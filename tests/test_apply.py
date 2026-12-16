import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from super_memory import cli
from super_memory.state import State
from super_memory.wiki import WikiStore


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.logs = self.root / "sessions"
        self.logs.mkdir()
        self.wiki = WikiStore(self.root / "wiki")
        self.state_path = self.root / "state.json"
        self.options = ["--wiki-dir", str(self.wiki.root), "--state-dir", str(self.root)]

    def add_turn(self, sid, text):
        record = {"type": "response_item", "payload": {"type": "message", "role": "user", "content": text}}
        path = self.logs / (sid + ".jsonl")
        with path.open("a") as stream:
            print(json.dumps(record), file=stream)
        return path

    def run_cli(self, *arguments, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(self.options + list(arguments))
        self.assertEqual(code, expected, err.getvalue() + out.getvalue())
        return out.getvalue()

    def pending(self):
        return json.loads(self.run_cli("pending", "--json", "--source", "codex", "--sessions-dir", str(self.logs)))

    def apply_args(self, checkpoint, results):
        cp, ops = self.root / "checkpoint.json", self.root / "ops.json"
        cp.write_text(json.dumps(checkpoint))
        ops.write_text(json.dumps({"sessions": results}))
        return ["apply", "--checkpoint", str(cp), "--ops", str(ops)]

    def result(self, sid, text):
        return {"session_id": sid, "log_entry": text, "ops": [
            {"action": "revise", "page": "decisions", "section": "Facts", "content": text},
        ]}

    def test_invalid_ops_and_unknown_ids_leave_session_pending(self):
        path = self.add_turn("first", "project facts")
        self.add_turn("second", "short-lived message")
        checkpoint = self.pending()
        invalid = self.result("first", "must not write")
        invalid["ops"].append({"action": "apend"})
        valid = {"session_id": "second", "ops": []}
        self.run_cli(*self.apply_args(checkpoint, [invalid, self.result("unknown", "incorrect"), valid]), expected=2)
        self.assertEqual([s["session_id"] for s in self.pending()["sessions"]], ["first"])
        self.assertNotIn(str(path), State(self.state_path).files)
        self.assertEqual(self.wiki.list_pages(), [])
        self.assertFalse(self.wiki.log_path.exists())

    def test_stale_checkpoint_cannot_rewind_cursor_or_replace_revision(self):
        path = self.add_turn("one", "first decision")
        old = self.pending()
        first = self.result("one", "old")
        self.run_cli(*self.apply_args(old, [first]))
        self.add_turn("one", "changed decision")
        new = self.pending()
        updated = self.result("one", "current")
        self.run_cli(*self.apply_args(new, [updated]))
        self.run_cli(*self.apply_args(new, [updated]))  # Retrying a completed batch.
        self.run_cli(*self.apply_args(old, [first]), expected=2)
        del old["sessions"][0]["start_offset"]  # A pre-start_offset checkpoint.
        self.run_cli(*self.apply_args(old, [first]), expected=2)
        self.assertEqual(self.wiki.load_page("decisions").sections, {"Facts": "current"})
        self.assertEqual(State(self.state_path).offset_for(str(path)), path.stat().st_size)
        self.assertEqual(self.wiki.log_path.read_text().count("(session one)"), 2)
        self.assertEqual(self.pending()["sessions"], [])

    def test_pending_scan_does_not_overwrite_concurrent_apply(self):
        session = self.add_turn("one", "project facts")
        checkpoint = self.pending()
        empty = self.logs / "empty.jsonl"
        empty.write_text(json.dumps({"type": "session_meta", "payload": {"id": "empty"}}) + "\n")
        collect = cli._collect_pending

        def scan_then_apply(*args, **kwargs):
            scan = collect(*args, **kwargs)
            self.run_cli(*self.apply_args(checkpoint, [self.result("one", "fact")]))
            return scan

        with mock.patch.object(cli, "_collect_pending", side_effect=scan_then_apply):
            self.pending()
        state = State(self.state_path)
        for path in (session, empty):
            self.assertEqual(state.offset_for(str(path)), path.stat().st_size)
        self.assertEqual(self.pending()["sessions"], [])

    def test_retry_after_failed_cursor_write_records_log_entry_once(self):
        self.add_turn("one", "initial decision")
        result = self.result("one", "decision")
        args = self.apply_args(self.pending(), [result])
        with mock.patch.object(Path, "replace", side_effect=OSError("cursor write failed")):
            self.run_cli(*args, expected=2)
        self.assertFalse(self.state_path.exists())
        self.run_cli(*args)
        self.assertEqual(self.wiki.log_path.read_text().count("(session one)"), 1)
        self.add_turn("one", "later confirmation")
        self.run_cli(*self.apply_args(self.pending(), [result]))
        self.assertEqual(self.wiki.log_path.read_text().count("(session one)"), 2)

    def test_archived_source_can_be_confirmed_from_its_checkpoint(self):
        path = self.add_turn("one", "ordinary decision")
        checkpoint = self.pending()
        path.rename(path.with_suffix(".archived"))
        self.run_cli(*self.apply_args(checkpoint, [self.result("one", "archived decision")]))
        self.assertEqual(self.wiki.load_page("decisions").sections["Facts"], "archived decision")

    def test_rewrite_between_pending_and_apply_rejects_old_ops(self):
        path = self.add_turn("one", "a" * 70000 + "old")
        checkpoint = self.pending()
        path.write_text(path.read_text().replace("old", "longer replacement"))
        self.run_cli(*self.apply_args(checkpoint, [self.result("one", "outdated")]), expected=2)
        self.assertEqual(self.wiki.list_pages(), [])
        self.assertFalse(self.wiki.log_path.exists())
        self.assertNotIn(str(path), State(self.state_path).files)
        self.assertEqual(len(self.pending()["sessions"]), 1)

    def test_checkpoint_accepts_append_and_uses_real_start_after_truncation(self):
        path = self.add_turn("one", "a long original line" * 20)
        checkpoint = self.pending()
        self.add_turn("one", "later")
        self.run_cli(*self.apply_args(checkpoint, [self.result("one", "original")]))
        later = self.pending()
        self.assertIn("later", later["sessions"][0]["transcript"])
        self.run_cli(*self.apply_args(later, [self.result("one", "later")]))
        path.write_text("")
        self.add_turn("one", "short")
        truncated = self.pending()
        meta = truncated["sessions"][0]
        self.assertGreater(meta["start_offset"], meta["end_offset"])
        self.assertEqual(meta["read_offset"], 0)
        self.run_cli(*self.apply_args(truncated, [self.result("one", "recovered")]))
        self.assertEqual(self.wiki.load_page("decisions").sections["Facts"], "recovered")
        self.assertEqual(self.pending()["sessions"], [])

    def test_two_processes_acknowledge_one_checkpoint_only_once(self):
        self.add_turn("one", "project facts")
        args = self.apply_args(self.pending(), [self.result("one", "concurrent fact")])
        command = [sys.executable, "-m", "super_memory.cli", *self.options, *args]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first:
            second = subprocess.run(command, capture_output=True, timeout=10)
            stdout, stderr = first.communicate(timeout=10)
            self.assertEqual(first.returncode, 0, stdout + stderr)
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(self.wiki.log_path.read_text().count("(session one)"), 1)
        self.assertEqual(self.pending()["sessions"], [])

    def test_logs_with_the_same_id_are_acknowledged_independently(self):
        first = self.add_turn("one", "project facts")
        copy = self.logs / "another-project" / first.name
        copy.parent.mkdir()
        copy.write_bytes(first.read_bytes())
        paths = []
        for _ in (first, copy):
            checkpoint = self.pending()
            self.assertEqual(len(checkpoint["sessions"]), 1)
            paths.append(checkpoint["sessions"][0]["source_file"])
            self.run_cli(*self.apply_args(checkpoint, [{"session_id": "one", "ops": []}]))
        self.assertCountEqual(paths, [str(first), str(copy)])
        self.assertEqual(self.pending()["sessions"], [])

    def test_ingest_does_not_apply_a_model_result_after_another_writer(self):
        self.add_turn("one", "project facts")
        checkpoint = self.pending()

        def finish_after_apply(*args, **kwargs):
            self.run_cli(*self.apply_args(checkpoint, [self.result("one", "accepted")]))
            return self.result("one", "stale")

        with mock.patch.object(cli, "load_config"), mock.patch.object(cli, "distill", side_effect=finish_after_apply):
            self.run_cli("ingest", "--source", "codex", "--sessions-dir", str(self.logs))
        self.assertEqual(self.wiki.load_page("decisions").sections, {"Facts": "accepted"})
        self.assertEqual(self.wiki.log_path.read_text().count("(session one)"), 1)
