#!/bin/bash
# super-memory codex 消化 worker：无积压时直接退出，有积压时让 codex 自己跑蒸馏协议。
# 通常由 digest.sh 调度，也可单独执行。
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SM="$REPO_DIR/.venv/bin/supermemory"
BATCHES="${SM_DIGEST_BATCHES:-10}"
MAX_SESSIONS="${SM_DIGEST_MAX_SESSIONS:-$((BATCHES * 5))}"
IDLE_SECONDS="${SM_DIGEST_IDLE_SECONDS:-0}"
CODEX_SKILL="${CODEX_HOME:-$HOME/.codex}/skills/super-memory/SKILL.md"
if ! [[ "$IDLE_SECONDS" =~ ^[0-9]+$ ]]; then
    echo "SM_DIGEST_IDLE_SECONDS must be a non-negative integer" >&2
    exit 2
fi

# 定位 codex CLI：环境变量 > PATH > ChatGPT.app 内置
if [[ -n "${CODEX_BIN:-}" ]]; then
    CODEX="$CODEX_BIN"
elif command -v codex >/dev/null 2>&1; then
    CODEX="$(command -v codex)"
elif [[ -x /Applications/ChatGPT.app/Contents/Resources/codex ]]; then
    CODEX=/Applications/ChatGPT.app/Contents/Resources/codex
else
    echo "$(date '+%F %T') codex CLI not found; set CODEX_BIN" >&2
    exit 1
fi

PENDING="$("$SM" pending --json --idle-seconds "$IDLE_SECONDS" --limit 1)"
PENDING_COUNT="$(python3 -c 'import json,sys
sessions = json.load(sys.stdin)["sessions"]
if not isinstance(sessions, list):
    raise ValueError("expected a sessions list")
print(len(sessions))' <<<"$PENDING")"
if [[ "$PENDING_COUNT" -eq 0 ]]; then
    echo "$(date '+%F %T') no pending sessions, skip"
    exit 0
fi

echo "$(date '+%F %T') pending backlog found, starting codex digest (${MAX_SESSIONS} sessions max)"
"$CODEX" exec --ephemeral --skip-git-repo-check \
    -s danger-full-access -c approval_policy="never" \
    -C "$REPO_DIR" \
    "super-memory digest 你是 super-memory 记忆系统的无人值守消化 worker。严格按照 \"$CODEX_SKILL\" 的协议二执行：每批用 $SM pending --json --idle-seconds ${IDLE_SECONDS} --limit N 取积压，N 为 5 与本轮剩余配额的较小者；按 skill 的 wiki 原则为每条会话产出 ops 文件，然后 apply。如此重复，本轮最多处理 ${MAX_SESSIONS} 个会话，达到上限或没有积压时停止。读完没有价值的会话也要列入 sessions（ops 为空）以确认消化。不要向用户提问，不要做任何与记忆消化无关的事。完成后用一行总结处理了几条会话、创建/更新了哪些页面。"
echo "$(date '+%F %T') digest finished"
