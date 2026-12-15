#!/bin/bash
# super-memory opencode 消化 worker：无积压时直接退出，有积压时让 opencode 跑蒸馏协议二。
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SM="$REPO_DIR/.venv/bin/supermemory"
BATCHES="${SM_DIGEST_BATCHES:-10}"
MAX_SESSIONS="${SM_DIGEST_MAX_SESSIONS:-$((BATCHES * 5))}"
IDLE_SECONDS="${SM_DIGEST_IDLE_SECONDS:-0}"
if ! [[ "$IDLE_SECONDS" =~ ^[0-9]+$ ]]; then
    echo "SM_DIGEST_IDLE_SECONDS must be a non-negative integer" >&2
    exit 2
fi

if [[ -n "${OPENCODE_BIN:-}" ]]; then
    OPENCODE="$OPENCODE_BIN"
elif command -v opencode >/dev/null 2>&1; then
    OPENCODE="$(command -v opencode)"
elif [[ -x "$HOME/.opencode/bin/opencode" ]]; then
    OPENCODE="$HOME/.opencode/bin/opencode"
else
    echo "$(date '+%F %T') opencode CLI not found; set OPENCODE_BIN" >&2
    exit 1
fi
if [[ ! -x "$OPENCODE" ]]; then
    echo "$(date '+%F %T') opencode CLI is not executable: $OPENCODE" >&2
    exit 1
fi

PENDING="$("$SM" pending --json --idle-seconds "$IDLE_SECONDS" --limit 1)"
if python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["sessions"] else 2)' <<<"$PENDING"; then
    :
else
    status=$?
    if [[ "$status" -eq 2 ]]; then
        echo "$(date '+%F %T') no pending sessions, skip"
        exit 0
    fi
    exit "$status"
fi

echo "$(date '+%F %T') pending backlog found, starting opencode digest (${MAX_SESSIONS} sessions max)"
OPENCODE_ARGS=(run)
if [[ -n "${OPENCODE_MODEL:-}" ]]; then
    OPENCODE_ARGS+=(--model "$OPENCODE_MODEL")
fi
"$OPENCODE" "${OPENCODE_ARGS[@]}" --title "super-memory digest" --dangerously-skip-permissions --dir "$REPO_DIR" --format json \
    "super-memory digest 你是 super-memory 记忆系统的无人值守消化 worker。严格按照 ~/.config/opencode/skills/super-memory/SKILL.md 的协议二执行：每批用 $SM pending --json --idle-seconds ${IDLE_SECONDS} --limit N 取积压，N 为 5 与本轮剩余配额的较小者；按 skill 的 wiki 原则为每条会话产出 ops 文件，然后 apply。如此重复，本轮最多处理 ${MAX_SESSIONS} 个会话，达到上限或没有积压时停止。读完没有价值的会话也要列入 sessions（ops 为空）以确认消化。不要向用户提问，不要做任何与记忆消化无关的事。完成后用一行总结处理了几条会话、创建/更新了哪些页面。" |
python3 -u -c '
import json
import sys

failed = False
for line in sys.stdin:
    print(line, end="", flush=True)
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        continue
    if isinstance(event, dict) and event.get("type") == "error":
        failed = True
        print(line, end="", file=sys.stderr, flush=True)
sys.exit(1 if failed else 0)
'
echo "$(date '+%F %T') digest finished"
