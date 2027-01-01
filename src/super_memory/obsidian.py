"""Optional macOS integration for the personal memory wiki."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote
from xml.parsers.expat import ExpatError

from . import spaces
from .state import DEFAULT_STATE_DIR
from .wiki import WikiStore


class ObsidianError(Exception):
    pass


def _app() -> Path | None:
    for base in (Path("/Applications"), Path.home() / "Applications"):
        app = base / "Obsidian.app"
        if (app / "Contents/MacOS/Obsidian").is_file():
            return app
    return None


def _install_dmg() -> Path:
    """Use the same release and checksum as the cask on Macs without Homebrew."""
    curl = ["/usr/bin/curl", "-q", "--proto", "=https", "-fsSL", "--connect-timeout", "15"]
    metadata = subprocess.run(
        [*curl, "--max-time", "45", "https://formulae.brew.sh/api/cask/obsidian.json"],
        check=True, stdout=subprocess.PIPE,
    )
    cask = json.loads(metadata.stdout)
    version = cask.get("version") if isinstance(cask, dict) else None
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ObsidianError("Unrecognized Obsidian release metadata.")
    url = f"https://github.com/obsidianmd/obsidian-releases/releases/download/v{version}/Obsidian-{version}.dmg"
    if cask.get("url") != url:
        raise ObsidianError("Unexpected Obsidian download URL.")
    applications = Path.home() / "Applications"
    applications.mkdir(exist_ok=True)
    target = applications / "Obsidian.app"
    with tempfile.TemporaryDirectory(dir=applications) as tmp:
        image = Path(tmp) / "Obsidian.dmg"
        mount = Path(tmp) / "volume"
        staged = Path(tmp) / target.name
        subprocess.run([*curl, "--max-time", "600", "-o", str(image), url], check=True)
        with image.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != cask.get("sha256"):
                raise ObsidianError("Obsidian download checksum mismatch.")
        subprocess.run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse",
                        "-mountpoint", str(mount), str(image)], check=True)
        try:
            subprocess.run(["/usr/bin/ditto", str(mount / target.name), str(staged)], check=True)
        finally:
            subprocess.run(["/usr/bin/hdiutil", "detach", str(mount)], check=True)
        subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "execute", str(staged)], check=True)
        if target.exists() or target.is_symlink():
            raise ObsidianError(f"Cannot overwrite {target}. Check your existing installation.")
        staged.rename(target)
    return target


def _install() -> Path:
    search = os.pathsep.join((os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin"))
    brew = shutil.which("brew", path=search)
    if not brew:
        try:
            return _install_dmg()
        except (subprocess.CalledProcessError, ValueError) as exc:
            raise ObsidianError(f"Obsidian installation failed: {exc}. See https://obsidian.md/download") from exc
    if subprocess.run([brew, "install", "--cask", "obsidian"]).returncode == 0:
        app = _app()
        if app:
            return app
    raise ObsidianError("Install Obsidian in Applications from https://obsidian.md/download "
                        "and retry 'supermemory obsidian setup'.")


def _require_closed() -> None:
    result = subprocess.run(["/usr/bin/pgrep", "-x", "Obsidian"], capture_output=True)
    if result.returncode == 0:
        raise ObsidianError("Quit Obsidian (Cmd+Q) before registering the wiki, then retry setup.")
    if result.returncode != 1 or result.stderr:
        raise ObsidianError("Cannot confirm Obsidian is closed. No configuration changes made.")


def _snapshot(path: Path) -> bytes | None:
    if path.is_symlink():
        raise ObsidianError(f"Refusing to change a symbolic link: {path}")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _read_config(path: Path) -> tuple[bytes | None, dict]:
    original = _snapshot(path)
    if original is None:
        return None, {"vaults": {}}
    try:
        data = json.loads(original)
    except ValueError as exc:
        raise ObsidianError(f"Cannot parse {path}. Original file preserved.") from exc
    if data == {}:
        return original, {"vaults": {}}
    vaults = data.get("vaults") if isinstance(data, dict) else None
    if not isinstance(vaults, dict) or not all(
        isinstance(v, dict) and isinstance(v.get("path"), str) and Path(v["path"]).is_absolute()
        for v in vaults.values()
    ):
        raise ObsidianError(f"Unrecognized vault configuration in {path}. Original file preserved.")
    return original, data


def _registered_path(data: dict, root: Path) -> Path | None:
    for vault in data["vaults"].values():
        path = Path(vault["path"])
        if path == root or (root.is_dir() and path.is_dir() and path.samefile(root)):
            return path
    return None


def _register(app: Path, config: Path, original: bytes | None, data: dict, root: Path) -> None:
    # Obsidian's URI can open registered vaults only. Limit private config writes
    # to the known desktop format and never replace a live or changed registry.
    try:
        with (app / "Contents/Info.plist").open("rb") as f:
            info = plistlib.load(f)
    except (OSError, plistlib.InvalidFileException, ExpatError):
        info = None
    if (not isinstance(info, dict) or info.get("CFBundleIdentifier") != "md.obsidian"
            or not str(info.get("CFBundleShortVersionString", "")).startswith("1.")):
        raise ObsidianError(f"Unsupported Obsidian version. Use 'Open folder as vault' for {root}.")
    _require_closed()
    config.parent.mkdir(parents=True, exist_ok=True)
    vault_id = secrets.token_hex(8)
    while vault_id in data["vaults"]:
        vault_id = secrets.token_hex(8)
    data["vaults"][vault_id] = {"path": str(root), "ts": int(time.time() * 1000), "open": True}
    staged = tempfile.NamedTemporaryFile(dir=config.parent, delete=False)
    path = Path(staged.name)
    try:
        with staged:
            staged.write(json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        if original is not None:
            with tempfile.NamedTemporaryFile(dir=config.parent, prefix="obsidian.json.",
                                             suffix=".bak", delete=False) as backup:
                backup.write(original)
            print(f"Configuration backup: {backup.name}")
        _require_closed()
        if _snapshot(config) != original:
            raise ObsidianError("Obsidian configuration changed. Retry setup.")
        if original is None:
            os.link(path, config)  # Never replace a newly created file.
        else:
            path.replace(config)
    finally:
        path.unlink(missing_ok=True)


def _ensure_index(wiki: WikiStore) -> None:
    if not wiki.index_path.exists():
        wiki.root.mkdir(parents=True, exist_ok=True)
        index = wiki.render_index()
        try:
            with wiki.index_path.open("x", encoding="utf-8") as f:
                f.write(index)
        except FileExistsError:
            pass  # A scheduled digest may have just created the index.
    if not wiki.index_path.is_file():
        raise ObsidianError(f"Cannot use {wiki.index_path} as a note.")


def cmd_obsidian(args) -> int:
    if sys.platform != "darwin":
        print("Obsidian automation requires macOS. Use 'Open folder as vault' for "
              f"{Path(args.wiki_dir).expanduser()}.", file=sys.stderr)
        return 2
    try:
        root = Path(args.wiki_dir).expanduser().resolve()
        wiki = WikiStore(root)
        config = Path.home() / "Library/Application Support/obsidian/obsidian.json"
        app = _app()
        original, data = _read_config(config)
        registered = _registered_path(data, root)
        if args.action == "status":
            print(f"Obsidian:   {app or 'not installed'}")
            print(f"Wiki:       {root}")
            print(f"Registered: {'yes' if registered else 'no'}")
            print(f"Index:      {'ready' if wiki.index_path.is_file() else 'missing'}")
            return 0

        spaces.check_personal_destination(root, Path(args.state_dir), DEFAULT_STATE_DIR)
        if args.action == "setup":
            app = app or _install()
            _ensure_index(wiki)
            if not registered:
                _register(app, config, original, data, root)
                registered = _registered_path(_read_config(config)[1], root)
        if not app or not registered or not wiki.index_path.is_file():
            raise ObsidianError("Obsidian, vault or index missing. Run 'supermemory obsidian setup'.")
        uri = "obsidian://open?path=" + quote(str(registered / "index.md"), safe="")
        if subprocess.run(["/usr/bin/open", "-a", str(app), uri]).returncode:
            raise ObsidianError(f"Could not launch Obsidian. Open {root} as a vault.")
        print(f"Requested Obsidian to open {wiki.index_path}")
        return 0
    except (ObsidianError, OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
