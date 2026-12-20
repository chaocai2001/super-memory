"""Parse codex rollout jsonl logs into condensed session transcripts."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .session_filter import is_rsi_prompt, is_rsi_session, task_text

DEFAULT_SESSIONS_DIR = Path.home() / ".codex" / "sessions"

MAX_TOOL_CHARS = 500
MAX_MSG_CHARS = 2000
MAX_TRANSCRIPT_CHARS = 12000
DIGEST_PROMPT_PREFIXES = (
    "super-memory digest",
    "你是 super-memory 记忆系统的无人值守消化 worker",
)


def default_sessions_dir() -> Path:
    codex_home = os.environ.get("CODEX_HOME")
    return Path(codex_home).expanduser() / "sessions" if codex_home else DEFAULT_SESSIONS_DIR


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


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for c in content or []:
        if isinstance(c, dict) and c.get("type") in ("input_text", "output_text"):
            parts.append(c.get("text", ""))
    return "\n".join(p for p in parts if p)


def _user_text(content) -> str:
    text = task_text(_content_text(content))
    # Older rollouts can have a standalone AGENTS header with no INSTRUCTIONS tags.
    return "" if text.startswith("# AGENTS.md instructions") else text


def _history_end(metadata: dict) -> int:
    ordinal = metadata.get("subagent_history_start_ordinal")
    return ordinal if type(ordinal) is int and ordinal > 0 else 0


def _discovery_metadata(path: Path) -> tuple[str, str | None, bool]:
    rsi_session = is_rsi_session(path)
    session_id = path.stem
    if path.stem.startswith("rollout-"):
        session_id = "-".join(path.stem.rsplit("-", 5)[-5:])
    parent_id = None
    seen_meta = False
    history_end = 0
    inherited_prompt = False
    try:
        with path.open("rb") as fh:
            for ordinal, raw in enumerate(fh):
                if not raw.endswith(b"\n"):
                    break
                try:
                    record = json.loads(raw)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if not isinstance(record, dict):
                    continue
                payload = record.get("payload") or {}
                if not isinstance(payload, dict):
                    continue
                if record.get("type") == "session_meta" and not seen_meta:
                    session_id = payload.get("id") or payload.get("session_id") or session_id
                    parent_id = payload.get("parent_thread_id") or payload.get("forked_from_id")
                    source = payload.get("source")
                    if not parent_id and isinstance(source, dict):
                        subagent = source.get("subagent")
                        if isinstance(subagent, dict):
                            spawn = subagent.get("thread_spawn")
                            parent_id = subagent.get("parent_thread_id")
                            if not parent_id and isinstance(spawn, dict):
                                parent_id = spawn.get("parent_thread_id")
                    if not parent_id and payload.get("session_id") != session_id:
                        parent_id = payload.get("session_id")
                    history_end = _history_end(payload)
                    seen_meta = True
                if record.get("type") != "response_item" or payload.get("type") != "message":
                    continue
                if payload.get("role") != "user":
                    continue
                text = _user_text(payload.get("content"))
                if not text:
                    continue
                if ordinal < history_end and inherited_prompt:
                    continue
                if rsi_session or is_rsi_prompt(text) or text.startswith(DIGEST_PROMPT_PREFIXES):
                    return session_id, parent_id, True
                if ordinal >= history_end:
                    return session_id, parent_id, False
                inherited_prompt = True
    except OSError:
        pass
    return session_id, parent_id, rsi_session


def find_log_files(sessions_dir: Path) -> list[Path]:
    if not sessions_dir.is_dir():
        return []
    files = [(path, *_discovery_metadata(path)) for path in sorted(sessions_dir.rglob("*.jsonl"))]
    children: dict[str, list[str]] = {}
    roots = []
    for _, session_id, parent_id, digest in files:
        if digest:
            roots.append(session_id)
        if parent_id:
            children.setdefault(parent_id, []).append(session_id)
    excluded = set()
    while roots:
        session_id = roots.pop()
        if session_id in excluded:
            continue
        excluded.add(session_id)
        roots.extend(children.get(session_id, []))
    return [path for path, session_id, _, _ in files if session_id not in excluded]


def parse_file(path: Path, offset: int = 0) -> tuple[Transcript | None, int]:
    """Parse complete new records, reloading metadata for incremental reads.

    Returns (transcript, end_offset). transcript is None when the file
    yielded no parseable new records. An incomplete trailing line is retained
    for the next read rather than included in end_offset.
    """
    size = path.stat().st_size
    if offset > size:
        offset = 0
    if offset >= size:
        return None, offset

    session_id = path.stem
    if path.stem.startswith("rollout-"):
        session_id = "-".join(path.stem.rsplit("-", 5)[-5:])
    cwd = ""
    started_at = ""
    seen_session_meta = False
    turns: list[Turn] = []

    with open(path, "rb") as fh:
        header = fh.readline() if offset else b""
        fh.seek(offset)
        chunk = fh.read()
    if not chunk.endswith(b"\n"):
        last_newline = chunk.rfind(b"\n")
        if last_newline < 0:
            return None, offset
        chunk = chunk[:last_newline + 1]
    end_offset = offset + len(chunk)

    raw_lines = chunk.split(b"\n")
    history_end = 0
    if header:
        try:
            metadata = json.loads(header)
        except (json.JSONDecodeError, UnicodeDecodeError):
            metadata = {}
        if isinstance(metadata, dict) and metadata.get("type") == "session_meta":
            # Restore session identity without replaying any earlier messages.
            raw_lines.insert(0, header)

    for ordinal, raw in enumerate(raw_lines):
        if ordinal and ordinal < history_end:
            continue
        raw = raw.decode("utf-8", errors="replace").strip()
        if not raw:
            continue
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError:
            continue

        rtype = rec.get("type")
        payload = rec.get("payload") or {}
        ptype = payload.get("type") if isinstance(payload, dict) else None
        ts = rec.get("timestamp", "")[:19]

        if rtype == "session_meta" and isinstance(payload, dict):
            # Forked logs may contain copied parent metadata after their own header.
            if not seen_session_meta:
                session_id = payload.get("id") or payload.get("session_id") or session_id
                cwd = payload.get("cwd") or cwd
                started_at = (payload.get("timestamp") or ts)[:19]
                seen_session_meta = True
                history_end = _history_end(payload)
                if history_end and offset:
                    # The saved cursor can fall inside the copied prefix. A
                    # synthetic header was inserted before this incremental read.
                    with path.open("rb") as source:
                        skipped = 0
                        while skipped < history_end and source.tell() < offset and source.readline():
                            skipped += 1
                    history_end = 1 + history_end - skipped
            continue

        if rtype != "response_item" or not isinstance(payload, dict):
            continue

        if ptype == "message":
            role = payload.get("role", "")
            if role not in ("user", "assistant"):
                continue
            content = payload.get("content")
            text = _user_text(content) if role == "user" else _content_text(content)
            if not text:
                continue
            turns.append(Turn(role=role, text=_clip(text, MAX_MSG_CHARS), ts=ts))
        elif ptype in ("custom_tool_call", "function_call"):
            name = payload.get("name", "?")
            args = payload.get("input") or payload.get("arguments") or ""
            if not isinstance(args, str):
                args = json.dumps(args, ensure_ascii=False)
            turns.append(Turn(role="tool", text=f"{name}: {_clip(args, MAX_TOOL_CHARS)}", ts=ts))
        elif ptype in ("custom_tool_call_output", "function_call_output"):
            out = _content_text(payload.get("output")) or str(payload.get("output") or "")
            turns.append(Turn(role="tool_output", text=_clip(out, MAX_TOOL_CHARS), ts=ts))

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
