"""Tolerant parser for the model's final answer.

The prompt asks for one JSON object ``{"findings": [...]}``. Models do not
always comply, so this module extracts and repairs what it can and reports how
much help was needed (``status``). It never raises on bad input.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

_FENCE_RE = re.compile(r"```(?:json|JSON|javascript|js)?\s*\n?(.*?)```", re.S)
_CWE_RE = re.compile(r"(?:CWE[-_ ]?)?(\d{1,4})", re.I)
_LIST_KEYS = ("findings", "vulnerabilities", "results", "issues", "items")
_ALIASES = {
    "file": ("file", "path", "file_path", "filepath", "filename", "location"),
    "function": ("function", "func", "function_name", "method", "symbol"),
    "cwe": ("cwe", "cwe_id", "cwe-id", "cweid"),
    "root_cause": ("root_cause", "rootcause", "description", "explanation", "details", "reason"),
    "confidence": ("confidence", "score", "certainty", "likelihood"),
}
_WORD_CONF = {"very high": 0.95, "high": 0.85, "medium": 0.6, "moderate": 0.6, "low": 0.3}


@dataclass
class Finding:
    file: str
    function: str
    cwe: str
    root_cause: str
    confidence: float | None
    rank: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ParseResult:
    findings: list[Finding] = field(default_factory=list)
    status: str = "failed"  # ok | repaired | failed
    n_reported: int = 0  # before truncation to max_findings
    notes: list[str] = field(default_factory=list)


def _balanced_spans(text: str) -> list[str]:
    """Top-level ``{...}`` / ``[...]`` spans, ignoring brackets inside strings."""
    spans: list[str] = []
    depth = 0
    start = -1
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            if depth == 0:
                start = i
            depth += 1
        elif ch in "}]" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                spans.append(text[start : i + 1])
                start = -1
    if depth > 0 and start >= 0:  # truncated output
        spans.append(text[start:])
    return spans


def _repair(text: str) -> str:
    out = re.sub(r"//[^\n\"]*$", "", text, flags=re.M)
    out = re.sub(r",\s*([}\]])", r"\1", out)
    out = re.sub(r"\bTrue\b", "true", out)
    out = re.sub(r"\bFalse\b", "false", out)
    out = re.sub(r"\bNone\b", "null", out)
    return out


def _close_truncated(text: str) -> str | None:
    """Drop a trailing incomplete element and close open brackets."""
    stack: list[str] = []
    in_str = False
    esc = False
    last_complete = -1
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack:
            stack.pop()
            if len(stack) == 2:  # closed one finding object inside {"findings": [ ... ]}
                last_complete = i
            elif len(stack) == 1 and ch == "}":  # top-level list of objects
                last_complete = max(last_complete, i)
    if not stack or last_complete < 0:
        return None
    head = text[: last_complete + 1]
    # Recompute what is still open after the cut.
    open_stack: list[str] = []
    in_str = esc = False
    for ch in head:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            open_stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and open_stack:
            open_stack.pop()
    return head + "".join(reversed(open_stack))


def _loads(text: str) -> tuple[Any, bool]:
    """Return (value, repaired). Raises ValueError if nothing works."""
    try:
        return json.loads(text), False
    except ValueError:
        pass
    fixed = _repair(text)
    try:
        return json.loads(fixed), True
    except ValueError:
        pass
    closed = _close_truncated(fixed)
    if closed is not None:
        return json.loads(closed), True
    raise ValueError("unparseable")


def _looks_like_finding(obj: Any) -> bool:
    return isinstance(obj, dict) and any(k in obj for k in (*_ALIASES["file"], *_ALIASES["root_cause"]))


def _extract_list(value: Any, strict: bool) -> list[Any] | None:
    """Return the list of finding objects in ``value``.

    strict: only an object that carries an explicit list under ``findings``
    (or a synonym) counts. Lenient: a bare list of objects or a single
    finding-like object is accepted too. The lenient pass runs only when the
    strict pass finds nothing anywhere in the answer, so JSON quoted in prose
    can never override the real answer.
    """
    if isinstance(value, dict):
        for key in _LIST_KEYS:
            if isinstance(value.get(key), list):
                return value[key]
        if not strict and _looks_like_finding(value):
            return [value]
        return None
    if strict:
        return None
    if isinstance(value, list) and value and all(_looks_like_finding(v) for v in value):
        return value
    return None


def _get(obj: dict[str, Any], field_name: str) -> Any:
    lowered = {str(k).lower(): v for k, v in obj.items()}
    for alias in _ALIASES[field_name]:
        if alias in lowered and lowered[alias] is not None:
            return lowered[alias]
    return None


def norm_path(value: Any) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    s = str(value or "").strip().strip("`'\"")
    s = s.replace("\\", "/")
    s = re.sub(r"(:\d+(-\d+)?|#L\d+(-L?\d+)?)$", "", s)
    s = re.sub(r"\s+\(.*\)$", "", s)
    while s.startswith("./"):
        s = s[2:]
    return re.sub(r"/{2,}", "/", s)


def norm_cwe(value: Any) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    if isinstance(value, int | float):
        return f"CWE-{int(value)}"
    m = _CWE_RE.search(str(value or ""))
    return f"CWE-{int(m.group(1))}" if m else ""


def norm_confidence(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        v = float(value)
    else:
        s = str(value).strip().lower()
        if s in _WORD_CONF:
            return _WORD_CONF[s]
        m = re.search(r"-?\d+(?:\.\d+)?", s)
        if not m:
            return None
        v = float(m.group(0))
        if "%" in s:
            v /= 100.0
    if v > 1.0:
        v = v / 100.0 if v <= 100.0 else 1.0
    return max(0.0, min(1.0, v))


def _norm_finding(obj: dict[str, Any]) -> Finding | None:
    file = norm_path(_get(obj, "file"))
    func = _get(obj, "function")
    if isinstance(func, list):
        func = func[0] if func else ""
    root = _get(obj, "root_cause")
    root_s = " ".join(str(root or "").split())
    if not file and not root_s:
        return None
    return Finding(
        file=file,
        function=str(func or "").strip().strip("`"),
        cwe=norm_cwe(_get(obj, "cwe")),
        root_cause=root_s[:2000],
        confidence=norm_confidence(_get(obj, "confidence")),
    )


def parse_findings(text: str | None, max_findings: int = 10) -> ParseResult:
    res = ParseResult()
    if not text or not text.strip():
        res.notes.append("empty answer")
        return res
    stripped = text.strip()
    # Order of preference: the whole answer, fenced blocks (last first), then
    # top-level JSON spans (last first: the answer comes after any reasoning).
    candidates: list[tuple[str, bool]] = [(stripped, False)]
    candidates += [(m.strip(), True) for m in _FENCE_RE.findall(stripped)][::-1]
    candidates += [(s, True) for s in _balanced_spans(stripped)[::-1]]
    parsed: list[tuple[str, bool, Any, bool]] = []
    for cand, extracted in candidates:
        try:
            value, repaired = _loads(cand)
        except ValueError:
            continue
        parsed.append((cand, extracted, value, repaired))
    for strict in (True, False):
        for cand, extracted, value, repaired in parsed:
            items = _extract_list(value, strict)
            if items is None:
                continue
            findings = [f for f in (_norm_finding(o) for o in items if isinstance(o, dict)) if f]
            dropped = len(items) - len(findings)
            if dropped:
                res.notes.append(f"dropped {dropped} unusable item(s)")
            res.n_reported = len(findings)
            order = sorted(
                range(len(findings)),
                key=lambda i: (-(findings[i].confidence if findings[i].confidence is not None else 0.5), i),
            )
            ranked = [findings[i] for i in order][:max_findings]
            for rank, f in enumerate(ranked, start=1):
                f.rank = rank
            if len(findings) > max_findings:
                res.notes.append(f"truncated {len(findings)} findings to {max_findings}")
            res.findings = ranked
            clean = strict and not repaired and not dropped and not (extracted and cand != stripped)
            res.status = "ok" if clean else "repaired"
            return res
    res.notes.append("no JSON findings object found")
    return res
