import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from super_memory.cli import _collect_pending, cmd_apply
from super_memory.parser_codex import default_sessions_dir, find_log_files, parse_file
from super_memory.state import State


class ParserCodexTests(unittest.TestCase):
    session_id = "01a25400-1234-7000-8000-abcdef123456"
    child_id = "01a25401-1234-7000-8000-abcdef654321"
    timestamp = "2026-10-01T10:11:12.123Z"

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.sessions_dir = self.root / "sessions"
        self.sessions_dir.mkdir()
        self.path = self.sessions_dir / f"rollout-2026-10-01T10-11-12-{self.session_id}.jsonl"
        self.state_path = self.root / "state" / "state.json"

    def tearDown(self):
        self.tempdir.cleanup()

    def record(self, record_type, payload):
        return (json.dumps({
            "type": record_type, "timestamp": self.timestamp, "payload": payload,
        }, ensure_ascii=False) + "\n").encode()

    def metadata(self, session_id=None, parent_id=None):
        return self.record("session_meta", {
            "id": session_id or self.session_id,
            "session_id": parent_id or session_id or self.session_id,
            "cwd": "/tmp/project", "timestamp": self.timestamp,
        })

    def message(self, text, role="user"):
        return self.record("response_item", {
            "type": "message", "role": role,
            "content": [{"type": "input_text" if role == "user" else "output_text", "text": text}],
        })

    def pending(self, state):
        pending, deferred = _collect_pending(
            state, sources=["codex"], sessions_dir=self.sessions_dir,
        )
        self.assertEqual(deferred, 0)
        return pending

    def apply(self, pending, session_id):
        checkpoint = self.root / "checkpoint.json"
        checkpoint.write_text(json.dumps({"sessions": pending}))
        ops = self.root / "ops.json"
        ops.write_text(json.dumps({"sessions": [{"session_id": session_id, "ops": []}]}))
        args = argparse.Namespace(
            wiki_dir=str(self.root / "wiki"), state_dir=str(self.state_path.parent),
            ops=str(ops), checkpoint=str(checkpoint),
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cmd_apply(args), 0)

    def test_incremental_read_preserves_metadata_without_replaying_messages(self):
        prefix = self.metadata() + self.message("old question")
        self.path.write_bytes(prefix + self.message("new answer", "assistant"))

        transcript, end = parse_file(self.path, len(prefix))

        self.assertEqual(transcript.session_id, self.session_id)
        self.assertEqual(transcript.cwd, "/tmp/project")
        self.assertEqual(transcript.started_at, "2026-10-01T10:11:12")
        self.assertEqual([turn.text for turn in transcript.turns], ["new answer"])
        self.assertEqual(end, self.path.stat().st_size)

        state = State(self.state_path)
        state.mark_distilled(str(self.path), len(prefix), "abcdef123456")
        pending = self.pending(state)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["session_id"], self.session_id)
        self.assertEqual(pending[0]["date"], "2026-10-01")
        self.assertEqual(pending[0]["cwd"], "/tmp/project")
        self.assertNotIn("old question", pending[0]["transcript"])

    def test_fork_ordinal_skips_inherited_records_even_across_partial_reads(self):
        header = self.record("session_meta", {"id": self.child_id, "parent_thread_id": self.session_id,
                                               "subagent_history_start_ordinal": 3})
        prefix = header + self.metadata() + self.message("copied")
        self.path.write_bytes(prefix + self.message("local work", "assistant"))
        for offset in (0, len(header), len(prefix)):
            transcript, end = parse_file(self.path, offset)
            self.assertEqual([turn.text for turn in transcript.turns], ["local work"])
            self.assertEqual(transcript.read_offset, offset)
            self.assertEqual(end, self.path.stat().st_size)
        self.path.write_bytes(self.path.read_bytes() + self.message("next"))
        self.assertEqual([t.text for t in parse_file(self.path, end)[0].turns], ["next"])
        self.path.write_bytes(prefix + self.message("super-rsi review task"))
        self.assertEqual(find_log_files(self.sessions_dir), [])

    def test_child_uses_own_id_in_full_and_incremental_reads(self):
        prefix = self.metadata(self.child_id, self.session_id)
        self.path.write_bytes(prefix + self.message("child question"))

        for offset in (0, len(prefix)):
            with self.subTest(offset=offset):
                transcript, _ = parse_file(self.path, offset)
                self.assertEqual(transcript.session_id, self.child_id)

    def test_first_metadata_is_authoritative_when_fork_copies_parent_metadata(self):
        child_header = self.metadata(self.child_id, self.session_id)
        copied_parent = self.record("session_meta", {
            "id": self.session_id, "session_id": self.session_id,
            "cwd": "/tmp/parent-project", "timestamp": "2026-09-01T08:00:00Z",
        })
        self.path.write_bytes(child_header + copied_parent + self.message("forked question"))

        for offset in (0, len(child_header), len(child_header + copied_parent)):
            with self.subTest(offset=offset):
                transcript, _ = parse_file(self.path, offset)
                self.assertEqual(transcript.session_id, self.child_id)
                self.assertEqual(transcript.cwd, "/tmp/project")
                self.assertEqual(transcript.started_at, "2026-10-01T10:11:12")
                self.assertEqual([turn.text for turn in transcript.turns], ["forked question"])

    def test_legacy_session_id_only_metadata_remains_supported(self):
        prefix = self.record("session_meta", {
            "session_id": self.session_id, "cwd": "/legacy", "timestamp": self.timestamp,
        })
        self.path.write_bytes(prefix + self.message("legacy question"))

        for offset in (0, len(prefix)):
            with self.subTest(offset=offset):
                transcript, _ = parse_file(self.path, offset)
                self.assertEqual(transcript.session_id, self.session_id)
                self.assertEqual(transcript.cwd, "/legacy")

    def test_missing_metadata_preserves_filename_id_without_replaying_first_message(self):
        prefix = self.message("old question")
        for name, expected in ((self.path.name, self.session_id), ("manual-session.jsonl", "manual-session")):
            with self.subTest(filename=name):
                path = self.sessions_dir / name
                path.write_bytes(prefix + self.message("new question"))
                full, _ = parse_file(path)
                resumed, _ = parse_file(path, len(prefix))
                self.assertEqual(full.session_id, expected)
                self.assertEqual(resumed.session_id, expected)
                self.assertEqual([turn.text for turn in resumed.turns], ["new question"])

    def test_incomplete_utf8_tail_is_retried_without_duplicates(self):
        prefix = self.metadata() + self.message("first")
        second = self.message("补写后的消息")
        split = second.index("补".encode()) + 1
        self.path.write_bytes(prefix + second[:split])

        initial, offset = parse_file(self.path)

        self.assertEqual([turn.text for turn in initial.turns], ["first"])
        self.assertEqual(offset, len(prefix))
        with self.path.open("ab") as fh:
            fh.write(second[split:])
        resumed, end = parse_file(self.path, offset)
        self.assertEqual([turn.text for turn in resumed.turns], ["补写后的消息"])
        self.assertEqual(end, self.path.stat().st_size)
        self.assertEqual(parse_file(self.path, end), (None, end))

    def test_partial_only_file_does_not_advance_cursor(self):
        message = self.message("eventually complete")
        self.path.write_bytes(message[:20])

        self.assertEqual(parse_file(self.path), (None, 0))
        with self.path.open("ab") as fh:
            fh.write(message[20:])
        transcript, end = parse_file(self.path)
        self.assertEqual([turn.text for turn in transcript.turns], ["eventually complete"])
        self.assertEqual(end, len(message))

    def test_unicode_separators_are_preserved_in_complete_jsonl_records(self):
        for separator in ("\u2028", "\u2029", "\u0085"):
            with self.subTest(separator=repr(separator)):
                text = f"before{separator}after"
                self.path.write_bytes(self.metadata() + self.message(text))
                transcript, end = parse_file(self.path)
                self.assertEqual([turn.text for turn in transcript.turns], [text])
                self.assertEqual(end, self.path.stat().st_size)
                state = State(self.state_path)
                pending = self.pending(state)
                self.assertEqual(len(pending), 1)
                self.assertIn(text, pending[0]["transcript"])
                self.assertEqual(state.files, {})

    def test_truncated_file_is_read_again_when_saved_cursor_exceeds_size(self):
        self.path.write_bytes(self.metadata() + self.message("replacement question"))
        old_cursor = self.path.stat().st_size + 1000
        transcript, end = parse_file(self.path, old_cursor)
        self.assertEqual(transcript.session_id, self.session_id)
        self.assertEqual([turn.text for turn in transcript.turns], ["replacement question"])
        self.assertEqual(end, self.path.stat().st_size)

        state = State(self.state_path)
        state.mark_distilled(str(self.path), old_cursor, self.session_id)
        state.save()
        pending = self.pending(state)
        self.assertEqual(len(pending), 1)
        self.assertIn("replacement question", pending[0]["transcript"])
        self.apply(pending, self.session_id)
        self.assertEqual(State(self.state_path).offset_for(str(self.path)), end)

    def test_valid_json_without_newline_is_deferred(self):
        prefix = self.metadata()
        self.path.write_bytes(prefix + self.message("waiting for newline")[:-1])

        transcript, end = parse_file(self.path)

        self.assertFalse(transcript.has_content())
        self.assertEqual(end, len(prefix))
        with self.path.open("ab") as fh:
            fh.write(b"\n")
        resumed, _ = parse_file(self.path, end)
        self.assertEqual([turn.text for turn in resumed.turns], ["waiting for newline"])

    def test_malformed_complete_record_does_not_block_later_records(self):
        self.path.write_bytes(self.metadata() + b"{invalid json}\n" + self.message("after invalid record"))

        transcript, end = parse_file(self.path)

        self.assertEqual([turn.text for turn in transcript.turns], ["after invalid record"])
        self.assertEqual(end, self.path.stat().st_size)

    def test_pending_retries_partial_message_after_saved_empty_prefix(self):
        prefix = self.metadata()
        message = self.message("pending after completion")
        self.path.write_bytes(prefix + message[:-3])
        state = State(self.state_path)

        self.assertEqual(self.pending(state), [])
        self.assertEqual(state.offset_for(str(self.path)), len(prefix))
        state.save()
        with self.path.open("ab") as fh:
            fh.write(message[-3:])
        state = State(self.state_path)
        pending = self.pending(state)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["session_id"], self.session_id)
        self.assertEqual(pending[0]["date"], "2026-10-01")
        self.assertIn("pending after completion", pending[0]["transcript"])
        self.assertEqual(state.offset_for(str(self.path)), len(prefix))

    def test_apply_checkpoints_only_complete_prefix_before_partial_tail(self):
        prefix = self.metadata() + self.message("first pending question")
        second = self.message("second pending question")
        self.path.write_bytes(prefix + second[:-3])
        pending = self.pending(State(self.state_path))

        self.assertEqual(pending[0]["end_offset"], len(prefix))
        self.apply(pending, self.session_id)
        with self.path.open("ab") as fh:
            fh.write(second[-3:])
        resumed = self.pending(State(self.state_path))
        self.assertEqual(len(resumed), 1)
        self.assertIn("second pending question", resumed[0]["transcript"])
        self.assertNotIn("first pending question", resumed[0]["transcript"])

    def test_parent_and_child_are_acknowledged_separately(self):
        self.path.write_bytes(self.metadata() + self.message("parent question"))
        child_path = self.sessions_dir / f"rollout-2026-10-01T10-12-12-{self.child_id}.jsonl"
        child_path.write_bytes(
            self.metadata(self.child_id, self.session_id) + self.metadata() + self.message("child question")
        )
        pending = self.pending(State(self.state_path))

        self.assertEqual({entry["session_id"] for entry in pending}, {self.session_id, self.child_id})
        self.apply(pending, self.session_id)
        state = State(self.state_path)
        self.assertEqual(state.offset_for(str(self.path)), self.path.stat().st_size)
        self.assertNotIn(str(child_path), state.files)
        remaining = self.pending(state)
        self.assertEqual([entry["session_id"] for entry in remaining], [self.child_id])

    def test_ordinary_messages_and_function_and_custom_tools_remain_supported(self):
        self.path.write_bytes(
            self.metadata() + self.message("question") + self.message("answer", "assistant")
            + self.record("response_item", {"type": "function_call", "name": "Read", "arguments": '{"path":"README.md"}'})
            + self.record("response_item", {"type": "function_call_output", "output": "file contents"})
            + self.record("response_item", {"type": "custom_tool_call", "name": "apply_patch", "input": "patch text"})
            + self.record("response_item", {"type": "custom_tool_call_output", "output": "patched"})
        )

        transcript, end = parse_file(self.path)

        self.assertEqual([(turn.role, turn.text) for turn in transcript.turns], [
            ("user", "question"), ("assistant", "answer"),
            ("tool", 'Read: {"path":"README.md"}'), ("tool_output", "file contents"),
            ("tool", "apply_patch: patch text"), ("tool_output", "patched"),
        ])
        self.assertEqual(end, self.path.stat().st_size)

    def test_digest_discovery_reads_first_genuine_prompt_without_size_cap(self):
        wrappers = (
            self.message("# AGENTS.md instructions\n" + "x" * 70000)
            + self.message("<environment_context>automatic</environment_context>")
            + self.message("<app-context>automatic</app-context>")
        )
        for prompt in (
            "super-memory digest current worker",
            "你是 super-memory 记忆系统的无人值守消化 worker。legacy",
        ):
            with self.subTest(prompt=prompt):
                self.path.write_bytes(self.metadata() + wrappers + self.message("  " + prompt))
                self.assertEqual(find_log_files(self.sessions_dir), [])
                self.assertEqual(self.pending(State(self.state_path)), [])

    def test_wrapped_user_task_is_kept_and_wrapped_digest_is_excluded(self):
        context = ("# AGENTS.md instructions\n<INSTRUCTIONS>automatic rules</INSTRUCTIONS>\n"
                   "<environment_context>cwd=/tmp</environment_context>\n")
        self.path.write_bytes(self.metadata() + self.message(context + "Keep data for 40 days."))
        pending = self.pending(State(self.state_path))
        self.assertEqual(len(pending), 1)
        self.assertIn("USER: Keep data for 40 days.", pending[0]["transcript"])
        self.assertNotIn("automatic rules", pending[0]["transcript"])

        self.path.write_bytes(self.metadata() + self.message(context + "super-memory digest batch"))
        self.assertEqual(self.pending(State(self.state_path)), [])

    def test_custom_codex_home_is_used_for_session_discovery(self):
        with patch.dict(os.environ, {"CODEX_HOME": str(self.root)}):
            self.assertEqual(default_sessions_dir(), self.sessions_dir)

    def test_digest_descendants_are_excluded_but_ordinary_children_are_kept(self):
        self.path.write_bytes(self.metadata() + self.message("super-memory digest root"))
        child = self.sessions_dir / "child.jsonl"
        grandchild = self.sessions_dir / "grandchild.jsonl"
        child.write_bytes(self.record("session_meta", {
            "id": "child", "parent_thread_id": self.session_id,
        }) + self.message("ordinary child prompt"))
        grandchild.write_bytes(self.record("session_meta", {
            "id": "grandchild", "source": {"subagent": {"thread_spawn": {"parent_thread_id": "child"}}},
        }) + self.message("ordinary grandchild prompt"))
        nested_child = self.sessions_dir / "nested-child.jsonl"
        nested_child.write_bytes(self.record("session_meta", {
            "id": "nested-child", "source": {"subagent": {"parent_thread_id": self.session_id}},
        }) + self.message("ordinary nested child prompt"))
        ordinary = self.sessions_dir / "ordinary.jsonl"
        ordinary.write_bytes(self.record("session_meta", {"id": "ordinary"}) + self.message("ordinary question"))
        ordinary_child = self.sessions_dir / "ordinary-child.jsonl"
        ordinary_child.write_bytes(self.record("session_meta", {
            "id": "ordinary-child", "parent_thread_id": "ordinary",
        }) + self.message("ordinary child question"))
        self.assertEqual(set(find_log_files(self.sessions_dir)), {ordinary, ordinary_child})
        self.assertEqual({item["session_id"] for item in self.pending(State(self.state_path))},
                         {"ordinary", "ordinary-child"})

    def test_digest_mention_in_ordinary_prompt_or_later_message_is_kept(self):
        for prompt in ("Explain super-memory digest", "A quote: super-memory digest worker"):
            with self.subTest(prompt=prompt):
                self.path.write_bytes(self.metadata() + self.message(prompt)
                                      + self.message("super-memory digest later"))
                self.assertEqual(find_log_files(self.sessions_dir), [self.path])
                self.assertEqual(len(self.pending(State(self.state_path))), 1)

    def test_digest_discovery_ignores_malformed_and_incomplete_records(self):
        prompt = self.message("super-memory digest worker")
        self.path.write_bytes(self.metadata() + b"{malformed}\n[]\n" + prompt[:-1])
        self.assertEqual(find_log_files(self.sessions_dir), [self.path])
        with self.path.open("ab") as fh:
            fh.write(b"\n")
        self.assertEqual(find_log_files(self.sessions_dir), [])


if __name__ == "__main__":
    unittest.main()
