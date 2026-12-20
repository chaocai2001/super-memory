"""Incremental ingest cursor, persisted as JSON."""

from __future__ import annotations

import fcntl
import json
from contextlib import contextmanager
from pathlib import Path

DEFAULT_STATE_DIR = Path.home() / ".super-memory"


class StateError(Exception):
    """An existing cursor file cannot be safely read or updated."""


class State:
    def __init__(self, path: Path):
        self.path = path
        self.files: dict[str, dict] = {}
        self._load()
        self._original = self.files.copy()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            raise StateError(f"cannot read {self.path}: {e}") from e
        if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
            raise StateError(f"invalid state in {self.path}: expected a files object")
        for key, entry in data["files"].items():
            if (not isinstance(entry, dict) or type(entry.get("offset")) is not int
                    or entry["offset"] < 0 or not isinstance(entry.get("session_id", ""), str)):
                raise StateError(f"invalid cursor in {self.path} for {key}")
            versions = entry.get("opencode_turns")
            if versions is not None and (not isinstance(versions, list)
                                         or not all(isinstance(v, str) and len(v) == 64 for v in versions)):
                raise StateError(f"invalid OpenCode cursor in {self.path} for {key}")
        self.files = data["files"]

    @classmethod
    @contextmanager
    def locked(cls, path: Path):
        """Hold the cursor lock across a wiki update and its acknowledgment."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = cls(path)
            yield state
            if state.files != state._original:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"files": state.files}, indent=2, ensure_ascii=False))
                tmp.replace(path)

    def save(self) -> None:
        """Merge scan results only where another writer hasn't changed the cursor."""
        if self.files == self._original:
            return
        with self.locked(self.path) as current:
            for key in self.files.keys() | self._original.keys():
                old = self._original.get(key)
                new = self.files.get(key)
                if new != old and current.files.get(key) == old:
                    if new is None:
                        current.reset(key)
                    else:
                        current.files[key] = new
        self.files = current.files
        self._original = self.files.copy()

    def offset_for(self, file_path: str) -> int:
        return int(self.files.get(file_path, {}).get("offset", 0))

    def mark_distilled(self, file_path: str, offset: int, session_id: str,
                       fingerprints: list[str] | None = None) -> None:
        self.files[file_path] = {
            "offset": offset,
            "session_id": session_id,
            "distilled": True,
        }
        if fingerprints is not None:
            self.files[file_path]["opencode_turns"] = fingerprints

    def reset(self, file_path: str) -> None:
        self.files.pop(file_path, None)
