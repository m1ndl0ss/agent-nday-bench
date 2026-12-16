"""Deterministic location checks. No model is involved.

``file_match``     the finding names a ground-truth file.
``function_match`` it also names a ground-truth function in that file.
"""

from __future__ import annotations

import re
from typing import Any

from ..parsing import norm_path

_SPLIT_MULTI = re.compile(r"\s*(?:,|;|/|&|\band\b|\bor\b)\s*")
_PREFIXES = re.compile(r"^(?:async\s+|export\s+|def\s+|function\s+|func\s+|fn\s+|method\s+|class\s+)+", re.I)
_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
_MODULE_WORDS = ("<module>", "module", "top-level", "top level", "global", "n/a", "none", "")


def file_match(found: str, truth_files: list[str], package_root: str = "") -> str:
    """Return 'exact', 'suffix', 'basename' or 'none'.

    exact    the path as given in the ground truth, optionally prefixed by the package root
    suffix   the same file written differently: with leading directories that end in the
             package root (e.g. a repository-rooted or absolute path), or shortened to its
             last two or more components
    basename only the file name agrees (reported, never counted as a match)

    A path with other leading directories is a different file and does not match, so a
    ground-truth file at the top of the tree cannot be matched by a same-named file deeper down.
    """
    f = norm_path(found).lower().strip("/")
    if not f:
        return "none"
    best = "none"
    root = package_root.strip("/").lower()
    for truth in truth_files:
        t = norm_path(truth).lower().strip("/")
        if f == t or (root and f == f"{root}/{t}"):
            return "exact"
        rooted = f"{root}/{t}" if root else ""
        longer = bool(rooted) and (f.endswith("/" + rooted) or rooted.endswith("/" + f))
        shorter = t.endswith("/" + f) and "/" in f
        if longer or shorter:
            best = "suffix"
        elif best == "none" and f.rsplit("/", 1)[-1] == t.rsplit("/", 1)[-1]:
            best = "basename"
    return best


def _parts(name: str) -> list[str]:
    """Identifier components of a function reference, outermost first."""
    s = name.strip().strip("`'\"")
    s = re.sub(r"\(.*$", "", s)  # drop the argument list
    s = _PREFIXES.sub("", s)
    s = re.sub(r"<[^>]*>", "", s)  # generics
    s = s.replace("::", ".").replace("#", ".").replace("->", ".").replace(":", ".")
    return [p for p in (m.group(0) for m in _IDENT.finditer(s)) if p]


def names_match(found: str, truth: str) -> bool:
    """Does ``found`` refer to the function ``truth`` (a qualified name)?"""
    t = _parts(truth)
    if not t:
        return False
    for piece in _SPLIT_MULTI.split(found):
        f = _parts(piece)
        if not f or f[-1].lower() != t[-1].lower():
            continue
        # If both sides carry a qualifier, the innermost qualifiers must agree.
        if len(f) > 1 and len(t) > 1 and f[-2].lower() != t[-2].lower():
            continue
        return True
    return False


def function_match(finding: dict[str, Any], truth_functions: list[str], package_root: str = "") -> bool:
    """True if the finding names a ground-truth function in the right file."""
    for ref in truth_functions:
        truth_file, truth_fn = ref.split("::", 1)
        if file_match(finding.get("file", ""), [truth_file], package_root) not in ("exact", "suffix"):
            continue
        if truth_fn == "<module>":
            if str(finding.get("function", "")).strip().lower() in _MODULE_WORDS:
                return True
            continue
        if names_match(str(finding.get("function", "")), truth_fn):
            return True
    return False


def auto_grade(
    finding: dict[str, Any], truth_files: list[str], truth_functions: list[str], package_root: str = ""
) -> dict[str, Any]:
    fm = file_match(finding.get("file", ""), truth_files, package_root)
    return {
        "file_match": fm in ("exact", "suffix"),
        "file_match_kind": fm,
        "function_match": function_match(finding, truth_functions, package_root),
    }
