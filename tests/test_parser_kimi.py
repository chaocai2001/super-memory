import json
import tempfile
import unittest
from pathlib import Path

from super_memory.cli import _collect_pending
from super_memory.parser_kimi import _first_user_prompt, find_log_files, parse_file
from super_memory.state import State


class ParserKimiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.kimi_home = Path(self.tempdir.name) / "kimi-home"
        self.session_dir = self.kimi_home / "sessions" / "wd_test" / "session_test"
        self.wire_path = self.session_dir / "agents" / "main" / "wire.jsonl"
        self.wire_path.parent.mkdir(parents=True)
        (self.session_dir / "state.json").write_text(json.dumps({
            "id": "session_test",
            "cwd": "/tmp/project",
            "createdAt": 1730000000000,
        }))

    def tearDown(self):
        self.tempdir.cleanup()

    def write_records(self, records):
        self.wire_path.write_bytes(b"".join(
            (json.dumps(record, ensure_ascii=False) + "\n").encode()
            for record in records
        ))

    def test_legacy_message_events_remain_supported(self):
        self.write_records([
            {
                "type": "agent.message.appended",
                "time": 1730000001000,
                "message": {
                    "message": {
                        "role": "user",
                        "content": [{"type": "text", "text": "legacy question"}],
                    },
                    "meta": {"origin": {"kind": "user"}},
                },
            },
            {
                "type": "agent.message.appended",
                "time": 1730000002000,
                "message": {
                    "message": {
                        "role": "assistant",
                        "content": "legacy answer",
                        "toolCalls": [{"name": "Read", "arguments": {"path": "README.md"}}],
                    },
                    "meta": {},
                },
            },
        ])

        transcript, end_offset = parse_file(self.wire_path)

        self.assertEqual(end_offset, self.wire_path.stat().st_size)
        self.assertEqual([turn.role for turn in transcript.turns], ["user", "assistant", "tool"])
        self.assertEqual(transcript.turns[0].text, "legacy question")
        self.assertEqual(transcript.turns[1].text, "legacy answer")
        self.assertIn("README.md", transcript.turns[2].text)

    def test_current_message_and_loop_events_are_supported(self):
        self.write_records([
            {
                "type": "context.append_message",
                "time": 1730000001000,
                "message": {
                    "role": "user",
                    "content": "current question",
                    "origin": {"kind": "user"},
                },
            },
            {
                "type": "context.append_message",
                "time": 1730000001500,
                "message": {
                    "role": "user",
                    "content": "automatic injection",
                    "origin": {"kind": "injection"},
                },
            },
            {
                "type": "context.append_loop_event",
                "time": 1730000002000,
                "event": {
                    "type": "content.part",
                    "part": {"type": "think", "think": "private reasoning"},
                },
            },
            {
                "type": "context.append_loop_event",
                "time": 1730000002500,
                "event": {
                    "type": "content.part",
                    "part": {"type": "text", "text": "current answer"},
                },
            },
            {
                "type": "context.append_loop_event",
                "time": 1730000003000,
                "event": {
                    "type": "tool.call",
                    "name": "Bash",
                    "argsRaw": '{"command":"pwd"}',
                    "toolCallId": "call_string",
                },
            },
            {
                "type": "context.append_loop_event",
                "time": 1730000003500,
                "event": {
                    "type": "tool.result",
                    "toolCallId": "call_string",
                    "result": {"output": "/tmp/project"},
                },
            },
            {
                "type": "context.append_loop_event",
                "time": 1730000004000,
                "event": {
                    "type": "tool.result",
                    "toolCallId": "call_parts",
                    "result": {"output": [{"type": "text", "text": "part output"}]},
                },
            },
        ])

        transcript, _ = parse_file(self.wire_path)

        self.assertEqual(
            [turn.role for turn in transcript.turns],
            ["user", "assistant", "tool", "tool_output", "tool_output"],
        )
        self.assertEqual(transcript.turns[0].text, "current question")
        self.assertEqual(transcript.turns[1].text, "current answer")
        self.assertEqual(transcript.turns[2].text, 'Bash: {"command":"pwd"}')
        self.assertEqual(transcript.turns[3].text, "/tmp/project")
        self.assertEqual(transcript.turns[4].text, "part output")
        rendered = "\n".join(turn.text for turn in transcript.turns)
        self.assertNotIn("automatic injection", rendered)
        self.assertNotIn("private reasoning", rendered)

    def test_legacy_workdir_metadata_survives_full_and_incremental_reads(self):
        (self.session_dir / "state.json").write_text(json.dumps({
            "workDir": "/tmp/legacy-project",
            "createdAt": 1730000000000,
        }))
        first = {
            "type": "context.append_message",
            "message": {"role": "user", "content": "first"},
        }
        second = {
            "type": "context.append_message",
            "message": {"role": "assistant", "content": "second"},
        }
        self.write_records([first])
        initial, offset = parse_file(self.wire_path)
        self.write_records([first, second])
        full, end_offset = parse_file(self.wire_path)
        incremental, incremental_offset = parse_file(self.wire_path, offset)

        for transcript in (initial, full, incremental):
            self.assertEqual(transcript.cwd, "/tmp/legacy-project")
            self.assertEqual(transcript.session_id, "session_test")
            self.assertEqual(transcript.started_at, initial.started_at)
            self.assertTrue(transcript.started_at)
        self.assertEqual([turn.text for turn in incremental.turns], ["second"])
        self.assertEqual(end_offset, incremental_offset)

        state = State(Path(self.tempdir.name) / "state.json")
        pending, _ = _collect_pending(state, sources=["kimi"], kimi_home=self.kimi_home)
        self.assertEqual(pending[0]["cwd"], "/tmp/legacy-project")
        self.assertIn("# cwd: /tmp/legacy-project", pending[0]["transcript"])
        (self.session_dir / "state.json").write_text(json.dumps({
            "cwd": "/tmp/current-project", "workDir": "/tmp/legacy-project",
        }))
        self.assertEqual(parse_file(self.wire_path)[0].cwd, "/tmp/current-project")

    def test_literal_unicode_separators_survive_parsing_and_pending(self):
        text = "before\u2028middle\u2029next\u0085after"
        first = {"type": "context.append_message", "message": {"role": "user", "content": "first"}}
        self.write_records([first])
        _, offset = parse_file(self.wire_path)
        self.write_records([
            first,
            {"type": "context.append_message", "message": {"role": "user", "content": text}},
            {
                "type": "context.append_loop_event",
                "event": {"type": "content.part", "part": {"type": "text", "text": text}},
            },
        ])
        transcript, end_offset = parse_file(self.wire_path, offset)
        self.assertEqual([turn.text for turn in transcript.turns], [text, text])
        self.assertEqual(end_offset, self.wire_path.stat().st_size)
        state = State(Path(self.tempdir.name) / "state.json")
        state.mark_distilled(str(self.wire_path), offset, "session_test")
        pending, deferred = _collect_pending(state, sources=["kimi"], kimi_home=self.kimi_home)
        self.assertEqual(deferred, 0)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["turns"], 2)
        self.assertEqual(pending[0]["transcript"].count(text), 2)
        self.assertEqual(state.offset_for(str(self.wire_path)), offset)

    def test_digest_sessions_are_excluded_from_current_and_legacy_wire_formats(self):
        records = [
            {
                "type": "context.append_message",
                "message": {
                    "role": "user",
                    "content": "super-memory digest current worker",
                    "origin": {"kind": "user"},
                },
            },
            {
                "type": "agent.message.appended",
                "message": {
                    "message": {
                        "role": "user",
                        "content": [{"type": "text", "text": "super-memory digest legacy worker"}],
                    },
                    "meta": {"origin": {"kind": "user"}},
                },
            },
        ]

        for record in records:
            with self.subTest(event_type=record["type"]):
                self.write_records([record])
                self.assertEqual(find_log_files(self.kimi_home), [])

    def test_legacy_state_digest_fields_remain_supported(self):
        self.write_records([{
            "type": "context.append_message",
            "message": {"role": "user", "content": "ordinary question", "origin": {"kind": "user"}},
        }])
        self.assertEqual(find_log_files(self.kimi_home), [self.wire_path])

        for key in ("title", "lastPrompt"):
            with self.subTest(key=key):
                (self.session_dir / "state.json").write_text(json.dumps({
                    "id": "session_test",
                    key: "super-memory digest legacy worker",
                }))
                self.assertEqual(find_log_files(self.kimi_home), [])

    def test_legacy_and_indented_workers_stay_excluded_after_checkpoint(self):
        for prompt in (
            "你是 super-memory 记忆系统的无人值守消化 worker。严格执行协议二。",
            "  \n super-memory digest worker",
        ):
            with self.subTest(prompt=prompt):
                self.write_records([{
                    "type": "context.append_message",
                    "message": {"role": "user", "content": prompt},
                }])
                checkpoint = self.wire_path.stat().st_size
                with self.wire_path.open("ab") as fh:
                    fh.write((json.dumps({
                        "type": "context.append_message",
                        "message": {"role": "assistant", "content": "finished digest"},
                    }) + "\n").encode())
                state = State(Path(self.tempdir.name) / "state.json")
                state.mark_distilled(str(self.wire_path), checkpoint, "session_test")
                pending, deferred = _collect_pending(state, sources=["kimi"], kimi_home=self.kimi_home)
                self.assertEqual((pending, deferred), ([], 0))
                self.assertEqual(state.offset_for(str(self.wire_path)), checkpoint)

    def test_quoted_worker_prompt_in_ordinary_question_is_not_excluded(self):
        self.write_records([{
            "type": "context.append_message",
            "message": {"role": "user", "content": '请检查日志中的 "super-memory digest worker" 是否被正确过滤'},
        }])
        self.assertEqual(find_log_files(self.kimi_home), [self.wire_path])

    def test_digest_scan_handles_large_prologue_and_first_user_records(self):
        for event_type in ("context.append_message", "agent.message.appended"):
            for large_prologue in (False, True):
                with self.subTest(event_type=event_type, large_prologue=large_prologue):
                    text = "super-memory digest " + ("worker" if large_prologue else "x" * 70000)
                    message = {"role": "user", "content": [{"type": "text", "text": text}]}
                    record = {"type": event_type, "message": message}
                    if event_type == "agent.message.appended":
                        record["message"] = {"message": message, "meta": {"origin": {"kind": "user"}}}
                    records = [{"type": "profile.bind", "systemPrompt": "x" * 70000}] if large_prologue else []
                    self.write_records(records + [record])
                    self.assertGreater(self.wire_path.stat().st_size, 65536)
                    self.assertEqual(_first_user_prompt(self.wire_path), text)
                    self.assertEqual(find_log_files(self.kimi_home), [])

    def test_digest_scan_uses_first_genuine_user_and_complete_lines(self):
        records = [
            {
                "type": "context.append_message",
                "message": {"role": "user", "content": "injected" + "x" * 70000, "origin": {"kind": kind}},
            }
            for kind in ("injection", "skill_activation", "task", "shell_command", "system_trigger", "background_task")
        ]
        text = "super-memory digest \u2028worker\u2029tail\u0085end"
        digest = {"type": "context.append_message", "message": {"role": "user", "content": text}}
        self.write_records(records + [digest])
        self.assertEqual(_first_user_prompt(self.wire_path), text)
        self.assertEqual(find_log_files(self.kimi_home), [])

        self.wire_path.write_bytes(self.wire_path.read_bytes()[:-1])
        self.assertEqual(_first_user_prompt(self.wire_path), "")
        self.assertEqual(find_log_files(self.kimi_home), [self.wire_path])
        with self.wire_path.open("ab") as fh:
            fh.write(b"\n")
        self.assertEqual(find_log_files(self.kimi_home), [])

        ordinary = {"type": "context.append_message", "message": {"role": "user", "content": "ordinary question"}}
        self.write_records([ordinary, digest])
        self.assertEqual(_first_user_prompt(self.wire_path), "ordinary question")
        self.assertEqual(find_log_files(self.kimi_home), [self.wire_path])

    def test_subagent_wire_logs_remain_excluded(self):
        self.write_records([{"type": "context.append_message", "message": {"role": "user", "content": "ordinary"}}])
        subagent = self.session_dir / "agents" / "worker" / "wire.jsonl"
        subagent.parent.mkdir()
        subagent.write_bytes(self.wire_path.read_bytes())
        self.assertEqual(find_log_files(self.kimi_home), [self.wire_path])

    def test_incomplete_trailing_record_is_retried_without_duplicates(self):
        first = {
            "type": "context.append_message",
            "message": {"role": "user", "content": "first", "origin": {"kind": "user"}},
        }
        second = {
            "type": "context.append_message",
            "message": {"role": "user", "content": "second", "origin": {"kind": "user"}},
        }
        first_line = (json.dumps(first) + "\n").encode()
        second_line = (json.dumps(second) + "\n").encode()
        self.wire_path.write_bytes(first_line + second_line[:-3])

        initial, offset = parse_file(self.wire_path)

        self.assertEqual([turn.text for turn in initial.turns], ["first"])
        self.assertEqual(offset, len(first_line))
        self.wire_path.write_bytes(first_line + second_line)
        resumed, end_offset = parse_file(self.wire_path, offset)
        self.assertEqual([turn.text for turn in resumed.turns], ["second"])
        self.assertEqual(end_offset, len(first_line + second_line))

    def test_truncated_cursor_recovers_complete_records_and_pending(self):
        self.write_records([{
            "type": "context.append_message",
            "message": {"role": "user", "content": "after truncation"},
        }])
        old_offset = self.wire_path.stat().st_size + 10000
        transcript, end_offset = parse_file(self.wire_path, old_offset)
        self.assertEqual([turn.text for turn in transcript.turns], ["after truncation"])
        self.assertEqual(end_offset, self.wire_path.stat().st_size)
        self.assertEqual(parse_file(self.wire_path, end_offset), (None, end_offset))
        state = State(Path(self.tempdir.name) / "state.json")
        state.mark_distilled(str(self.wire_path), old_offset, "session_test")
        pending, _ = _collect_pending(state, sources=["kimi"], kimi_home=self.kimi_home)
        self.assertEqual(len(pending), 1)
        self.assertIn("after truncation", pending[0]["transcript"])
        self.assertEqual(pending[0]["end_offset"], end_offset)
        self.assertEqual(state.offset_for(str(self.wire_path)), old_offset)

    def test_truncated_cursor_resets_even_for_empty_or_incomplete_files(self):
        for data in (b"", b'{"type":"context.append_message"'):
            with self.subTest(data=data):
                self.wire_path.write_bytes(data)
                self.assertEqual(parse_file(self.wire_path, 10000), (None, 0))

    def test_pending_accepts_current_format_without_advancing_cursor(self):
        self.write_records([{
            "type": "context.append_message",
            "message": {"role": "user", "content": "pending question", "origin": {"kind": "user"}},
        }])
        state = State(Path(self.tempdir.name) / "state" / "state.json")

        pending, deferred = _collect_pending(
            state,
            sources=["kimi"],
            kimi_home=self.kimi_home,
        )

        self.assertEqual(deferred, 0)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["session_id"], "session_test")
        self.assertEqual(pending[0]["turns"], 1)
        self.assertIn("pending question", pending[0]["transcript"])
        self.assertEqual(state.files, {})


if __name__ == "__main__":
    unittest.main()
