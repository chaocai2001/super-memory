"""Parse opencode session storage into condensed transcripts.

Self-contained opencode harness adapter: intentionally shares no code with
parser_codex.py so the two harnesses can evolve independently.

Storage layout (three generations; the sqlite store is preferred when present):

  SQLite: ~/.local/share/opencode/opencode.db
    Legacy tables: session, message, part
    Current tables: session_v2, session_message, session_part
    Messages retain inline text/content JSON; external parts may overlap that content.
    Current messages store role in the type column.

  Legacy JSON: ~/.local/share/opencode/storage/ (or $XDG_DATA_HOME/opencode/storage/)
    session/<projectID>/<sessionID>.json   metadata: directory, title, time.{created,updated}
    message/<sessionID>/<messageID>.json   role, time.created
    part/<messageID>/<partID>.json         type: text | tool | reasoning | step-* | patch | file
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

MAX_TOOL_CHARS = 500
MAX_MSG_CHARS = 2000
MAX_TRANSCRIPT_CHARS = 12000

DIGEST_TITLE_PREFIX = "super-memory digest"


def default_storage_dir() -> Path:
    data_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(data_home) / "opencode" / "storage"


def default_db_path() -> Path:
    data_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(data_home) / "opencode" / "opencode.db"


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

    def has_content(self) -> bool:
        return any(t.role in ("user", "assistant") for t in self.turns)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit] + f"…[+{len(text) - limit} chars]"


def _iso(ms: int | float | None) -> str:
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000).isoformat(timespec="seconds")


def _load_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def find_sessions(storage_dir: Path) -> list[Path]:
    """Session JSON paths sorted by creation time, excluding digest workers and descendants."""
    sessions_dir = storage_dir / "session"
    if not sessions_dir.is_dir():
        return []
    metas = []
    sessions = {}
    for path in sessions_dir.glob("*/*.json"):
        data = _load_json(path)
        if data is None:
            continue
        session_id = data.get("id") or path.stem
        sessions[session_id] = (data.get("title") or "", data.get("parentID"))
        metas.append((data.get("time", {}).get("created", 0), path, session_id))
    excluded = _digest_session_ids(sessions)
    return [p for _, p, session_id in sorted(metas) if session_id not in excluded]


def _digest_session_ids(sessions: dict[str, tuple[str, str | None]]) -> set[str]:
    children: dict[str, list[str]] = {}
    roots = []
    for session_id, (title, parent_id) in sessions.items():
        if title.startswith(DIGEST_TITLE_PREFIX):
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
    return excluded


def _tool_output(state: dict) -> str:
    if state.get("output"):
        return str(state["output"])
    content = state.get("content")
    return "\n".join(
        item.get("text") or "" for item in (content if isinstance(content, list) else [])
        if isinstance(item, dict) and item.get("type") == "text"
    )


def _append_part_turns(turns: list[Turn], role: str, ts: str, part: dict) -> None:
    ptype = part.get("type")
    if ptype == "text":
        text = part.get("text") or ""
        if text.strip():
            turns.append(Turn(role=role, text=_clip(text, MAX_MSG_CHARS), ts=ts))
    elif ptype == "tool":
        state = part.get("state") or {}
        name = part.get("tool") or part.get("name") or "?"
        args = json.dumps(state.get("input") or {}, ensure_ascii=False)
        turns.append(Turn(role="tool", text=f"{name}: {_clip(args, MAX_TOOL_CHARS)}", ts=ts))
        turns.append(Turn(role="tool_output", text=_clip(_tool_output(state), MAX_TOOL_CHARS), ts=ts))


def _inline_parts(msg: dict) -> list[dict]:
    parts = []
    if isinstance(msg.get("text"), str) and msg["text"].strip():
        parts.append({"type": "text", "text": msg["text"]})
    content = msg.get("content")
    if isinstance(content, str):
        parts.append({"type": "text", "text": content})
    elif isinstance(content, list):
        parts.extend(part for part in content if isinstance(part, dict))
    return parts


def _part_key(part: dict) -> tuple:
    if part.get("type") == "text":
        return "text", (part.get("text") or "").strip()
    if part.get("type") == "tool":
        call_id = part.get("callID") or part.get("call_id") or part.get("id")
        if call_id:
            return "tool", call_id
        return "tool", part.get("tool") or part.get("name"), json.dumps(
            (part.get("state") or {}).get("input") or {}, sort_keys=True
        )
    return part.get("type"), json.dumps(part, sort_keys=True)


def _merge_parts(inline: list[dict], external: list[dict]) -> list[dict]:
    """Keep inline order, preferring external copies with their completed outputs."""
    copies: dict[tuple, list[int]] = {}
    for index, part in enumerate(external):
        copies.setdefault(_part_key(part), []).append(index)
    used = set()
    merged = []
    for part in inline:
        matches = copies.get(_part_key(part), [])
        if matches:
            index = matches.pop(0)
            used.add(index)
            copy = external[index]
            if part.get("type") == "tool":
                external_state = copy.get("state") or {}
                inline_state = part.get("state") or {}
                if not _tool_output(external_state) and _tool_output(inline_state):
                    # Legacy error/cleared parts may omit an inline result still present.
                    copy = {**copy, "state": {**external_state, "output": _tool_output(inline_state)}}
            part = copy
        merged.append(part)
    merged.extend(part for index, part in enumerate(external) if index not in used)
    return merged


def _json_activity(path: Path, data: dict) -> int:
    timestamps = data.get("time") or {}
    return max(
        int(timestamps.get("created") or 0), int(timestamps.get("updated") or 0),
        path.stat().st_mtime_ns // 1_000_000,
    )


def parse_session(session_path: Path, cursor_ms: int = 0) -> tuple[Transcript | None, int]:
    """Parse one opencode session into a transcript.

    Returns (transcript, end_cursor). transcript is None when the session has
    not been updated past cursor_ms. The cursor is the latest session/message/part
    activity in milliseconds (including JSON file mtimes); the whole session is re-rendered on each change (wiki
    append dedupe makes re-distillation idempotent).
    """
    meta = _load_json(session_path)
    if meta is None:
        return None, cursor_ms
    updated = _json_activity(session_path, meta)

    storage_dir = session_path.parent.parent.parent
    session_id = meta.get("id") or session_path.stem
    cwd = meta.get("directory") or ""
    started_at = _iso(meta.get("time", {}).get("created"))

    messages = []
    messages_dir = storage_dir / "message" / session_id
    if messages_dir.is_dir():
        for path in messages_dir.glob("*.json"):
            data = _load_json(path)
            if data is not None:
                updated = max(updated, _json_activity(path, data))
                parts = []
                parts_dir = storage_dir / "part" / (data.get("id") or path.stem)
                for part_path in sorted(parts_dir.glob("*.json")):  # IDs are time-ordered.
                    part = _load_json(part_path)
                    if part is not None:
                        updated = max(updated, _json_activity(part_path, part))
                        parts.append(part)
                messages.append((data, parts))
        messages.sort(key=lambda item: item[0].get("time", {}).get("created", 0))

    if updated <= cursor_ms:
        return None, cursor_ms

    turns: list[Turn] = []
    for msg, parts in messages:
        role = msg.get("role", "")
        if role not in ("user", "assistant"):
            continue
        ts = _iso(msg.get("time", {}).get("created"))
        for part in _merge_parts(_inline_parts(msg), parts):
            _append_part_turns(turns, role, ts, part)

    if not turns and not cwd:
        return None, updated
    return (
        Transcript(
            session_id=session_id,
            cwd=cwd,
            started_at=started_at,
            source_file=str(session_path),
            turns=turns,
        ),
        updated,
    )


DB_KEY_PREFIX = "sqlite://"


def db_key(db_path: Path, session_id: str) -> str:
    return f"{DB_KEY_PREFIX}{db_path}#{session_id}"


def split_db_key(key: str) -> tuple[Path, str]:
    db_str, _, session_id = key[len(DB_KEY_PREFIX):].rpartition("#")
    return Path(db_str), session_id


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.execute("BEGIN")  # All schema, cursor, and transcript reads share one snapshot.
    return conn


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone() is not None


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _db_activity(conn: sqlite3.Connection, session_id: str) -> int:
    updated = 0
    for table in ("session", "session_v2", "message", "session_message", "part", "session_part"):
        columns = _table_columns(conn, table)
        if not columns:
            continue
        key = "id" if table in ("session", "session_v2") else "session_id"
        for timestamp in ("time_created", "time_updated"):
            if timestamp in columns:
                row = conn.execute(
                    f"SELECT MAX({timestamp}) FROM {table} WHERE {key} = ?", (session_id,)
                ).fetchone()
                updated = max(updated, int(row[0] or 0))
    return updated


def find_db_sessions(db_path: Path) -> list[str]:
    """Unit keys for SQLite sessions, excluding digest workers and descendants."""
    if not db_path.is_file():
        return []
    conn = _connect(db_path)
    try:
        sessions = {}
        for table in ("session", "session_v2"):
            if not _table_exists(conn, table):
                continue
            parent = "parent_id" if "parent_id" in _table_columns(conn, table) else "NULL"
            rows = conn.execute(f"SELECT id, title, time_created, {parent} FROM {table}").fetchall()
            for session_id, title, created, parent_id in rows:
                sessions[session_id] = (title or "", created, parent_id)
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    excluded = _digest_session_ids({sid: (row[0], row[2]) for sid, row in sessions.items()})
    return [
        db_key(db_path, session_id)
        for session_id, _ in sorted(sessions.items(), key=lambda item: item[1][1])
        if session_id not in excluded
    ]


def parse_db_session(db_path: Path, session_id: str, cursor_ms: int = 0) -> tuple[Transcript | None, int]:
    """Parse one session from the sqlite store; same cursor semantics as parse_session."""
    conn = _connect(db_path)
    try:
        row = None
        for table in ("session_v2", "session"):
            if not _table_exists(conn, table):
                continue
            row = conn.execute(
                f"SELECT directory, time_created FROM {table} WHERE id = ?",
                (session_id,),
            ).fetchone()
            if row is not None:
                break
        if row is None:
            return None, cursor_ms
        cwd, created = row
        updated = _db_activity(conn, session_id)
        if updated <= cursor_ms:
            return None, cursor_ms

        messages = {}
        if _table_exists(conn, "message"):
            rows = conn.execute(
                "SELECT id, time_created, data FROM message WHERE session_id = ?",
                (session_id,),
            ).fetchall()
            for message_id, m_created, data in rows:
                messages[message_id] = (m_created, 0, "", data)
        if _table_exists(conn, "session_message"):
            rows = conn.execute(
                "SELECT id, time_created, seq, type, data FROM session_message WHERE session_id = ?",
                (session_id,),
            ).fetchall()
            for message_id, m_created, seq, message_type, data in rows:
                messages[message_id] = (m_created, seq, message_type, data)

        turns: list[Turn] = []
        has_old_parts = _table_exists(conn, "part")
        has_v2_parts = _table_exists(conn, "session_part")
        for message_id, (m_created, _, message_type, data) in sorted(
            messages.items(), key=lambda item: (item[1][0], item[1][1], item[0])
        ):
            try:
                msg = json.loads(data)
            except json.JSONDecodeError:
                continue
            role = message_type or msg.get("role", "")
            if role not in ("user", "assistant"):
                continue
            ts = _iso(msg.get("time", {}).get("created") or m_created)
            parts = []
            if has_v2_parts:
                parts = conn.execute(
                    "SELECT data FROM session_part WHERE message_id = ? ORDER BY ordinal",
                    (message_id,),
                ).fetchall()
            if not parts and has_old_parts:
                parts = conn.execute(
                    "SELECT data FROM part WHERE message_id = ? ORDER BY time_created",
                    (message_id,),
                ).fetchall()
            external = []
            for (part_data,) in parts:
                try:
                    part = json.loads(part_data)
                except json.JSONDecodeError:
                    continue
                external.append(part)
            for part in _merge_parts(_inline_parts(msg), external):
                _append_part_turns(turns, role, ts, part)
    except sqlite3.Error:
        return None, cursor_ms
    finally:
        conn.close()

    if not turns and not cwd:
        return None, updated
    return (
        Transcript(
            session_id=session_id,
            cwd=cwd or "",
            started_at=_iso(created),
            source_file=db_key(db_path, session_id),
            turns=turns,
        ),
        updated,
    )


def parse_unit(key: str, cursor_ms: int = 0) -> tuple[Transcript | None, int]:
    """Parse a unit key: a sqlite:// key for the db store, otherwise a legacy JSON path."""
    if key.startswith(DB_KEY_PREFIX):
        db_path, session_id = split_db_key(key)
        return parse_db_session(db_path, session_id, cursor_ms)
    return parse_session(Path(key), cursor_ms)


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
