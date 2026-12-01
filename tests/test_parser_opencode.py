import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from super_memory.cli import _collect_pending
from super_memory.parser_opencode import db_key, find_db_sessions, parse_db_session
from super_memory.state import State


class ParserOpenCodeDBTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "opencode.db"

    def tearDown(self):
        self.tempdir.cleanup()

    def connect(self):
        return sqlite3.connect(self.db_path)

    def create_legacy_schema(self):
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE session (
                    id TEXT PRIMARY KEY, title TEXT, directory TEXT,
                    time_created INTEGER, time_updated INTEGER
                );
                CREATE TABLE message (
                    id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, data TEXT
                );
                CREATE TABLE part (
                    id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT,
                    time_created INTEGER, data TEXT
                );
            """)

    def create_v2_schema(self):
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE session_v2 (
                    id TEXT PRIMARY KEY, title TEXT, directory TEXT,
                    time_created INTEGER, time_updated INTEGER
                );
                CREATE TABLE session_message (
                    id TEXT PRIMARY KEY, session_id TEXT, type TEXT, seq INTEGER,
                    time_created INTEGER, data TEXT
                );
                CREATE TABLE session_part (
                    message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT,
                    call_id TEXT, time_created INTEGER, data TEXT
                );
            """)

    def add_legacy_session(self, session_id, title="Legacy session", created=1730000000000):
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO session VALUES (?, ?, '/tmp/project', ?, ?)",
                (session_id, title, created, created + 4000),
            )

    def add_v2_session(self, session_id, title="Current session", created=1730000000000):
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO session_v2 VALUES (?, ?, '/tmp/project', ?, ?)",
                (session_id, title, created, created + 4000),
            )

    def add_legacy_message(self, session_id, message_id, role, created, parts):
        data = {"role": role, "time": {"created": created}}
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO message VALUES (?, ?, ?, ?)",
                (message_id, session_id, created, json.dumps(data)),
            )
            for index, part in enumerate(parts):
                conn.execute(
                    "INSERT INTO part VALUES (?, ?, ?, ?, ?)",
                    (f"{message_id}_part_{index}", message_id, session_id, created + index, json.dumps(part)),
                )

    def add_v2_message(self, session_id, message_id, role, seq, created, parts):
        data = {"time": {"created": created}}
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?)",
                (message_id, session_id, role, seq, created, json.dumps(data)),
            )
            for index, part in enumerate(parts):
                conn.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (message_id, session_id, index, part["type"], part.get("id"), created + index, json.dumps(part)),
                )

    def test_legacy_schema_remains_supported(self):
        self.create_legacy_schema()
        self.add_legacy_session("ses_legacy")
        self.add_legacy_message("ses_legacy", "msg_user", "user", 1730000001000, [
            {"type": "text", "text": "legacy question"},
        ])
        self.add_legacy_message("ses_legacy", "msg_assistant", "assistant", 1730000002000, [
            {"type": "text", "text": "legacy answer"},
            {"type": "tool", "tool": "Read", "state": {"input": {"path": "README.md"}, "output": "contents"}},
        ])

        self.assertEqual(find_db_sessions(self.db_path), [db_key(self.db_path, "ses_legacy")])
        transcript, end_cursor = parse_db_session(self.db_path, "ses_legacy")

        self.assertEqual(end_cursor, 1730000004000)
        self.assertEqual(
            [turn.role for turn in transcript.turns],
            ["user", "assistant", "tool", "tool_output"],
        )
        self.assertEqual(transcript.turns[0].text, "legacy question")
        self.assertEqual(transcript.turns[1].text, "legacy answer")
        self.assertIn("Read", transcript.turns[2].text)
        self.assertEqual(transcript.turns[3].text, "contents")

    def test_v2_schema_is_scanned_and_parsed(self):
        self.create_v2_schema()
        self.add_v2_session("ses_current")
        self.add_v2_message("ses_current", "msg_user", "user", 1, 1730000001000, [
            {"type": "text", "text": "current question"},
        ])
        self.add_v2_message("ses_current", "msg_assistant", "assistant", 2, 1730000002000, [
            {"type": "text", "text": "current answer"},
            {"type": "tool", "id": "part_tool", "name": "Bash", "state": {"input": {"command": "pwd"}, "output": "/tmp"}},
        ])
        state = State(Path(self.tempdir.name) / "state" / "state.json")

        pending, deferred = _collect_pending(
            state,
            sources=["opencode"],
            db_path=self.db_path,
        )

        self.assertEqual(deferred, 0)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["session_id"], "ses_current")
        self.assertIn("current question", pending[0]["transcript"])
        self.assertIn("current answer", pending[0]["transcript"])
        self.assertIn("Bash", pending[0]["transcript"])
        self.assertIn("/tmp", pending[0]["transcript"])
        self.assertEqual(state.files, {})

    def test_mixed_schema_merges_sessions_and_messages_without_duplicates(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        self.add_legacy_session("ses_legacy")
        self.add_v2_session("ses_current", created=1730000010000)
        self.add_legacy_session("ses_shared", created=1730000020000)
        self.add_v2_session("ses_shared", created=1730000020000)
        self.add_v2_session("ses_digest", title="super-memory digest worker", created=1730000030000)
        self.add_legacy_message("ses_shared", "msg_shared", "user", 1730000001000, [
            {"type": "text", "text": "shared user"},
        ])
        self.add_v2_message("ses_shared", "msg_shared", "user", 1, 1730000001000, [])
        self.add_legacy_message("ses_shared", "msg_old_only", "assistant", 1730000002000, [
            {"type": "text", "text": "old assistant"},
        ])
        self.add_v2_message("ses_shared", "msg_new_only", "assistant", 3, 1730000003000, [
            {"type": "text", "text": "new assistant"},
        ])

        self.assertEqual(
            find_db_sessions(self.db_path),
            [
                db_key(self.db_path, "ses_legacy"),
                db_key(self.db_path, "ses_current"),
                db_key(self.db_path, "ses_shared"),
            ],
        )
        transcript, _ = parse_db_session(self.db_path, "ses_shared")

        self.assertEqual(
            [turn.text for turn in transcript.turns],
            ["shared user", "old assistant", "new assistant"],
        )


if __name__ == "__main__":
    unittest.main()
