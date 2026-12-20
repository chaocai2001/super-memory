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

import hashlib
import json
from collections import Counter
import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .rsi_invocations import tool_runs_auto
from .session_filter import is_rsi_prompt, task_text

MAX_TOOL_CHARS = 500
MAX_MSG_CHARS = 2000
MAX_TRANSCRIPT_CHARS = 12000

DIGEST_TITLE_PREFIX = "super-memory digest"
DIGEST_PROMPT_PREFIXES = (
    DIGEST_TITLE_PREFIX,
    "你是 super-memory 记忆系统的无人值守消化 worker",
)


def _task_prompt_text(text: str) -> str:
    while True:
        text = task_text(text)
        if not text.startswith('"'):
            return text
        try:
            decoded, end = json.JSONDecoder().raw_decode(text)
        except json.JSONDecodeError:
            # OpenCode run can surround a multi-line argument with literal
            # quotes without escaping newlines or the JSON inside the prompt.
            inner = text[1:-1].strip()
            if text.endswith('"') and "\n" in text and (is_rsi_prompt(inner) or inner.startswith(DIGEST_PROMPT_PREFIXES)):
                return inner
            return text
        if not isinstance(decoded, str):
            return text
        trailing = text[end:].strip()
        if trailing and task_text(decoded):
            return text
        text = decoded + ("\n" + trailing if trailing else "")


def _is_digest_prompt(text: str) -> bool:
    text = _task_prompt_text(text)
    return is_rsi_prompt(text) or text.startswith(DIGEST_PROMPT_PREFIXES)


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
    fingerprints: list[str] = field(default_factory=list)
    activity_ms: int = 0

    def has_content(self) -> bool:
        return any(t.role in ("user", "assistant", "tool_output") and t.text.strip() for t in self.turns)

    def snapshot_id(self) -> str:
        return hashlib.sha256("".join(self.fingerprints).encode()).hexdigest()


class _Delta:
    """Track rendered turns by native message ID, retaining duplicate occurrences."""

    def __init__(self, previous: list[str] | None):
        self.previous = previous
        self.remaining = Counter(previous or ())
        self.turns: list[Turn] = []
        self.fingerprints: list[str] = []

    def add(self, mid: str, role: str, ts: str, parts: list[dict], changed: bool) -> None:
        for part in parts:
            turns = []
            _append_part_turns(turns, role, ts, part)
            for turn in turns:
                identity = json.dumps([mid, turn.role, turn.text], ensure_ascii=False)
                key = hashlib.sha256(identity.encode()).hexdigest()
                self.fingerprints.append(key)
                if self.remaining[key]:
                    self.remaining[key] -= 1
                elif self.previous is not None or changed:
                    self.turns.append(turn)

    def finish(self, sid: str, cwd: str, started: str, key: str, updated: int, cursor: int):
        if not self.turns and updated <= cursor and (self.previous or []) == self.fingerprints:
            return None, cursor
        # A logical step distinguishes edits with identical native timestamps.
        # Idle checks always use the actual activity time.
        end = max(updated, cursor + 1)
        return Transcript(sid, cwd, started, key, self.turns, self.fingerprints, updated), end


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
    digest_ids = set()
    for path in sessions_dir.glob("*/*.json"):
        data = _load_json(path)
        if data is None:
            continue
        session_id = data.get("id") or path.stem
        sessions[session_id] = (data.get("title") or "", data.get("parentID"))
        metas.append((data.get("time", {}).get("created", 0), path, session_id))
        if not (data.get("title") or "").startswith(DIGEST_TITLE_PREFIX):
            if (_is_digest_prompt(_first_json_user_prompt(storage_dir, session_id))
                    or _json_runs_auto(storage_dir, session_id)):
                digest_ids.add(session_id)
    excluded = _digest_session_ids(sessions, digest_ids)
    return [p for _, p, session_id in sorted(metas) if session_id not in excluded]


def _digest_session_ids(sessions: dict[str, tuple[str, str | None]],
                        digest_ids: set[str] | None = None) -> set[str]:
    children: dict[str, list[str]] = {}
    roots = []
    for session_id, (title, parent_id) in sessions.items():
        if title.startswith(DIGEST_TITLE_PREFIX) or (digest_ids is not None and session_id in digest_ids):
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


