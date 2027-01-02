# 在原位置替换 super-memory 协议，省略第二个参数时仅移除该块。
# 保留相邻指令的顺序，避免重装时累积空行。
update_protocol() {
    local agents="$1" snippet="${2:-}" tmp
    if [[ ! -f "$agents" ]] || ! grep -Eq '^[[:space:]]*<!-- super-memory:start -->[[:space:]]*$' "$agents"; then
        if [[ -n "$snippet" ]]; then
            printf '\n%s\n' "$snippet" >> "$agents"
        fi
        return 0
    fi
    tmp="$(mktemp "$agents.XXXXXX")"
    cp -p "$agents" "$tmp"
    if ! SNIPPET="$snippet" awk '
        /^[[:space:]]*<!-- super-memory:start -->[[:space:]]*$/ {
            if (skip) exit 1
            if (!inserted && ENVIRON["SNIPPET"] != "") print ENVIRON["SNIPPET"]
            inserted = skip = 1
            next
        }
        skip && /^[[:space:]]*<!-- super-memory:end -->[[:space:]]*$/ { skip = 0; next }
        !skip
        END { if (skip) exit 1 }
    ' "$agents" > "$tmp"; then
        rm -f "$tmp"
        echo "无法更新协议块，请检查 $agents 的标记是否完整" >&2
        return 1
    fi
    mv "$tmp" "$agents"
}
