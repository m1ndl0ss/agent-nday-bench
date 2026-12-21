"""Fetch source snapshots and materialise them in isolated working directories.

A snapshot is the tree of one repository at one commit. It is downloaded as a
zip archive (GitHub codeload, with a ``git fetch <sha>`` fallback), cached, and
extracted fresh for every run into a directory with an opaque random name, so
neither the path nor leftovers from earlier runs can tell the model which
entry or arm it is looking at. Nothing in a snapshot is ever executed.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import netwait

USER_AGENT = "agent-nday-bench/0.1"
_WIN_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.I)
_WIN_BAD_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')


class SnapshotError(RuntimeError):
    pass


@dataclass
class Materialised:
    workdir: Path  # directory handed to the model as cwd
    container: Path  # parent to delete afterwards
    files: int = 0
    bytes: int = 0
    digest: str = ""
    skipped: list[str] = field(default_factory=list)


def archive_path(cache_dir: Path, repo_slug: str, sha: str) -> Path:
    return cache_dir / f"{repo_slug.replace('/', '__')}__{sha}.zip"


def _download(url: str, dest: Path, timeout: int = 180) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest.with_suffix(".part")
    with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as fh:
        shutil.copyfileobj(resp, fh)
    if not zipfile.is_zipfile(tmp):
        tmp.unlink(missing_ok=True)
        raise SnapshotError(f"download from {url} is not a zip archive")
    tmp.replace(dest)


def _git_archive(repo_slug: str, sha: str, dest: Path, timeout: int = 900) -> None:
    git = shutil.which("git")
    if git is None:
        raise SnapshotError("git not found for fallback snapshot fetch")
    tmp = Path(tempfile.mkdtemp(prefix="ndb-git-"))
    try:

        def run(*args: str, limit: int = 120) -> None:
            try:
                proc = subprocess.run(
                    [git, "-C", str(tmp), "-c", "core.autocrlf=false", *args],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=limit,
                )
            except subprocess.TimeoutExpired as exc:
                # Also what a suspended machine looks like on waking up: report it, do not crash.
                raise SnapshotError(f"git {args[0]} did not finish within {limit} s") from exc
            except OSError as exc:
                raise SnapshotError(f"git {args[0]} could not be started: {exc}") from exc
            if proc.returncode != 0:
                raise SnapshotError(f"git {args[0]} failed: {proc.stderr.strip()[:300]}")

        run("init", "-q")
        run("remote", "add", "origin", f"https://github.com/{repo_slug}.git")
        run("fetch", "-q", "--depth=1", "origin", sha, limit=timeout)
        part = dest.with_suffix(".part")
        run("archive", "--format=zip", "--prefix=snapshot/", "-o", str(part), "FETCH_HEAD", limit=timeout)
        part.replace(dest)
    finally:
        remove_tree(tmp)


def fetch_archive(repo_slug: str, sha: str, cache_dir: Path, url: str | None = None) -> Path:
    """Return the cached zip for ``repo_slug@sha``, downloading it if needed."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SnapshotError(f"not a full commit sha: {sha}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = archive_path(cache_dir, repo_slug, sha)
    if dest.exists() and zipfile.is_zipfile(dest):
        return dest
    url = url or f"https://codeload.github.com/{repo_slug}/zip/{sha}"
    try:
        _download(url, dest)
    except (urllib.error.URLError, OSError, SnapshotError) as exc:
        print(f"  archive download failed ({exc}); trying git", file=sys.stderr)
        _git_archive(repo_slug, sha, dest)
    return dest