def _parts_run_auto(parts: list[dict]) -> bool:
    return any(
        part.get("type") == "tool" and tool_runs_auto(
            part.get("tool") or part.get("name") or "",
            (part.get("state") or {}).get("input") or {},
        )
        for part in parts
    )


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


def _prompt_text(msg: dict, external: list[dict]) -> str:
    if msg.get("synthetic") or msg.get("isMeta"):
        return ""
    return _task_prompt_text("\n".join(
        part.get("text") or ""
        for part in _merge_parts(_inline_parts(msg), external)
        if part.get("type") == "text" and not part.get("synthetic") and not part.get("ignored")
    ))


def _first_json_user_prompt(storage_dir: Path, session_id: str) -> str:
    messages = []
    for path in (storage_dir / "message" / session_id).glob("*.json"):
        msg = _load_json(path)
        if isinstance(msg, dict) and msg.get("role") == "user":
            messages.append((msg.get("time", {}).get("created", 0), path.name, msg))
    for _, name, msg in sorted(messages):
        parts = []
        for path in sorted((storage_dir / "part" / (msg.get("id") or Path(name).stem)).glob("*.json")):
            part = _load_json(path)
            if isinstance(part, dict):
                parts.append(part)
        text = _prompt_text(msg, parts)
        if text:
            return text
    return ""


def _json_runs_auto(storage_dir: Path, session_id: str) -> bool:
    for path in (storage_dir / "message" / session_id).glob("*.json"):
        msg = _load_json(path)
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        parts = []
        for part_path in sorted((storage_dir / "part" / (msg.get("id") or path.stem)).glob("*.json")):
            part = _load_json(part_path)
            if isinstance(part, dict):
                parts.append(part)
        if _parts_run_auto(_inline_parts(msg) + parts):
            return True
    return False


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


def parse_session(session_path: Path, cursor_ms: int = 0, previous: list[str] | None = None,
                  *, bootstrap: bool = False) -> tuple[Transcript | None, int]:
    """Use content fingerprints when available, native activity for legacy cursors."""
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
                activity = _json_activity(path, data)
                parts = []
                parts_dir = storage_dir / "part" / (data.get("id") or path.stem)
                for part_path in sorted(parts_dir.glob("*.json")):  # IDs are time-ordered.
                    part = _load_json(part_path)
                    if part is not None:
                        activity = max(activity, _json_activity(part_path, part))
                        parts.append(part)
                updated = max(updated, activity)
                messages.append((data, parts, data.get("id") or path.stem, activity))
        messages.sort(key=lambda item: (item[0].get("time", {}).get("created", 0), item[2]))

    if updated <= cursor_ms and previous is None and not bootstrap:
        return None, cursor_ms

    delta = _Delta(previous)
    for msg, parts, mid, activity in messages:
        role = msg.get("role", "")
        if role not in ("user", "assistant"):
            continue
        ts = _iso(msg.get("time", {}).get("created"))
        delta.add(mid, role, ts, _merge_parts(_inline_parts(msg), parts), not cursor_ms or activity > cursor_ms)
    return delta.finish(session_id, cwd, started_at, str(session_path), updated, cursor_ms)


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


def _activity_times(conn: sqlite3.Connection, session_id: str | None = None) -> dict[str, int]:
    """Latest activity in milliseconds, optionally restricted to a single session."""
    updated = {}
    for table in ("session", "session_v2", "message", "session_message", "part", "session_part"):
        columns = _table_columns(conn, table)
        fields = [f"MAX({col})" for col in ("time_created", "time_updated") if col in columns]
        if not fields:
            continue
        key = "id" if table in ("session", "session_v2") else "session_id"
        query = f"SELECT {key}, {', '.join(fields)} FROM {table}"
        params = ()
        if session_id is not None:
            query += f" WHERE {key} = ?"
            params = (session_id,)
        for sid, *times in conn.execute(query + f" GROUP BY {key}", params):
            updated[sid] = max(updated.get(sid, 0), *(int(t or 0) for t in times))
    return updated


def _db_activity(conn: sqlite3.Connection, session_id: str) -> int:
    return _activity_times(conn, session_id).get(session_id, 0)


def db_activity_times(db_path: Path) -> dict[str, int]:
    """Read all session times from one SQLite snapshot for status."""
    try:
        with closing(_connect(db_path)) as conn:
            return _activity_times(conn)
    except (sqlite3.Error, ValueError, OSError):
        return {}


