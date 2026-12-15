"""CLI entry point: supermemory ingest / pending / apply / search / inject / status."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date as date_type
from pathlib import Path

from . import parser_claude, parser_codex, parser_kimi, parser_opencode
from .distill import DistillError, distill, load_config, validate_ops
from .search import build_injection, search
from .state import DEFAULT_STATE_DIR, State
from .session_filter import is_rsi_checkpoint
from .wiki import DEFAULT_WIKI_DIR, WikiStore


def _date_of(ts: str) -> str:
    return ts[:10] if ts else date_type.today().isoformat()


def _non_negative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be a non-negative integer")
    return parsed


def _resolve_sources(selected: list[str] | None) -> list[str]:
    """Explicit --source wins; otherwise auto-detect by data dir presence."""
    if selected:
        return list(dict.fromkeys(selected))
    found = []
    if parser_codex.DEFAULT_SESSIONS_DIR.is_dir():
        found.append("codex")
    if parser_opencode.default_storage_dir().is_dir() or parser_opencode.default_db_path().is_file():
        found.append("opencode")
    if parser_kimi.default_sessions_dir().is_dir():
        found.append("kimi")
    if parser_claude.default_projects_dir().is_dir():
        found.append("claude")
    return found or ["codex"]


def _seed_db_cursors(state: State, db_keys: list[str]) -> None:
    """Carry legacy JSON-file cursors over to sqlite keys for already-distilled sessions."""
    legacy: dict[str, int] = {}
    for key, entry in state.files.items():
        session_id = entry.get("session_id", "")
        if key.startswith(parser_opencode.DB_KEY_PREFIX) or not session_id.startswith("ses_"):
            continue
        legacy[session_id] = max(legacy.get(session_id, 0), int(entry.get("offset", 0)))
    for key in db_keys:
        session_id = key.rsplit("#", 1)[1]
        if key not in state.files and session_id in legacy:
            state.mark_distilled(key, legacy[session_id], session_id)


def _source_units(source: str, state: State, sessions_dir: Path | None, storage_dir: Path | None,
                  db_path: Path | None, kimi_home: Path | None,
                  claude_home: Path | None) -> list[tuple[str, str]]:
    if source == "codex":
        cdir = sessions_dir or parser_codex.DEFAULT_SESSIONS_DIR
        return [(str(p), "codex") for p in parser_codex.find_log_files(cdir)]
    if source == "kimi":
        khome = kimi_home or parser_kimi.default_kimi_home()
        return [(str(p), "kimi") for p in parser_kimi.find_log_files(khome)]
    if source == "claude":
        chome = claude_home or parser_claude.default_claude_home()
        return [(str(p), "claude") for p in parser_claude.find_log_files(chome)]
    db = db_path or parser_opencode.default_db_path()
    if db.is_file():
        keys = parser_opencode.find_db_sessions(db)
        _seed_db_cursors(state, keys)
        return [(k, "opencode") for k in keys]
    odir = storage_dir or parser_opencode.default_storage_dir()
    return [(str(p), "opencode") for p in parser_opencode.find_sessions(odir)]


def _parse_unit(key: str, source: str, cursor: int):
    if source == "codex":
        return parser_codex.parse_file(Path(key), cursor)
    if source == "kimi":
        return parser_kimi.parse_file(Path(key), cursor)
    if source == "claude":
        return parser_claude.parse_file(Path(key), cursor)
    return parser_opencode.parse_unit(key, cursor)


def _display_name(key: str) -> str:
    if key.startswith(parser_opencode.DB_KEY_PREFIX):
        return key.rsplit("#", 1)[1]
    return Path(key).name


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
    deferred = 0
    now_ms = int(time.time() * 1000)
    units: list[tuple[str, str]] = []
    for source in _resolve_sources(sources):
        units += _source_units(source, state, sessions_dir, storage_dir, db_path, kimi_home, claude_home)
    for key, source in units:
        if limit and len(pending) >= limit:
            break
        cursor = state.offset_for(key)
        try:
            transcript, end_cursor = _parse_unit(key, source, cursor)
        except OSError:
            continue
        if end_cursor == cursor:
            continue
        if idle_seconds:
            try:
                last_activity_ms = (int(end_cursor) if source == "opencode"
                                    else int(Path(key).stat().st_mtime * 1000))
            except OSError:
                continue
            if now_ms - last_activity_ms < idle_seconds * 1000:
                deferred += 1
                continue
        if transcript is None or not transcript.has_content():
            state.mark_distilled(key, end_cursor, transcript.session_id if transcript else "")
            continue
        pending.append({
            "source_file": key,
            "session_id": transcript.session_id,
            "date": _date_of(transcript.started_at),
            "cwd": transcript.cwd,
            "end_offset": end_cursor,
            "start_offset": cursor,
            "turns": len(transcript.turns),
            "transcript": _render_unit(transcript, source),
        })
    return pending, deferred


def cmd_ingest(args) -> int:
    wiki = WikiStore(Path(args.wiki_dir))
    state = State(Path(args.state_dir) / "state.json")

    sessions_dir = Path(args.sessions_dir).expanduser() if args.sessions_dir else None
    storage_dir = Path(args.storage_dir).expanduser() if args.storage_dir else None
    db_path = Path(args.db_path).expanduser() if args.db_path else None
    kimi_home = Path(args.kimi_home).expanduser() if args.kimi_home else None
    claude_home = Path(args.claude_home).expanduser() if args.claude_home else None
    units: list[tuple[str, str]] = []
    for source in _resolve_sources(args.source):
        units += _source_units(source, state, sessions_dir, storage_dir, db_path, kimi_home, claude_home)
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

    processed = skipped = failed = 0
    for key, source in units:
        cursor = 0 if args.reprocess else state.offset_for(key)
        if args.reprocess:
            state.reset(key)
        try:
            transcript, end_cursor = _parse_unit(key, source, cursor)
        except OSError as e:
            print(f"skip {_display_name(key)}: {e}", file=sys.stderr)
            skipped += 1
            continue

        if transcript is None or not transcript.has_content():
            state.mark_distilled(key, end_cursor, transcript.session_id if transcript else "")
            skipped += 1
            continue

        text = _render_unit(transcript, source)
        index = wiki.index_summary()
        sess_date = _date_of(transcript.started_at)

        if args.dry_run:
            print(f"===== {_display_name(key)} (session {transcript.session_id[:8]}, {len(transcript.turns)} turns) =====")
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

        source_tag = f"session {transcript.session_id[:8]}, {sess_date}"
        applied = wiki.apply_ops(result["ops"], source_tag, today=sess_date)
        if result.get("log_entry"):
            wiki.append_log(sess_date, transcript.cwd, result["log_entry"], transcript.session_id)
        state.mark_distilled(key, end_cursor, transcript.session_id)
        state.save()
        print(f"ingested {_display_name(key)}: {len(applied)} ops ({', '.join(applied) or 'none'})")
        processed += 1

    if not args.dry_run:
        state.save()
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
            print(f"===== session {s['session_id'][:8]} ({s['date']}, {s['cwd']}, {s['turns']} turns) =====")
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


def cmd_apply(args) -> int:
    wiki = WikiStore(Path(args.wiki_dir))
    state = State(Path(args.state_dir) / "state.json")

    try:
        ops_data = json.loads(Path(args.ops).read_text() if args.ops != "-" else sys.stdin.read())
        checkpoint = json.loads(Path(args.checkpoint).read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"error: cannot read ops/checkpoint JSON: {e}", file=sys.stderr)
        return 2

    sessions_meta = {s["session_id"]: s for s in checkpoint.get("sessions", [])}

    results = ops_data.get("sessions")
    if results is None:
        results = [ops_data]
    acked = set()

    total_applied = 0
    excluded = set()
    discoveries = {}
    for result in results:
        session_id = result.get("session_id", "")
        meta = sessions_meta.get(session_id, {})
        if _is_excluded_checkpoint(meta, discoveries):
            excluded.add(session_id)
            print(f"excluded internal learning session {session_id[:8]}")
            continue
        sess_date = meta.get("date") or date_type.today().isoformat()
        try:
            clean = validate_ops(result)
        except DistillError as e:
            print(f"invalid ops for session {session_id[:8]}: {e}", file=sys.stderr)
            continue
        source_tag = f"session {session_id[:8]}, {sess_date}"
        applied = wiki.apply_ops(clean["ops"], source_tag, today=sess_date)
        if clean.get("log_entry"):
            wiki.append_log(sess_date, meta.get("cwd", ""), clean["log_entry"], session_id)
        if session_id:
            acked.add(session_id)
        total_applied += len(applied)
        if applied:
            print(f"session {session_id[:8]}: {', '.join(applied)}")

    for s in checkpoint.get("sessions", []):
        if s["session_id"] in acked:
            state.mark_distilled(s["source_file"], s["end_offset"], s["session_id"])
    state.save()
    leftover = len(checkpoint.get("sessions", [])) - len((acked | excluded) & {s["session_id"] for s in checkpoint.get("sessions", [])})
    print(f"applied {total_applied} ops across {len(results)} session(s); "
          f"{len(acked)} session(s) checkpointed" +
          (f"; {leftover} pending session(s) NOT acknowledged, left for next run" if leftover else "") +
          (f"; {len(excluded)} internal session(s) excluded" if excluded else ""))
    return 0


def cmd_search(args) -> int:
    wiki = WikiStore(Path(args.wiki_dir))
    hits = search(wiki, args.query, limit=args.n)
    if not hits:
        print("no matches")
        return 1
    for hit in hits:
        print(f"{hit.score:6.1f}  wiki/pages/{hit.page.slug}.md")
        print(f"         {hit.snippet}")
    return 0


def cmd_inject(args) -> int:
    wiki = WikiStore(Path(args.wiki_dir))
    block = build_injection(wiki, args.query, max_chars=args.max_chars)
    if not block:
        print("no relevant memory found", file=sys.stderr)
        return 1
    print(block)
    return 0


def cmd_status(args) -> int:
    wiki = WikiStore(Path(args.wiki_dir))
    state = State(Path(args.state_dir) / "state.json")
    pages = wiki.list_pages()
    print(f"wiki dir:      {wiki.root.resolve()}")
    print(f"pages:         {len(pages)}")
    print(f"tracked files: {len(state.files)}")
    if state.files:
        recent = max(
            ((Path(f).name, v.get("session_id", "")) for f, v in state.files.items()),
            default=None,
        )
        if recent:
            print(f"latest log:    {recent[0]}")
    if pages:
        newest = max(pages, key=lambda p: p.updated)
        print(f"latest page:   {newest.slug} (updated {newest.updated})")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="supermemory",
        description="Distill AI agent (codex / opencode / Kimi Code / Claude Code) session logs into an LLM-curated memory wiki.",
    )
    ap.add_argument("--wiki-dir", default=str(DEFAULT_WIKI_DIR), help="wiki directory (default: ~/.super-memory/wiki)")
    ap.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR), help="state directory (default: ~/.super-memory)")
    sub = ap.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="parse new log bytes and distill them into the wiki")
    p_ingest.add_argument("--sessions-dir", default=None, help="codex sessions dir (default: ~/.codex/sessions)")
    p_ingest.add_argument("--storage-dir", default=None, help="opencode legacy JSON storage dir (default: ~/.local/share/opencode/storage)")
    p_ingest.add_argument("--db-path", default=None, help="opencode sqlite db (default: ~/.local/share/opencode/opencode.db; preferred over storage dir when present)")
    p_ingest.add_argument("--kimi-home", default=None, help="Kimi Code data dir (default: $KIMI_CODE_HOME or ~/.kimi-code)")
    p_ingest.add_argument("--claude-home", default=None, help="Claude Code data dir (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    p_ingest.add_argument("--source", choices=["codex", "opencode", "kimi", "claude"], action="append", default=None,
                          help="harness to read (repeatable; default: auto-detect all present)")
    p_ingest.add_argument("--reprocess", action="store_true", help="ignore saved offsets and redo everything")
    p_ingest.add_argument("--dry-run", action="store_true", help="print transcripts, do not call the LLM or write the wiki")
    p_ingest.set_defaults(func=cmd_ingest)

    p_pending = sub.add_parser("pending", help="list sessions with unprocessed log bytes (for agent-driven distillation)")
    p_pending.add_argument("--sessions-dir", default=None, help="codex sessions dir (default: ~/.codex/sessions)")
    p_pending.add_argument("--storage-dir", default=None, help="opencode legacy JSON storage dir (default: ~/.local/share/opencode/storage)")
    p_pending.add_argument("--db-path", default=None, help="opencode sqlite db (default: ~/.local/share/opencode/opencode.db; preferred over storage dir when present)")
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

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
