#!/usr/bin/env bash
# super-memory 一键安装：venv + CLI + harness 集成（skill + 全局协议）+ launchd 定时消化
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${PYTHON:-python3}"
WITH_LAUNCHD=1
WITH_OBSIDIAN=0
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
OPENCODE_CONFIG_HOME="${OPENCODE_CONFIG_HOME:-${XDG_CONFIG_HOME:-$HOME/.config}/opencode}"
KIMI_CODE_HOME="${KIMI_CODE_HOME:-$HOME/.kimi-code}"
CLAUDE_CONFIG_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
HARNESSES=()

while [[ $# -gt 0 ]]; do
    arg="$1"
    shift
    case "$arg" in
        --no-launchd) WITH_LAUNCHD=0 ;;
        --with-obsidian) WITH_OBSIDIAN=1 ;;
        --harness|--harness=*)
            if [[ "$arg" == --harness ]]; then
                if [[ $# -eq 0 ]]; then echo "--harness requires a value" >&2; exit 2; fi
                harness="$1"
                shift
            else
                harness="${arg#--harness=}"
            fi
            case "$harness" in
                codex|opencode|kimi|claude|all) HARNESSES+=("$harness") ;;
                *) echo "unknown harness: $harness（可选 codex|opencode|kimi|claude|all）" >&2; exit 2 ;;
            esac ;;
        -h|--help)
            echo "usage: ./install.sh [--no-launchd] [--with-obsidian] [--harness codex|opencode|kimi|claude|all]"
            echo "  --with-obsidian macOS 上关联并打开个人记忆库，缺少 Obsidian 时自动安装"
            echo "  --no-launchd    只安装 CLI 与 harness 集成，不注册定时消化任务"
            echo "  --harness       安装目标 harness，可重复传；缺省 all = 对本机检测到的 harness 全部安装"
            exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

step() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

want_codex=0
want_opencode=0
want_kimi=0
want_claude=0
if [[ ${#HARNESSES[@]} -eq 0 || " ${HARNESSES[*]} " == *" all "* ]]; then
    [[ -d "$CODEX_HOME" || -n "${CODEX_BIN:-}" || -x /Applications/ChatGPT.app/Contents/Resources/codex ]] \
        && want_codex=1 || true
    { [[ -d "$OPENCODE_CONFIG_HOME" ]] || command -v opencode >/dev/null 2>&1; } \
        && want_opencode=1 || true
    { [[ -d "$KIMI_CODE_HOME" ]] || command -v kimi >/dev/null 2>&1; } \
        && want_kimi=1 || true
    { [[ -d "$CLAUDE_CONFIG_DIR" ]] || command -v claude >/dev/null 2>&1; } \
        && want_claude=1 || true
else
    for h in "${HARNESSES[@]}"; do
        case "$h" in
            codex) want_codex=1 ;;
            opencode) want_opencode=1 ;;
            kimi) want_kimi=1 ;;
            claude) want_claude=1 ;;
        esac
    done
fi
if [[ $want_codex -eq 0 && $want_opencode -eq 0 && $want_kimi -eq 0 && $want_claude -eq 0 ]]; then
    echo "未检测到 codex、opencode、Kimi Code 或 Claude Code，没有可安装的 harness" >&2
    exit 1
fi

# 1. venv + CLI
step "安装 Python 包到 $REPO_DIR/.venv"
if [[ ! -x "$REPO_DIR/.venv/bin/supermemory" ]]; then
    "$PYTHON" -m venv "$REPO_DIR/.venv"
    "$REPO_DIR/.venv/bin/pip" install -q -e "$REPO_DIR"
else
    "$REPO_DIR/.venv/bin/pip" install -q -e "$REPO_DIR"
fi
SM="$REPO_DIR/.venv/bin/supermemory"
"$SM" --help >/dev/null

