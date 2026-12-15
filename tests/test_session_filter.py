import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from super_memory import parser_claude, parser_codex, parser_kimi
from super_memory.cli import _collect_pending, _is_excluded_checkpoint, cmd_apply, cmd_ingest
from super_memory.session_filter import is_rsi_checkpoint, is_rsi_prompt, is_rsi_session
from super_memory.state import State


def codex_message(text, role="user"):
    return {"type": "response_item", "payload": {"type": "message", "role": role, "content": text}}


def write_log(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record) + "\n" for record in records))


class SessionFilterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.sessions = self.root / "sessions"

    def tearDown(self):
        self.temporary.cleanup()

    def test_reserved_prompts_skip_wrappers_and_preserve_normal_discussion(self):
        wrapper = "# AGENTS.md instructions\n<INSTRUCTIONS>rules</INSTRUCTIONS>"
        for text in ("super-rsi review task", "super-rsi review repair task", "super-rsi learning — digest", wrapper + "\nsuper-rsi review task"):
            self.assertTrue(is_rsi_prompt(text), text)
        for text in ("Discuss super-rsi review", "super-rsi reviewer is failing", "Run super-rsi auto", wrapper + "\nFix testing"):
            self.assertFalse(is_rsi_prompt(text), text)

    def test_codex_native_worker_and_descendants_are_excluded(self):
        parent = self.sessions / "parent.jsonl"
        child = self.sessions / "child.jsonl"
        normal = self.sessions / "normal.jsonl"
        write_log(parent, [{"type": "session_meta", "payload": {"id": "parent"}}, codex_message("super-rsi review repair task")])
        write_log(child, [{"type": "session_meta", "payload": {"id": "child", "parent_thread_id": "parent"}}, codex_message("subtask")])
        write_log(normal, [{"type": "session_meta", "payload": {"id": "normal"}}, codex_message("Explain super-rsi review")])
        self.assertEqual(parser_codex.find_log_files(self.sessions), [normal])

    def test_codex_actual_auto_and_descendants_are_excluded(self):
        parent = self.sessions / "parent.jsonl"
        child = self.sessions / "child.jsonl"
        write_log(parent, [{"type": "session_meta", "payload": {"id": "parent"}}, codex_message("digest sessions"),
                          {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": 'await tools.exec_command({cmd:"super-rsi auto"});'}}])
        write_log(child, [{"type": "session_meta", "payload": {"id": "child", "forked_from_id": "parent"}}, codex_message("subtask")])
        self.assertEqual(parser_codex.find_log_files(self.sessions), [])

    def test_codex_context_combined_with_internal_task_is_excluded(self):
        path = self.sessions / "wrapped.jsonl"
        write_log(path, [codex_message("# AGENTS.md instructions\n<INSTRUCTIONS>rules</INSTRUCTIONS>\nsuper-rsi review task")])
        self.assertEqual(parser_codex.find_log_files(self.sessions), [])

    def test_kimi_internal_messages_and_shell_events_are_excluded(self):
        home = self.root / "kimi"
        path = home / "sessions" / "wd" / "session" / "agents" / "main" / "wire.jsonl"
        for records in (
            [{"type": "context.append_message", "message": {"role": "user", "content": "super-rsi review task"}}],
            [{"type": "agent.message.appended", "message": {"message": {"role": "user", "content": "super-rsi learning — digest"}}}],
            [{"type": "context.append_message", "message": {"role": "user", "content": "digest sessions"}},
             {"type": "context.append_loop_event", "event": {"type": "tool.call", "name": "Shell", "argsRaw": json.dumps({"command": "super-rsi auto"})}}],
        ):
            with self.subTest(records=records):
                write_log(path, records)
                self.assertEqual(parser_kimi.find_log_files(home), [])

    def test_claude_internal_tasks_and_actual_bash_calls_are_excluded(self):
        home = self.root / "claude"
        path = home / "projects" / "project" / "session.jsonl"
        for records in (
            [{"type": "user", "message": {"role": "user", "content": "super-rsi learning — digest"}}],
            [{"type": "user", "message": {"role": "user", "content": "digest sessions"}},
             {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "super-rsi auto"}}]}}],
        ):
            with self.subTest(records=records):
                write_log(path, records)
                self.assertEqual(parser_claude.find_log_files(home), [])

    def test_printed_commands_and_later_user_prefix_do_not_exclude_normal_sessions(self):
        path = self.sessions / "normal.jsonl"
        write_log(path, [codex_message("Explain super-rsi auto"), codex_message("super-rsi review is failing"),
                        {"type": "response_item", "payload": {"type": "function_call", "name": "exec_command", "arguments": json.dumps({"cmd": "echo 'super-rsi auto'"})}},
                        {"type": "response_item", "payload": {"type": "function_call_output", "output": "super-rsi auto"}}])
        self.assertFalse(is_rsi_session(path))
        self.assertEqual(parser_codex.find_log_files(self.sessions), [path])

    def test_claude_sidechain_and_meta_prompt_do_not_exclude_main_session(self):
        path = self.root / "claude.jsonl"
        write_log(path, [{"type": "user", "isSidechain": True, "message": {"role": "user", "content": "super-rsi review task"}},
                        {"type": "user", "isMeta": True, "message": {"role": "user", "content": "super-rsi learning task"}},
                        {"type": "user", "origin": {"kind": "agent"}, "message": {"role": "user", "content": "super-rsi review task"}},
                        {"type": "user", "origin": {"kind": "injection"}, "message": {"role": "user", "content": "super-rsi learning task"}},
                        {"type": "user", "message": {"role": "user", "content": "ordinary task"}}])
        self.assertFalse(is_rsi_session(path))

    def test_saved_cursor_cannot_reintroduce_internal_session(self):
        path = self.sessions / "worker.jsonl"
        write_log(path, [codex_message("super-rsi review task")])
        offset = path.stat().st_size
        with path.open("a") as handle:
            handle.write(json.dumps(codex_message("done", "assistant")) + "\n")
        state = State(self.root / "state.json")
        state.mark_distilled(str(path), offset, "worker")
        pending, _ = _collect_pending(state, sources=["codex"], sessions_dir=self.sessions)
        self.assertEqual(pending, [])
        self.assertEqual(state.offset_for(str(path)), offset)

    def test_normal_incremental_prefix_is_kept_and_apply_rechecks_full_source(self):
        path = self.sessions / "normal.jsonl"
        write_log(path, [codex_message("ordinary task")])
        offset = path.stat().st_size
        with path.open("a") as handle:
            handle.write(json.dumps(codex_message("super-rsi review is failing")) + "\n")
        state = State(self.root / "state.json")
        state.mark_distilled(str(path), offset, "normal")
        pending, _ = _collect_pending(state, sources=["codex"], sessions_dir=self.sessions)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["start_offset"], offset)
        self.assertFalse(is_rsi_checkpoint(pending[0]))

    def test_stale_checkpoint_is_rechecked_before_wiki_ops_are_applied(self):
        path = self.sessions / "worker.jsonl"
        write_log(path, [codex_message("super-rsi review task")])
        checkpoint = self.root / "checkpoint.json"
        checkpoint.write_text(json.dumps({"sessions": [{"session_id": "worker", "source_file": str(path), "end_offset": path.stat().st_size}]}))
        ops = self.root / "ops.json"
        ops.write_text(json.dumps({"sessions": [{"session_id": "worker", "log_entry": "must not be saved", "ops": [
            {"action": "create", "page": "should-not-exist", "title": "wrong", "summary": "wrong", "section": "facts", "content": "wrong"},
        ]}]}))
        args = argparse.Namespace(wiki_dir=str(self.root / "wiki"), state_dir=str(self.root / "state"), ops=str(ops), checkpoint=str(checkpoint))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cmd_apply(args), 0)
        self.assertFalse((self.root / "wiki" / "pages" / "should-not-exist.md").exists())
        self.assertNotIn(str(path), State(self.root / "state" / "state.json").files)

    def test_missing_source_checkpoint_rechecks_rendered_internal_task(self):
        meta = {"source_file": str(self.root / "missing.jsonl"), "start_offset": 0, "transcript": "# Session worker\nUSER: super-rsi review task\nASSISTANT: done"}
        self.assertTrue(is_rsi_checkpoint(meta))
        meta.update(start_offset=100, transcript="USER: super-rsi review is failing")
        self.assertFalse(is_rsi_checkpoint(meta))

    def test_stale_codex_descendant_checkpoint_uses_discovery_exclusion(self):
        parent = self.sessions / "parent.jsonl"
        child = self.sessions / "child.jsonl"
        write_log(parent, [{"type": "session_meta", "payload": {"id": "parent"}}, codex_message("super-rsi review task")])
        write_log(child, [{"type": "session_meta", "payload": {"id": "child", "parent_thread_id": "parent"}}, codex_message("ordinary subtask")])
        self.assertTrue(_is_excluded_checkpoint({"source_file": str(child)}))

    def test_stale_opencode_json_checkpoint_reads_full_source(self):
        path = self.root / "storage" / "session" / "project" / "worker.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"id": "worker", "directory": "/tmp/project", "time": {"created": 1730000000000}}))
        message = self.root / "storage" / "message" / "worker" / "message.json"
        message.parent.mkdir(parents=True)
        message.write_text(json.dumps({"id": "message", "role": "user", "time": {"created": 1730000000000}}))
        part = self.root / "storage" / "part" / "message" / "part.json"
        part.parent.mkdir(parents=True)
        part.write_text(json.dumps({"type": "text", "text": "super-rsi review task"}))
        self.assertTrue(_is_excluded_checkpoint({"source_file": str(path), "transcript": "USER: super-rsi review task"}))

    def test_old_opencode_db_checkpoint_reloads_full_normal_session(self):
        import test_parser_opencode
        from super_memory.parser_opencode import db_key
        fixture = test_parser_opencode.ParserOpenCodeDBTests()
        fixture.setUp()
        try:
            fixture.create_v2_schema()
            fixture.add_v2_session("normal")
            fixture.add_v2_message("normal", "first", "user", 0, 1730000000000, [{"type": "text", "text": "ordinary task"}])
            fixture.add_v2_message("normal", "second", "user", 1, 1730000001000, [{"type": "text", "text": "super-rsi review is failing"}])
            meta = {"source_file": db_key(fixture.db_path, "normal"), "transcript": "USER: super-rsi review is failing"}
            self.assertFalse(_is_excluded_checkpoint(meta))
            fixture.add_v2_session("worker")
            fixture.add_v2_message("worker", "worker-first", "user", 0, 1730000000000, [{"type": "text", "text": "super-rsi learning task"}])
            self.assertTrue(_is_excluded_checkpoint({"source_file": db_key(fixture.db_path, "worker")}))
        finally:
            fixture.tearDown()

    def test_synthetic_opencode_prefix_does_not_hide_ordinary_human_task(self):
        import test_parser_opencode
        from super_memory.parser_opencode import db_key
        fixture = test_parser_opencode.ParserOpenCodeDBTests()
        fixture.setUp()
        try:
            fixture.create_v2_schema()
            fixture.add_v2_session("normal")
            fixture.add_v2_message("normal", "synthetic", "user", 0, 1730000000000,
                                   [{"type": "text", "synthetic": True, "text": "super-rsi review task"}])
            fixture.add_v2_message("normal", "human", "user", 1, 1730000001000,
                                   [{"type": "text", "text": "ordinary task"}])
            state = State(self.root / "state.json")
            pending, _ = _collect_pending(state, sources=["opencode"], db_path=fixture.db_path)
            self.assertEqual(len(pending), 1)
            self.assertFalse(_is_excluded_checkpoint({"source_file": db_key(fixture.db_path, "normal")}))
        finally:
            fixture.tearDown()

    def test_ingest_never_sends_internal_session_to_distiller(self):
        worker = self.sessions / "worker.jsonl"
        normal = self.sessions / "normal.jsonl"
        write_log(worker, [codex_message("super-rsi review task")])
        write_log(normal, [codex_message("ordinary work")])
        args = argparse.Namespace(wiki_dir=str(self.root / "wiki"), state_dir=str(self.root / "state"),
                                  sessions_dir=str(self.sessions), storage_dir=None, db_path=None, kimi_home=None,
                                  claude_home=None, source=["codex"], dry_run=False, reprocess=False)
        with mock.patch("super_memory.cli.load_config", return_value={}), mock.patch("super_memory.cli.distill", return_value={"ops": []}) as distiller:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cmd_ingest(args), 0)
        self.assertEqual(distiller.call_count, 1)
        self.assertNotIn("super-rsi review task", distiller.call_args.args[0])
