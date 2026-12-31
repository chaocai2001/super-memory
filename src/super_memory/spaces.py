"""Project-scoped, read-only views of the last synchronized Git commits."""

from __future__ import annotations

import fcntl
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .wiki import Page, parse_page

_COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class SpaceError(Exception):
    pass


def _git(repo: Path, *args: str, data: bytes = b"") -> bytes:
    # Never let a parent worktree or an interactive prompt hijack scheduled sync.
    env = {k: v for k, v in os.environ.items() if k not in
           {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"}}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file:ssh:https:http:git",
               GIT_NO_REPLACE_OBJECTS="1")
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    try:
        return subprocess.run(
            ["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", *args],
            input=data, capture_output=True, check=True, timeout=30, env=env,
        ).stdout
    except subprocess.TimeoutExpired as e:
        raise SpaceError(f"git {args[0]} timed out") from e
    except subprocess.CalledProcessError as e:
        # Git errors can echo a private remote URL.
        raise SpaceError(f"git {args[0]} failed (exit {e.returncode})") from e


def _verified_commit(repo: Path) -> str:
    commit = _git(repo, "rev-parse", "HEAD").decode().strip()
    if commit != _git(repo, "rev-parse", "@{upstream}").decode().strip():
        raise SpaceError("HEAD differs from upstream")
    return commit


def check_personal_destination(path: Path, *state_dirs: Path) -> None:
    """Reject team clones and their linked worktrees, even before a wiki exists."""
    roots = {(root / "spaces").resolve() for root in state_dirs}
    target = path.resolve()
    if any(target.is_relative_to(root) for root in roots):
        raise SpaceError("team clones are read-only for personal digestion")
    for parent in (target, *target.parents):
        # Linked worktrees have a .git file pointing back to the shared repository.
        if (parent / ".git").is_file():
            common = os.fsdecode(_git(parent, "rev-parse", "--git-common-dir")).rstrip("\n")
            git_dir = (parent / common).resolve()
            if any(git_dir.is_relative_to(root) for root in roots):
                raise SpaceError("team worktrees are read-only for personal digestion")


def _write(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(text)
    Path(tmp.name).replace(path)


def _validate(name: str, url: str, projects: list[str]) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name) or name.lower() == "personal":
        raise SpaceError(f"invalid space name: {name!r} (personal is reserved)")
    if not isinstance(url, str) or not url.strip() or url.startswith("-") or "\n" in url:
        raise SpaceError(f"{name}: invalid repository URL")
    if "://" in url:
        parts = urlsplit(url)
        if parts.password is not None or (parts.scheme in ("http", "https") and parts.username):
            raise SpaceError("use Git authentication instead of embedding credentials in URLs")
    if not isinstance(projects, list) or not projects or not all(
            isinstance(p, str) and (p.startswith("~/") or Path(p).is_absolute()) for p in projects):
        raise SpaceError(f"{name}: projects must contain absolute or ~/ paths")


@dataclass
class Space:
    root: Path
    name: str
    url: str
    projects: list[str]

    @property
    def repo(self) -> Path:
        return self.root / "spaces" / self.name

    @property
    def status_path(self) -> Path:
        return self.repo.with_name(f".{self.name}.json")

    def matches(self, cwd: Path) -> bool:
        for path in self.projects:
            project = Path(path).expanduser().resolve()
            if cwd.is_relative_to(project):
                return True
            # A case-insensitive volume can preserve a different spelling in cwd.
            # Compare directory identities at the project depth, never lowercase paths.
            depth = len(project.parts)
            if depth > len(cwd.parts) or not project.is_dir():
                continue
            if project.samefile(Path(*cwd.parts[:depth])):
                return True
        return False

    def status(self) -> dict:
        invalid = {"error": "invalid sync status, run sync to rebuild"}
        try:
            status = json.loads(self.status_path.read_text())
        except FileNotFoundError:
            return {}
        except ValueError:
            return invalid
        if not isinstance(status, dict) or not isinstance(status.get("url"), str):
            return invalid
        if status["url"] != self.url:
            return {}
        if any(not isinstance(status[k], str) for k in ("commit", "synced", "error") if k in status):
            return invalid
        if "commit" in status and not _COMMIT_ID.fullmatch(status["commit"]):
            return invalid
        return status

    def local_status(self) -> dict:
        """Check that the last synced commit can still be used without a network connection."""
        status = self.status()
        if commit := status.get("commit"):
            if not self._has_clone():
                return {"error": "missing local clone, run sync to recover"}
            try:
                _git(self.repo, "cat-file", "-e", f"{commit}^{{commit}}")
            except SpaceError:
                return {"error": "synced commit unavailable, run sync to recover"}
        return status

    def _has_clone(self) -> bool:
        return not self.repo.is_symlink() and (self.repo / ".git").is_dir()

    def _text(self, *args: str) -> str:
        return _git(self.repo, *args).decode().strip()

    def _clone(self) -> str:
        # Publish the clone only once its default branch can actually be read.
        with tempfile.TemporaryDirectory(dir=self.repo.parent) as tmp:
            path = Path(tmp) / "repo"
            _git(Path(tmp), "clone", "--origin", "origin", "--single-branch", "--no-tags",
                 "--", self.url, "repo")
            if not _git(path, "for-each-ref", "--count=1", "refs/heads"):
                raise SpaceError("remote has no default commit, create one and retry")
            commit = _verified_commit(path)
            path.rename(self.repo)
            return commit

    def _update(self, previous: str | None) -> str:
        if not self._has_clone():
            raise SpaceError("expected a dedicated Git clone")
        # Older clones may have inherited the user's clone.defaultRemoteName.
        local_branch = self._text("symbolic-ref", "--short", "HEAD")
        remote = self._text("for-each-ref", "--format=%(upstream:remotename)",
                            f"refs/heads/{local_branch}")
        if not remote:
            remotes = self._text("remote").splitlines()
            remote = remotes[0] if len(remotes) == 1 else "origin"
        if self._text("config", "--get", f"remote.{remote}.url") != self.url:
            raise SpaceError("remote differs from configured URL")
        if self._text("status", "--porcelain", "--untracked-files=normal", "--ignored"):
            raise SpaceError("local changes present, left untouched")
        refs = self._text("ls-remote", "--symref", remote, "HEAD")
        default = re.search(r"^ref: refs/heads/(.+)\tHEAD$", refs, re.MULTILINE)
        if not default:
            raise SpaceError("remote has no default commit, create one and retry")
        branch = default.group(1)
        if not previous and not self._text("for-each-ref", "--count=1", "refs/heads"):
            # Older empty --single-branch clones can lack both HEAD and a fetch refspec.
            self._text("config", "--local", "--replace-all", f"remote.{remote}.fetch",
                       f"+refs/heads/{branch}:refs/remotes/{remote}/{branch}")
            self._text("fetch", "--no-tags", remote)
            self._text("switch", "--track", "-c", branch, f"{remote}/{branch}")
        else:
            if local_branch != branch:
                raise SpaceError("not on the remote default branch")
            self._text("fetch", "--no-tags", remote, f"refs/heads/{branch}")
            target = self._text("rev-parse", "FETCH_HEAD")
            head = self._text("rev-parse", "HEAD")
            # A previous fast-forward may have completed before the status write.
            # Only advance if the fetched default branch contains every local commit.
            if head != target:
                if self._text("merge-base", head, target) != head:
                    raise SpaceError("unexpected local commits, left untouched")
                self._text("merge", "--ff-only", "--no-autostash", target)
                if self._text("rev-parse", "HEAD") != target:
                    raise SpaceError("HEAD differs from the fetched default branch")
        return _verified_commit(self.repo)

    def sync(self, *, record_failure: bool = True) -> str:
        self.repo.parent.mkdir(parents=True, exist_ok=True)
        status = self.status()
        try:
            commit = self._update(status.get("commit")) if self.repo.exists() else self._clone()
        except (SpaceError, OSError, ValueError) as e:
            if record_failure:
                status.update(url=self.url, error=str(e))
                _write(self.status_path, json.dumps(status))
            raise
        status = {"url": self.url, "commit": commit,
                  "synced": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        _write(self.status_path, json.dumps(status))
        return commit

    def list_pages(self) -> list[Page]:
        """Read blobs by ID. Never follow symlinks or inject unreviewed local edits."""
        commit = self.status().get("commit", "")
        if not commit:
            return []
        if not self._has_clone():
            raise SpaceError("missing local clone")
        tree = _git(self.repo, "ls-tree", "-z", commit, "--", "pages/")
        blobs = []
        for entry in tree.split(b"\0"):
            if not entry:
                continue
            info, path = entry.split(b"\t", 1)
            mode, kind, oid = info.split()
            if mode in (b"100644", b"100755") and kind == b"blob" and path.endswith(b".md"):
                blobs.append((oid, Path(path.decode()).stem))
        if not blobs:
            return []
        stream = io.BytesIO(_git(self.repo, "cat-file", "--batch",
                                 data=b"".join(oid + b"\n" for oid, _ in blobs)))
        pages = []
        for oid, slug in blobs:
            obj, kind, size = stream.readline().split()
            if obj != oid or kind != b"blob":
                raise SpaceError("invalid Git object")
            body = stream.read(int(size))
            stream.read(1)
            pages.append(parse_page(slug, body.decode("utf-8", errors="replace"), include_intro=True))
        return pages


def _check_name(name: str, spaces: dict[str, Space]) -> None:
    for other in spaces:
        if name != other and name.lower() == other.lower():
            raise SpaceError(f"space names must be unique ignoring case: {other!r} and {name!r}")


def load(root: Path) -> dict[str, Space]:
    try:
        config = tomllib.loads((root / "spaces.toml").read_text())
    except FileNotFoundError:
        return {}
    entries = config.get("spaces", {})
    if config.keys() - {"spaces"} or not isinstance(entries, dict):
        raise SpaceError("expected [spaces.NAME] tables in spaces.toml")
    spaces = {}
    for name, item in entries.items():
        if not isinstance(item, dict) or set(item) != {"url", "projects"}:
            raise SpaceError(f"{name}: expected url and projects in spaces.toml")
        _validate(name, item["url"], item["projects"])
        _check_name(name, spaces)
        spaces[name] = Space(root, name, item["url"], item["projects"])
    return spaces


@contextmanager
def _locked(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    with (root / "spaces.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield load(root)


def _save(root: Path, spaces: dict[str, Space]) -> None:
    blocks = [f"[spaces.{s.name}]\nurl = {json.dumps(s.url, ensure_ascii=False)}\n"
              f"projects = {json.dumps(s.projects, ensure_ascii=False)}\n" for s in spaces.values()]
    _write(root / "spaces.toml", "\n".join(blocks))


def project_root() -> Path:
    cwd = Path.cwd().resolve()
    return next((p for p in (cwd, *cwd.parents) if (p / ".git").exists()), cwd)


def add(root: Path, name: str, url: str, projects: list[str]) -> None:
    _validate(name, url, projects)
    if "://" not in url and ":" not in url:
        url = str(Path(url).expanduser().resolve())
    with _locked(root) as spaces:
        _check_name(name, spaces)
        space = spaces.get(name)
        if space is None:
            space = Space(root, name, url, projects)
            space.sync(record_failure=False)
            spaces[name] = space
        elif space.url != url:
            raise SpaceError("name already bound to a different repository")
        elif not space.local_status().get("commit"):
            space.sync()
        space.projects = list(dict.fromkeys([*space.projects, *projects]))
        _save(root, spaces)


def remove(root: Path, name: str) -> None:
    with _locked(root) as spaces:
        if name not in spaces:
            raise SpaceError(f"unknown space: {name}")
        del spaces[name]
        _save(root, spaces)


def sync_all(root: Path) -> int:
    with _locked(root) as spaces:
        failed = False
        for space in spaces.values():
            try:
                print(f"{space.name}: {space.sync()[:12]}")
            except (SpaceError, OSError, ValueError) as e:
                print(f"{space.name}: {e}", file=sys.stderr)
                failed = True
        return 2 if failed else 0
