import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from super_memory import parser_opencode
from super_memory.cli import _apply_session, _collect_pending
from super_memory.wiki import WikiStore
from super_memory.parser_opencode import db_key, find_db_sessions, find_sessions, parse_db_session, parse_session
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
                "INSERT INTO message (id, session_id, time_created, data) VALUES (?, ?, ?, ?)",
                (message_id, session_id, created, json.dumps(data)),
            )
            for index, part in enumerate(parts):
                conn.execute(
                    "INSERT INTO part (id, message_id, session_id, time_created, data) VALUES (?, ?, ?, ?, ?)",
                    (f"{message_id}_part_{index}", message_id, session_id, created + index, json.dumps(part)),
                )

    def add_v2_message(self, session_id, message_id, role, seq, created, parts):
        data = {"time": {"created": created}}
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO session_message (id, session_id, type, seq, time_created, data) VALUES (?, ?, ?, ?, ?, ?)",
                (message_id, session_id, role, seq, created, json.dumps(data)),
            )
            for index, part in enumerate(parts):
                conn.execute(
                    "INSERT INTO session_part (message_id, session_id, ordinal, type, call_id, time_created, data) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (message_id, session_id, index, part["type"], part.get("id"), created + index, json.dumps(part)),
                )

    def test_restart_title_same_ms_append_edit_and_stale_checkpoint(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        for version in ("legacy", "v2"):
            with self.subTest(version=version):
                sid = f"ses_{version}"
                root = self.db_path.parent / version
                path = root / "state.json"
                wiki = WikiStore(root / "wiki")
                table, part = ("session", "part") if version == "legacy" else ("session_v2", "session_part")
                getattr(self, f"add_{version}_session")(sid)

                def append(mid, text):
                    args = [sid, mid + sid, "user"]
                    if version == "v2":
                        args.append(1)
                    getattr(self, f"add_{version}_message")(*args, 1730000001000, [{"type": "text", "text": text}])

                def scan():
                    state = State(path)
                    pending, _ = _collect_pending(state, sources=["opencode"], db_path=self.db_path)
                    state.save()
                    return [item for item in pending if item["session_id"] == sid]

                def confirm(meta):
                    _apply_session(wiki, path, meta, {"session_id": sid, "ops": [], "log_entry": "checked"})

                append("a", "first")
                first, = scan()
                confirm(first)
                confirm(first)
                self.assertEqual(scan(), [])
                with self.connect() as conn:
                    conn.execute(f"UPDATE {table} SET title='rename', time_updated=time_updated+1 WHERE id=?", (sid,))
                self.assertEqual(scan(), [])
                append("b", "second")
                second, = scan()
                self.assertNotIn("first", second["transcript"])
                self.assertIn("second", second["transcript"])
                with self.connect() as conn:
                    conn.execute(f"UPDATE {part} SET data=? WHERE message_id=?",
                                 (json.dumps({"type": "text", "text": "edited"}), "b" + sid))
                with self.assertRaisesRegex(ValueError, "stale"):
                    confirm(second)
                edited, = scan()
                self.assertIn("edited", edited["transcript"])
                self.assertNotIn("first", edited["transcript"])
                confirm(edited)
                append("c", "first")
                repeated, = scan()
                self.assertEqual(repeated["turns"], 1)
                self.assertIn("first", repeated["transcript"])
                confirm(repeated)
                self.assertEqual(scan(), [])
                self.assertEqual((root / "wiki/log.md").read_text().count("<!-- checkpoint"), 3)

    def test_timestamp_only_cursor_bootstraps_without_replaying_old_messages(self):
        self.create_legacy_schema()
        self.add_legacy_session("s")
        self.add_legacy_message("s", "a", "user", 1730000001000, [{"type": "text", "text": "old"}])
        key = db_key(self.db_path, "s")
        state = State(self.db_path.parent / "state.json")
        state.mark_distilled(key, 1730000004000, "s")
        self.assertEqual(_collect_pending(state, sources=["opencode"], db_path=self.db_path)[0], [])
        state.save()
        self.assertTrue(State(state.path).files[key]["opencode_turns"])
        self.add_legacy_message("s", "b", "user", 1730000001000, [{"type": "text", "text": "new"}])
        pending, _ = _collect_pending(State(state.path), sources=["opencode"], db_path=self.db_path)
        self.assertNotIn("old", pending[0]["transcript"])
        self.assertIn("new", pending[0]["transcript"])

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

    def test_partial_migration_restores_only_missing_external_text(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        for sid, text in (("ordinary", "original"), ("worker", "super-memory digest job"),
                          ("edited", "obsolete")):
            self.add_v2_session(sid)
            self.add_legacy_message(sid, sid, "user", 1000, [{"type": "text", "text": text}])
            self.add_v2_message(sid, sid, "user", 1, 1000, [{"type": "file", "url": "note.txt"}])
        with self.connect() as conn:
            conn.execute("UPDATE session_message SET data=? WHERE id='edited'", (json.dumps({"text": "new"}),))
        state = State(self.db_path.parent / "state.json")
        pending, _ = _collect_pending(state, sources=["opencode"], db_path=self.db_path)
        texts = {item["session_id"]: item["transcript"] for item in pending}
        self.assertEqual(set(texts), {"ordinary", "edited"})
        self.assertIn("USER: original", texts["ordinary"])
        self.assertIn("USER: new", texts["edited"])
        self.assertNotIn("obsolete", texts["edited"])
        self.assertEqual(state.files, {})

    def test_status_uses_live_session_activity_in_shared_database(self):
        import contextlib
        import io
        from super_memory.cli import main

        self.create_legacy_schema()
        self.create_v2_schema()
        self.add_legacy_session("ses_zzz")
        self.add_v2_session("ses_aaa")
        root = self.db_path.parent
        state = State(root / "state.json")
        for sid in ("ses_zzz", "ses_aaa"):
            state.mark_distilled(db_key(self.db_path, sid), 1730000004000, sid)
        state.save()
        self.add_v2_message("ses_aaa", "latest", "user", 1, 1730000050000, [{"type": "text", "text": "hi"}])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["--wiki-dir", str(root / "wiki"), "--state-dir", str(root), "status"]), 0)
        self.assertIn("latest log:    opencode.db#ses_aaa", output.getvalue())

    def test_migrated_message_recovers_legacy_inline_text_when_current_text_is_missing(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        self.add_v2_session("ses_migration")
        self.add_legacy_message("ses_migration", "msg_user", "user", 1730000001000, [])
        self.add_v2_message("ses_migration", "msg_user", "user", 1, 1730000001000, [])
        with self.connect() as conn:
            conn.execute("UPDATE message SET data=? WHERE id='msg_user'", (
                json.dumps({"role": "user", "text": "original question"}),))
        state = State(Path(self.tempdir.name) / "state.json")
        pending, _ = _collect_pending(state, sources=["opencode"], db_path=self.db_path)
        self.assertEqual(len(pending), 1)
        self.assertIn("USER: original question", pending[0]["transcript"])
        self.assertEqual(state.files, {})

        with self.connect() as conn:
            conn.execute("UPDATE session_message SET data=? WHERE id='msg_user'", (
                json.dumps({"text": "edited question"}),))
        transcript, _ = parse_db_session(self.db_path, "ses_migration")
        self.assertEqual([turn.text for turn in transcript.turns], ["edited question"])

    def test_inline_current_messages_include_text_and_tool_results(self):
        self.create_v2_schema()
        self.add_v2_session("ses_inline")
        self.add_v2_message("ses_inline", "msg_user", "user", 1, 1730000001000, [])
        self.add_v2_message("ses_inline", "msg_assistant", "assistant", 2, 1730000002000, [])
        with self.connect() as conn:
            conn.execute("UPDATE session_message SET data=? WHERE id='msg_user'", (
                json.dumps({"text": "inline question"}),
            ))
            conn.execute("UPDATE session_message SET data=? WHERE id='msg_assistant'", (
                json.dumps({"content": [
                    {"type": "text", "text": "inline answer"},
                    {"type": "tool", "name": "Read", "id": "call_1", "state": {
                        "input": {"path": "README.md"},
                        "content": [{"type": "text", "text": "inline result"}],
                    }},
                ]}),
            ))
        state = State(Path(self.tempdir.name) / "state.json")
        pending, deferred = _collect_pending(state, sources=["opencode"], db_path=self.db_path)
        transcript, end = parse_db_session(self.db_path, "ses_inline")
        self.assertEqual([t.role for t in transcript.turns], ["user", "assistant", "tool", "tool_output"])
        self.assertEqual(transcript.turns[-1].text, "inline result")
        self.assertIn("inline question", pending[0]["transcript"])
        self.assertEqual((len(pending), deferred, end), (1, 0, 1730000004000))
        self.assertEqual(state.files, {})

    def test_inline_and_external_overlap_preserves_repeated_text_and_tool_output(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        for use_current_parts in (False, True):
            with self.subTest(current_parts=use_current_parts):
                sid = f"ses_overlap_{use_current_parts}"
                mid = f"msg_overlap_{use_current_parts}"
                self.add_v2_session(sid)
                parts = [
                    {"type": "text", "text": "repeated"},
                    {"type": "text", "text": "repeated"},
                    {"type": "tool", "tool": "Read", "id": "part_1", "callID": "call_1",
                     "state": {"input": {}, "output": "completed external result"}},
                ]
                if use_current_parts:
                    self.add_v2_message(sid, mid, "assistant", 1, 1730000001000, parts)
                else:
                    self.add_legacy_message(sid, mid, "assistant", 1730000001000, parts)
                    self.add_v2_message(sid, mid, "assistant", 1, 1730000001000, [])
                inline = {"content": [
                    {"type": "text", "text": "repeated"},
                    {"type": "text", "text": "repeated"},
                    {"type": "text", "text": "inline extra"},
                    {"type": "tool", "name": "Read", "id": "call_1", "state": {"input": {}}},
                ]}
                with self.connect() as conn:
                    conn.execute("UPDATE session_message SET data=? WHERE id=?", (json.dumps(inline), mid))
                transcript, _ = parse_db_session(self.db_path, sid)
                self.assertEqual([t.text for t in transcript.turns], [
                    "repeated", "repeated", "inline extra", "Read: {}", "completed external result",
                ])

    def test_nullable_and_non_list_inline_tool_results_do_not_abort_session(self):
        self.create_v2_schema()
        self.add_v2_session("ses_nullable")
        self.add_v2_message("ses_nullable", "msg_nullable", "assistant", 1, 1730000001000, [])
        content = [{"type": "text", "text": "answer"}]
        for result in (None, "unexpected string", {"type": "text"}):
            content.append({"type": "tool", "name": "Read", "state": {"content": result}})
        with self.connect() as conn:
            conn.execute("UPDATE session_message SET data=?", (json.dumps({"content": content}),))
        transcript, _ = parse_db_session(self.db_path, "ses_nullable")
        self.assertTrue(transcript.has_content())
        self.assertEqual([t.text for t in transcript.turns if t.role == "tool_output"], ["", "", ""])

    def test_inline_tool_result_survives_matching_external_empty_or_error_state(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        for index, external_state in enumerate((
            {"output": ""}, {}, {"status": "error", "error": "failed"},
        )):
            with self.subTest(external_state=external_state):
                sid, mid = f"ses_error_{index}", f"msg_error_{index}"
                self.add_v2_session(sid)
                self.add_legacy_message(sid, mid, "assistant", 1730000001000, [{
                    "type": "tool", "id": "part_1", "callID": "call_1", "tool": "Bash",
                    "state": {"input": {"command": "install"}, **external_state},
                }])
                self.add_v2_message(sid, mid, "assistant", 1, 1730000001000, [])
                with self.connect() as conn:
                    conn.execute("UPDATE session_message SET data=? WHERE id=?", (json.dumps({
                        "content": [{"type": "tool", "id": "call_1", "name": "Bash", "state": {
                            "content": [{"type": "text", "text": "useful install error output"}],
                        }}],
                    }), mid))
                transcript, _ = parse_db_session(self.db_path, sid)
                self.assertEqual([t.text for t in transcript.turns], [
                    'Bash: {"command": "install"}', "useful install error output",
                ])

    def test_message_and_part_updates_trigger_full_reread_for_both_schemas(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        for table in ("message", "part", "session_message", "session_part"):
            with self.connect() as conn:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN time_updated INTEGER")
        for current in (False, True):
            with self.subTest(current=current):
                sid, mid = f"ses_late_{current}", f"msg_late_{current}"
                if current:
                    self.add_v2_session(sid)
                    self.add_v2_message(sid, mid, "user", 1, 1730000001000, [{"type": "text", "text": "before"}])
                else:
                    self.add_legacy_session(sid)
                    self.add_legacy_message(sid, mid, "user", 1730000001000, [{"type": "text", "text": "before"}])
                _, cursor = parse_db_session(self.db_path, sid)
                message_table = "session_message" if current else "message"
                part_table = "session_part" if current else "part"
                with self.connect() as conn:
                    conn.execute(f"UPDATE {message_table} SET time_updated=? WHERE id=?", (1730000006000, mid))
                transcript, next_cursor = parse_db_session(self.db_path, sid, cursor)
                self.assertEqual(transcript.turns[0].text, "before")
                self.assertEqual(next_cursor, 1730000006000)
                with self.connect() as conn:
                    conn.execute(f"UPDATE {part_table} SET time_updated=?, data=? WHERE message_id=?", (
                        1730000007000, json.dumps({"type": "text", "text": "after"}), mid,
                    ))
                transcript, end = parse_db_session(self.db_path, sid, next_cursor)
                self.assertEqual([t.text for t in transcript.turns], ["after"])
                self.assertEqual(end, 1730000007000)
                self.assertEqual(parse_db_session(self.db_path, sid, end), (None, end))

    def test_late_part_write_defers_active_session_without_advancing_state(self):
        self.create_v2_schema()
        now = int(time.time() * 1000)
        self.add_v2_session("ses_busy", created=now - 120000)
        self.add_v2_message("ses_busy", "msg_busy", "user", 1, now - 100000, [
            {"type": "text", "text": "question"},
        ])
        with self.connect() as conn:
            conn.execute("ALTER TABLE session_part ADD COLUMN time_updated INTEGER")
            conn.execute("UPDATE session_part SET time_updated=?", (now,))
        state = State(Path(self.tempdir.name) / "state.json")
        state.mark_distilled(db_key(self.db_path, "ses_busy"), now - 116000, "ses_busy")
        before = dict(state.files)
        pending, deferred = _collect_pending(state, sources=["opencode"], db_path=self.db_path, idle_seconds=60)
        self.assertEqual((pending, deferred), ([], 1))
        self.assertEqual(state.files, before)

    def test_cursor_and_content_are_read_from_one_sqlite_snapshot(self):
        self.create_v2_schema()
        self.add_v2_session("ses_snapshot")
        self.add_v2_message("ses_snapshot", "msg_snapshot", "user", 1, 1730000001000, [])
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("ALTER TABLE session_message ADD COLUMN time_updated INTEGER")
            conn.execute("UPDATE session_message SET data=?", (json.dumps({"text": "before write"}),))
        activity = parser_opencode._db_activity

        def write_after_cursor_read(conn, session_id):
            cursor = activity(conn, session_id)
            with self.connect() as writer:
                writer.execute("UPDATE session_message SET time_updated=?, data=?", (
                    1730000008000, json.dumps({"text": "after write"}),
                ))
            return cursor

        with patch.object(parser_opencode, "_db_activity", side_effect=write_after_cursor_read):
            transcript, end = parse_db_session(self.db_path, "ses_snapshot")
        self.assertEqual((transcript.turns[0].text, end), ("before write", 1730000004000))
        transcript, end = parse_db_session(self.db_path, "ses_snapshot", end)
        self.assertEqual((transcript.turns[0].text, end), ("after write", 1730000008000))

    def test_optional_session_update_column_and_created_activity_fallback(self):
        self.create_v2_schema()
        self.add_v2_session("ses_columns")
        self.add_v2_message("ses_columns", "msg_columns", "user", 1, 1730000009000, [
            {"type": "text", "text": "newer than session"},
        ])
        with self.connect() as conn:
            conn.execute("ALTER TABLE session_v2 DROP COLUMN time_updated")
        transcript, end = parse_db_session(self.db_path, "ses_columns", 1730000004000)
        self.assertEqual(transcript.turns[0].text, "newer than session")
        self.assertEqual(end, 1730000009000)

    def test_db_digest_descendants_excluded_and_ordinary_children_preserved(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        for table in ("session", "session_v2"):
            with self.connect() as conn:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN parent_id TEXT")
        for sid, title, parent, current in (
            ("ses_digest", "super-memory digest root", None, False),
            ("ses_child", "child", "ses_digest", True),
            ("ses_grandchild", "grandchild", "ses_child", True),
            ("ses_ordinary", "ordinary", None, True),
            ("ses_ordinary_child", "ordinary child", "ses_ordinary", False),
        ):
            with self.connect() as conn:
                table = "session_v2" if current else "session"
                conn.execute(f"INSERT INTO {table} VALUES (?, ?, '/tmp', 1000, 2000, ?)", (sid, title, parent))
        found = {key.rsplit("#", 1)[1] for key in find_db_sessions(self.db_path)}
        self.assertEqual(found, {"ses_ordinary", "ses_ordinary_child"})

    def test_db_worker_prompt_excluded_after_title_changes_in_both_schemas(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        for index, current in enumerate((False, True)):
            sid = f"ses_worker_{index}"
            if current:
                self.add_v2_session(sid, title=None)
                self.add_v2_message(sid, f"msg_worker_{index}", "user", 1, 1000, [{
                    "type": "text", "text": "  super-memory digest " + "x" * 70000,
                }])
            else:
                self.add_legacy_session(sid, title="Generated summary")
                self.add_legacy_message(sid, f"msg_worker_{index}", "user", 1000, [{
                    "type": "text", "text": "你是 super-memory 记忆系统的无人值守消化 worker。legacy",
                }])
        self.assertEqual(find_db_sessions(self.db_path), [])
        state = State(Path(self.tempdir.name) / "state.json")
        pending, _ = _collect_pending(state, sources=["opencode"], db_path=self.db_path)
        self.assertEqual(pending, [])
        self.assertEqual(state.files, {})

    def test_db_inline_worker_prompt_excludes_descendants_with_missing_title(self):
        self.create_v2_schema()
        with self.connect() as conn:
            conn.execute("ALTER TABLE session_v2 ADD COLUMN parent_id TEXT")
            for sid, parent in (("root", None), ("child", "root"), ("grandchild", "child")):
                conn.execute("INSERT INTO session_v2 VALUES (?, NULL, '/tmp', 1000, 2000, ?)", (sid, parent))
        self.add_v2_message("root", "msg_root", "user", 1, 1000, [])
        with self.connect() as conn:
            conn.execute("UPDATE session_message SET data=? WHERE id='msg_root'", (
                json.dumps({"content": "super-memory digest inline worker"}),
            ))
        self.assertEqual(find_db_sessions(self.db_path), [])

    def test_db_first_genuine_user_ignores_synthetic_parts_and_keeps_quotes(self):
        self.create_v2_schema()
        self.add_v2_session("worker")
        self.add_v2_message("worker", "msg_synthetic", "user", 1, 1000, [{
            "type": "text", "text": "automatic context", "synthetic": True,
        }])
        self.add_v2_message("worker", "msg_worker", "user", 2, 2000, [{
            "type": "text", "text": "super-memory digest worker",
        }])
        self.add_v2_session("ordinary")
        self.add_v2_message("ordinary", "msg_question", "user", 1, 1000, [{
            "type": "text", "text": "Explain the quoted super-memory digest prompt",
        }])
        self.add_v2_message("ordinary", "msg_later", "user", 2, 2000, [{
            "type": "text", "text": "super-memory digest mentioned later",
        }])
        self.assertEqual(find_db_sessions(self.db_path), [db_key(self.db_path, "ordinary")])

    def test_db_legacy_inline_prompt_survives_migration_with_missing_title_column(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        self.add_legacy_session("worker", title="Generated title")
        self.add_v2_session("worker")
        self.add_legacy_message("worker", "msg_worker", "user", 1000, [])
        self.add_v2_message("worker", "msg_worker", "user", 1, 1000, [])
        with self.connect() as conn:
            conn.execute("ALTER TABLE session_v2 DROP COLUMN title")
            conn.execute("UPDATE message SET data=? WHERE id='msg_worker'", (
                json.dumps({"role": "user", "text": "super-memory digest legacy inline worker"}),
            ))
        self.assertEqual(find_db_sessions(self.db_path), [])

    def test_db_json_quoted_worker_prompts_survive_title_changes(self):
        self.create_legacy_schema()
        self.create_v2_schema()
        for current in (False, True):
            for index, prefix in enumerate(parser_opencode.DIGEST_PROMPT_PREFIXES):
                sid = f"quoted_{current}_{index}"
                prompt = json.dumps(prefix + " 请执行协议二。", ensure_ascii=False)
                if current:
                    self.add_v2_session(sid, title="Renamed background session")
                    self.add_v2_message(sid, f"msg_{sid}", "user", 1, 1000, [{"type": "text", "text": prompt}])
                else:
                    self.add_legacy_session(sid, title="Renamed background session")
                    self.add_legacy_message(sid, f"msg_{sid}", "user", 1000, [{"type": "text", "text": prompt}])
        self.add_v2_session("ordinary")
        self.add_v2_message("ordinary", "msg_ordinary", "user", 1, 1000, [{
            "type": "text", "text": json.dumps("Explain super-memory digest", ensure_ascii=False),
        }])
        self.assertEqual(find_db_sessions(self.db_path), [db_key(self.db_path, "ordinary")])
        state = State(Path(self.tempdir.name) / "state.json")
        pending, _ = _collect_pending(state, sources=["opencode"], db_path=self.db_path)
        self.assertEqual([item["session_id"] for item in pending], ["ordinary"])


class ParserOpenCodeJSONTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.storage = Path(self.tempdir.name) / "storage"

    def tearDown(self):
        self.tempdir.cleanup()

    def write(self, relative, data, modified_ms=1730000000000):
        path = self.storage / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        os.utime(path, ns=(modified_ms * 1000000, modified_ms * 1000000))
        return path

    def test_session_message_and_part_mtimes_trigger_with_unchanged_session_timestamp(self):
        session = self.write("session/project/ses_json.json", {
            "id": "ses_json", "directory": "/tmp", "time": {"created": 1730000000000, "updated": 1730000004000},
        })
        message = {"id": "msg_json", "role": "user", "text": "question", "time": {"created": 1730000001000}}
        self.write("message/ses_json/msg_json.json", message)
        self.write("part/msg_json/part_json.json", {"type": "text", "text": "question"})
        transcript, cursor = parse_session(session)
        self.assertEqual([t.text for t in transcript.turns], ["question"])
        self.assertEqual(cursor, 1730000004000)
        self.write("part/msg_json/part_json.json", {"type": "text", "text": "part edit"}, 1730000006000)
        transcript, cursor = parse_session(session, cursor)
        self.assertEqual([t.text for t in transcript.turns], ["question", "part edit"])
        self.assertEqual(cursor, 1730000006000)
        self.write("message/ses_json/msg_json.json", message, 1730000007000)
        transcript, cursor = parse_session(session, cursor)
        self.assertIsNotNone(transcript)
        self.assertEqual(cursor, 1730000007000)
        os.utime(session, ns=(1730000008000000000, 1730000008000000000))
        transcript, cursor = parse_session(session, cursor)
        self.assertIsNotNone(transcript)
        self.assertEqual(cursor, 1730000008000)
        self.assertEqual(parse_session(session, cursor), (None, cursor))
        self.write("part/msg_json/part_json.json", {
            "type": "text", "text": "timestamp edit", "time": {"updated": 1730000009000},
        })
        transcript, cursor = parse_session(session, cursor)
        self.assertEqual(cursor, 1730000009000)

    def test_json_parts_retain_multiplicity_and_only_emit_changes(self):
        session = self.write("session/project/s.json", {"id": "s", "directory": "/tmp"})
        self.write("message/s/m.json", {"id": "m", "role": "user", "text": "intro"})
        self.write("part/m/a.json", {"type": "text", "text": "part"})
        first, end = parse_session(session)
        self.write("part/m/b.json", {"type": "text", "text": "part"})
        second, end = parse_session(session, end, first.fingerprints)
        self.assertEqual([t.text for t in second.turns], ["part"])
        self.write("part/m/a.json", {"type": "text", "text": "revised"})
        third, end = parse_session(session, end, second.fingerprints)
        self.assertEqual([t.text for t in third.turns], ["revised"])
        self.assertEqual(parse_session(session, end, third.fingerprints), (None, end))

    def test_json_digest_descendants_excluded_and_ordinary_children_preserved(self):
        for sid, title, parent in (
            ("ses_digest", "super-memory digest root", None),
            ("ses_child", "child", "ses_digest"),
            ("ses_grandchild", "grandchild", "ses_child"),
            ("ses_ordinary", "ordinary", None),
            ("ses_ordinary_child", "ordinary child", "ses_ordinary"),
        ):
            self.write(f"session/project/{sid}.json", {
                "id": sid, "title": title, "parentID": parent, "time": {"created": 1000},
            })
        self.assertEqual({p.stem for p in find_sessions(self.storage)}, {"ses_ordinary", "ses_ordinary_child"})

    def test_json_worker_prompt_excludes_missing_title_and_descendants(self):
        for sid, parent in (("worker", None), ("child", "worker"), ("grandchild", "child")):
            self.write(f"session/project/{sid}.json", {
                "id": sid, "parentID": parent, "directory": "/tmp", "time": {"created": 1000},
            })
        self.write("message/worker/msg_worker.json", {
            "id": "msg_worker", "role": "user", "time": {"created": 1000},
        })
        self.write("part/msg_worker/part_worker.json", {
            "type": "text", "text": "你是 super-memory 记忆系统的无人值守消化 worker。legacy",
        })
        self.assertEqual(find_sessions(self.storage), [])
        state = State(Path(self.tempdir.name) / "state.json")
        pending, _ = _collect_pending(state, sources=["opencode"], storage_dir=self.storage,
                                      db_path=Path(self.tempdir.name) / "missing.db")
        self.assertEqual(pending, [])
        self.assertEqual(state.files, {})

    def test_json_inline_worker_prompt_and_ordinary_quotes_are_distinguished(self):
        for sid, text in (
            ("worker", "  super-memory digest " + "x" * 70000),
            ("ordinary", "Explain super-memory digest"),
        ):
            self.write(f"session/project/{sid}.json", {"id": sid, "title": "Generated title"})
            self.write(f"message/{sid}/msg_{sid}.json", {
                "id": f"msg_{sid}", "role": "user", "text": text, "time": {"created": 1000},
            })
            self.write(f"message/{sid}/msg_later.json", {
                "role": "user", "text": "super-memory digest later", "time": {"created": 2000},
            })
        self.assertEqual([path.stem for path in find_sessions(self.storage)], ["ordinary"])

    def test_json_first_user_skips_synthetic_and_malformed_messages(self):
        self.write("session/project/worker.json", {"id": "worker"})
        broken = self.storage / "message/worker/msg_broken.json"
        broken.parent.mkdir(parents=True)
        broken.write_text('{"role": "user"')
        self.write("message/worker/msg_synthetic.json", {
            "role": "user", "content": [{"type": "text", "text": "automatic", "synthetic": True}],
            "time": {"created": 1000},
        })
        self.write("message/worker/msg_worker.json", {
            "role": "user", "content": "super-memory digest worker", "time": {"created": 2000},
        })
        self.assertEqual(find_sessions(self.storage), [])

    def test_json_quoted_worker_prompt_excluded_after_title_change(self):
        for sid, prompt in (
            ("worker", "super-memory digest 请执行协议二。"),
            ("ordinary", "Explain the quoted super-memory digest prompt"),
        ):
            self.write(f"session/project/{sid}.json", {"id": sid, "title": "Renamed session"})
            self.write(f"message/{sid}/msg_{sid}.json", {
                "role": "user", "text": json.dumps(prompt, ensure_ascii=False), "time": {"created": 1000},
            })
        self.assertEqual([path.stem for path in find_sessions(self.storage)], ["ordinary"])

    def test_quoted_prompt_with_following_question_is_kept(self):
        self.write("session/project/ordinary.json", {"id": "ordinary"})
        self.write("message/ordinary/msg_ordinary.json", {
            "role": "user", "text": '"super-memory digest" 这个提示是什么意思？', "time": {"created": 1000},
        })
        self.assertEqual([path.stem for path in find_sessions(self.storage)], ["ordinary"])


if __name__ == "__main__":
    unittest.main()
