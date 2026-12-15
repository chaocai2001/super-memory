import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from super_memory.cli import _collect_pending, cmd_apply
from super_memory.parser_claude import (
    MAX_MSG_CHARS, MAX_TOOL_CHARS, find_log_files, parse_file, render_transcript,
)
from super_memory.state import State


class ParserClaudeTests(unittest.TestCase):
    session_id = "claude-main-session"

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.claude_home = self.root / "claude"
        self.project = self.claude_home / "projects" / "project"
        self.project.mkdir(parents=True)
        self.path = self.project / f"{self.session_id}.jsonl"
        self.state_path = self.root / "state" / "state.json"

    def tearDown(self):
        self.tempdir.cleanup()

    def encode(self, record):
        return (json.dumps(record, ensure_ascii=False) + "\n").encode()

    def message(self, text, role="user", **fields):
        return self.encode({
            "type": role,
            "sessionId": self.session_id,
            "cwd": "/original/project",
            "timestamp": "2026-12-01T23:59:00.123Z",
            "message": {"role": role, "content": text},
            **fields,
        })

    def pending(self, state):
        pending, deferred = _collect_pending(
            state, sources=["claude"], claude_home=self.claude_home,
        )
        self.assertEqual(deferred, 0)
        return pending

    def apply(self, pending, session_id=None):
        checkpoint = self.root / "checkpoint.json"
        checkpoint.write_text(json.dumps({"sessions": pending}))
        ops = self.root / "ops.json"
        ops.write_text(json.dumps({"sessions": [{
            "session_id": session_id or self.session_id, "ops": [],
        }]}))
        args = argparse.Namespace(
            wiki_dir=str(self.root / "wiki"), state_dir=str(self.state_path.parent),
            ops=str(ops), checkpoint=str(checkpoint),
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cmd_apply(args), 0)

    def test_original_metadata_and_date_are_stable_in_full_and_incremental_reads(self):
        sidechain = self.message(
            "child question", isSidechain=True, sessionId="child", cwd="/child",
            timestamp="2026-11-01T12:00:00Z",
        )
        original = self.message("old question")
        prefix = sidechain + original
        answer = self.message(
            "new answer", "assistant", cwd="/later/project", sessionId="foreign",
            timestamp="2026-12-02T00:01:00Z",
        )
        self.path.write_bytes(prefix + answer)

        for offset, expected in ((0, ["old question", "new answer"]), (len(prefix), ["new answer"])):
            with self.subTest(offset=offset):
                transcript, end = parse_file(self.path, offset)
                self.assertEqual(transcript.session_id, self.session_id)
                self.assertEqual(transcript.cwd, "/original/project")
                self.assertEqual(transcript.started_at, "2026-12-01T23:59:00")
                self.assertEqual([turn.text for turn in transcript.turns], expected)
                self.assertEqual(end, self.path.stat().st_size)

        for offset in (0, len(prefix)):
            with self.subTest(pending_offset=offset):
                state = State(self.state_path)
                if offset:
                    state.mark_distilled(str(self.path), offset, "previous-id")
                saved = dict(state.files)
                pending = self.pending(state)
                self.assertEqual(len(pending), 1)
                self.assertEqual(pending[0]["session_id"], self.session_id)
                self.assertEqual(pending[0]["date"], "2026-12-01")
                self.assertEqual(pending[0]["cwd"], "/original/project")
                self.assertEqual(state.files, saved)
                if offset:
                    self.assertNotIn("old question", pending[0]["transcript"])

    def test_prefix_metadata_is_preserved_when_new_records_omit_it(self):
        prefix = self.encode({
            "type": "system", "cwd": "/original/project",
            "timestamp": "2026-12-01T23:59:00Z",
        }) + self.message("old question")
        self.path.write_bytes(prefix + self.encode({
            "type": "assistant", "message": {"role": "assistant", "content": "new answer"},
            "timestamp": "2026-12-02T00:01:00Z",
        }))

        transcript, _ = parse_file(self.path, len(prefix))

        self.assertEqual(transcript.session_id, self.session_id)
        self.assertEqual(transcript.cwd, "/original/project")
        self.assertEqual(transcript.started_at, "2026-12-01T23:59:00")
        self.assertEqual([turn.text for turn in transcript.turns], ["new answer"])

    def test_discovery_keeps_only_main_logs_and_parser_skips_sidechains(self):
        self.path.write_bytes(self.message("sidechain", isSidechain=True))
        nested = self.project / self.session_id / "subagents" / "agent-child.jsonl"
        nested.parent.mkdir(parents=True)
        nested.write_bytes(self.message("nested question"))

        self.assertEqual(find_log_files(self.claude_home), [self.path])
        self.assertEqual(parse_file(self.path), (None, self.path.stat().st_size))

    def test_digest_is_excluded_after_oversized_metadata_prologue(self):
        self.path.write_bytes(
            self.encode({"type": "file-history-snapshot", "snapshot": "x" * 70000})
            + self.message("super-memory digest worker")
        )

        self.assertEqual(find_log_files(self.claude_home), [])
        self.assertEqual(self.pending(State(self.state_path)), [])

    def test_oversized_first_user_digest_is_excluded(self):
        self.path.write_bytes(self.message("super-memory digest " + "x" * 70000))

        self.assertEqual(find_log_files(self.claude_home), [])

    def test_digest_skips_meta_injection_sidechain_and_nonuser_records(self):
        self.path.write_bytes(
            self.message("automatic meta", isMeta=True)
            + self.message("automatic injection", origin={"kind": "injection"})
            + self.message("automatic agent", origin={"kind": "agent"})
            + self.message("child prompt", isSidechain=True)
            + self.encode({"type": "user", "message": {"role": "assistant", "content": "wrong role"}})
            + self.message("super-memory digest worker", origin={"kind": "human"})
        )

        self.assertEqual(find_log_files(self.claude_home), [])

    def test_queue_operation_worker_prompt_remains_supported(self):
        for text, expected in (("super-memory digest " + "x" * 70000, []), ("ordinary queued prompt", [self.path])):
            with self.subTest(text_prefix=text[:30]):
                self.path.write_bytes(
                    self.encode({"type": "queue-operation", "content": "synthetic", "isMeta": True})
                    + self.encode({"type": "queue-operation", "content": text})
                    + self.message("super-memory digest later user")
                )
                self.assertEqual(find_log_files(self.claude_home), expected)

    def test_ordinary_first_prompt_is_kept_even_when_digest_is_mentioned_later(self):
        self.path.write_bytes(self.message("ordinary question") + self.message("super-memory digest later"))

        self.assertEqual(find_log_files(self.claude_home), [self.path])

    def test_legacy_and_indented_workers_stay_excluded_after_checkpoint(self):
        for prompt in (
            "你是 super-memory 记忆系统的无人值守消化 worker。严格执行协议二。",
            "  \n super-memory digest worker",
        ):
            with self.subTest(prompt=prompt):
                prefix = self.message(prompt)
                self.path.write_bytes(prefix + self.message("finished digest", "assistant"))
                state = State(self.state_path)
                state.mark_distilled(str(self.path), len(prefix), self.session_id)
                self.assertEqual(self.pending(state), [])
                self.assertEqual(state.offset_for(str(self.path)), len(prefix))

    def test_quoted_worker_prompt_in_ordinary_question_is_not_excluded(self):
        self.path.write_bytes(self.message('请检查日志中的 "super-memory digest worker" 是否被正确过滤'))
        self.assertEqual(find_log_files(self.claude_home), [self.path])

    def test_digest_partial_record_is_deferred_until_newline(self):
        prompt = self.message("super-memory digest worker")
        self.path.write_bytes(prompt[:-1])

        self.assertEqual(find_log_files(self.claude_home), [self.path])
        self.assertEqual(parse_file(self.path), (None, 0))
        with self.path.open("ab") as fh:
            fh.write(b"\n")
        self.assertEqual(find_log_files(self.claude_home), [])

    def test_unicode_line_separators_do_not_split_json_records(self):
        text = "before\u0085middle\u2028second\u2029after 中文"
        self.path.write_bytes(
            self.message(text)
            + self.message([{"type": "text", "text": text}], "assistant")
            + self.message([{"type": "tool_result", "content": text}])
        )

        transcript, end = parse_file(self.path)

        self.assertEqual([(turn.role, turn.text) for turn in transcript.turns], [
            ("user", text), ("assistant", text), ("tool_output", text),
        ])
        self.assertEqual(end, self.path.stat().st_size)

    def test_partial_utf8_tail_recovers_exactly_once(self):
        prefix = self.message("first")
        second = self.message("补写后的消息", "assistant", timestamp="2026-12-02T00:01:00Z")
        split = second.index("补".encode()) + 1
        self.path.write_bytes(prefix + second[:split])

        initial, offset = parse_file(self.path)

        self.assertEqual([turn.text for turn in initial.turns], ["first"])
        self.assertEqual(offset, len(prefix))
        with self.path.open("ab") as fh:
            fh.write(second[split:])
        resumed, end = parse_file(self.path, offset)
        self.assertEqual([turn.text for turn in resumed.turns], ["补写后的消息"])
        self.assertEqual(resumed.started_at, "2026-12-01T23:59:00")
        self.assertEqual(end, self.path.stat().st_size)
        self.assertEqual(parse_file(self.path, end), (None, end))

    def test_partial_only_file_keeps_cursor_until_complete(self):
        record = self.message("eventually complete")
        self.path.write_bytes(record[:20])

        self.assertEqual(parse_file(self.path), (None, 0))
        with self.path.open("ab") as fh:
            fh.write(record[20:])
        transcript, end = parse_file(self.path)
        self.assertEqual([turn.text for turn in transcript.turns], ["eventually complete"])
        self.assertEqual(end, len(record))

    def test_saved_cursor_beyond_truncated_file_restarts_from_zero(self):
        replacement = self.message("replacement question")
        self.path.write_bytes(replacement)
        stale_offset = len(replacement) + 1000

        transcript, end = parse_file(self.path, stale_offset)

        self.assertEqual([turn.text for turn in transcript.turns], ["replacement question"])
        self.assertEqual(end, len(replacement))
        state = State(self.state_path)
        state.mark_distilled(str(self.path), stale_offset, self.session_id)
        pending = self.pending(state)
        self.assertEqual(len(pending), 1)
        self.assertEqual(state.offset_for(str(self.path)), stale_offset)
        state.save()
        self.apply(pending)
        self.assertEqual(State(self.state_path).offset_for(str(self.path)), len(replacement))

    def test_truncated_partial_only_file_resets_cursor_for_later_retry(self):
        record = self.message("replacement after completion")
        self.path.write_bytes(record[:30])
        state = State(self.state_path)
        state.mark_distilled(str(self.path), len(record) + 100, self.session_id)

        self.assertEqual(self.pending(state), [])
        self.assertEqual(state.offset_for(str(self.path)), 0)
        with self.path.open("ab") as fh:
            fh.write(record[30:])
        pending = self.pending(state)
        self.assertEqual(len(pending), 1)
        self.assertIn("replacement after completion", pending[0]["transcript"])

    def test_apply_checkpoints_complete_prefix_without_consuming_partial_tail(self):
        prefix = self.message("first pending question")
        second = self.message("second pending question", "assistant", timestamp="2026-12-02T00:01:00Z")
        self.path.write_bytes(prefix + second[:-3])
        pending = self.pending(State(self.state_path))

        self.assertEqual(pending[0]["end_offset"], len(prefix))
        self.apply(pending)
        with self.path.open("ab") as fh:
            fh.write(second[-3:])
        state = State(self.state_path)
        resumed = self.pending(state)
        self.assertEqual(len(resumed), 1)
        self.assertEqual(resumed[0]["date"], "2026-12-01")
        self.assertIn("second pending question", resumed[0]["transcript"])
        self.assertNotIn("first pending question", resumed[0]["transcript"])
        self.assertEqual(state.offset_for(str(self.path)), len(prefix))

    def test_pending_retries_partial_message_after_saved_metadata_prefix(self):
        prefix = self.encode({
            "type": "system", "cwd": "/original/project",
            "timestamp": "2026-12-01T23:59:00Z",
        })
        message = self.message("pending after completion", timestamp="2026-12-02T00:01:00Z")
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
        self.assertEqual(pending[0]["date"], "2026-12-01")
        self.assertIn("pending after completion", pending[0]["transcript"])
        self.assertEqual(state.offset_for(str(self.path)), len(prefix))

    def test_apply_acknowledges_only_own_filename_identity(self):
        self.path.write_bytes(self.message("main question", sessionId="foreign-id"))
        other = self.project / "other-main-session.jsonl"
        other.write_bytes(self.message("other question", sessionId="foreign-id"))
        pending = self.pending(State(self.state_path))

        self.assertEqual({entry["session_id"] for entry in pending}, {self.session_id, other.stem})
        self.apply(pending)
        state = State(self.state_path)
        self.assertEqual(state.offset_for(str(self.path)), self.path.stat().st_size)
        self.assertNotIn(str(other), state.files)
        self.assertEqual([entry["session_id"] for entry in self.pending(state)], [other.stem])

    def test_supported_text_tools_filtering_and_clipping_are_preserved(self):
        self.path.write_bytes(
            b"{invalid json}\n"
            + self.message("question")
            + self.message("automatic injection", origin={"kind": "injection"})
            + self.message("automatic meta", isMeta=True)
            + self.message([
                {"type": "thinking", "thinking": "private reasoning"},
                {"type": "text", "text": "answer"},
                {"type": "tool_use", "name": "Read", "input": {"path": "README.md"}},
            ], "assistant")
            + self.message([{"type": "tool_result", "content": [{"type": "text", "text": "file contents"}]}])
            + self.message("x" * (MAX_MSG_CHARS + 20))
            + self.message([{"type": "tool_result", "content": "x" * (MAX_TOOL_CHARS + 20)}])
        )

        transcript, end = parse_file(self.path)

        self.assertEqual([(turn.role, turn.text) for turn in transcript.turns[:4]], [
            ("user", "question"), ("assistant", "answer"),
            ("tool", 'Read: {"path": "README.md"}'), ("tool_output", "file contents"),
        ])
        self.assertEqual(transcript.turns[4].text, "x" * MAX_MSG_CHARS + "…[+20 chars]")
        self.assertEqual(transcript.turns[5].text, "x" * MAX_TOOL_CHARS + "…[+20 chars]")
        rendered = render_transcript(transcript)
        for skipped in ("automatic injection", "automatic meta", "private reasoning"):
            self.assertNotIn(skipped, rendered)
        self.assertEqual(end, self.path.stat().st_size)


if __name__ == "__main__":
    unittest.main()
