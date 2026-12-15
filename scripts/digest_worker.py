"""Run installed digest workers once each, switching only after quota exhaustion."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import selectors
import shutil
import subprocess
import sys
import time

WORKERS = ("codex", "opencode", "kimi", "claude")
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
EXHAUSTED = re.compile(
    r"insufficient_quota|quota_exhausted|quota.{0,60}(?:exhausted|exceeded|depleted)"
    r"|(?:exhausted|exceeded|depleted).{0,60}quota"
    r"|(?:usage|weekly|monthly|daily|7[- ]day).{0,30}(?:quota|limit).{0,60}(?:exhausted|exceeded|reached)"
    r"|(?:reached|hit).{0,60}(?:usage|weekly|monthly|daily).{0,30}limit"
    r"|you(?:'ve| have) (?:hit|reached) your (?:usage )?limit"
    r"|(?:额度|配额|用量).{0,60}(?:耗尽|用尽|超限)", re.IGNORECASE,
)
ERROR_PREFIX = re.compile(
    r"^(?:error\b|\w*error\s*:|\[error\]|429\b|quota\b|usage (?:quota|limit)\b"
    r"|you(?:'ve| have) (?:hit|reached) your\b)",
    re.IGNORECASE,
)


def quota_error(line: bytes, stderr: bool) -> bool:
    text = ANSI.sub("", line.decode("utf-8", errors="replace")).strip()
    try:
        event = json.loads(text)
    except json.JSONDecodeError:
        # Model text and quoted transcripts on stdout are not error reports.
        return stderr and bool(ERROR_PREFIX.match(text) and EXHAUSTED.search(text))
    if not isinstance(event, dict):
        return False
    if event.get("type") == "error":
        error = event.get("error") or event.get("message") or event
    elif event.get("is_error") is True:
        error = event.get("result") or event.get("error") or event.get("message")
    elif isinstance(event.get("error"), (dict, str)) and set(event) <= {"error", "status", "code"}:
        error = event["error"]
    else:
        return False
    return bool(EXHAUSTED.search(json.dumps(error, ensure_ascii=False)))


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


def run_worker(script: Path, env: dict[str, str]) -> tuple[int, bool]:
    exhausted = False
    with subprocess.Popen([str(script)], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        with selectors.DefaultSelector() as selector:
            for stream, target, is_stderr in (
                (process.stdout, sys.stdout.buffer, False),
                (process.stderr, sys.stderr.buffer, True),
            ):
                selector.register(stream, selectors.EVENT_READ, [target, is_stderr, b"", False])
            while selector.get_map():
                for key, _ in selector.select():
                    target, is_stderr, pending, oversized = key.data
                    chunk = os.read(key.fd, 8192)
                    if not chunk:
                        if pending and not oversized:
                            exhausted |= quota_error(pending, is_stderr)
                        selector.unregister(key.fileobj)
                        continue
                    target.write(chunk)
                    target.flush()
                    pieces = (pending + chunk).split(b"\n")
                    for line in pieces[:-1]:
                        if not oversized and len(line) <= 65536:
                            exhausted |= quota_error(line, is_stderr)
                        oversized = False
                    tail = pieces[-1]
                    oversized |= len(tail) > 65536
                    key.data[2:] = [b"" if oversized else tail, oversized]
        status = process.wait()
    # A successful model discussion containing an error example is not a failure.
    return status, status != 0 and exhausted


def main(worker: str, repo: Path) -> int:
    home = Path.home() / ".super-memory"
    quota_path = home / "digest-quota.json"
    cooldown = int(os.environ.get("SM_DIGEST_QUOTA_COOLDOWN_SECONDS", "86400"))
    maximum_value = os.environ.get("SM_DIGEST_MAX_SESSIONS")
    maximum = int(maximum_value) if maximum_value is not None else int(os.environ.get("SM_DIGEST_BATCHES", "10")) * 5
    if cooldown <= 0 or maximum <= 0:
        raise ValueError("digest quota cooldown and max sessions must be positive integers")
    quotas = read_json(quota_path)
    if any(name not in WORKERS or not isinstance(until, (int, float))
           or not math.isfinite(until) for name, until in quotas.items()):
        raise ValueError(f"invalid quota cooldown state: {quota_path}")
    candidates = ([worker] if worker != "auto" else []) + [
        name for name in WORKERS if name != worker and available(name)
    ]
    if not candidates:
        print("no codex, opencode, kimi, or claude CLI found; set CODEX_BIN, OPENCODE_BIN, KIMI_BIN, or CLAUDE_BIN", file=sys.stderr)
        return 1
    remaining = maximum
    last_status = 0
    for name in candidates:
        if quotas.get(name, 0) > time.time():
            print(f"{name} quota cooldown active, skip", flush=True)
            continue
        before = offsets(home / "state.json")
        env = dict(os.environ, SM_DIGEST_MAX_SESSIONS=str(remaining))
        status, exhausted = run_worker(repo / f"scripts/digest_{name}.sh", env)
        if not exhausted:
            return status
        quotas[name] = time.time() + cooldown
        home.mkdir(parents=True, exist_ok=True)
        temporary = quota_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(quotas))
        temporary.replace(quota_path)
        print(f"{name} quota exhausted; paused for {cooldown} seconds, trying another installed worker", flush=True)
        after = offsets(home / "state.json")
        # Cursor advances include empty records; counting them is conservative.
        remaining -= sum(value != before.get(key) for key, value in after.items())
        last_status = status
        if remaining <= 0:
            return 0
    print("no eligible digest worker remains; waiting for quota cooldown", flush=True)
    return last_status


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1], Path(sys.argv[2])))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"digest supervisor error: {error}", file=sys.stderr)
        sys.exit(2)