def _db_messages(conn: sqlite3.Connection, session_id: str) -> dict[str, tuple]:
    messages = {}
    if _table_exists(conn, "message"):
        for message_id, created, data in conn.execute(
            "SELECT id, time_created, data FROM message WHERE session_id = ?", (session_id,),
        ):
            messages[message_id] = (created, 0, "", data, None)
    if _table_exists(conn, "session_message"):
        for message_id, created, seq, role, data in conn.execute(
            "SELECT id, time_created, seq, type, data FROM session_message WHERE session_id = ?", (session_id,),
        ):
            legacy = messages.get(message_id)
            messages[message_id] = (created, seq, role, data, legacy[3] if legacy else None)
    return messages


def _message_data(raw) -> dict:
    try:
        msg = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return msg if isinstance(msg, dict) else {}


def _has_text(parts: list[dict]) -> bool:
    return any(p.get("type") == "text" and (p.get("text") or "").strip() for p in parts)


def _db_parts(conn: sqlite3.Connection, message_id: str, *, include_legacy: bool = False,
              inline_text: bool = False) -> list[dict]:
    parts = []
    if _table_exists(conn, "session_part"):
        rows = conn.execute(
            "SELECT data FROM session_part WHERE message_id = ? ORDER BY ordinal", (message_id,),
        )
        parts = [part for (raw,) in rows if (part := _message_data(raw))]
    if not include_legacy and parts and (inline_text or _has_text(parts)):
        return parts
    if _table_exists(conn, "part"):
        rows = conn.execute(
            "SELECT data FROM part WHERE message_id = ? ORDER BY time_created", (message_id,),
        )
        legacy = [part for (raw,) in rows if (part := _message_data(raw))]
        if not parts or include_legacy:
            return parts + legacy
        # Partial migrations can leave the only text next to newer files or tools.
        parts.extend(p for p in legacy if p.get("type") == "text")
    return parts


def _db_runs_auto(conn: sqlite3.Connection, session_id: str) -> bool:
    for table in ("message", "session_message"):
        if not _table_exists(conn, table):
            continue
        role_column = "type" if table == "session_message" else "''"
        for message_id, role, data in conn.execute(
            f"SELECT id, {role_column}, data FROM {table} WHERE session_id = ?", (session_id,),
        ):
            try:
                msg = json.loads(data)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(msg, dict) or (role or msg.get("role")) != "assistant":
                continue
            if _parts_run_auto(_inline_parts(msg) + _db_parts(conn, message_id, include_legacy=True)):
                return True
    return False


def _first_db_user_prompt(conn: sqlite3.Connection, session_id: str) -> str:
    has_legacy = _table_exists(conn, "message")
    has_current = _table_exists(conn, "session_message")
    queries = []
    params = []
    if has_legacy:
        query = "SELECT id, time_created, 0 AS seq, '' AS role, data FROM message WHERE session_id = ?"
        params.append(session_id)
        if has_current:
            query += " AND id NOT IN (SELECT id FROM session_message WHERE session_id = ?)"
            params.append(session_id)
        queries.append(query)
    if has_current:
        queries.append("SELECT id, time_created, seq, type AS role, data FROM session_message "
                       "WHERE session_id = ? AND (type = 'user' OR type IS NULL OR type = '')")
        params.append(session_id)
    if not queries:
        return ""
    query = " UNION ALL ".join(queries) + " ORDER BY time_created, seq, id"
    for message_id, _, _, role, data in conn.execute(query, params):
        try:
            msg = json.loads(data)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(msg, dict) or (role or msg.get("role")) != "user":
            continue
        parts = _db_parts(conn, message_id, inline_text=_has_text(_inline_parts(msg)))
        text = _prompt_text(msg, parts)
        if not text and has_legacy and has_current:
            row = conn.execute("SELECT data FROM message WHERE id = ? AND session_id = ?",
                               (message_id, session_id)).fetchone()
            if row is not None:
                try:
                    legacy = json.loads(row[0])
                except (json.JSONDecodeError, TypeError):
                    legacy = None
                if isinstance(legacy, dict):
                    text = _prompt_text(legacy, parts)
        if text:
            return text
    return ""


