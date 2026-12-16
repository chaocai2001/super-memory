"""Run installed digest workers with bounded retries and fallback."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

WORKERS = ("codex", "opencode", "kimi", "claude")


def available(worker: str) -> bool:
    explicit = os.environ.get(f"{worker.upper()}_BIN")
    if explicit:
        return os.access(explicit, os.X_OK) and Path(explicit).is_file()
    if shutil.which(worker):
        return True
    home = Path.home()
    defaults = {
        "codex": Path("/Applications/ChatGPT.app/Contents/Resources/codex"),
        "opencode": home / ".opencode/bin/opencode",
        "kimi": Path(os.environ.get("KIMI_CODE_HOME", str(home / ".kimi-code"))) / "bin/kimi",
        "claude": home / ".local/bin/claude",
    }
    path = defaults[worker]
    return path.is_file() and os.access(path, os.X_OK)


def read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"invalid digest state: {path}")
    return value


def offsets(path: Path) -> dict:
    files = read_json(path).get("files", {})
    if not isinstance(files, dict):
        raise ValueError(f"invalid digest cursors: {path}")
    return files


def run_worker(script: Path, env: dict[str, str]) -> int:
    return subprocess.run([str(script)], env=env, check=False).returncode


def retry_delays() -> tuple[float, float]:
    value = os.environ.get("SM_DIGEST_RETRY_BACKOFF_SECONDS", "300,900")
    try:
        delays = tuple(float(item) for item in value.split(","))
    except ValueError as error:
        raise ValueError("SM_DIGEST_RETRY_BACKOFF_SECONDS must contain two non-negative numbers") from error
    if len(delays) != 2 or any(not math.isfinite(delay) or delay < 0 for delay in delays):
        raise ValueError("SM_DIGEST_RETRY_BACKOFF_SECONDS must contain two non-negative numbers")
    return delays


def main(worker: str, repo: Path) -> int:
    home = Path.home() / ".super-memory"
    delays = retry_delays()
    maximum_value = os.environ.get("SM_DIGEST_MAX_SESSIONS")
    maximum = int(maximum_value) if maximum_value is not None else int(os.environ.get("SM_DIGEST_BATCHES", "10")) * 5
    if maximum <= 0:
        raise ValueError("digest max sessions must be a positive integer")
    candidates = ([worker] if worker != "auto" else []) + [
        name for name in WORKERS if name != worker and available(name)
    ]
    if not candidates:
        print("no codex, opencode, kimi, or claude CLI found; set CODEX_BIN, OPENCODE_BIN, KIMI_BIN, or CLAUDE_BIN", file=sys.stderr)
        return 1
    remaining = maximum
    last_status = 0
    for candidate_index, name in enumerate(candidates):
        for attempt in range(3):
            before = offsets(home / "state.json")
            env = dict(os.environ, SM_DIGEST_MAX_SESSIONS=str(remaining))
            status = run_worker(repo / f"scripts/digest_{name}.sh", env)
            last_status = status
            after = offsets(home / "state.json")
            # Cursor advances include empty records; counting them is conservative.
            remaining -= sum(value != before.get(key) for key, value in after.items())
            if status == 0:
                return 0
            if remaining <= 0:
                return 0
            if attempt < 2:
                delay = delays[attempt]
                print(f"{name} attempt {attempt + 1} failed; retrying in {delay:g} seconds", flush=True)
                time.sleep(delay)
        if candidate_index + 1 < len(candidates):
            following = candidates[candidate_index + 1]
            print(f"{name} failed 3 times; switching to {following}", flush=True)
    print("no eligible digest worker remains after three attempts each", flush=True)
    return last_status


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1], Path(sys.argv[2])))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"digest supervisor error: {error}", file=sys.stderr)
        sys.exit(2)
