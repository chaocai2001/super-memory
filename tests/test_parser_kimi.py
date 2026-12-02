import json
import tempfile
import unittest
from pathlib import Path

from super_memory.cli import _collect_pending
from super_memory.parser_kimi import find_log_files, parse_file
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
            (json.dumps(record) + "\n").encode()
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
