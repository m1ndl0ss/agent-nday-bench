"""Path classification shared by dataset construction and the size limit."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

SOURCE_EXT = {
    ".py",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".go",
    ".rs",
    ".cs",
    ".java",
    ".kt",
    ".rb",
    ".php",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
    ".swift",
    ".sh",
    ".ps1",
}
MANIFESTS = {
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "package.json",
    "cargo.toml",
    "go.mod",
}
LOCKS_AND_DEPS = {
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "uv.lock",
    "cargo.lock",
    "go.sum",
    "bun.lockb",
    "bun.lock",
    "npm-shrinkwrap.json",
}
DOC_EXT = {".md", ".mdx", ".rst", ".txt", ".adoc", ".ipynb"}
TEST_RE = re.compile(
    r"(^|/)(tests?|__tests__|testing|e2e|spec|specs|fixtures|testdata|__mocks__|cassettes)(/|$)"
    r"|(^|/)(test_[^/]+|conftest)\.py$"
    r"|_test\.(py|go|rs)$"
    r"|\.(test|spec|e2e)\.[cm]?[jt]sx?$",
    re.I,
)
DOC_RE = re.compile(r"(^|/)(docs?|documentation|examples?|cookbook|changelog[^/]*|\.changeset)(/|$)", re.I)
CI_RE = re.compile(r"(^|/)(\.github|\.circleci|\.gitlab|\.husky|\.vscode|\.devcontainer)(/|$)")
REQ_RE = re.compile(r"(^|/)requirements[^/]*\.txt$", re.I)


def classify(path: str) -> str:
    """Return one of: source, test, doc, manifest, lock, ci, other."""
    p = PurePosixPath(path)
    name = p.name.lower()
    if CI_RE.search(path):
        return "ci"
    if name in LOCKS_AND_DEPS or REQ_RE.search(path):
        return "lock"
    if TEST_RE.search(path):
        return "test"
    if name in MANIFESTS:
        return "manifest"
    if DOC_RE.search(path) or p.suffix.lower() in DOC_EXT or name.startswith("changelog"):
        return "doc"
    if p.suffix.lower() in SOURCE_EXT:
        return "source"
    return "other"


def is_source(path: str) -> bool:
    return classify(path) == "source"


def package_root(changed_source: list[str], tree: list[str]) -> str:
    """Nearest common ancestor of the changed source files that holds a manifest.

    Returns "" for the repository root. This is the directory the model is
    pointed at, so a monorepo sub-package is audited on its own.
    """
    manifest_dirs = {
        str(PurePosixPath(t).parent) for t in tree if "/" in t and PurePosixPath(t).name.lower() in MANIFESTS
    }
    parts_list = [PurePosixPath(p).parent.parts for p in changed_source]
    common: list[str] = []
    for level in zip(*parts_list, strict=False):
        if len(set(level)) == 1:
            common.append(level[0])
        else:
            break
    while common:
        cand = "/".join(common)
        if cand in manifest_dirs:
            return cand
        common.pop()
    return ""
