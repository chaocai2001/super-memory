#!/bin/bash
# super-memory 定期消化入口（launchd 或手动调用）——调度器。
# 无积压时直接退出，不起 worker 会话；有积压时按 codex → opencode → Kimi Code → Claude Code 顺序选择 worker。
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SM="$REPO_DIR/.venv/bin/supermemory"
IDLE_SECONDS="${SM_DIGEST_IDLE_SECONDS:-0}"
WORKER="${SM_DIGEST_WORKER:-auto}"

case "$WORKER" in
    auto|codex|opencode|kimi|claude) ;;
    *)
        echo "SM_DIGEST_WORKER must be auto, codex, opencode, kimi, or claude" >&2
        exit 2
        ;;
esac

while [[ $# -gt 0 ]]; do
    case "$1" in
        --max-sessions)
            if [[ $# -lt 2 ]]; then
                echo "--max-sessions requires a positive integer" >&2
                exit 2
            fi
            MAX_SESSIONS="$2"
            shift 2
            ;;
        --max-sessions=*)
            MAX_SESSIONS="${1#--max-sessions=}"
            shift
            ;;
        --idle-seconds)
            if [[ $# -lt 2 ]]; then
                echo "--idle-seconds requires a non-negative integer" >&2
                exit 2
            fi
            IDLE_SECONDS="$2"
            shift 2
            ;;
        --idle-seconds=*)
            IDLE_SECONDS="${1#--idle-seconds=}"
            shift
            ;;
        -h|--help)
            echo "usage: ./scripts/digest.sh [--max-sessions N] [--idle-seconds N]"
            echo "  --max-sessions N  limit sessions per run; overrides SM_DIGEST_MAX_SESSIONS"
            echo "  --idle-seconds N  only digest sessions idle for N seconds (default: 0)"
            exit 0
            ;;
        *)
            echo "unknown option: $1" >&2
            exit 2
            ;;
    esac
done

if [[ ${MAX_SESSIONS+x} ]]; then
    if ! [[ "$MAX_SESSIONS" =~ ^[1-9][0-9]*$ ]]; then
        echo "--max-sessions requires a positive integer" >&2
        exit 2
    fi
    export SM_DIGEST_MAX_SESSIONS="$MAX_SESSIONS"
fi

if ! [[ "$IDLE_SECONDS" =~ ^[0-9]+$ ]]; then
    echo "--idle-seconds/SM_DIGEST_IDLE_SECONDS requires a non-negative integer" >&2
    exit 2
fi
export SM_DIGEST_IDLE_SECONDS="$IDLE_SECONDS"

LOCK_FILE="${SM_DIGEST_LOCK_FILE:-$HOME/.super-memory/digest.lock}"
mkdir -p "$(dirname "$LOCK_FILE")"
exec 9>"$LOCK_FILE"
if ! python3 -c 'import fcntl, sys
try:
    fcntl.flock(int(sys.argv[1]), fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(1)' 9; then
    echo "$(date '+%F %T') another digest is running, skip"
    exit 0
fi

if [[ -s "$HOME/.super-memory/spaces.toml" ]]; then
    "$SM" sync || echo "$(date '+%F %T') team sync incomplete, continuing personal digest" >&2
fi

PENDING="$("$SM" pending --json --idle-seconds "$IDLE_SECONDS" --limit 1)"
PENDING_STATUS=0
PENDING_SUMMARY="$(python3 -c 'import json,sys
data = json.load(sys.stdin)
sessions = data["sessions"]
if not isinstance(sessions, list):
    raise ValueError("expected a sessions list")
deferred = data.get("deferred_sessions", 0)
print(f"{deferred} active session(s) deferred" if deferred else "")
sys.exit(0 if sessions else 2)' <<<"$PENDING")" || PENDING_STATUS=$?
if [[ $PENDING_STATUS -eq 2 ]]; then
    echo "$(date '+%F %T') no ready pending sessions${PENDING_SUMMARY:+, $PENDING_SUMMARY}, skip"
    exit 0
elif [[ $PENDING_STATUS -ne 0 ]]; then
    exit "$PENDING_STATUS"
fi

# The supervisor retains fd 9 while workers run, including retries and fallback.
exec python3 "$REPO_DIR/scripts/digest_worker.py" "$WORKER" "$REPO_DIR"
