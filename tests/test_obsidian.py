import hashlib
import io
import json
import plistlib
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from super_memory import cli, obsidian


class ObsidianTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.wiki = self.home / "记忆 & notes #1"
        self.config = self.home / "Library/Application Support/obsidian/obsidian.json"
        self.app = self.home / "Applications/Obsidian.app"
        self.plist = self.app / "Contents/Info.plist"
        self.plist.parent.mkdir(parents=True)
        self.plist.write_bytes(plistlib.dumps({"CFBundleIdentifier": "md.obsidian",
                                             "CFBundleShortVersionString": "1.12.7"}))
        self.enterContext(patch.object(obsidian.sys, "platform", "darwin"))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.find_app = self.enterContext(patch.object(obsidian, "_app", return_value=self.app))
        self.process = self.enterContext(patch.object(obsidian.subprocess, "run",
                                                     side_effect=self.fake_process))
        self.brew = self.enterContext(patch.object(obsidian.shutil, "which", return_value="/bin/brew"))

    @staticmethod
    def fake_process(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, int(cmd[0] == "/usr/bin/pgrep"), stderr=b"")

    def run_cli(self, action, code=0):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            result = cli.main(["--wiki-dir", str(self.wiki), "--state-dir", str(self.home),
                               "obsidian", action])
        self.assertEqual(result, code, output.getvalue())
        return output.getvalue()

    def config_with_vaults(self, vaults):
        self.config.parent.mkdir(parents=True)
        self.config.write_text(json.dumps({"vaults": vaults, "custom": {"keep": [42]}}))
        return self.config.read_bytes()

    def test_status_and_open_never_install_or_register(self):
        self.find_app.return_value = None
        output = self.run_cli("status")
        for field in ("not installed", str(self.wiki), "no", "missing"):
            self.assertIn(field, output)
        self.assertIn("setup", self.run_cli("open", 2))
        self.assertFalse(self.wiki.exists())
        self.assertFalse(self.config.exists())
        self.process.assert_not_called()
        self.brew.assert_not_called()

    def test_first_install_and_encoded_uri(self):
        self.find_app.side_effect = [None, self.app]
        self.run_cli("setup")
        self.assertEqual(self.process.call_args_list[0].args[0], ["/bin/brew", "install", "--cask", "obsidian"])
        data = json.loads(self.config.read_text())
        self.assertEqual(len(data["vaults"]), 1)
        key, vault = next(iter(data["vaults"].items()))
        self.assertRegex(key, "^[0-9a-f]{16}$")
        self.assertEqual(vault["path"], str(self.wiki))
        self.assertTrue(vault["open"])
        index = self.wiki / "index.md"
        self.assertIn("Memory Wiki Index", index.read_text())
        uri = "obsidian://open?path=" + quote(str(index), safe="")
        self.process.assert_called_with(["/usr/bin/open", "-a", str(self.app), uri])
        self.assertFalse(list(self.config.parent.glob("*.bak")))

    def test_preserves_existing_settings_index_and_one_backup_on_repeat(self):
        previous = {"abc": {"path": "/Users/example/Notes", "open": False, "ts": 99}}
        original = self.config_with_vaults(previous)
        self.wiki.mkdir()
        index = self.wiki / "index.md"
        index.write_text("my own homepage")
        self.run_cli("setup")
        saved = self.config.read_bytes()
        data = json.loads(saved)
        self.assertEqual(data["custom"], {"keep": [42]})
        self.assertEqual(data["vaults"]["abc"], previous["abc"])
        self.assertEqual(len(data["vaults"]), 2)
        self.process.reset_mock()
        self.run_cli("setup")
        self.run_cli("open")
        self.assertIn("yes", self.run_cli("status"))
        self.assertEqual(self.process.call_count, 2)
        self.assertEqual(self.config.read_bytes(), saved)
        self.assertEqual([p.read_bytes() for p in self.config.parent.glob("*.bak")], [original])
        self.assertEqual(index.read_text(), "my own homepage")
        self.brew.assert_not_called()

    def test_reuses_registered_alias_and_builds_missing_index_from_pages(self):
        pages = self.wiki / "pages"
        pages.mkdir(parents=True)
        (pages / "topic.md").write_text("# Topic\n")
        alias = self.home / "shortcut"
        alias.symlink_to(self.wiki)
        original = self.config_with_vaults({"abc": {"path": str(alias)}})
        self.run_cli("setup")
        self.assertEqual(self.config.read_bytes(), original)
        self.assertIn("[[topic]]", (self.wiki / "index.md").read_text())
        self.assertIn("shortcut%2Findex.md", self.process.call_args.args[0][-1])

    def test_failed_homebrew_install_reports_download(self):
        self.find_app.return_value = None
        self.process.side_effect = lambda cmd: subprocess.CompletedProcess(cmd, 1)
        self.assertIn("https://obsidian.md/download", self.run_cli("setup", 2))
        self.assertFalse(self.config.exists())

    def simulate_dmg(self, *, corrupt=False, reject=False):
        self.find_app.return_value = None
        self.brew.return_value = None
        url = "https://github.com/obsidianmd/obsidian-releases/releases/download/v1.12.7/Obsidian-1.12.7.dmg"
        metadata = {"version": "1.12.7", "url": url, "sha256": hashlib.sha256(b"image").hexdigest()}
        info = self.plist.read_bytes()
        self.app.rename(self.home / "fixture")

        def simulate(cmd, **kwargs):
            if cmd[0] == "/usr/bin/curl":
                if cmd[-1] == "https://formulae.brew.sh/api/cask/obsidian.json":
                    return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(metadata).encode())
                self.assertEqual(cmd[-1], url)
                Path(cmd[cmd.index("-o") + 1]).write_bytes(b"bad" if corrupt else b"image")
            if cmd[0] == "/usr/bin/ditto":
                contents = Path(cmd[-1]) / "Contents"
                contents.mkdir(parents=True)
                (contents / "Info.plist").write_bytes(info)
            if cmd[0] == "/usr/sbin/spctl" and reject:
                raise subprocess.CalledProcessError(1, cmd)
            return self.fake_process(cmd, **kwargs)
        self.process.side_effect = simulate

    def test_no_homebrew_installs_verified_official_dmg_and_registers(self):
        self.simulate_dmg()
        self.run_cli("setup")
        self.assertTrue(self.plist.is_file())
        self.assertTrue(self.config.is_file())
        commands = [call.args[0][:2] for call in self.process.call_args_list]
        self.assertIn(["/usr/bin/hdiutil", "detach"], commands)
        self.assertIn(["/usr/sbin/spctl", "--assess"], commands)

    def test_checksum_failure_before_mount(self):
        self.simulate_dmg(corrupt=True)
        self.assertIn("checksum mismatch", self.run_cli("setup", 2))
        self.assertEqual(self.process.call_count, 2)
        self.assertFalse(self.app.exists())
        self.assertFalse(self.config.exists())

    def test_failed_gatekeeper_check_does_not_install_or_register(self):
        self.simulate_dmg(reject=True)
        self.assertIn("installation failed", self.run_cli("setup", 2))
        self.assertFalse(self.app.exists())
        self.assertFalse(self.config.exists())

    def test_empty_registry_is_backed_up_before_first_vault(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text("{}")
        self.run_cli("setup")
        self.assertEqual(len(json.loads(self.config.read_text())["vaults"]), 1)
        self.assertEqual([p.read_text() for p in self.config.parent.glob("*.bak")], ["{}"])

    def test_invalid_app_metadata_never_registers(self):
        self.plist.write_bytes(b"<?xml version='1.0'?><plist>")
        self.assertIn("Open folder as vault", self.run_cli("setup", 2))
        self.assertFalse(self.config.exists())
        self.process.assert_not_called()

    def test_running_app_and_failed_process_check_block_registration(self):
        original = self.config_with_vaults({})
        for rc in (0, 2):
            self.process.side_effect = lambda cmd, **kw: subprocess.CompletedProcess(cmd, rc)
            self.assertIn("Obsidian", self.run_cli("setup", 2))
            self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse(list(self.config.parent.glob("*.bak")))

    def test_unknown_config_or_app_version_is_preserved(self):
        self.config.parent.mkdir(parents=True)
        for raw in ("{", "[]", '{"vaults":[]}', '{"vaults":{"id":{}}}', '{"future":true}'):
            self.config.write_text(raw)
            self.run_cli("setup", 2)
            self.assertEqual(self.config.read_text(), raw)
        self.config.write_text('{"vaults":{}}')
        self.plist.write_bytes(plistlib.dumps({"CFBundleIdentifier": "md.obsidian",
                                             "CFBundleShortVersionString": "2.0"}))
        self.assertIn("Open folder as vault", self.run_cli("setup", 2))
        self.assertEqual(self.config.read_text(), '{"vaults":{}}')
        self.process.assert_not_called()

    def test_concurrent_change_is_not_overwritten(self):
        self.config_with_vaults({})
        def change(cmd, **kwargs):
            self.config.write_text('{"vaults":{},"changed":true}')
            return self.fake_process(cmd, **kwargs)
        self.process.side_effect = change
        self.assertIn("changed", self.run_cli("setup", 2))
        self.assertTrue(json.loads(self.config.read_text())["changed"])

    def test_launch_failure_can_be_retried(self):
        def fail_open(cmd, **kwargs):
            if cmd[0] == "/usr/bin/open":
                return subprocess.CompletedProcess(cmd, 1)
            return self.fake_process(cmd, **kwargs)
        self.process.side_effect = fail_open
        self.assertIn("Could not launch", self.run_cli("setup", 2))
        self.process.side_effect = self.fake_process
        self.run_cli("open")

    def test_does_not_register_team_clones_or_run_on_linux(self):
        self.wiki = self.home / "spaces" / "team"
        self.assertIn("read-only", self.run_cli("setup", 2))
        with patch.object(obsidian.sys, "platform", "linux"):
            self.assertIn("requires macOS", self.run_cli("setup", 2))
        self.process.assert_not_called()
        self.assertFalse(self.wiki.exists())
