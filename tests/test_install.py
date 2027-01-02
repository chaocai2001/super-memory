import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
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
        self.profiles = {
            "codex": self.profile,
            "opencode": self.home / ".config/opencode",
            "kimi": self.home / ".kimi-code",
            "claude": self.home / ".claude",
        }

    def run_script(self, name, *args):
        return subprocess.run(
            ["/bin/bash", str(self.repo / name), *args], env=self.env,
            capture_output=True, text=True, timeout=10,
        )

    def instructions(self, harness):
        return self.profiles[harness] / ("CLAUDE.md" if harness == "claude" else "AGENTS.md")

    def install_all_without_launchd(self):
        selectors = [f"--harness={name}" for name in self.profiles]
        self.run_script("install.sh", "--no-launchd", *selectors).check_returncode()

    def test_single_harness_install_and_uninstall_leave_other_profiles_alone(self):
        for harness in self.profiles:
            with self.subTest(harness=harness):
                before = {name: self.instructions(name).read_bytes() if self.instructions(name).exists() else None
                          for name in self.profiles if name != harness}
                self.run_script("install.sh", "--no-launchd", "--harness", harness).check_returncode()
                self.assertIn("**Recall notices.**", self.instructions(harness).read_text())
                for name, profile in self.profiles.items():
                    self.assertEqual((profile / "skills/super-memory/SKILL.md").exists(), name == harness)
                self.run_script("uninstall.sh", "--harness", harness).check_returncode()
                self.assertFalse((self.profiles[harness] / "skills/super-memory").exists())
                self.assertNotIn("super-memory", self.instructions(harness).read_text())
                for name, original in before.items():
                    path = self.instructions(name)
                    self.assertEqual(path.read_bytes() if path.exists() else None, original)

    def test_upgrade_reinstall_and_partial_removal_preserve_neighbors_and_schedule(self):
        preference = "# Personal preferences\nMerge recall notices into one update.\nExample: `<!-- super-memory:start -->`\n"
        other = "<!-- example:start -->\nKeep unrelated rules.\n<!-- example:end -->\n"
        start, end = "<!-- super-memory:start -->", "<!-- super-memory:end -->"
        for name, profile in self.profiles.items():
            skill = profile / "skills/super-memory/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("legacy skill")
            self.instructions(name).write_text(preference + f"{start}\nlegacy recall\n{end}\n" + other)
            self.instructions(name).chmod(0o640)
        config = self.profile / "config.toml"
        original = 'model = "demo"\n[sandbox_workspace_write]\nwritable_roots = ["/demo"]\n'
        config.write_text(original)
        memory = self.home / ".super-memory/wiki/pages/demo.md"
        memory.parent.mkdir(parents=True)
        memory.write_text("fictional data")
        self.run_script("install.sh", "--harness=all").check_returncode()
        plist = self.home / "Library/LaunchAgents/com.supermemory.digest.plist"
        settings = plistlib.loads(plist.read_bytes())
        settings["EnvironmentVariables"]["SM_DIGEST_WORKER"] = "kimi"
        plist.write_bytes(plistlib.dumps(settings))
        installed = {name: self.instructions(name).read_text() for name in self.profiles}
        self.run_script("install.sh").check_returncode()
        self.assertEqual(plistlib.loads(plist.read_bytes()), settings)
        for name, text in installed.items():
            with self.subTest(harness=name):
                self.assertEqual(self.instructions(name).read_text(), text)
                self.assertEqual(text.splitlines().count(start), 1)
                self.assertEqual(text.splitlines().count(end), 1)
                self.assertTrue(text.startswith(preference + start))
                self.assertTrue(text.endswith(end + "\n" + other))
                self.assertNotIn("legacy", text)
                self.assertEqual(text.count("**Recall notices.**"), 1)
                self.assertIn("### 召回简报", (self.profiles[name] / "skills/super-memory/SKILL.md").read_text())
        self.run_script("uninstall.sh", "--harness=opencode").check_returncode()
        self.assertEqual(plistlib.loads(plist.read_bytes()), settings)
        for name in ("codex", "kimi", "claude"):
            self.assertEqual(self.instructions(name).read_text(), installed[name])
        self.assertFalse((self.profiles["opencode"] / "skills/super-memory").exists())
        self.assertEqual(self.instructions("opencode").read_text(), preference + other)
        self.run_script("uninstall.sh").check_returncode()
        self.assertFalse(plist.exists())
        self.assertEqual(tomllib.loads(config.read_text()), tomllib.loads(original))
        self.assertEqual(memory.read_text(), "fictional data")
        for name, profile in self.profiles.items():
            self.assertEqual(self.instructions(name).read_text(), preference + other)
            self.assertEqual(self.instructions(name).stat().st_mode & 0o777, 0o640)
            self.assertFalse((profile / "skills/super-memory").exists())

    def test_upgrade_with_unclosed_marker_keeps_personal_instructions(self):
        path = self.instructions("kimi")
        path.parent.mkdir(parents=True)
        original = "<!-- super-memory:start -->\nIncomplete old block\n# Personal rules\nKeep this.\n"
        path.write_text(original)
        for command in (("install.sh", "--no-launchd"), ("uninstall.sh",)):
            result = self.run_script(*command, "--harness=kimi")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_text(), original)

    def test_recall_instructions_are_self_contained_and_consistent(self):
        self.install_all_without_launchd()
        notices, skills = set(), set()
        for name, profile in self.profiles.items():
            text = self.instructions(name).read_text()
            notices.add(text.split("**Recall notices.**", 1)[1].split("Digestion is owned", 1)[0])
            skill = (profile / "skills/super-memory/SKILL.md").read_text()
            skills.add(skill.split("### 召回简报", 1)[1].split("\n## ", 1)[0])
            self.assertIn('输出 "no relevant memory found" 时，换一组改写查询再试一次', skill)
        self.assertEqual(len(notices), 1)
        self.assertEqual(len(skills), 1)
        # Prompt contracts only. Agent behavior and history rendering require client checks.
        notice, skill = notices.pop(), skills.pop()
        for english, chinese in (
            ("personally ran this turn", "本轮你亲自执行"), ("observable result", "能看到结果"),
            ("without loading the skill", "未加载技能"), ("Otherwise stay silent", "没有这样的调用就静默"),
            ("personal preferences", "个人偏好"), ("at most once in progress", "不再追加进度"),
            ("final reply, include one short line", "最终回复用简短一行"), ("first batch and later calls", "首批和本轮后续"),
            ("actual attempt count and each outcome", "实际尝试次数及每次结果"),
            ("no matches, failures and skipped sources", "无命中、失败和来源跳过"),
            ("(exit 1) as no match", "（退出码 1）仍算无命中"),
            ("known source date", "已知来源日期"), ("actual use or non-use", "是否采用"),
            ("impact and verification status", "实际影响、验证状态"),
            ("silence requests and strict formats", "静默要求和严格输出格式"),
            ("raw text, queries, private identifiers", "原文、查询、私有标识"),
            ("external content", "外发内容"),
            ("tool calls, writes, background messages or wakeups", "工具调用、写入、后台消息或唤醒"),
        ):
            self.assertIn(english, notice)
            self.assertIn(chinese, skill)

    def test_direct_recall_without_skill_uses_real_cli_and_does_not_write(self):
        self.install_all_without_launchd()
        cli = self.repo / ".venv/bin/supermemory"
        cli.write_text(f"#!{sys.executable}\nfrom super_memory.cli import main\nraise SystemExit(main())\n")
        env = dict(self.env, PYTHONPATH=str(PROJECT / "src"), PYTHONDONTWRITEBYTECODE="1")
        state = self.home / ".super-memory"
        page = state / "wiki/pages/fixture.md"
        page.parent.mkdir(parents=True)
        page.write_text("# Fixture\n\n## Tests\nUse sunstone (session private-demo, 2026-05-03)\n")
        before = page.read_bytes()
        for name, profile in self.profiles.items():
            with self.subTest(harness=name):
                (profile / "skills/super-memory/SKILL.md").unlink()
                template = self.instructions(name).read_text().split("Recall — run `", 1)[1].split("`", 1)[0]
                command = shlex.split(template)[:2]
                self.assertEqual(command, [str(cli), "inject"])

                def recall(*args):
                    return subprocess.run([*command, *args], env=env, cwd=self.home,
                                          capture_output=True, text=True, timeout=10)

                miss = recall("quartz", "amethyst")
                self.assertEqual((miss.returncode, miss.stdout, miss.stderr), (1, "", "no relevant memory found\n"))
                retry = recall("sunstone", "amber")
                self.assertEqual((retry.returncode, retry.stderr), (0, ""))
                self.assertIn("private-demo, 2026-05-03", retry.stdout)
                failed = recall("sunstone", "--max-chars", "invalid")
                self.assertEqual(failed.returncode, 2)
                self.assertNotIn("no relevant memory found", failed.stderr)
                # A later call can have a personal hit and a skipped source at the same time.
                subscriptions = state / "spaces.toml"
                subscriptions.write_text("[bad")
                later = recall("sunstone")
                self.assertEqual(later.returncode, 0)
                self.assertIn("sunstone", later.stdout)
                self.assertIn("ignoring spaces.toml", later.stderr)
                self.assertEqual(subscriptions.read_text(), "[bad")
                subscriptions.unlink()
        self.assertEqual([p for p in state.rglob("*") if p.is_file()], [page])
        self.assertEqual(page.read_bytes(), before)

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
