import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from super_memory.cli import main
from super_memory.search import Hit, render_spaces
from super_memory.wiki import Page, WikiStore


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


@unittest.skipUnless(shutil.which("git"), "team integration tests need Git")
class TeamTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.alice, self.bob = root / "Alice", root / "Bob"
        self.project, self.other = root / "支付 api", root / "支付 api-other"
        self.repo = root / "team"
        for path in (self.project / "sub", self.other, self.repo / "pages"):
            path.mkdir(parents=True)
        env = patch.dict(os.environ, HOME=str(root), GIT_CONFIG_NOSYSTEM="1",
                         GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Test",
                         GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_NAME="Test",
                         GIT_COMMITTER_EMAIL="test@example.org")
        env.start()
        self.addCleanup(env.stop)
        git(self.repo, "init", "-b", "trunk")
        self.page = self.repo / "pages/retry.md"
        self.publish("团队约定")
        self.clone = self.bob / "spaces/pay"
        self.cli("add", "pay", self.repo)

    def publish(self, content):
        self.page.write_text("# 支付\n\n## 设计\n\n支付超时 " + content)
        git(self.repo, "add", "pages")
        git(self.repo, "commit", "-m", "update")

    def cli(self, *args, state=None, cwd=None, code=0):
        state = state or self.bob
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(cwd or self.project), patch("super_memory.cli.DEFAULT_WIKI_DIR", state / "wiki"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = main(["--state-dir", str(state), *map(str, args)])
        self.assertEqual(result, code, out.getvalue() + err.getvalue())
        return out.getvalue()

    def test_review_then_sync_and_local_privacy(self):
        self.cli("add", "pay", self.repo, state=self.alice)
        WikiStore(self.alice / "wiki").save_page(Page("private", "私人", sections={"P": "私密"}))
        (self.alice / "state.json").write_text("{}")
        draft = self.alice / "proposal"
        git(self.alice / "spaces/pay", "worktree", "add", "-b", "proposal", str(draft))
        (draft / "pages/retry.md").write_text("# 支付\n## 设计\n支付超时先查单")
        git(draft, "commit", "-am", "提议")
        git(draft, "push", "origin", "proposal")
        for user in (self.alice, self.bob):
            self.cli("sync", state=user)
            self.assertNotIn("先查单", self.cli("inject", "支付", state=user))
        git(self.repo, "merge", "--ff-only", "proposal")
        self.cli("sync")
        self.assertIn("先查单", self.cli("inject", "支付"))
        self.assertEqual(git(self.repo, "ls-files").stdout.strip(), "pages/retry.md")
        self.assertNotIn("私密", self.page.read_text())

    def test_personal_git_sharing_and_project_subscription(self):
        """Simulate the agent's section selection and confirmation with a real Git remote."""
        alice = WikiStore(self.alice / "wiki")
        alice.save_page(Page("training", "模型优化", sources=["session private-id"],
                             sections={"数据加载": "先测量每批等待时间。", "本机": "/private/notes"}))
        source = alice.pages_dir / "training.md"
        original = source.read_bytes()
        WikiStore(self.bob / "wiki").save_page(Page("training", "模型优化", sections={"习惯": "本地调试"}))
        remote = self.alice / "shared.git"
        git(self.alice, "init", "--bare", "-b", "trunk", str(remote))
        draft = self.alice / "draft"
        git(self.alice, "clone", "--", str(remote), str(draft))
        (draft / "pages").mkdir()
        page = draft / "pages/training.md"
        (draft / "README.md").write_text("# 使用说明\n仅供订阅者阅读")

        # Only the selected lesson goes into the staged diff. No subscription is needed to share.
        lesson = alice.load_page("training").sections["数据加载"]
        page.write_text(f"# 模型优化\n## 数据加载\n{lesson}\n")
        git(draft, "add", "--", "README.md", "pages/training.md")
        preview = git(draft, "diff", "--cached").stdout
        self.assertIn(lesson, preview)
        self.assertNotIn("/private/notes", preview)
        self.assertNotIn("private-id", preview)
        self.assertEqual(git(remote, "branch", "--list").stdout, "")
        git(draft, "commit", "-m", "Share training notes")
        git(draft, "push", "origin", "HEAD:trunk")
        self.assertFalse((self.alice / "spaces.toml").exists())
        self.cli("add", "alice", remote, "--project", self.project, "--project", self.other)
        for project in (self.project / "sub", self.other):
            recalled = self.cli("inject", "模型优化", cwd=project)
            for item in ("[personal]", "本地调试", "[alice]", lesson):
                self.assertIn(item, recalled)
        self.assertNotIn("[alice]", self.cli("inject", "模型优化", cwd=self.bob))

        # A fresh clone is enough to compare repeats and add just the new lesson.
        second = self.alice / "update"
        git(self.alice, "clone", "--", str(remote), str(second))
        shared = second / "pages/training.md"
        self.assertEqual(shared.read_text(), page.read_text())
        git(second, "diff", "--exit-code", "HEAD")
        update = "再调整加载进程数。"
        shared.write_text(shared.read_text() + update + "\n")
        git(second, "add", "--", "pages/training.md")
        self.assertEqual(git(second, "diff", "--cached", "--numstat").stdout, "1\t0\tpages/training.md\n")
        git(second, "commit", "-m", "Update training notes")
        git(second, "push", "origin", "HEAD:trunk")
        self.assertEqual(git(remote, "rev-list", "--count", "HEAD").stdout.strip(), "2")
        self.assertNotIn(update, self.cli("inject", "模型优化"))
        self.cli("sync")
        result = self.cli("inject", "模型优化")
        self.assertEqual(result.count(lesson), 1)
        self.assertIn(update, result)
        self.assertEqual(source.read_bytes(), original)
        self.cli("remove", "alice")
        self.assertNotIn("[alice]", self.cli("inject", "模型优化"))

    def test_personal_sharing_finds_section_heading_without_exposing_related_links(self):
        wiki = WikiStore(self.bob / "wiki")
        wiki.save_page(Page("training", "训练", sections={
            "背景": "概述", "模型优化": "先测量每批等待时间。", "Related": "- [[crosslink]]"}))
        for command in ("search", "inject"):
            with self.subTest(command=command):
                result = self.cli("--wiki-dir", wiki.root, command, "模型优化")
                self.assertIn("先测量每批等待时间。", result)
                self.assertNotIn("crosslink", result)
                self.assertIn("[personal]", self.cli(command, "模型优化"))
                self.cli("--wiki-dir", wiki.root, command, "Related", code=1)
                self.cli("--wiki-dir", wiki.root, command, "crosslink", code=1)

    def test_add_recovers_missing_clone_before_linking_new_project(self):
        self.clone.rename(self.bob / "saved")
        self.assertIn("missing local clone", self.cli("list"))
        self.publish("恢复后的新版本")
        self.cli("add", "pay", self.repo, cwd=self.other)
        self.assertIn("OK", self.cli("list"))
        for project in (self.project, self.other):
            self.assertIn("恢复后的新版本", self.cli("inject", "支付", cwd=project))

    def test_failed_repair_does_not_link_project_or_replace_local_files(self):
        config = self.bob / "spaces.toml"
        before = config.read_bytes()
        self.clone.rename(self.bob / "saved")
        self.clone.mkdir()
        draft = self.clone / "notes"
        draft.write_text("draft")
        self.cli("add", "pay", self.repo, cwd=self.other, code=2)
        self.assertEqual(draft.read_text(), "draft")
        self.assertEqual(config.read_bytes(), before)
        self.assertIn("missing local clone", self.cli("list"))

    def test_add_rebuilds_status_when_recorded_commit_is_missing(self):
        status = self.bob / "spaces/.pay.json"
        state = json.loads(status.read_text())
        state["commit"] = "0" * len(state["commit"])
        status.write_text(json.dumps(state))
        self.assertIn("run sync", self.cli("list"))
        self.cli("add", "pay", self.repo, cwd=self.other)
        self.assertIn("团队约定", self.cli("inject", "支付", cwd=self.other))
        self.assertEqual(json.loads(status.read_text())["commit"],
                         git(self.repo, "rev-parse", "HEAD").stdout.strip())

    def test_add_uses_verified_local_commit_offline(self):
        self.repo.rename(self.repo.with_name("offline"))
        self.cli("sync", code=2)
        self.cli("add", "pay", self.repo, cwd=self.other)
        self.assertIn("团队约定", self.cli("inject", "支付", cwd=self.other))
        self.assertIn("failed", self.cli("list"))

    def test_project_case_follows_filesystem_identity(self):
        project = self.other / "MyProject"
        alias = self.other / "myproject"
        (project / "src").mkdir(parents=True)
        alias.mkdir(exist_ok=True)
        self.cli("add", "pay", self.repo, "--project", alias)
        self.assertIn("[pay]", self.cli("inject", "支付", cwd=alias))
        for path in (project, project / "src"):
            if alias.samefile(project):
                self.assertIn("[pay]", self.cli("inject", "支付", cwd=path))
            else:
                self.cli("inject", "支付", cwd=path, code=1)
        self.cli("inject", "支付", cwd=self.other, code=1)

    def test_shared_page_keeps_additional_top_level_headings(self):
        self.page.write_text("# 资料\n第一段\n# Neptune\n第二段\n## 后续\n第三段")
        git(self.repo, "commit", "-am", "multiple top-level headings")
        self.cli("sync")
        self.assertIn("第二段", self.cli("search", "Neptune"))
        result = self.cli("inject", "Neptune")
        self.assertIn("[pay] 资料", result)
        for item in ("第一段", "Neptune", "第二段", "第三段"):
            self.assertEqual(result.count(item), 1)

    def test_empty_remote_add_can_be_retried_after_first_commit(self):
        remote = self.other
        git(remote, "init", "-b", "trunk")
        self.cli("add", "empty", remote, code=2)
        self.assertNotIn("empty", self.cli("list"))
        self.assertFalse((self.bob / "spaces/empty").exists())
        self.assertFalse((self.bob / "spaces/.empty.json").exists())
        (remote / "pages").mkdir()
        (remote / "pages/start.md").write_text("# First\n## Notes\n初始化完成")
        git(remote, "add", "pages")
        git(remote, "commit", "-m", "first")
        self.cli("add", "empty", remote)
        self.assertIn("[empty]", self.cli("inject", "初始化完成"))

    def test_recover_existing_unborn_clone_without_overwriting_user_files(self):
        remote = self.other
        git(remote, "init", "-b", "trunk")
        clone = self.bob / "spaces/legacy"
        git(self.bob, "clone", "--single-branch", "--no-tags", str(remote), str(clone))
        (clone / "notes").write_text("local draft")
        (remote / "pages").mkdir()
        page = remote / "pages/start.md"
        page.write_text("# First\n## Notes\n第一条记录")
        git(remote, "add", "pages")
        git(remote, "commit", "-m", "first")
        self.cli("add", "legacy", remote, code=2)
        self.assertEqual((clone / "notes").read_text(), "local draft")
        (clone / "notes").rename(self.project / "saved-notes")
        self.cli("add", "legacy", remote)
        self.assertIn("[legacy]", self.cli("inject", "第一条记录"))
        page.write_text("# Next\n## Notes\n后续同步")
        git(remote, "commit", "-am", "second")
        self.cli("sync")
        self.assertIn("[legacy]", self.cli("inject", "后续同步"))
        self.assertEqual(git(clone, "rev-parse", "@{upstream}").stdout,
                         git(remote, "rev-parse", "HEAD").stdout)

    def test_case_collisions_in_toml_rejected_before_sync(self):
        config = self.bob / "spaces.toml"
        status = self.bob / "spaces/.pay.json"
        previous = config.read_text()
        before = status.read_bytes()
        self.publish("尚未同步")
        config.write_text(previous + f'\n[spaces.PAY]\nurl = "{self.other}"\nprojects = ["{self.project}"]\n')
        with patch("super_memory.spaces.Space.sync") as sync:
            self.cli("sync", code=2)
            sync.assert_not_called()
        self.cli("list", code=2)
        self.assertEqual(status.read_bytes(), before)
        config.write_text(previous)
        self.assertIn("团队约定", self.cli("inject", "支付"))
        self.cli("sync")
        self.assertIn("尚未同步", self.cli("inject", "支付"))

    def test_same_slug_projects_and_explicit_wiki(self):
        wiki = WikiStore(self.bob / "wiki")
        wiki.save_page(Page("retry", "个人偏好", sections={"设置": "支付超时 本地调试"}))
        for cmd in ("search", "inject"):
            out = self.cli(cmd, "支付超时", cwd=self.project / "sub")
            for term in ("[personal]", "[pay]", "团队约定", "本地调试"):
                self.assertIn(term, out)
            self.assertNotIn("[pay]", self.cli(cmd, "支付超时", cwd=self.other))
            self.assertNotIn("团队约定", self.cli("--wiki-dir", wiki.root, cmd, "支付超时"))
        self.cli("add", "pay", self.repo, cwd=self.other)
        self.assertIn("[pay]", self.cli("inject", "支付", cwd=self.other))
        self.assertIn("团队约定", self.cli("inject", "支付"))
        self.assertIn(str(self.other), self.cli("list"))

    def test_personal_digest_never_targets_team(self):
        logs = self.project / "sessions"
        logs.mkdir()
        record = {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "private"}}
        (logs / "one.jsonl").write_text(json.dumps(record) + "\n")
        cp, ops = self.bob / "checkpoint.json", self.bob / "ops.json"
        cp.write_text(self.cli("pending", "--json", "--source", "codex", "--sessions-dir", logs))
        self.assertNotIn("retry", json.loads(cp.read_text())["index"])
        ops.write_text(json.dumps({"sessions": [{"session_id": "one", "log_entry": "private", "ops": [
            {"action": "revise", "page": "retry", "section": "Facts", "content": "private"}]}]}))
        args = ["apply", "--checkpoint", cp, "--ops", ops]
        self.cli("--wiki-dir", self.clone, *args, code=2)
        draft = self.bob / "outside spaces"
        git(self.clone, "worktree", "add", "-b", "proposal", str(draft))
        for target in (draft, draft / "new" / "wiki"):
            self.cli("--wiki-dir", target, *args, code=2)
            with patch("super_memory.cli.cmd_ingest") as ingest:
                self.cli("--wiki-dir", target, "ingest", code=2)
                ingest.assert_not_called()
        with patch("super_memory.cli.DEFAULT_STATE_DIR", self.bob):
            self.cli("--wiki-dir", draft, *args, state=self.alice, code=2)
            self.cli("--wiki-dir", self.alice / "wiki", *args, state=draft, code=2)
        self.assertEqual(git(draft, "status", "--porcelain").stdout, "")
        self.assertFalse((self.bob / "state.json").exists())
        self.cli(*args)
        self.assertIn("private", (self.bob / "wiki/pages/retry.md").read_text())
        self.assertTrue((self.bob / "state.json").exists())
        self.assertEqual(git(self.clone, "status", "--porcelain").stdout, "")

    def test_git_root_explicit_projects_and_plain_markdown(self):
        git(self.project, "init", "-b", "main")
        (self.repo / "pages/note.md").write_text("# 标题\n- 普通正文")
        git(self.repo, "add", "pages")
        git(self.repo, "commit", "-m", "plain markdown")
        self.cli("add", "docs", self.repo, cwd=self.project / "sub", state=self.alice)
        self.assertIn("普通正文", self.cli("inject", "普通正文", state=self.alice))
        self.cli("add", "manual", self.repo, "--project", self.other, "--project", self.project / "sub")
        self.assertIn("[manual]", self.cli("inject", "普通正文", cwd=self.other))
        self.assertIn("[manual]", self.cli("inject", "普通正文", cwd=self.project / "sub"))
        self.assertNotIn("[manual]", self.cli("inject", "支付"))

    def test_team_query_only_in_section_heading(self):
        self.page.write_text("# 团队规则\n## 背景\n通用说明\n## 支付超时\n先查单")
        git(self.repo, "commit", "-am", "use heading")
        self.cli("sync")
        for cmd in ("search", "inject"):
            result = self.cli(cmd, "支付超时")
            self.assertIn("[pay]", result)
            self.assertIn("先查单", result)

    def test_team_related_is_content_but_personal_links_stay_hidden(self):
        self.page.write_text("# Billing\n## Related\nUse Seafoam for invoices.")
        git(self.repo, "commit", "-am", "related section")
        self.cli("sync")
        WikiStore(self.bob / "wiki").save_page(Page(
            "notes", "Seafoam", sections={"Notes": "private", "Related": "- [[other]]"}))
        for query in ("Seafoam", "Related"):
            for command in ("search", "inject"):
                result = self.cli(command, query)
                self.assertIn("Use Seafoam for invoices.", result)
                self.assertNotIn("[[other]]", result)

    def test_team_front_matter_title_falls_back_to_heading(self):
        for title, expected in (("tags: [docs]", "Vortex"), ("title: ", "Vortex"),
                                ("title: Aurora", "Aurora")):
            with self.subTest(title=title):
                self.page.write_text(f"---\n{title}\n---\n# Vortex\nDetails")
                git(self.repo, "commit", "-am", "change metadata")
                self.cli("sync")
                self.assertIn("Details", self.cli("search", expected))
                self.assertIn(f"[pay] {expected}", self.cli("inject", expected))

    def test_dirty_tree_and_unsubscribe(self):
        local = self.clone / "pages/retry.md"
        local.write_text("# 支付\n## 设计\n支付超时 未审核")
        self.publish("更新")
        self.cli("sync", code=2)
        self.assertIn("local changes", self.cli("list"))
        self.assertIn("团队约定", self.cli("inject", "支付"))
        self.cli("remove", "pay")
        self.assertIn("未审核", local.read_text())
        self.cli("inject", "支付", code=1)

    def test_sync_failure_isolated_and_recovers(self):
        self.cli("add", "another", self.repo)
        self.publish("新内容")
        # One clone is on a local branch, the other still receives updates.
        git(self.clone, "switch", "-c", "draft")
        self.cli("sync", code=2)
        text = self.cli("inject", "支付")
        self.assertIn("新内容", text)
        self.assertIn("团队约定", text)
        git(self.clone, "switch", "trunk")
        self.cli("sync")
        self.assertNotIn("团队约定", self.cli("inject", "支付"))
        self.repo.rename(self.repo.with_name("offline"))
        self.cli("sync", code=2)
        self.assertIn("新内容", self.cli("inject", "支付"))
        self.assertIn("failed", self.cli("list"))

    def test_conflicting_local_commit_is_preserved_and_never_injected(self):
        (self.clone / "pages/retry.md").write_text("# 支付\n## 设计\n支付超时 未合并")
        git(self.clone, "commit", "-am", "edit")
        self.publish("另一修改")
        before = git(self.clone, "rev-parse", "HEAD").stdout
        self.cli("sync", code=2)
        self.assertEqual(before, git(self.clone, "rev-parse", "HEAD").stdout)
        self.assertNotIn("未合并", self.cli("inject", "支付"))
        self.assertIn("团队约定", self.cli("inject", "支付"))

    def test_interrupted_sync_recovers_after_remote_advances_again(self):
        self.publish("第二版")
        with patch("super_memory.spaces._write", side_effect=OSError("disk full")):
            self.cli("sync", code=2)
        self.assertEqual(git(self.clone, "rev-parse", "HEAD").stdout,
                         git(self.repo, "rev-parse", "HEAD").stdout)
        self.assertIn("团队约定", self.cli("inject", "支付"))
        self.publish("第三版")
        self.cli("sync")
        self.assertIn("第三版", self.cli("inject", "支付"))

    def test_local_commits_ahead_of_default_branch_stay_private(self):
        (self.clone / "pages/retry.md").write_text("# 支付\n未合并")
        git(self.clone, "commit", "-am", "local draft")
        before = git(self.clone, "rev-parse", "HEAD").stdout
        self.cli("sync", code=2)
        self.assertEqual(before, git(self.clone, "rev-parse", "HEAD").stdout)
        self.assertIn("团队约定", self.cli("inject", "支付"))

    def test_corrupt_status_is_isolated_and_rebuilt_only_from_verified_sync(self):
        self.cli("add", "healthy", self.repo)
        status = self.bob / "spaces/.pay.json"
        for broken in (b"{", b"\xff", json.dumps({"url": str(self.repo), "commit": 1}).encode()):
            status.write_bytes(broken)
            listing = self.cli("list")
            self.assertIn("invalid", listing)
            self.assertIn("healthy", listing)
            self.assertNotIn("[pay]", self.cli("inject", "支付"))
        git(self.clone, "switch", "-c", "draft")
        self.publish("第三版")
        self.cli("sync", code=2)
        self.assertNotIn("[pay]", self.cli("inject", "支付"))
        git(self.clone, "switch", "trunk")
        self.cli("sync")
        self.assertIn("[pay]", self.cli("inject", "第三版"))
        self.assertNotIn("invalid", self.cli("list"))

    def test_custom_default_remote_and_existing_non_origin_clone(self):
        with patch.dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="clone.defaultRemoteName",
                        GIT_CONFIG_VALUE_0="upstream"):
            self.cli("add", "fresh", self.repo)
            self.assertEqual(git(self.bob / "spaces/fresh", "remote").stdout.strip(), "origin")
            git(self.clone, "remote", "rename", "origin", "upstream")
            git(self.clone, "remote", "add", "fork", str(self.other))
            self.publish("升级成功")
            self.cli("sync")
            result = self.cli("inject", "升级成功")
            self.assertIn("[pay]", result)
            self.assertIn("[fresh]", result)

    def test_linked_files_and_untracked_pages_are_not_recalled(self):
        secret = self.other / "private.md"
        secret.write_text("# 私密\n## 正文\n机密信息")
        (self.repo / "pages/link.md").symlink_to(secret)
        self.publish("安全")
        self.cli("sync")
        (self.clone / "pages/untracked.md").write_text(secret.read_text())
        self.cli("inject", "机密信息", code=1)
        self.assertIn("安全", self.cli("inject", "支付"))

    def test_invalid_config_and_bad_add_leave_personal_usable(self):
        for name in ("../escape", "personal", "PAY"):
            self.cli("add", name, self.repo, code=2)
        self.cli("add", "pay", self.other, code=2)
        self.cli("add", "missing", self.other, code=2)
        self.assertNotIn("missing", self.cli("list"))
        (self.bob / "spaces.toml").write_text("[bad")
        WikiStore(self.bob / "wiki").save_page(Page("notes", "本地", sections={"设置": "支付超时"}))
        self.assertIn("本地", self.cli("inject", "支付"))
        self.cli("sync", code=2)


