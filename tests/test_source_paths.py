import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from super_memory.cli import main


class SourcePathTests(unittest.TestCase):
    def test_status_uses_log_mtime_for_latest_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            older = root / "z-older.jsonl"
            newer = root / "a-newer.jsonl"
            older.write_text("")
            newer.write_text("")
            os.utime(older, (1000, 1000))
            os.utime(newer, (2000, 2000))
            (root / "state.json").write_text(json.dumps({"files": {
                str(older): {"offset": 0, "session_id": "older"},
                str(newer): {"offset": 0, "session_id": "newer"},
            }}))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["--wiki-dir", str(root / "wiki"), "--state-dir", str(root), "status"]), 0)
            self.assertIn(f"latest log:    {newer.name}", out.getvalue())

    def test_pending_and_ingest_discover_overridden_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex = root / "codex-profile"
            storage = root / "legacy-storage"
            kimi = root / "kimi-archive"
            claude = root / "claude-archive"
            data_home = root / "data"

            def record(path, value):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value) + "\n")

            message = {"role": "user", "content": "remember this"}
            record(codex / "sessions/codex-one.jsonl", {
                "type": "response_item", "payload": {"type": "message", **message},
            })
            record(kimi / "sessions/work/kimi-one/agents/main/wire.jsonl", {
                "type": "context.append_message", "message": message,
            })
            record(claude / "projects/work/claude-one.jsonl", {"type": "user", "message": message})
            record(storage / "session/work/oc-one.json", {"id": "oc-one", "directory": "/work"})
            record(storage / "message/oc-one/msg.json", {"id": "msg", "role": "user", "text": "a fact"})
            # Explicit legacy storage must win even when a default database exists.
            (data_home / "opencode").mkdir(parents=True)
            sqlite3.connect(data_home / "opencode/opencode.db").close()

            args = ["--storage-dir", str(storage), "--kimi-home", str(kimi), "--claude-home", str(claude)]
            paths = ["--state-dir", str(root / "state"), "--wiki-dir", str(root / "wiki")]
            env = {"HOME": str(root), "CODEX_HOME": str(codex), "XDG_DATA_HOME": str(data_home)}
            with mock.patch.dict(os.environ, env, clear=True):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(main(paths + ["pending", "--json"] + args), 0)
                self.assertCountEqual([s["session_id"] for s in json.loads(out.getvalue())["sessions"]],
                                      ["codex-one", "oc-one", "kimi-one", "claude-one"])
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(main(paths + ["ingest", "--dry-run"] + args), 0)
                self.assertIn("4 ingested", out.getvalue())
