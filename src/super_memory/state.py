"""Incremental ingest cursor, persisted as JSON."""

from __future__ import annotations

import fcntl
import json
from contextlib import contextmanager
from pathlib import Path

DEFAULT_STATE_DIR = Path.home() / ".super-memory"


class State:
    def __init__(self, path: Path):
        self.path = path
        self.files: dict[str, dict] = {}
        self._load()
        self._original = self.files.copy()

    def _load(self) -> None:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text())
                self.files = data.get("files", {})
            except (json.JSONDecodeError, OSError):
                self.files = {}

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

    def mark_distilled(self, file_path: str, offset: int, session_id: str) -> None:
        self.files[file_path] = {
            "offset": offset,
            "session_id": session_id,
            "distilled": True,
        }

    def reset(self, file_path: str) -> None:
        self.files.pop(file_path, None)