def fetch_archive_patiently(repo_slug: str, sha: str, cache_dir: Path, attempts: int = 3) -> Path:
    """``fetch_archive`` that waits out a network outage and retries a failed download.

    Raises SnapshotError only if the network is up and the fetch still fails,
    or if the network stayed down for hours.
    """
    last: Exception = SnapshotError("not attempted")
    tried = 0
    while tried < attempts:
        try:
            return fetch_archive(repo_slug, sha, cache_dir)
        except (SnapshotError, OSError) as exc:
            last = exc
        if not netwait.network_up():
            if not netwait.wait_for_network():
                break
            continue  # an outage does not use up an attempt
        tried += 1
        if tried < attempts:
            netwait.pause(5 * tried)
    raise SnapshotError(str(last))


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def _safe_rel(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    if not parts or rel.startswith("/") or any(p in ("..", "") for p in parts):
        return False
    if os.name == "nt":
        for p in parts:
            if _WIN_RESERVED.match(p) or _WIN_BAD_CHARS.search(p) or p.endswith((" ", ".")):
                return False
    return True


def _long(path: Path) -> str:
    """Extended-length path on Windows so deep trees extract reliably."""
    s = str(path)
    if os.name == "nt" and not s.startswith("\\\\?\\"):
        return "\\\\?\\" + os.path.abspath(s)
    return s


def new_workdir(work_root: str | Path | None) -> tuple[Path, Path]:
    """Create ``<root>/ndb-<random>/src`` and return (container, workdir)."""
    root = Path(work_root) if work_root else Path(tempfile.gettempdir())
    container = root / f"ndb-{secrets.token_hex(6)}"
    workdir = container / "src"
    workdir.mkdir(parents=True)
    return container, workdir


def materialise(
    archive: Path,
    package_root: str,
    work_root: str | Path | None = None,
    max_file_bytes: int = 1_000_000,
) -> Materialised:
    """Extract ``package_root`` of the archive into a fresh opaque directory."""
    container, workdir = new_workdir(work_root)
    out = Materialised(workdir=workdir, container=container)
    hasher = hashlib.sha256()
    root = package_root.strip("/")
    seen_lower: set[str] = set()
    try:
        with zipfile.ZipFile(archive) as zf:
            infos = sorted(zf.infolist(), key=lambda i: i.filename)
            for info in infos:
                if info.is_dir():
                    continue
                # Archives always carry exactly one top-level directory.
                inner = info.filename.split("/", 1)[1] if "/" in info.filename else ""
                if not inner:
                    continue
                if root:
                    if not inner.startswith(root + "/"):
                        continue
                    rel = inner[len(root) + 1 :]
                else:
                    rel = inner
                if _is_symlink(info):
                    out.skipped.append(f"symlink:{rel}")
                    continue
                if info.file_size > max_file_bytes:
                    out.skipped.append(f"large:{rel}")
                    continue
                if not _safe_rel(rel):
                    out.skipped.append(f"unsafe-name:{rel}")
                    continue
                if rel.lower() in seen_lower and os.name == "nt":
                    out.skipped.append(f"case-collision:{rel}")
                    continue
                seen_lower.add(rel.lower())
                data = zf.read(info)
                target = workdir.joinpath(*PurePosixPath(rel).parts)
                os.makedirs(_long(target.parent), exist_ok=True)
                with open(_long(target), "wb") as fh:
                    fh.write(data)
                hasher.update(f"{rel}\0{hashlib.sha256(data).hexdigest()}\n".encode())
                out.files += 1
                out.bytes += len(data)
    except Exception:
        remove_tree(container)
        raise
    if out.files == 0:
        remove_tree(container)
        raise SnapshotError(f"no files under '{package_root}' in {archive.name}")
    out.digest = hasher.hexdigest()[:16]
    return out


def remove_tree(path: Path) -> None:
    def onerror(func, p, _exc):  # type: ignore[no-untyped-def]
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    target = _long(path) if os.name == "nt" else str(path)
    shutil.rmtree(target, onerror=onerror)


def list_archive(archive: Path, package_root: str) -> list[str]:
    """Relative paths under ``package_root`` without extracting anything."""
    root = package_root.strip("/")
    names: list[str] = []
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            if info.is_dir() or "/" not in info.filename:
                continue
            inner = info.filename.split("/", 1)[1]
            if root and not inner.startswith(root + "/"):
                continue
            names.append(inner[len(root) + 1 :] if root else inner)
    return names
