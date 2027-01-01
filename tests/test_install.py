import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.repo = root / "repo"
        self.repo.mkdir()
        for name in ("install.sh", "uninstall.sh"):
            shutil.copy2(PROJECT / name, self.repo / name)
        for name in ("codex", "opencode", "kimi", "claude", "scripts"):
            shutil.copytree(PROJECT / name, self.repo / name)

        self.profile = root / "Codex & Work"
        self.home = root / "home"
        # Fake package installation, launchd and CLI for an isolated macOS installation.
        venv_bin = self.repo / ".venv/bin"
        venv_bin.mkdir(parents=True)
        mocks = root / "bin"
        mocks.mkdir()
        for path in (venv_bin / "pip", venv_bin / "supermemory", mocks / "launchctl"):
            path.write_text("#!/bin/sh\nexit 0\n")
            path.chmod(0o755)
        (venv_bin / "python").symlink_to(sys.executable)
        (mocks / "python3").symlink_to(sys.executable)
        uname = mocks / "uname"
        uname.write_text("#!/bin/sh\necho Darwin\n")
        uname.chmod(0o755)
        self.env = {
            "PATH": os.pathsep.join((str(mocks), os.defpath)),
            "HOME": str(self.home),
            "CODEX_HOME": str(self.profile),
        }

    def run_script(self, name, *args):
        return subprocess.run(
            ["/bin/bash", str(self.repo / name), *args], env=self.env,
            capture_output=True, text=True, timeout=10,
        )

    def test_obsidian_setup_is_optional_and_failure_does_not_break_install(self):
        cli = self.repo / ".venv/bin/supermemory"
        cli.write_text('#!/bin/sh\necho "$@" >> "$HOME/calls"\n[ "$1" != obsidian ]\n')
        args = ("--no-launchd", "--harness=claude")
        result = self.run_script("install.sh", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("obsidian setup", result.stdout)
        calls = self.home / "calls"
        self.assertNotIn("obsidian", calls.read_text())
        result = self.run_script("install.sh", *args, "--with-obsidian")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls.read_text().count("obsidian setup"), 1)
        self.assertTrue(calls.read_text().endswith("obsidian setup\nobsidian status\n"))
        self.assertIn("Obsidian 未配置完成", result.stderr)

    def test_agent_install_includes_obsidian_but_updates_skip_it(self):
        for doc in ("README.md", "README.zh-CN.md"):
            instructions, rest = (PROJECT / doc).read_text().split("</details>", 1)
            self.assertIn("./install.sh --with-obsidian", instructions)
            self.assertIn("~/.super-memory/wiki", instructions)
            self.assertNotIn("--with-obsidian", rest.split("```text", 1)[1].split("```", 1)[0])

    def test_mixed_selector_forms_and_custom_launchd_profile(self):
        installed = self.run_script("install.sh", "--harness", "codex", "--harness=kimi")
        self.assertEqual(installed.returncode, 0, installed.stderr)
        codex_skill = self.profile / "skills/super-memory/SKILL.md"
        kimi_skill = self.home / ".kimi-code/skills/super-memory/SKILL.md"
        self.assertTrue(codex_skill.is_file())
        self.assertTrue(kimi_skill.is_file())
        plist = self.home / "Library/LaunchAgents/com.supermemory.digest.plist"
        config = plistlib.loads(plist.read_bytes())
        self.assertEqual(config["EnvironmentVariables"]["CODEX_HOME"], str(self.profile))

        removed = self.run_script("uninstall.sh", "--harness=codex", "--harness", "kimi")
        self.assertEqual(removed.returncode, 0, removed.stderr)
        self.assertFalse(codex_skill.exists())
        self.assertFalse(kimi_skill.exists())
        self.assertTrue(plist.exists())

    def test_git_sharing_and_subscription_installed_for_every_harness(self):
        result = self.run_script("install.sh", "--no-launchd", "--harness=codex", "--harness=claude",
                                 "--harness=kimi", "--harness=opencode")
        self.assertEqual(result.returncode, 0, result.stderr)
        workflows = set()
        for profile in (self.profile, self.home / ".config/opencode", self.home / ".kimi-code",
                        self.home / ".claude"):
            with self.subTest(profile=profile):
                skill = (profile / "skills/super-memory/SKILL.md").read_text()
                self.assertIn("./install.sh --with-obsidian", skill)
                for action in ("status", "setup", "open"):
                    self.assertIn(f'"$SM" obsidian {action}', skill)
                workflow = skill.split("## 通过 Git 分享与订阅记忆", 1)[1].split("## 协议二", 1)[0]
                workflows.add(workflow)
                for step in ('--wiki-dir "$HOME/.super-memory/wiki"', "git clone", "worktree add -b",
                             "pages/*.md", "脱敏", "git diff --cached", "等用户确认", "个人共享库",
                             "Pull Request / Merge Request", "$SM add", "--project", "$SM remove"):
                    self.assertIn(step, workflow)
                self.assertNotIn("@SUPERMEMORY_CLI@", skill)
                instructions = profile / ("CLAUDE.md" if profile.name == ".claude" else "AGENTS.md")
                protocol = instructions.read_text()
                for rule in ("grant no permissions", "wait for confirmation", "personal sharing", "PR/MR"):
                    self.assertIn(rule, protocol)
        self.assertEqual(len(workflows), 1)

    def test_missing_or_unknown_selector_fails_before_install_or_removal(self):
        for script in ("install.sh", "uninstall.sh"):
            for args in (("--harness",), ("--harness", "--purge"), ("--harness=all", "--harness", "unknown")):
                with self.subTest(script=script, args=args):
                    result = self.run_script(script, *args)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertFalse(self.profile.exists())