class SpaceBudgetTests(unittest.TestCase):
    def hit(self, content):
        return Hit(Page("retry", "支付", sections={"约定": content}), 5, "", ("支付超时", "支付"))

    def test_splitting_rebalancing_and_cjk_match(self):
        groups = {name: [self.hit(c * 5000 + "支付超时" + c * 5000)]
                  for name, c in [("personal", "甲"), ("pay", "乙"), ("ops", "丙")]}
        text = render_spaces(groups, 4000)
        self.assertLessEqual(len(text), 4000)
        self.assertEqual(text.count("支付超时"), 3)
        self.assertGreater(text.count("甲"), 1900)
        self.assertAlmostEqual(text.count("乙"), text.count("丙"), delta=2)
        groups["pay"] = [self.hit("支付超时")]
        self.assertGreater(render_spaces(groups, 4000).count("丙"), 1800)
        groups["personal"] = []
        self.assertGreater(render_spaces(groups, 4000).count("丙"), 3800)
        groups["ops"] = []
        groups["personal"] = [self.hit("甲" * 6000 + "支付超时")]
        self.assertGreater(render_spaces(groups, 4000).count("甲"), 3800)

    def test_tiny_budgets_never_drop_source_labels(self):
        group = {"pay": [self.hit("支付" + "字" * 1000 + "支付超时")]}
        for size in range(200):
            text = render_spaces(group, size)
            self.assertLessEqual(len(text), size)
            if text:
                self.assertIn("[pay]", text, size)
            if size >= 10:
                self.assertIn("支付超时", text, size)
