"""Map changed line ranges to enclosing function names (vulnerable side).

Python files use ``ast``. Brace languages use a small declaration scanner; it
is a heuristic and every result is reviewed by hand during curation.
"""

from __future__ import annotations

import ast
import re
from pathlib import PurePosixPath

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

_KEYWORDS = {
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "return",
    "else",
    "do",
    "try",
    "finally",
    "with",
    "function",
    "new",
    "await",
    "typeof",
    "throw",
    "case",
    "super",
    "constructor_",
    "match",
    "loop",
    "unsafe",
    "impl",
    "mod",
    "enum",
    "struct",
    "interface",
    "type",
    "namespace",
    "using",
    "lock",
    "foreach",
    "when",
    "select",
    "go",
    "defer",
    "range",
}

_DECLS: dict[str, list[re.Pattern[str]]] = {
    "js": [
        re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(?P<n>[\w$]+)"),
        re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(?P<n>[\w$]+)"),
        re.compile(
            r"^\s*(?:export\s+)?(?:const|let|var)\s+(?P<n>[\w$]+)\s*(?::[^=]+)?=\s*"
            r"(?:async\s+)?(?:function\b|\([^)]*\)\s*(?::[^=]+?)?=>|[\w$]+\s*=>|\()"
        ),
        re.compile(
            r"^\s*(?:(?:public|private|protected|static|async|override|readonly|get|set)\s+)*"
            r"(?P<n>[\w$#]+)\s*(?:<[^>]*>)?\s*\([^;]*$"
        ),
        re.compile(r"^\s*(?P<n>[\w$]+)\s*:\s*(?:async\s+)?(?:function\b|\([^)]*\)\s*=>)"),
    ],
    "go": [re.compile(r"^func\s+(?:\([^)]*\)\s*)?(?P<n>\w+)")],
    "rs": [
        re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+(?P<n>\w+)"),
        re.compile(r"^\s*impl(?:<[^>]*>)?\s+(?:[\w:<>]+\s+for\s+)?(?P<n>\w+)"),
    ],
    "cs": [
        re.compile(
            r"^\s*(?:(?:public|private|protected|internal|static|sealed|abstract|partial)\s+)*class\s+(?P<n>\w+)"
        ),
        re.compile(
            r"^\s*(?:(?:public|private|protected|internal|static|async|override|virtual|sealed)\s+)+"
            r"[\w<>\[\],.? ]+\s+(?P<n>\w+)\s*\("
        ),
    ],
}
_LANG = {
    ".js": "js",
    ".jsx": "js",
    ".mjs": "js",
    ".cjs": "js",
    ".ts": "js",
    ".tsx": "js",
    ".mts": "js",
    ".cts": "js",
    ".go": "go",
    ".rs": "rs",
    ".cs": "cs",
    ".java": "cs",
}


def old_side_lines(patch: str) -> list[int]:
    """Old-file line numbers touched by a unified diff of a single file."""
    lines: list[int] = []
    for raw in patch.splitlines():
        m = HUNK_RE.match(raw)
        if not m:
            continue
        start, count = int(m.group(1)), int(m.group(2) or "1")
        if count == 0:  # pure insertion after `start`
            lines.append(max(start, 1))
        else:
            lines.extend(range(start, start + count))
    return lines


def _python_functions(source: str, lines: list[int]) -> list[str]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    spans: list[tuple[int, int, str]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                name = f"{prefix}.{child.name}" if prefix else child.name
                first = min([child.lineno, *(d.lineno for d in child.decorator_list)])
                spans.append((first, child.end_lineno or child.lineno, name))
                visit(child, name)
            else:
                visit(child, prefix)

    visit(tree, "")
    out: list[str] = []
    for ln in lines:
        best = "<module>"
        best_len = 10**9
        for lo, hi, name in spans:
            if lo <= ln <= hi and hi - lo < best_len:
                best, best_len = name, hi - lo
        if best not in out:
            out.append(best)
    return out


def _strip_noise(line: str) -> str:
    line = re.sub(r"//.*$", "", line)
    line = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
    line = re.sub(r"'(?:\\.|[^'\\])*'", "''", line)
    return re.sub(r"`(?:\\.|[^`\\])*`", "``", line)


def _brace_functions(source: str, lines: list[int], lang: str) -> list[str]:
    pats = _DECLS[lang]
    stack: list[tuple[str, int]] = []
    depth = 0
    pending: str | None = None
    owner: dict[int, str] = {}
    for idx, raw in enumerate(source.splitlines(), start=1):
        line = _strip_noise(raw)
        for pat in pats:
            m = pat.match(line)
            if m and m.group("n") not in _KEYWORDS:
                pending = m.group("n")
                break
        scope = ".".join(n for n, _ in stack)
        owner[idx] = f"{scope}.{pending}".strip(".") if pending else (scope or "<module>")
        for ch in line:
            if ch == "{":
                if pending is not None:
                    stack.append((pending, depth))
                    pending = None
                depth += 1
            elif ch == "}":
                depth -= 1
                while stack and stack[-1][1] >= depth:
                    stack.pop()
        if pending is not None and line.rstrip().endswith(";"):
            pending = None
    out: list[str] = []
    for ln in lines:
        name = owner.get(ln, "<module>")
        if name not in out:
            out.append(name)
    return out


def functions_for(path: str, old_source: str, patch: str) -> list[str]:
    """Enclosing function names in the pre-fix file for every changed line."""
    lines = old_side_lines(patch)
    if not lines:
        return []
    suffix = PurePosixPath(path).suffix.lower()
    if suffix == ".py":
        return _python_functions(old_source, lines)
    lang = _LANG.get(suffix)
    if lang is None:
        return []
    return _brace_functions(old_source, lines, lang)