# 2. codex 集成（skill + AGENTS.md 协议 + config.toml 沙箱放行）
if [[ $want_codex -eq 1 ]]; then
    step "安装 codex skill 到 $CODEX_HOME/skills/super-memory/"
    mkdir -p "$CODEX_HOME/skills/super-memory"
    sed "s|@SUPERMEMORY_CLI@|$SM|g" "$REPO_DIR/codex/SKILL.md" > "$CODEX_HOME/skills/super-memory/SKILL.md"

    step "写入 $CODEX_HOME/AGENTS.md 记忆协议块"
    SNIPPET="$(sed "s|@SUPERMEMORY_CLI@|$SM|g" "$REPO_DIR/codex/AGENTS.snippet.md")"
    AGENTS="$CODEX_HOME/AGENTS.md"
    touch "$AGENTS"
    if grep -q '<!-- super-memory:start -->' "$AGENTS"; then
        awk '/<!-- super-memory:start -->/{skip=1} /<!-- super-memory:end -->/{skip=0; next} !skip' "$AGENTS" > "$AGENTS.tmp"
        mv "$AGENTS.tmp" "$AGENTS"
    fi
    printf '\n%s\n' "$SNIPPET" >> "$AGENTS"

    # 幂等；避免记忆写入触发 auto_review 审批 503。失败不阻断安装
    step "配置 $CODEX_HOME/config.toml：沙箱直接可写 $HOME/.super-memory"
    if ! "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/codex_config.py" install \
            --codex-home "$CODEX_HOME" --memory-dir "$HOME/.super-memory"; then
        echo "警告: config.toml 自动配置失败，请按上面提示手动加入 writable_roots" >&2
    fi
fi

# 3. opencode 集成（skill + AGENTS.md 协议；opencode 无需 config 改动）
if [[ $want_opencode -eq 1 ]]; then
    step "安装 opencode skill 到 $OPENCODE_CONFIG_HOME/skills/super-memory/"
    mkdir -p "$OPENCODE_CONFIG_HOME/skills/super-memory"
    sed "s|@SUPERMEMORY_CLI@|$SM|g" "$REPO_DIR/opencode/SKILL.md" > "$OPENCODE_CONFIG_HOME/skills/super-memory/SKILL.md"

    step "写入 $OPENCODE_CONFIG_HOME/AGENTS.md 记忆协议块"
    SNIPPET="$(sed "s|@SUPERMEMORY_CLI@|$SM|g" "$REPO_DIR/opencode/AGENTS.snippet.md")"
    AGENTS="$OPENCODE_CONFIG_HOME/AGENTS.md"
    touch "$AGENTS"
    if grep -q '<!-- super-memory:start -->' "$AGENTS"; then
        awk '/<!-- super-memory:start -->/{skip=1} /<!-- super-memory:end -->/{skip=0; next} !skip' "$AGENTS" > "$AGENTS.tmp"
        mv "$AGENTS.tmp" "$AGENTS"
    fi
    printf '\n%s\n' "$SNIPPET" >> "$AGENTS"
fi

# 4. Kimi Code 集成（skill + AGENTS.md 协议；无需 config 改动）
if [[ $want_kimi -eq 1 ]]; then
    step "安装 Kimi Code skill 到 $KIMI_CODE_HOME/skills/super-memory/"
    mkdir -p "$KIMI_CODE_HOME/skills/super-memory"
    sed "s|@SUPERMEMORY_CLI@|$SM|g" "$REPO_DIR/kimi/SKILL.md" > "$KIMI_CODE_HOME/skills/super-memory/SKILL.md"

    step "写入 $KIMI_CODE_HOME/AGENTS.md 记忆协议块"
    SNIPPET="$(sed -e "s|@SUPERMEMORY_CLI@|$SM|g" -e "s|@KIMI_CODE_HOME@|$KIMI_CODE_HOME|g" "$REPO_DIR/kimi/AGENTS.snippet.md")"
    AGENTS="$KIMI_CODE_HOME/AGENTS.md"
    touch "$AGENTS"
    if grep -q '<!-- super-memory:start -->' "$AGENTS"; then
        awk '/<!-- super-memory:start -->/{skip=1} /<!-- super-memory:end -->/{skip=0; next} !skip' "$AGENTS" > "$AGENTS.tmp"
        mv "$AGENTS.tmp" "$AGENTS"
    fi
    printf '\n%s\n' "$SNIPPET" >> "$AGENTS"
fi

