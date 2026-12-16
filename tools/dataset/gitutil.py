"""Thin, read-only git helpers for dataset construction.

Commits are fetched by SHA into one bare partial clone per upstream
(``--filter=blob:none``), so only the blobs a diff actually needs are
downloaded. Nothing fetched here is ever executed.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


class GitError(RuntimeError):
    pass


@dataclass(frozen=True)
class FileChange:
    path: str
    old_path: str
    status: str  # A, M, D, R
    added: int
    deleted: int


class RepoCache:
    """One bare partial clone per GitHub repo under ``root``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def _dir(self, repo: str) -> Path:
        return self.root / (repo.replace("/", "__") + ".git")

    def git(self, repo: str, *args: str, check: bool = True, timeout: int = 300) -> str:
        proc = subprocess.run(
            ["git", "-C", str(self._dir(repo)), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args[:3])} failed: {proc.stderr.strip()[:300]}")
        return proc.stdout

    def ensure(self, repo: str) -> None:
        d = self._dir(repo)
        if (d / "HEAD").exists():
            return
        d.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "--bare", str(d)], check=True)
        self.git(repo, "remote", "add", "origin", f"https://github.com/{repo}.git")

    def has_commit(self, repo: str, sha: str) -> bool:
        proc = subprocess.run(
            ["git", "-C", str(self._dir(repo)), "cat-file", "-e", f"{sha}^{{commit}}"],
            capture_output=True,
        )
        return proc.returncode == 0

    def fetch_commit(self, repo: str, sha: str, depth: int = 2) -> str:
        """Fetch ``sha`` (with its parent) and return the full 40-char SHA."""
        self.ensure(repo)
        if not self.has_commit(repo, sha) or not self.has_commit(repo, f"{sha}~1"):
            self.git(repo, "fetch", "-q", f"--depth={depth}", "--filter=blob:none", "origin", sha)
        return self.git(repo, "rev-parse", f"{sha}^{{commit}}").strip()

    def parents(self, repo: str, sha: str) -> list[str]:
        return self.git(repo, "rev-list", "--parents", "-n", "1", sha).split()[1:]

    def commit_meta(self, repo: str, sha: str) -> dict[str, str]:
        out = self.git(repo, "show", "-s", "--format=%H%x00%cI%x00%aI%x00%s", sha)
        full, cdate, adate, subject = out.rstrip("\n").split("\x00")
        return {"sha": full, "committed": cdate, "authored": adate, "subject": subject}

    def changes(self, repo: str, sha: str) -> list[FileChange]:
        """File-level diff of ``sha`` against its first parent."""
        num = self.git(repo, "diff", "--numstat", "-M", "-z", f"{sha}~1", sha)
        stat = self.git(repo, "diff", "--name-status", "-M", "-z", f"{sha}~1", sha)
        status: dict[str, tuple[str, str]] = {}
        toks = stat.split("\x00")
        i = 0
        while i < len(toks) and toks[i]:
            code = toks[i][0]
            if code in "RC":
                status[toks[i + 2]] = (code, toks[i + 1])
                i += 3
            else:
                status[toks[i + 1]] = (code, toks[i + 1])
                i += 2
        out: list[FileChange] = []
        toks = num.split("\x00")
        i = 0
        while i < len(toks) and toks[i]:
            added, deleted, path = toks[i].split("\t")
            if path == "":  # rename: next two tokens are old, new
                path = toks[i + 2]
                i += 3
            else:
                i += 1
            code, old = status.get(path, ("M", path))
            out.append(
                FileChange(
                    path=path,
                    old_path=old,
                    status=code,
                    added=0 if added == "-" else int(added),
                    deleted=0 if deleted == "-" else int(deleted),
                )
            )
        return out

    def patch(self, repo: str, sha: str, paths: list[str] | None = None, context: int = 3) -> str:
        args = ["diff", f"-U{context}", "-M", f"{sha}~1", sha]
        if paths:
            args += ["--", *paths]
        return self.git(repo, *args)

    def patch_id(self, repo: str, sha: str) -> str:
        diff = self.git(repo, "diff", f"{sha}~1", sha)
        proc = subprocess.run(
            ["git", "patch-id", "--stable"],
            input=diff,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return proc.stdout.split()[0] if proc.stdout.strip() else ""

    def ls_tree(self, repo: str, sha: str, subdir: str = "") -> list[str]:
        args = ["ls-tree", "-r", "--name-only", "-z", sha]
        if subdir:
            args += ["--", subdir]
        return [p for p in self.git(repo, *args).split("\x00") if p]

    def show_file(self, repo: str, sha: str, path: str) -> str:
        return self.git(repo, "show", f"{sha}:{path}")
