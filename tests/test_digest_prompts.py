import json
import unittest

import test_digest_worker


class DigestPromptTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_digest_worker.DigestWorkerTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_all_workers_mark_first_prompt_for_session_exclusion(self):
        for worker in ("codex", "opencode", "kimi", "claude"):
            with self.subTest(worker=worker):
                self.fixture.record_worker(self.fixture.bin / worker, worker)
                self.fixture.worker_calls.unlink(missing_ok=True)
                result = self.fixture.run_script(f"digest_{worker}.sh")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                calls = self.fixture.read_calls(self.fixture.worker_calls)
                self.assertEqual(len(calls), 1)
                self.assertTrue(calls[0]["args"][-1].startswith("super-memory digest "))

    def test_claude_error_result_propagates_to_scheduler(self):
        result = {"type": "result", "is_error": True, "result": "usage quota exhausted"}
        self.fixture.write_executable(
            self.fixture.bin / "claude",
            f"print({json.dumps(json.dumps(result))})\n",
        )
        process = self.fixture.run_script("digest_claude.sh")
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("usage quota exhausted", process.stderr)
        self.assertNotIn("digest finished", process.stdout)

    def test_codex_prompt_uses_configured_skill_directory(self):
        custom_home = self.fixture.root / "codex profile"
        self.fixture.env["CODEX_HOME"] = str(custom_home)
        self.fixture.record_worker(self.fixture.bin / "codex", "codex")
        result = self.fixture.run_script("digest_codex.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        prompt = self.fixture.read_calls(self.fixture.worker_calls)[0]["args"][-1]
        self.assertIn(str(custom_home / "skills/super-memory/SKILL.md"), prompt)

    def test_opencode_error_event_propagates_even_when_cli_exits_zero(self):
        event = {"type": "error", "error": {"name": "APIError", "message": "usage quota exhausted"}}
        self.fixture.write_executable(
            self.fixture.bin / "opencode",
            f"print({json.dumps(json.dumps(event))})\n",
        )
        process = self.fixture.run_script("digest_opencode.sh")
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("usage quota exhausted", process.stderr)
        self.assertNotIn("digest finished", process.stdout)

    def test_opencode_quoted_error_in_model_text_is_success(self):
        event = {"type": "text", "part": {"text": '{"type":"error","message":"quota exhausted"}'}}
        self.fixture.write_executable(
            self.fixture.bin / "opencode",
            f"print({json.dumps(json.dumps(event))})\n",
        )
        process = self.fixture.run_script("digest_opencode.sh")
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("digest finished", process.stdout)

    def test_claude_structured_quota_report_survives_formatter(self):
        message = 'API Error: 429 {"error":{"code":"insufficient_quota","message":"usage quota exhausted"}}'
        event = {"type": "result", "is_error": True, "result": message}
        self.fixture.write_executable(
            self.fixture.bin / "claude",
            f"print({json.dumps(json.dumps(event))})\n",
        )
        process = self.fixture.run_script("digest_claude.sh")
        self.assertNotEqual(process.returncode, 0)
        error = json.loads(process.stderr)
        self.assertEqual(error, {"type": "error", "error": message})
        self.fixture.record_worker(self.fixture.bin / "opencode", "fallback")
        self.fixture.env["SM_DIGEST_WORKER"] = "claude"
        self.fixture.worker_calls.unlink(missing_ok=True)
        process = self.fixture.run_script()
        self.assertEqual(process.returncode, 0, process.stderr)
        calls = self.fixture.read_calls(self.fixture.worker_calls)
        self.assertEqual([call["name"] for call in calls], ["fallback"])
        self.assertFalse((self.fixture.home / ".super-memory/digest-quota.json").exists())


if __name__ == "__main__":
    unittest.main()