def find_db_sessions(db_path: Path, *, with_messages_only: bool = False) -> list[str]:
    """Unit keys for SQLite sessions, excluding digest workers and descendants."""
    if not db_path.is_file():
        return []
    conn = _connect(db_path)
    try:
        sessions = {}
        for table in ("session", "session_v2"):
            if not _table_exists(conn, table):
                continue
            columns = _table_columns(conn, table)
            parent = "parent_id" if "parent_id" in columns else "NULL"
            title = "title" if "title" in columns else "NULL"
            rows = conn.execute(f"SELECT id, {title}, time_created, {parent} FROM {table}").fetchall()
            for session_id, title, created, parent_id in rows:
                sessions[session_id] = (title or "", created, parent_id)
        # Idle clients can create thousands of empty session shells. Keep
        # them in the parent graph, but never schedule work for empty shells.
        populated = set()
        for table in ("message", "session_message"):
            if _table_exists(conn, table):
                populated.update(row[0] for row in conn.execute(f"SELECT DISTINCT session_id FROM {table}"))
        digest_ids = {
            session_id for session_id, (title, _, _) in sessions.items()
            if session_id in populated and not title.startswith(DIGEST_TITLE_PREFIX)
            and (_is_digest_prompt(_first_db_user_prompt(conn, session_id))
                 or _db_runs_auto(conn, session_id))
        }
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    excluded = _digest_session_ids({sid: (row[0], row[2]) for sid, row in sessions.items()}, digest_ids)
    return [
        db_key(db_path, session_id)
        for session_id, _ in sorted(sessions.items(), key=lambda item: item[1][1])
        if session_id not in excluded and (not with_messages_only or session_id in populated)
    ]


def _changed_messages(conn: sqlite3.Connection, sid: str, cursor: int) -> set[str]:
    """Bootstrap old timestamp-only checkpoints without replaying earlier messages."""
    changed = set()
    for table in ("message", "session_message", "part", "session_part"):
        columns = _table_columns(conn, table)
        times = [name for name in ("time_created", "time_updated") if name in columns]
        if times:
            key = "message_id" if table in ("part", "session_part") else "id"
            condition = " OR ".join(f"{name} > ?" for name in times)
            rows = conn.execute(f"SELECT {key} FROM {table} WHERE session_id = ? AND ({condition})",
                                (sid, *[cursor] * len(times)))
            changed.update(row[0] for row in rows)
    return changed


def parse_db_session(db_path: Path, session_id: str, cursor_ms: int = 0,
                     previous: list[str] | None = None, *, bootstrap: bool = False) -> tuple[Transcript | None, int]:
    """Parse one session in a consistent SQLite snapshot."""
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
        if updated <= cursor_ms and previous is None and not bootstrap:
            return None, cursor_ms

        messages = _db_messages(conn, session_id)
        changed = None
        if messages and cursor_ms and previous is None:
            changed = _changed_messages(conn, session_id, cursor_ms) if updated > cursor_ms else set()
        delta = _Delta(previous)
        for message_id, (m_created, _, message_type, data, legacy_data) in sorted(
            messages.items(), key=lambda item: (item[1][0], item[1][1], item[0])
        ):
            msg = _message_data(data)
            legacy = _message_data(legacy_data) if legacy_data else {}
            role = message_type or msg.get("role") or legacy.get("role")
            if role not in ("user", "assistant"):
                continue
            ts = _iso(msg.get("time", {}).get("created") or m_created)
            inline = _inline_parts(msg)
            external = _db_parts(conn, message_id, inline_text=_has_text(inline))
            parts = _merge_parts(inline, external)
            if legacy and not _has_text(parts):
                # A migrated message can retain its only text in the legacy inline copy.
                parts = _merge_parts(_inline_parts(legacy), parts)
            delta.add(message_id, role, ts, parts, changed is None or message_id in changed)
    except sqlite3.Error:
        return None, cursor_ms
    finally:
        conn.close()

    return delta.finish(session_id, cwd or "", _iso(created), db_key(db_path, session_id), updated, cursor_ms)


def parse_unit(key: str, cursor_ms: int = 0, previous: list[str] | None = None) -> tuple[Transcript | None, int]:
    """Parse a unit key: a sqlite:// key for the db store, otherwise a legacy JSON path."""
    if key.startswith(DB_KEY_PREFIX):
        db_path, session_id = split_db_key(key)
        return parse_db_session(db_path, session_id, cursor_ms, previous, bootstrap=True)
    return parse_session(Path(key), cursor_ms, previous, bootstrap=True)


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
