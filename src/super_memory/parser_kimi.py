"""Parse Kimi Code wire.jsonl logs into condensed session transcripts."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .session_filter import is_rsi_session

MAX_TOOL_CHARS = 500
MAX_MSG_CHARS = 2000
MAX_TRANSCRIPT_CHARS = 12000

DIGEST_PROMPT_PREFIX = "super-memory digest"
DIGEST_PROMPT_PREFIXES = (DIGEST_PROMPT_PREFIX, "你是 super-memory 记忆系统的无人值守消化 worker")


def default_kimi_home() -> Path:
    return Path(os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code")


def default_sessions_dir() -> Path:
    return default_kimi_home() / "sessions"


@dataclass
class Turn:
    role: str  # user | assistant | tool | tool_output
    text: str
    ts: str = ""


@dataclass
class Transcript:
    session_id: str
    cwd: str
    started_at: str
    source_file: str
    turns: list[Turn] = field(default_factory=list)
    read_offset: int = 0
    source_sha256: str = ""

    def has_content(self) -> bool:
        return any(t.role in ("user", "assistant") for t in self.turns)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit] + f"…[+{len(text) - limit} chars]"


def _iso(value: int | float | str | None) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat(timespec="seconds")
    return datetime.fromtimestamp(value / 1000).isoformat(timespec="seconds")


def _load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _session_dir(wire_path: Path) -> Path:
    return wire_path.parent.parent.parent


def _first_user_prompt(wire_path: Path) -> str:
    try:
        with open(wire_path, "rb") as fh:
            for raw in fh:
                if not raw.endswith(b"\n"):
                    break
                try:
                    rec = json.loads(raw.decode("utf-8", errors="ignore"))
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue
                event_type = rec.get("type")
                if event_type == "agent.message.appended":
                    envelope = rec.get("message") or {}
                    message = envelope.get("message") or {}
                    origin = (envelope.get("meta") or {}).get("origin") or {}
                elif event_type == "context.append_message":
                    message = rec.get("message") or {}
                    origin = message.get("origin") or {}
                else:
                    continue
                if message.get("role") != "user" or origin.get("kind", "user") != "user":
                    continue
                text = _content_text(message.get("content"))
                if text.strip():
                    return text
    except OSError:
        return ""
    return ""


def _is_digest_session(wire_path: Path) -> bool:
    if is_rsi_session(wire_path):
        return True
    state = _load_json(_session_dir(wire_path) / "state.json")
    if any(
        str(state.get(key) or "").startswith(DIGEST_PROMPT_PREFIX)
        for key in ("title", "lastPrompt")
    ):
        return True
    return _first_user_prompt(wire_path).lstrip().startswith(DIGEST_PROMPT_PREFIXES)


def find_log_files(kimi_home: Path) -> list[Path]:
    sessions_dir = kimi_home / "sessions"
    if not sessions_dir.is_dir():
        return []
    return [
        path
        for path in sorted(sessions_dir.glob("*/*/agents/main/wire.jsonl"))
        if not _is_digest_session(path)
    ]


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for item in content or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(item.get("text", ""))
    return "\n".join(part for part in parts if part)


def _append_message(turns: list[Turn], message: dict, origin: dict, ts: str) -> None:
    role = message.get("role", "")
    if role not in ("user", "assistant", "tool"):
        return
    if role == "user" and origin.get("kind", "user") != "user":
        return

    text = _content_text(message.get("content"))
    if text.strip():
        turns.append(Turn(
            role="tool_output" if role == "tool" else role,
            text=_clip(text, MAX_TOOL_CHARS if role == "tool" else MAX_MSG_CHARS),
            ts=ts,
        ))
    if role != "assistant":
        return

    for call in message.get("toolCalls") or []:
        if not isinstance(call, dict):
            continue
        name = call.get("name", "?")
        args = call.get("arguments") or ""
        if not isinstance(args, str):
            args = json.dumps(args, ensure_ascii=False)
        turns.append(Turn(role="tool", text=f"{name}: {_clip(args, MAX_TOOL_CHARS)}", ts=ts))


def _append_loop_event(turns: list[Turn], event: dict, ts: str) -> None:
    event_type = event.get("type")
    if event_type == "content.part":
        part = event.get("part") or {}
        text = part.get("text", "") if part.get("type") == "text" else ""
        if text.strip():
            turns.append(Turn(role="assistant", text=_clip(text, MAX_MSG_CHARS), ts=ts))
    elif event_type == "tool.call":
        name = event.get("name", "?")
        args = event.get("argsRaw")
        if args is None:
            args = event.get("args") or ""
        if not isinstance(args, str):
            args = json.dumps(args, ensure_ascii=False)
        turns.append(Turn(role="tool", text=f"{name}: {_clip(args, MAX_TOOL_CHARS)}", ts=ts))
    elif event_type == "tool.result":
        result = event.get("result") or {}
        output = _content_text(result.get("output"))
        if output.strip():
            turns.append(Turn(role="tool_output", text=_clip(output, MAX_TOOL_CHARS), ts=ts))


def parse_file(path: Path, offset: int = 0) -> tuple[Transcript | None, int]:
    """Parse complete new JSONL records, retaining an incomplete trailing line."""
    size = path.stat().st_size
    if offset > size:
        offset = 0
    if offset >= size:
        return None, offset

    with open(path, "rb") as fh:
        fh.seek(offset)
        chunk = fh.read()
    if not chunk.endswith(b"\n"):
        last_newline = chunk.rfind(b"\n")
        if last_newline < 0:
            return None, offset
        chunk = chunk[:last_newline + 1]
    end_offset = offset + len(chunk)

    session_dir = _session_dir(path)
    state = _load_json(session_dir / "state.json")
    session_id = state.get("id") or session_dir.name
    cwd = state.get("cwd") or state.get("workDir") or ""
    started_at = _iso(state.get("createdAt"))
    turns: list[Turn] = []

    for raw in chunk.split(b"\n"):
        try:
            rec = json.loads(raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            continue
        ts = _iso(rec.get("time"))
        event_type = rec.get("type")
        if event_type == "agent.message.appended":
            envelope = rec.get("message") or {}
            meta = envelope.get("meta") or {}
            _append_message(
                turns,
                envelope.get("message") or {},
                meta.get("origin") or {},
                ts,
            )
        elif event_type == "context.append_message":
            message = rec.get("message") or {}
            _append_message(turns, message, message.get("origin") or {}, ts)
        elif event_type == "context.append_loop_event":
            event = rec.get("event") or {}
            _append_loop_event(turns, event, _iso(rec.get("time") or event.get("startedAt")))

    if not turns and not cwd:
        return None, end_offset
    return (
        Transcript(
            session_id=session_id,
            cwd=cwd,
            started_at=started_at,
            source_file=str(path),
            turns=turns,
            read_offset=offset,
            source_sha256=hashlib.sha256(chunk).hexdigest(),
        ),
        end_offset,
    )


def render_transcript(t: Transcript) -> str:
    """Render a condensed, token-bounded transcript for the distill prompt."""
    lines = [
        f"# Session {t.session_id}",
        f"# cwd: {t.cwd}",
        f"# started: {t.started_at}",
        "",
    ]
    role_label = {"user": "USER", "assistant": "ASSISTANT", "tool": "TOOL CALL", "tool_output": "TOOL OUT"}
    for turn in t.turns:
        label = role_label.get(turn.role, turn.role.upper())
        prefix = f"[{turn.ts}] " if turn.ts else ""
        lines.append(f"{prefix}{label}: {turn.text}")
        lines.append("")

    body = "\n".join(lines)
    if len(body) > MAX_TRANSCRIPT_CHARS:
        half = MAX_TRANSCRIPT_CHARS // 2
        body = (
            body[:half]
            + f"\n\n…[middle {len(body) - MAX_TRANSCRIPT_CHARS} chars omitted]…\n\n"
            + body[-half:]
        )
    return body
