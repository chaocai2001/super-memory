import fcntl
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class DigestWorkerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        self.repo = self.root / "repo"
        self.scripts = self.repo / "scripts"
        self.scripts.mkdir(parents=True)
        for source in SCRIPTS.glob("digest*.sh"):
            shutil.copy2(source, self.scripts / source.name)
        shutil.copy2(SCRIPTS / "digest_worker.py", self.scripts / "digest_worker.py")

        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for command in ("dirname", "date", "mkdir"):
            (self.bin / command).symlink_to(shutil.which(command))
        (self.bin / "python3").symlink_to(sys.executable)

        self.pending_calls = self.root / "pending.jsonl"
        self.worker_calls = self.root / "workers.jsonl"
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.bin),
            "SM_DIGEST_LOCK_FILE": str(self.root / "digest.lock"),
            "SM_TEST_PENDING_CALLS": str(self.pending_calls),
            "SM_TEST_WORKER_CALLS": str(self.worker_calls),
            "SM_TEST_PENDING": json.dumps({"sessions": [{"session_id": "test"}]}),
            "SM_TEST_PENDING_STATUS": "0",
            "SM_DIGEST_RETRY_BACKOFF_SECONDS": "0,0",
        }
        self.write_executable(self.repo / ".venv/bin/supermemory", """
import os
import sys
import json
with open(os.environ["SM_TEST_PENDING_CALLS"], "a") as calls:
    calls.write(json.dumps(sys.argv[1:]) + "\\n")
print(os.environ["SM_TEST_PENDING"])
if os.environ["SM_TEST_PENDING_STATUS"] != "0":
    print("pending command failed", file=sys.stderr)
sys.exit(int(os.environ["SM_TEST_PENDING_STATUS"]))
""")

    def write_executable(self, path: Path, source: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!{sys.executable}\n" + source.lstrip())
        path.chmod(0o755)
        return path

    def record_worker(self, path: Path, name: str) -> Path:
        return self.write_executable(path, f"""
import json
import os
import sys
with open(os.environ["SM_TEST_WORKER_CALLS"], "a") as calls:
    calls.write(json.dumps({{
        "name": {name!r}, "args": sys.argv[1:],
        "max_sessions": os.environ.get("SM_DIGEST_MAX_SESSIONS"),
        "idle_seconds": os.environ.get("SM_DIGEST_IDLE_SECONDS"),
    }}) + "\\n")
""")

    def stub_workers(self) -> None:
        for worker in ("codex", "opencode", "kimi", "claude"):
            self.record_worker(self.scripts / f"digest_{worker}.sh", worker)

    def run_script(self, name: str = "digest.sh", *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["/bin/bash", str(self.scripts / name), *args],
            env=self.env,
            cwd=self.repo,
            text=True,
            capture_output=True,
            timeout=10,
        )

    def read_calls(self, path: Path) -> list:
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def assert_success(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_sync_before_empty_pending_and_failure_is_nonfatal(self) -> None:
        config = self.home / ".super-memory/spaces.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text("[spaces.test]\n")
        self.write_executable(self.repo / ".venv/bin/supermemory", """
import os, sys, json
with open(os.environ["SM_TEST_PENDING_CALLS"], "a") as calls:
    calls.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "sync":
    sys.exit(2)
print('{"sessions":[]}')
""")
        result = self.run_script()
        self.assert_success(result)
        self.assertIn("team sync incomplete", result.stderr)
        self.assertEqual([c[0] for c in self.read_calls(self.pending_calls)], ["sync", "pending"])
        self.assertFalse(self.worker_calls.exists())

    def test_pinned_workers_override_available_codex(self) -> None:
        self.stub_workers()
        self.record_worker(self.bin / "codex", "codex-cli")
        for worker in ("codex", "opencode", "kimi", "claude"):
            with self.subTest(worker=worker):
                self.env["SM_DIGEST_WORKER"] = worker
                self.worker_calls.unlink(missing_ok=True)
                result = self.run_script()
                self.assert_success(result)
                calls = self.read_calls(self.worker_calls)
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0]["name"], worker)
                self.assertEqual(calls[0]["args"], [])

    def test_auto_preserves_codex_priority_and_forwards_limits(self) -> None:
        self.stub_workers()
        for worker in ("codex", "opencode", "kimi", "claude"):
            self.record_worker(self.bin / worker, worker)
        for selector in (None, "auto"):
            with self.subTest(selector=selector):
                if selector is not None:
                    self.env["SM_DIGEST_WORKER"] = selector
                self.worker_calls.unlink(missing_ok=True)
                result = self.run_script("digest.sh", "--max-sessions", "7", "--idle-seconds", "90")
                self.assert_success(result)
                call = self.read_calls(self.worker_calls)[0]
                self.assertEqual(call["name"], "codex")
                self.assertEqual(call["max_sessions"], "7")
                self.assertEqual(call["idle_seconds"], "90")
                self.assertEqual(
                    self.read_calls(self.pending_calls)[-1],
                    ["pending", "--json", "--idle-seconds", "90", "--limit", "1"],
                )

    def test_invalid_selector_fails_before_pending_or_dispatch(self) -> None:
        self.stub_workers()
        self.env["SM_DIGEST_WORKER"] = "typo"
        self.env["SM_TEST_PENDING"] = json.dumps({"sessions": []})
        result = self.run_script()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("SM_DIGEST_WORKER", result.stderr)
        self.assertEqual(self.read_calls(self.pending_calls), [])
        self.assertEqual(self.read_calls(self.worker_calls), [])

    def test_existing_lock_prevents_pending_and_dispatch(self) -> None:
        self.stub_workers()
        with Path(self.env["SM_DIGEST_LOCK_FILE"]).open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_script()
        self.assert_success(result)
        self.assertIn("another digest is running", result.stdout)
        self.assertEqual(self.read_calls(self.pending_calls), [])
        self.assertEqual(self.read_calls(self.worker_calls), [])

    def test_empty_pending_starts_no_worker(self) -> None:
        workers = ("codex", "opencode", "kimi", "claude")
        for worker in workers:
            self.record_worker(self.bin / worker, worker)
        self.env["SM_DIGEST_WORKER"] = "opencode"
        self.env["SM_TEST_PENDING"] = json.dumps({"sessions": [], "deferred_sessions": 2})
        for script in ("digest.sh", *(f"digest_{worker}.sh" for worker in workers)):
            with self.subTest(script=script):
                result = self.run_script(script)
                self.assert_success(result)
                self.assertIn("skip", result.stdout)
                self.assertEqual(self.read_calls(self.worker_calls), [])
                self.assertTrue(all(args[0] in {"sync", "pending"} for args in self.read_calls(self.pending_calls)))

    def test_explicit_opencode_path_with_spaces_overrides_path_and_home(self) -> None:
        explicit = self.record_worker(self.root / "custom tools/opencode binary", "explicit")
        self.record_worker(self.bin / "opencode", "path")
        self.record_worker(self.home / ".opencode/bin/opencode", "home")
        self.env["OPENCODE_BIN"] = str(explicit)
        self.env["SM_DIGEST_MAX_SESSIONS"] = "7"
        self.env["SM_DIGEST_IDLE_SECONDS"] = "90"
        result = self.run_script("digest_opencode.sh")
        self.assert_success(result)
        calls = self.read_calls(self.worker_calls)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "explicit")
        args = calls[0]["args"]
        self.assertEqual(args[:6], ["run", "--title", "super-memory digest", "--dangerously-skip-permissions", "--dir", str(self.repo)])
        self.assertIn("--idle-seconds 90", args[-1])
        self.assertIn("7", args[-1])
        self.assertEqual(self.read_calls(self.pending_calls)[0], ["pending", "--json", "--idle-seconds", "90", "--limit", "1"])

    def test_opencode_path_takes_priority_over_home(self) -> None:
        self.record_worker(self.bin / "opencode", "path")
        self.record_worker(self.home / ".opencode/bin/opencode", "home")
        result = self.run_script("digest_opencode.sh")
        self.assert_success(result)
        self.assertEqual(self.read_calls(self.worker_calls)[0]["name"], "path")

    def test_explicit_opencode_model_is_forwarded_once(self) -> None:
        self.record_worker(self.bin / "opencode", "opencode")
        self.env["OPENCODE_MODEL"] = "mv/qwen3.7-max"
        self.env["SM_DIGEST_WORKER"] = "opencode"
        result = self.run_script()
        self.assert_success(result)
        args = self.read_calls(self.worker_calls)[0]["args"]
        self.assertEqual(args[:3], ["run", "--model", "mv/qwen3.7-max"])
        self.assertEqual(args.count("--model"), 1)

    def test_pinned_opencode_uses_home_fallback_with_minimal_path(self) -> None:
        self.record_worker(self.bin / "codex", "codex")
        self.record_worker(self.home / ".opencode/bin/opencode", "home")
        self.env["SM_DIGEST_WORKER"] = "opencode"
        result = self.run_script()
        self.assert_success(result)
        self.assertEqual(self.read_calls(self.worker_calls)[0]["name"], "home")

    def test_missing_opencode_falls_back_only_through_scheduler(self) -> None:
        self.record_worker(self.bin / "codex", "codex")
        self.env["SM_DIGEST_WORKER"] = "opencode"
        result = self.run_script("digest_opencode.sh")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OPENCODE_BIN", result.stderr)
        self.assertEqual(self.read_calls(self.worker_calls), [])

        result = self.run_script()
        self.assert_success(result)
        self.assertIn("opencode failed 3 times; switching to codex", result.stdout)
        self.assertEqual([call["name"] for call in self.read_calls(self.worker_calls)], ["codex"])

    def test_missing_explicit_opencode_does_not_use_path_fallback(self) -> None:
        self.record_worker(self.bin / "opencode", "path")
        self.env["OPENCODE_BIN"] = str(self.root / "missing opencode")
        result = self.run_script("digest_opencode.sh")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(self.env["OPENCODE_BIN"], result.stderr)
        self.assertEqual(self.read_calls(self.worker_calls), [])

    def test_pending_command_failure_is_not_reported_as_empty(self) -> None:
        self.record_worker(self.bin / "opencode", "opencode")
        self.record_worker(self.bin / "codex", "codex")
        self.env["SM_DIGEST_WORKER"] = "opencode"
        self.env["SM_TEST_PENDING"] = json.dumps({"sessions": []})
        self.env["SM_TEST_PENDING_STATUS"] = "7"
        for script in ("digest.sh", "digest_opencode.sh", "digest_codex.sh"):
            with self.subTest(script=script):
                result = self.run_script(script)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("pending command failed", result.stderr)
                self.assertNotIn("skip", result.stdout)
                self.assertEqual(self.read_calls(self.worker_calls), [])

    def test_invalid_pending_json_is_not_reported_as_empty(self) -> None:
        self.record_worker(self.bin / "opencode", "opencode")
        self.record_worker(self.bin / "codex", "codex")
        self.env["SM_DIGEST_WORKER"] = "opencode"
        self.env["SM_TEST_PENDING"] = "not json"
        for script in ("digest.sh", "digest_opencode.sh", "digest_codex.sh"):
            with self.subTest(script=script):
                result = self.run_script(script)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(result.stderr)
                self.assertNotIn("skip", result.stdout)
                self.assertEqual(self.read_calls(self.worker_calls), [])

    def test_invalid_sessions_field_is_not_an_empty_queue(self) -> None:
        self.record_worker(self.bin / "codex", "codex")
        self.env["SM_TEST_PENDING"] = json.dumps({"sessions": {}})
        for script in ("digest.sh", "digest_codex.sh"):
            with self.subTest(script=script):
                result = self.run_script(script)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("skip", result.stdout)
                self.assertEqual(self.read_calls(self.worker_calls), [])

    def worker_cli(self, worker: str, message: str = "Error: worker failed",
                   status: int = 1, stdout: bool = False, advances: int = 0,
                   succeed_on: int | None = None) -> None:
        # Prevent host-wide application paths from leaking into isolated tests.
        for name in ("codex", "opencode", "kimi", "claude"):
            self.env[f"{name.upper()}_BIN"] = str(self.bin / name)
        self.write_executable(self.bin / worker, f"""
import json
import os
from pathlib import Path
import sys
calls_path = Path(os.environ["SM_TEST_WORKER_CALLS"])
attempt_path = calls_path.with_name(calls_path.name + ".{worker}.attempts")
attempt = int(attempt_path.read_text()) + 1 if attempt_path.exists() else 1
attempt_path.write_text(str(attempt))
with calls_path.open("a") as calls:
    calls.write(json.dumps({{"name": {worker!r}, "max_sessions": os.environ.get("SM_DIGEST_MAX_SESSIONS"), "args": sys.argv[1:]}}) + "\\n")
if {advances}:
    state = Path.home() / ".super-memory/state.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({{"files": {{str(i): {{"offset": attempt}} for i in range({advances})}}}}))
print({message!r}, file=sys.stdout if {stdout} else sys.stderr)
sys.exit(0 if attempt == {succeed_on!r} else {status})
""")

    def test_second_attempt_success_stops_without_fallback(self) -> None:
        self.env["SM_DIGEST_WORKER"] = "kimi"
        self.worker_cli("kimi", succeed_on=2)
        self.record_worker(self.bin / "opencode", "opencode")
        result = self.run_script()
        self.assert_success(result)
        self.assertEqual([call["name"] for call in self.read_calls(self.worker_calls)], ["kimi", "kimi"])
        self.assertFalse((self.home / ".super-memory/digest-quota.json").exists())

    def test_three_failures_switch_and_next_run_retries_preferred_worker(self) -> None:
        self.env["SM_DIGEST_WORKER"] = "kimi"
        self.env["OPENCODE_MODEL"] = "provider/alternate-model"
        self.worker_cli("kimi")
        self.record_worker(self.bin / "opencode", "opencode")
        for _ in range(2):
            self.worker_calls.unlink(missing_ok=True)
            result = self.run_script()
            self.assert_success(result)
            calls = self.read_calls(self.worker_calls)
            self.assertEqual([call["name"] for call in calls], ["kimi", "kimi", "kimi", "opencode"])
            self.assertEqual(calls[-1]["args"][:3], ["run", "--model", "provider/alternate-model"])
            self.assertIn("kimi failed 3 times; switching to opencode", result.stdout)
            self.assertFalse((self.home / ".super-memory/digest-quota.json").exists())

    def test_all_workers_get_three_attempts_then_return_last_failure(self) -> None:
        self.env["SM_DIGEST_WORKER"] = "auto"
        for status, name in enumerate(("codex", "opencode", "kimi", "claude"), 1):
            self.worker_cli(name, status=status)
        result = self.run_script()
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        calls = self.read_calls(self.worker_calls)
        self.assertEqual([call["name"] for call in calls],
                         [name for name in ("codex", "opencode", "kimi", "claude") for _ in range(3)])
        self.assertFalse((self.home / ".super-memory/digest-quota.json").exists())

    def test_error_format_does_not_change_three_attempt_policy(self) -> None:
        cases = (
            "Error: network disconnected",
            "Error: 429 usage quota exhausted",
            'USER: previous error was "429 usage quota exhausted"',
            json.dumps({"type": "error", "error": {"data": {
                "code": "insufficient_user_quota", "message": "Not enough quota to pre-consume",
            }}}),
        )
        self.env["SM_DIGEST_WORKER"] = "opencode"
        for message in cases:
            with self.subTest(message=message):
                self.worker_cli("opencode", message, stdout=True)
                self.record_worker(self.bin / "kimi", "kimi")
                self.worker_calls.unlink(missing_ok=True)
                result = self.run_script()
                self.assert_success(result)
                calls = self.read_calls(self.worker_calls)
                self.assertEqual([call["name"] for call in calls], ["opencode", "opencode", "opencode", "kimi"])
                self.assertFalse((self.home / ".super-memory/digest-quota.json").exists())

    def test_success_exit_never_retries_regardless_of_output_text(self) -> None:
        self.env["SM_DIGEST_WORKER"] = "kimi"
        self.worker_cli("kimi", "Error: 429 usage quota exhausted", status=0)
        self.record_worker(self.bin / "opencode", "opencode")
        self.assert_success(self.run_script())
        self.assertEqual([call["name"] for call in self.read_calls(self.worker_calls)], ["kimi"])

    def test_default_retry_delays_and_no_sleep_before_fallback(self) -> None:
        spec = importlib.util.spec_from_file_location("digest_worker", SCRIPTS / "digest_worker.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with (
            mock.patch.dict(module.os.environ, {"SM_DIGEST_MAX_SESSIONS": "5"}, clear=True),
            mock.patch.object(module, "available", side_effect=lambda name: name == "kimi"),
            mock.patch.object(module, "offsets", return_value={}),
            mock.patch.object(module, "run_worker", side_effect=[1, 1, 1, 0]),
            mock.patch.object(module.time, "sleep") as sleep,
        ):
            self.assertEqual(module.main("opencode", self.repo), 0)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [300.0, 900.0])

    def test_partial_progress_reduces_fallback_session_budget(self) -> None:
        self.env["SM_DIGEST_WORKER"] = "kimi"
        self.worker_cli("kimi", advances=1)
        self.record_worker(self.bin / "opencode", "opencode")
        self.assert_success(self.run_script("digest.sh", "--max-sessions", "5"))
        calls = self.read_calls(self.worker_calls)
        self.assertEqual([call["max_sessions"] for call in calls], ["5", "4", "3", "2"])

    def test_exhausted_session_budget_stops_before_retry_or_fallback(self) -> None:
        self.env["SM_DIGEST_WORKER"] = "kimi"
        self.worker_cli("kimi", advances=5)
        self.record_worker(self.bin / "opencode", "opencode")
        self.assert_success(self.run_script("digest.sh", "--max-sessions", "5"))
        self.assertEqual([call["name"] for call in self.read_calls(self.worker_calls)], ["kimi"])

    def test_supervisor_retains_lock_while_worker_runs(self) -> None:
        self.env["SM_DIGEST_WORKER"] = "kimi"
        for name in ("codex", "opencode", "kimi", "claude"):
            self.env[f"{name.upper()}_BIN"] = str(self.bin / name)
        self.write_executable(self.bin / "kimi", """
import fcntl
import os
with open(os.environ["SM_DIGEST_LOCK_FILE"], "w") as lock:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("supervisor lock retained")
    else:
        raise SystemExit("supervisor lost lock")
""")
        result = self.run_script()
        self.assert_success(result)
        self.assertIn("supervisor lock retained", result.stdout)

    def test_invalid_retry_delays_prevent_worker_calls(self) -> None:
        self.env["SM_DIGEST_WORKER"] = "opencode"
        self.record_worker(self.bin / "opencode", "opencode")
        for value in ("", "1", "-1,2", "1,2,3", "abc,2", "nan,2"):
            with self.subTest(value=value):
                self.env["SM_DIGEST_RETRY_BACKOFF_SECONDS"] = value
                result = self.run_script()
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("SM_DIGEST_RETRY_BACKOFF_SECONDS", result.stderr)
                self.assertEqual(self.read_calls(self.worker_calls), [])


if __name__ == "__main__":
    unittest.main()