# 5. Claude Code 集成（skill + CLAUDE.md 协议；无需 settings 改动）
if [[ $want_claude -eq 1 ]]; then
    step "安装 Claude Code skill 到 $CLAUDE_CONFIG_DIR/skills/super-memory/"
    mkdir -p "$CLAUDE_CONFIG_DIR/skills/super-memory"
    sed "s|@SUPERMEMORY_CLI@|$SM|g" "$REPO_DIR/claude/SKILL.md" > "$CLAUDE_CONFIG_DIR/skills/super-memory/SKILL.md"

    step "写入 $CLAUDE_CONFIG_DIR/CLAUDE.md 记忆协议块"
    SNIPPET="$(sed -e "s|@SUPERMEMORY_CLI@|$SM|g" -e "s|@CLAUDE_CONFIG_DIR@|$CLAUDE_CONFIG_DIR|g" "$REPO_DIR/claude/CLAUDE.snippet.md")"
    AGENTS="$CLAUDE_CONFIG_DIR/CLAUDE.md"
    touch "$AGENTS"
    if grep -q '<!-- super-memory:start -->' "$AGENTS"; then
        awk '/<!-- super-memory:start -->/{skip=1} /<!-- super-memory:end -->/{skip=0; next} !skip' "$AGENTS" > "$AGENTS.tmp"
        mv "$AGENTS.tmp" "$AGENTS"
    fi
    printf '\n%s\n' "$SNIPPET" >> "$AGENTS"
fi

# 6. launchd 定时消化（仅 macOS）
if [[ "$WITH_LAUNCHD" -eq 1 ]]; then
    if [[ "$(uname)" != "Darwin" ]]; then
        step "非 macOS，跳过 launchd（经用户确认后可配置 cron：每 5 分钟检查，@reboot 补跑）"
    else
        step "注册 launchd 定时消化（每 5 分钟检查，登录/唤醒后补跑）"
        PLIST="$HOME/Library/LaunchAgents/com.supermemory.digest.plist"
        mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.super-memory"
        NEW_PLIST="$(mktemp "$HOME/Library/LaunchAgents/.supermemory.XXXXXX")"
        sed -e "s|@REPO_DIR@|$REPO_DIR|g" -e "s|@HOME@|$HOME|g" \
            -e "s|@KIMI_CODE_HOME@|$KIMI_CODE_HOME|g" \
            -e "s|@CLAUDE_CONFIG_DIR@|$CLAUDE_CONFIG_DIR|g" \
            "$REPO_DIR/scripts/com.supermemory.digest.plist" > "$NEW_PLIST"
        python3 - "$PLIST" "$NEW_PLIST" "$CODEX_HOME" <<'PY'
import plistlib
import sys
from pathlib import Path

previous, current = map(Path, sys.argv[1:3])
data = plistlib.loads(current.read_bytes())
env = data["EnvironmentVariables"]
env["CODEX_HOME"] = sys.argv[3]
if previous.is_file():
    old_env = plistlib.loads(previous.read_bytes()).get("EnvironmentVariables", {})
    for key in ("SM_DIGEST_WORKER", "OPENCODE_BIN", "OPENCODE_MODEL"):
        if key in old_env:
            env[key] = old_env[key]
current.write_bytes(plistlib.dumps(data))
PY
        mv "$NEW_PLIST" "$PLIST"
        chmod +x "$REPO_DIR/scripts/digest.sh" "$REPO_DIR/scripts/digest_codex.sh" "$REPO_DIR/scripts/digest_opencode.sh" "$REPO_DIR/scripts/digest_kimi.sh" "$REPO_DIR/scripts/digest_claude.sh"
        launchctl bootout "gui/$(id -u)/com.supermemory.digest" 2>/dev/null || true
        launchctl bootstrap "gui/$(id -u)" "$PLIST"
    fi
fi

step "安装完成"
"$SM" status || true
cat <<EOF

接下来：
  - 正常使用已安装的 harness（codex / opencode / Kimi Code / Claude Code）即可：新任务自动召回记忆，后台定时器在会话静默后自动消化
  - macOS 安装加载时会先做一次小批量补跑检查；Linux 可由 agent 在确认后配置周期 cron 和 @reboot
  - 手动触发一次消化（默认最多 50 个会话）: $REPO_DIR/scripts/digest.sh
  - 首次构建记忆且历史会话较多时，可调大单次上限: $REPO_DIR/scripts/digest.sh --max-sessions 500
  - 口令触发: 在 harness 里说「消化积压」「沉淀记忆」「记住: ...」
  - 卸载: $REPO_DIR/uninstall.sh
EOF

if [[ "$WITH_OBSIDIAN" -eq 1 ]]; then
    step "配置 Obsidian 记忆可视化"
    "$SM" obsidian setup || echo "警告: Obsidian 未配置完成，可稍后重试。Super-Memory 已安装。" >&2
    "$SM" obsidian status || echo "警告: 无法核对 Obsidian 配置。" >&2
elif [[ "$(uname)" == "Darwin" ]]; then
    printf '  - 可选：开启记忆可视化（缺少 Obsidian 时自动安装）: "%s" obsidian setup\n' "$SM"
fi
