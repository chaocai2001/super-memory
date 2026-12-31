"""Offline, presenter-paced walkthrough of team memory using real Git and CLI calls."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


SOURCE = Path(__file__).resolve().parents[1] / "src"
QUERY = "支付超时"
ALICE_PRIVATE = "我在本机用 8088 端口复现"
BOB_PRIVATE = "我习惯用 Docker 跑测试"
RULE = "先查原订单状态，确认未扣款后再按原幂等键重试。"


def demo(root: Path, interactive: bool) -> None:
    # Whitelist the environment so personal Git configuration, hooks and tokens stay out.
    env = dict(PATH=os.environ["PATH"], HOME=str(root), PYTHONPATH=str(SOURCE),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file",
               GIT_TERMINAL_PROMPT="0", GIT_AUTHOR_NAME="Alice", GIT_AUTHOR_EMAIL="alice@example.test",
               GIT_COMMITTER_NAME="Alice", GIT_COMMITTER_EMAIL="alice@example.test")
    team = root / "team"
    project, other = root / "payment-api", root / "personal-blog"
    for folder in (team, project, other):
        folder.mkdir()

    def run(cwd, *args, user=None):
        result = subprocess.run(args, cwd=cwd, env={**env, "HOME": str(root / user if user else root)},
                                capture_output=True, text=True, timeout=45)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip())
        return result.stdout.strip()

    def git(cwd, *args):
        return run(cwd, "git", *args)

    def sm(user, *args, cwd=project):
        return run(cwd, sys.executable, "-m", "super_memory.cli", *args, user=user)

    def scene(number, title):
        if number > 1 and interactive:
            input("\n  按回车继续 › ")
        line = f"{number}/4  {title}"
        if sys.stdout.isatty() and "NO_COLOR" not in os.environ:
            line = f"\033[1;36m{line}\033[0m"
        print(f"\n{line}\n{'─' * 62}", flush=True)

    def recall(user, expected, cwd=project):
        text = sm(user, "inject", QUERY, cwd=cwd)
        print(f'{user} · {cwd.name}  $ supermemory inject "{QUERY}"\n\n{text}')
        private = ALICE_PRIVATE if user == "Alice" else BOB_PRIVATE
        forbidden = BOB_PRIVATE if user == "Alice" else ALICE_PRIVATE
        if (private not in text or forbidden in text or (RULE in text) != expected
                or ("[payment]" in text) != expected):
            raise RuntimeError("召回结果与预期不符，演示停止。")

    git(team, "init", "-q", "-b", "main")
    git(team, "commit", "--allow-empty", "-qm", "Initialize payment wiki")
    for user, note in (("Alice", ALICE_PRIVATE), ("Bob", BOB_PRIVATE)):
        pages = root / user / ".super-memory/wiki/pages"
        pages.mkdir(parents=True)
        (pages / "retry.md").write_text(f"# {user} 的调试偏好\n## 本地测试\n- 测试{QUERY}场景时，{note}。\n")
        sm(user, "add", "payment", str(team))

    print("SUPER MEMORY  /  两个人，一个支付团队\n本地 Git 演示 · 评审由讲解人模拟 · 无需网络或模型")
    scene(1, "Alice 复现了支付超时，她想分享处理经验")
    recall("Alice", False)
    print("\nAlice 的本机配置留在个人库。下面只提议分享处理规则。")

    scene(2, "提议已提交，Bob 能看到吗？")
    draft = root / "proposal"
    git(root / "Alice/.super-memory/spaces/payment", "worktree", "add", "-b", "retry-rule", str(draft))
    (draft / "pages").mkdir()
    (draft / "pages/retry.md").write_text(f"# 支付重试规则\n## {QUERY}\n- {RULE}\n")
    git(draft, "add", "pages/retry.md")
    git(draft, "commit", "-qm", "Document timeout handling")
    git(draft, "push", "origin", "retry-rule")
    print("Alice 的提议 · pages/retry.md\n" + git(team, "show", "retry-rule:pages/retry.md"))
    print("\nBob 已同步，提议还在评审分支。")
    sm("Bob", "sync")
    recall("Bob", False)

    scene(3, "评审通过，Bob 再问同一个问题")
    git(team, "merge", "--ff-only", "retry-rule")
    print("Bob · payment-api  $ supermemory sync")
    print(sm("Bob", "sync") + "\n")
    recall("Bob", True)
    print("\nBob 有了团队规则，仍保留自己的调试偏好。Alice 的端口没有共享。")

    scene(4, "Bob 切回个人博客，再问一次")
    recall("Bob", False, cwd=other)
    print("\n✓ 团队规则只在关联项目出现。临时演示数据将在退出时清理。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auto", action="store_true", help="run without waiting for Enter")
    args = parser.parse_args()
    if not shutil.which("git"):
        parser.error("请先安装 Git。")
    try:
        with tempfile.TemporaryDirectory(prefix="sm-team-demo-") as temp:
            demo(Path(temp).resolve(), sys.stdin.isatty() and not args.auto)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        sys.exit(f"演示中止：{error}")
    except (KeyboardInterrupt, EOFError):
        sys.exit("演示已退出。")
