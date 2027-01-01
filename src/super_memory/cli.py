"""Command-line interface for personal and shared memory."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from datetime import date as date_type
from pathlib import Path

from . import parser_claude, parser_codex, parser_kimi, parser_opencode, spaces
from .distill import DistillError, distill, load_config, validate_ops
from .obsidian import cmd_obsidian
from .search import Hit, render_hits, render_spaces, search
from .state import DEFAULT_STATE_DIR, State, StateError
from .session_filter import is_rsi_checkpoint
from .wiki import DEFAULT_WIKI_DIR, WikiStore, short_session_id


def _date_of(ts: str) -> str:
    return ts[:10] if ts else date_type.today().isoformat()


def _non_negative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be a non-negative integer")
    return parsed


def _seed_db_cursors(state: State, db_keys: list[str]) -> None:
    """Carry legacy JSON-file cursors over to sqlite keys for already-distilled sessions."""
    legacy: dict[str, dict] = {}
    for key, entry in state.files.items():
        session_id = entry.get("session_id", "")
        if key.startswith(parser_opencode.DB_KEY_PREFIX) or not session_id.startswith("ses_"):
            continue
        if session_id not in legacy or entry["offset"] > legacy[session_id]["offset"]:
            legacy[session_id] = entry
    for key in db_keys:
        session_id = key.rsplit("#", 1)[1]
        if key not in state.files and session_id in legacy:
            entry = legacy[session_id]
            state.mark_distilled(key, entry["offset"], session_id, entry.get("opencode_turns"))


def _source_units(source: str, state: State, sessions_dir: Path | None, storage_dir: Path | None,
                  db_path: Path | None, kimi_home: Path | None,
                  claude_home: Path | None) -> list[tuple[str, str]]:
    if source == "codex":
        cdir = sessions_dir or parser_codex.default_sessions_dir()
        return [(str(p), "codex") for p in parser_codex.find_log_files(cdir)]
    if source == "kimi":
        khome = kimi_home or parser_kimi.default_kimi_home()
        return [(str(p), "kimi") for p in parser_kimi.find_log_files(khome)]
    if source == "claude":
        chome = claude_home or parser_claude.default_claude_home()
        return [(str(p), "claude") for p in parser_claude.find_log_files(chome)]
    db = db_path or parser_opencode.default_db_path()
    if (db_path is not None or storage_dir is None) and db.is_file():
        keys = parser_opencode.find_db_sessions(db, with_messages_only=True)
        _seed_db_cursors(state, keys)
        return [(k, "opencode") for k in keys]
    odir = storage_dir or parser_opencode.default_storage_dir()
    return [(str(p), "opencode") for p in parser_opencode.find_sessions(odir)]


def _discover_units(sources: list[str] | None, state: State, sessions_dir: Path | None,
                    storage_dir: Path | None, db_path: Path | None, kimi_home: Path | None,
                    claude_home: Path | None) -> list[tuple[str, str]]:
    units = []
    for source in dict.fromkeys(sources or ("codex", "opencode", "kimi", "claude")):
        units.extend(_source_units(source, state, sessions_dir, storage_dir, db_path, kimi_home, claude_home))
    return units


def _parse_unit(key: str, source: str, cursor: int, state: State | None = None):
    if source == "codex":
        return parser_codex.parse_file(Path(key), cursor)
    if source == "kimi":
        return parser_kimi.parse_file(Path(key), cursor)
    if source == "claude":
        return parser_claude.parse_file(Path(key), cursor)
    previous = state.files.get(key, {}).get("opencode_turns") if state and cursor else None
    return parser_opencode.parse_unit(key, cursor, previous)


def _display_name(key: str) -> str:
    if key.startswith(parser_opencode.DB_KEY_PREFIX):
        return key.rsplit("#", 1)[1]
    return Path(key).name


def _latest_log(state: State) -> str | None:
    databases = {}
    latest = None
    for key in state.files:
        if key.startswith(parser_opencode.DB_KEY_PREFIX):
            db, sid = parser_opencode.split_db_key(key)
            if db not in databases:
                databases[db] = parser_opencode.db_activity_times(db)
            if sid not in databases[db]:
                continue
            time_ns = databases[db][sid] * 1_000_000
        else:
            try:
                time_ns = Path(key).stat().st_mtime_ns
            except OSError:
                continue
        candidate = (time_ns, Path(key).name)
        if latest is None or candidate > latest:
            latest = candidate
    return latest[1] if latest else None


def _render_unit(transcript, source: str) -> str:
    if source == "codex":
        return parser_codex.render_transcript(transcript)
    if source == "kimi":
        return parser_kimi.render_transcript(transcript)
    if source == "claude":
        return parser_claude.render_transcript(transcript)
    return parser_opencode.render_transcript(transcript)


def _collect_pending(state: State, limit: int = 0, sources: list[str] | None = None,
                     sessions_dir: Path | None = None, storage_dir: Path | None = None,
                     db_path: Path | None = None, kimi_home: Path | None = None,
                     claude_home: Path | None = None,
                     idle_seconds: int = 0) -> tuple[list[dict], int]:
    """Parse enabled sources past their saved cursors, optionally deferring active sessions."""
    pending = []
    session_ids = set()
    deferred = 0
    now_ms = int(time.time() * 1000)
    units = _discover_units(sources, state, sessions_dir, storage_dir, db_path, kimi_home, claude_home)
    for key, source in units:
        if limit and len(pending) >= limit:
            break
        cursor = state.offset_for(key)
        try:
            transcript, end_cursor = _parse_unit(key, source, cursor, state)
        except OSError:
            continue
        if end_cursor == cursor:
            continue
        if idle_seconds:
            try:
                last_activity_ms = (transcript.activity_ms if source == "opencode"
                                    else int(Path(key).stat().st_mtime * 1000))
            except OSError:
                continue
            if now_ms - last_activity_ms < idle_seconds * 1000:
                deferred += 1
                continue
        if transcript is None or not transcript.has_content():
            state.mark_distilled(key, end_cursor, transcript.session_id if transcript else "",
                                 getattr(transcript, "fingerprints", None))
            continue
        # Results identify sessions by ID; collect copied logs in separate batches.
        if transcript.session_id in session_ids:
            continue
        session_ids.add(transcript.session_id)
        entry = {
            "source_file": key,
            "session_id": transcript.session_id,
            "date": _date_of(transcript.started_at),
            "cwd": transcript.cwd,
            "end_offset": end_cursor,
            "start_offset": cursor,
            "turns": len(transcript.turns),
            "transcript": _render_unit(transcript, source),
        }
        if source == "opencode":
            entry["opencode_snapshot"] = transcript.snapshot_id()
        else:
            entry["read_offset"] = transcript.read_offset
            entry["source_sha256"] = transcript.source_sha256
        pending.append(entry)
    return pending, deferred


def _verify_ingest_source(key: str, source: str, transcript, end: int) -> None:
    if source == "opencode":
        # A delta and its source snapshot differ in turns, but must have
        # identical message fingerprints even when activity time did not change.
        fresh, _ = _parse_unit(key, source, 0)
        if fresh is None or fresh.fingerprints != transcript.fingerprints:
            raise ValueError("source contents changed; rescan the session")
        return
    _verify_checkpoint_source({
        "source_file": key, "read_offset": transcript.read_offset,
        "end_offset": end, "source_sha256": transcript.source_sha256,
    }, allow_archived=False)


def cmd_ingest(args) -> int:
    wiki = WikiStore(Path(args.wiki_dir))
    state = State(Path(args.state_dir) / "state.json")

    sessions_dir = Path(args.sessions_dir).expanduser() if args.sessions_dir else None
    storage_dir = Path(args.storage_dir).expanduser() if args.storage_dir else None
    db_path = Path(args.db_path).expanduser() if args.db_path else None
    kimi_home = Path(args.kimi_home).expanduser() if args.kimi_home else None
    claude_home = Path(args.claude_home).expanduser() if args.claude_home else None
    units = _discover_units(args.source, state, sessions_dir, storage_dir, db_path, kimi_home, claude_home)
    if not units:
        print("No session logs found for enabled sources", file=sys.stderr)
        return 1

    cfg = None
    if not args.dry_run:
        try:
            cfg = load_config()
        except DistillError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        state.save()  # Persist any cursors migrated from legacy OpenCode storage.

    processed = skipped = failed = 0
    for key, source in units:
        start = state.offset_for(key)
        cursor = 0 if args.reprocess else start
        try:
            transcript, end_cursor = _parse_unit(key, source, cursor, state)
        except OSError as e:
            print(f"skip {_display_name(key)}: {e}", file=sys.stderr)
            skipped += 1
            continue

        if transcript is None or not transcript.has_content():
            if not args.dry_run and end_cursor != start:
                with State.locked(state.path) as current:
                    if current.offset_for(key) == start:
                        current.mark_distilled(key, end_cursor, transcript.session_id if transcript else "",
                                               getattr(transcript, "fingerprints", None))
            skipped += 1
            continue

        text = _render_unit(transcript, source)
        index = wiki.index_summary()
        sess_date = _date_of(transcript.started_at)

        if args.dry_run:
            print(f"===== {_display_name(key)} (session {short_session_id(transcript.session_id)}, {len(transcript.turns)} turns) =====")
            print(text[:2000])
            if len(text) > 2000:
                print(f"…[{len(text) - 2000} more chars]")
            print()
            processed += 1
            continue

        try:
            result = distill(text, index, transcript.session_id, sess_date, cfg=cfg)
        except DistillError as e:
            print(f"distill failed for {_display_name(key)}: {e}", file=sys.stderr)
            failed += 1
            continue

        source_tag = f"session {short_session_id(transcript.session_id)}, {sess_date}"
        with State.locked(state.path) as current:
            if current.offset_for(key) != start:
                print(f"skip {_display_name(key)}: cursor changed during ingest", file=sys.stderr)
                skipped += 1
                continue
            try:
                _verify_ingest_source(key, source, transcript, end_cursor)
            except (ValueError, OSError, sqlite3.Error) as e:
                print(f"cannot ingest {_display_name(key)}: {e}", file=sys.stderr)
                failed += 1
                continue
            applied = wiki.apply_ops(result["ops"], source_tag, today=sess_date)
            if result.get("log_entry"):
                wiki.append_log(sess_date, transcript.cwd, result["log_entry"], transcript.session_id,
                                (key, getattr(transcript, "read_offset", cursor), end_cursor,
                                 getattr(transcript, "source_sha256", "")))
            current.mark_distilled(key, end_cursor, transcript.session_id, getattr(transcript, "fingerprints", None))
        print(f"ingested {_display_name(key)}: {len(applied)} ops ({', '.join(applied) or 'none'})")
        processed += 1

    print(f"\ndone: {processed} ingested, {skipped} unchanged, {failed} failed")
    return 0 if failed == 0 else 3


def cmd_pending(args) -> int:
    wiki = WikiStore(Path(args.wiki_dir))
    state = State(Path(args.state_dir) / "state.json")
    sessions_dir = Path(args.sessions_dir).expanduser() if args.sessions_dir else None
    storage_dir = Path(args.storage_dir).expanduser() if args.storage_dir else None
    db_path = Path(args.db_path).expanduser() if args.db_path else None
    kimi_home = Path(args.kimi_home).expanduser() if args.kimi_home else None
    claude_home = Path(args.claude_home).expanduser() if args.claude_home else None
    pending, deferred = _collect_pending(
        state, limit=args.limit, sources=args.source,
        sessions_dir=sessions_dir, storage_dir=storage_dir, db_path=db_path,
        kimi_home=kimi_home, claude_home=claude_home, idle_seconds=args.idle_seconds,
    )
    state.save()

    if args.json:
        out = {
            "index": wiki.index_summary(),
            "deferred_sessions": deferred,
            "sessions": pending,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        if deferred:
            print(f"{deferred} active session(s) deferred until idle", file=sys.stderr)
        if not pending:
            print("no pending sessions")
            return 0
        print(f"index:\n{wiki.index_summary() or '(empty)'}\n")
        for s in pending:
            print(f"===== session {short_session_id(s['session_id'])} ({s['date']}, {s['cwd']}, {s['turns']} turns) =====")
            print(s["transcript"])
            print()
    return 0


def _is_excluded_checkpoint(meta: dict, discoveries: dict | None = None) -> bool:
    key = meta.get("source_file") or ""
    path = Path(key)
    discoveries = discoveries if discoveries is not None else {}
    if key.startswith(parser_opencode.DB_KEY_PREFIX):
        db_path, _ = parser_opencode.split_db_key(key)
        if db_path.is_file():
            cache_key = ("opencode-db", db_path)
            if cache_key not in discoveries:
                discoveries[cache_key] = set(parser_opencode.find_db_sessions(db_path))
            return key not in discoveries[cache_key]
    elif path.suffix == ".json" and path.is_file():
        root = path.parent.parent.parent
        cache_key = ("opencode-json", root)
        if cache_key not in discoveries:
            discoveries[cache_key] = set(parser_opencode.find_sessions(root))
        return path not in discoveries[cache_key]
    if is_rsi_checkpoint(meta):
        return True
    if path.is_file() and path.suffix == ".jsonl":
        try:
            with path.open("rb") as handle:
                header = json.loads(handle.readline())
        except (OSError, ValueError):
            return False
        if isinstance(header, dict) and header.get("type") == "session_meta":
            _, parent, internal = parser_codex._discovery_metadata(path)
            if internal:
                return True
            if parent:
                root = next((ancestor for ancestor in path.parents if ancestor.name == "sessions"), path.parent)
                if root not in discoveries:
                    discoveries[root] = set(parser_codex.find_log_files(root))
                return path not in discoveries[root]
    return False


def _checkpoint_sessions(checkpoint: dict) -> dict[str, dict]:
    if not isinstance(checkpoint, dict) or not isinstance(checkpoint.get("sessions"), list):
        raise ValueError("checkpoint must contain a sessions list")
    sessions = {}
    for meta in checkpoint["sessions"]:
        if not isinstance(meta, dict):
            raise ValueError("checkpoint session must be an object")
        for field in ("session_id", "source_file"):
            if not isinstance(meta.get(field), str) or not meta[field].strip():
                raise ValueError(f"checkpoint session needs a nonempty {field}")
        for field in ("cwd", "date", "transcript"):
            if field in meta and not isinstance(meta[field], str):
                raise ValueError(f"checkpoint {field} must be a string")
        for field in ("end_offset", "start_offset"):
            if field == "start_offset" and field not in meta:  # Older checkpoints lack this field.
                continue
            if type(meta.get(field)) is not int or meta[field] < 0:
                raise ValueError(f"checkpoint {field} must be a non-negative integer")
        sid = meta["session_id"]
        if sid in sessions:
            raise ValueError(f"ambiguous session_id in checkpoint: {sid}")
        sessions[sid] = meta
    return sessions


def _verify_checkpoint_source(meta: dict, *, allow_archived: bool = True) -> None:
    if "source_sha256" not in meta and "read_offset" not in meta:
        return  # Older checkpoints and OpenCode snapshots.
    start, end = meta.get("read_offset"), meta["end_offset"]
    if type(start) is not int or not 0 <= start < end or not isinstance(meta.get("source_sha256"), str):
        raise ValueError("invalid checkpoint byte range or digest")
    digest = hashlib.sha256()
    remaining = end - start
    try:
        with Path(meta["source_file"]).open("rb") as stream:
            stream.seek(start)
            while remaining:
                chunk = stream.read(min(65536, remaining))
                if not chunk:
                    break
                digest.update(chunk)
                remaining -= len(chunk)
    except (OSError, OverflowError) as e:
        if allow_archived and isinstance(e, FileNotFoundError):
            # Archived logs can still be acknowledged from their saved transcript.
            return
        raise ValueError(f"cannot verify checkpoint source: {e}") from e
    if remaining or digest.hexdigest() != meta["source_sha256"]:
        raise ValueError("stale checkpoint: source contents changed; rescan the log")


def _apply_session(wiki: WikiStore, state_path: Path, meta: dict, result: dict) -> list[str]:
    clean = validate_ops(result)
    key, sid, end = meta["source_file"], meta["session_id"], meta["end_offset"]
    with State.locked(state_path) as state:
        current = state.offset_for(key)
        if current == end and key in state.files:
            return []  # Safe retry of an already acknowledged checkpoint.
        start = meta.get("start_offset")
        if (start is not None and current != start) or (start is None and current > end):
            raise ValueError("stale checkpoint: cursor changed; run pending again")
        _verify_checkpoint_source(meta)
        fingerprints = None
        if "opencode_snapshot" in meta:
            fresh, fresh_end = _parse_unit(key, "opencode", current, state)
            if (fresh is None or fresh_end != end or fresh.session_id != sid
                    or fresh.snapshot_id() != meta["opencode_snapshot"]):
                raise ValueError("stale OpenCode checkpoint: rescan the session")
            fingerprints = fresh.fingerprints
        date = meta.get("date") or date_type.today().isoformat()
        applied = wiki.apply_ops(clean["ops"], f"session {short_session_id(sid)}, {date}", today=date)
        if clean["log_entry"]:
            wiki.append_log(date, meta.get("cwd", ""), clean["log_entry"], sid,
                            (key, meta.get("read_offset", start or 0), end, meta.get("source_sha256", "")))
        state.mark_distilled(key, end, sid, fingerprints)
    return applied


def cmd_apply(args) -> int:
    wiki = WikiStore(Path(args.wiki_dir))
    state_path = Path(args.state_dir) / "state.json"

    try:
        ops_data = json.loads(Path(args.ops).read_text() if args.ops != "-" else sys.stdin.read())
        checkpoint = json.loads(Path(args.checkpoint).read_text())
        sessions_meta = _checkpoint_sessions(checkpoint)
        if not isinstance(ops_data, dict):
            raise ValueError("ops must be an object")
        results = ops_data.get("sessions", [ops_data])
        if not isinstance(results, list):
            raise ValueError("ops sessions must be a list")
        submitted = set()
        for result in results:
            sid = result.get("session_id") if isinstance(result, dict) else None
            if not isinstance(sid, str) or not sid:
                raise ValueError("each result needs a session_id")
            if sid in submitted:
                raise ValueError(f"duplicate session result: {sid}")
            submitted.add(sid)
    except (OSError, ValueError) as e:
        print(f"error: invalid ops/checkpoint: {e}", file=sys.stderr)
        return 2

    acked = set()
    total_applied = 0
    failed = False
    excluded = set()
    discoveries = {}
    for result in results:
        session_id = result["session_id"]
        meta = sessions_meta.get(session_id)
        if meta is None:
            print(f"unknown session_id {session_id}: not in checkpoint", file=sys.stderr)
            failed = True
            continue
        if _is_excluded_checkpoint(meta, discoveries):
            excluded.add(session_id)
            print(f"excluded internal learning session {short_session_id(session_id)}")
            continue
        try:
            applied = _apply_session(wiki, state_path, meta, result)
        except (DistillError, ValueError, OSError) as e:
            print(f"cannot apply session {short_session_id(session_id)}: {e}", file=sys.stderr)
            failed = True
            continue
        acked.add(session_id)
        total_applied += len(applied)
        if applied:
            print(f"session {short_session_id(session_id)}: {', '.join(applied)}")

    leftover = len(sessions_meta) - len(acked) - len(excluded)
    print(f"applied {total_applied} ops across {len(results)} session(s); "
          f"{len(acked)} session(s) checkpointed" +
          (f"; {leftover} pending session(s) NOT acknowledged, left for next run" if leftover else "") +
          (f"; {len(excluded)} internal session(s) excluded" if excluded else ""))
    return 2 if failed else 0


def cmd_spaces(args) -> int:
    root = Path(args.state_dir).resolve()
    try:
        if args.command == "add":
            projects = [str(Path(p).expanduser().resolve()) for p in args.project or [spaces.project_root()]]
            spaces.add(root, args.name, args.url, projects)
            print(f"subscribed: {args.name}")
        elif args.command == "remove":
            spaces.remove(root, args.name)
            print(f"unsubscribed: {args.name}, local clone retained")
        elif args.command == "sync":
            return spaces.sync_all(root)
        else:
            subscriptions = spaces.load(root)
            if not subscriptions:
                print("no subscriptions")
            for space in subscriptions.values():
                try:
                    status = space.local_status()
                except OSError as e:
                    status = {"error": str(e)}
                result = status.get("error", "OK" if status.get("commit") else "pending")
                print(f"{space.name}  {status.get('commit', '')[:12]}  "
                      f"{status.get('synced', 'never synced')}  {result}")
                print(f"  projects: {', '.join(space.projects)}")
        return 0
    except (OSError, ValueError, RuntimeError) as e:
        raise spaces.SpaceError(str(e)) from e


def _recall(args, limit: int) -> dict[str, list[Hit]]:
    groups = {"personal": search(WikiStore(Path(args.wiki_dir)), args.query, limit)}
    if args.explicit_wiki:
        return groups
    try:
        subscriptions = spaces.load(Path(args.state_dir))
    except (spaces.SpaceError, OSError, ValueError) as e:
        print(f"warning: ignoring spaces.toml: {e}", file=sys.stderr)
        return groups
    for space in subscriptions.values():
        try:
            if space.matches(Path.cwd().resolve()):
                groups[space.name] = search(space, args.query, limit)
        except (spaces.SpaceError, OSError, ValueError, RuntimeError) as e:
            print(f"warning: skipping {space.name}: {e}", file=sys.stderr)
    return groups


def cmd_search(args) -> int:
    groups = _recall(args, args.n)
    hits = [(name, hit) for name, matches in groups.items() for hit in matches]
    if not hits:
        print("no matches")
        return 1
    hits.sort(key=lambda pair: pair[1].score, reverse=True)
    for name, hit in hits[:args.n]:
        label = f"[{name}] " if len(groups) > 1 else ""
        root = "wiki" if name == "personal" else f"spaces/{name}"
        print(f"{hit.score:6.1f}  {label}{root}/pages/{hit.page.slug}.md")
        print(f"         {hit.snippet}")
    return 0


def cmd_inject(args) -> int:
    groups = _recall(args, 5)
    block = (render_hits(groups["personal"], args.max_chars) if len(groups) == 1
             else render_spaces(groups, args.max_chars))
    if not block:
        print("no relevant memory found", file=sys.stderr)
        return 1
    print(block, end="\n" if len(block) < args.max_chars and not block.endswith("\n") else "")
    return 0


def cmd_status(args) -> int:
    wiki = WikiStore(Path(args.wiki_dir))
    state = State(Path(args.state_dir) / "state.json")
    pages = wiki.list_pages()
    print(f"wiki dir:      {wiki.root.resolve()}")
    print(f"pages:         {len(pages)}")
    print(f"tracked files: {len(state.files)}")
    recent = _latest_log(state)
    if recent:
        print(f"latest log:    {recent}")
    if pages:
        newest = max(pages, key=lambda p: p.updated)
        print(f"latest page:   {newest.slug} (updated {newest.updated})")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="supermemory",
        description="Distill AI agent (codex / opencode / Kimi Code / Claude Code) session logs into an LLM-curated memory wiki.",
    )
    ap.add_argument("--wiki-dir", help="wiki directory (default: ~/.super-memory/wiki)")
    ap.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR), help="state directory (default: ~/.super-memory)")
    sub = ap.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="parse new log bytes and distill them into the wiki")
    p_ingest.add_argument("--sessions-dir", default=None, help="Codex sessions directory (default: $CODEX_HOME/sessions or ~/.codex/sessions)")
    p_ingest.add_argument("--storage-dir", default=None, help="OpenCode legacy JSON storage directory (overrides the default SQLite database)")
    p_ingest.add_argument("--db-path", default=None, help="OpenCode SQLite database (preferred when both paths are supplied)")
    p_ingest.add_argument("--kimi-home", default=None, help="Kimi Code data dir (default: $KIMI_CODE_HOME or ~/.kimi-code)")
    p_ingest.add_argument("--claude-home", default=None, help="Claude Code data dir (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    p_ingest.add_argument("--source", choices=["codex", "opencode", "kimi", "claude"], action="append", default=None,
                          help="harness to read (repeatable; default: auto-detect all present)")
    p_ingest.add_argument("--reprocess", action="store_true", help="ignore saved offsets and redo everything")
    p_ingest.add_argument("--dry-run", action="store_true", help="print transcripts, do not call the LLM or write the wiki")
    p_ingest.set_defaults(func=cmd_ingest)

    p_pending = sub.add_parser("pending", help="list sessions with unprocessed log bytes (for agent-driven distillation)")
    p_pending.add_argument("--sessions-dir", default=None, help="Codex sessions directory (default: $CODEX_HOME/sessions or ~/.codex/sessions)")
    p_pending.add_argument("--storage-dir", default=None, help="OpenCode legacy JSON storage directory (overrides the default SQLite database)")
    p_pending.add_argument("--db-path", default=None, help="OpenCode SQLite database (preferred when both paths are supplied)")
    p_pending.add_argument("--kimi-home", default=None, help="Kimi Code data dir (default: $KIMI_CODE_HOME or ~/.kimi-code)")
    p_pending.add_argument("--claude-home", default=None, help="Claude Code data dir (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    p_pending.add_argument("--source", choices=["codex", "opencode", "kimi", "claude"], action="append", default=None,
                           help="harness to read (repeatable; default: auto-detect all present)")
    p_pending.add_argument("--json", action="store_true", help="emit JSON checkpoint usable by 'apply'")
    p_pending.add_argument("--limit", type=int, default=0, help="max sessions per batch (0 = all)")
    p_pending.add_argument("--idle-seconds", type=_non_negative_int, default=0, metavar="N",
                           help="only include sessions unchanged for at least N seconds (0 = include active sessions)")
    p_pending.set_defaults(func=cmd_pending)

    p_apply = sub.add_parser("apply", help="apply wiki ops JSON produced by an agent, then checkpoint")
    p_apply.add_argument("--ops", required=True, help="ops JSON file path, or '-' for stdin")
    p_apply.add_argument("--checkpoint", required=True, help="JSON file previously produced by 'pending --json'")
    p_apply.set_defaults(func=cmd_apply)

    p_search = sub.add_parser("search", help="keyword search over wiki pages")
    p_search.add_argument("query", nargs="+", help="one or more query variants (paraphrases, synonyms, 中英)")
    p_search.add_argument("-n", type=int, default=5)
    p_search.set_defaults(func=cmd_search)

    p_inject = sub.add_parser("inject", help="render relevant memory as a paste-ready markdown block")
    p_inject.add_argument("query", nargs="+", help="one or more query variants (paraphrases, synonyms, 中英)")
    p_inject.add_argument("--max-chars", type=int, default=4000)
    p_inject.set_defaults(func=cmd_inject)

    p_status = sub.add_parser("status", help="show wiki and ingest state")
    p_status.set_defaults(func=cmd_status)

    p_obsidian = sub.add_parser("obsidian", help="browse the personal wiki in Obsidian (macOS)")
    p_obsidian.add_argument("action", choices=("status", "setup", "open"),
                            help="check status, install if missing and register/open the wiki, "
                                 "or open an already registered wiki")
    p_obsidian.set_defaults(func=cmd_obsidian)

    add = sub.add_parser("add", help="subscribe to a team Git wiki")
    add.add_argument("name")
    add.add_argument("url")
    add.add_argument("--project", action="append", help="project directory (repeatable, default: Git root or cwd)")
    add.set_defaults(func=cmd_spaces)
    remove = sub.add_parser("remove", help="unsubscribe without deleting the local clone")
    remove.add_argument("name")
    remove.set_defaults(func=cmd_spaces)
    sub.add_parser("list", help="list subscriptions and last sync results").set_defaults(func=cmd_spaces)
    sub.add_parser("sync", help="fast-forward all team wikis").set_defaults(func=cmd_spaces)

    args = ap.parse_args(argv)
    args.explicit_wiki = args.wiki_dir is not None
    if not args.explicit_wiki:
        args.wiki_dir = str(DEFAULT_WIKI_DIR)
    try:
        if args.command in ("apply", "ingest"):
            try:
                state_dir = Path(args.state_dir)
                spaces.check_personal_destination(Path(args.wiki_dir), state_dir, DEFAULT_STATE_DIR)
                if state_dir != DEFAULT_STATE_DIR:
                    spaces.check_personal_destination(state_dir, DEFAULT_STATE_DIR)
            except (OSError, RuntimeError) as e:
                raise spaces.SpaceError(f"cannot verify personal memory directory: {e}") from e
        return args.func(args)
    except (StateError, spaces.SpaceError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
