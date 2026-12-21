"""Blind LLM grader, run through ``claude -p`` with no tools.

The grader receives the ground truth of one entry and the findings of one run
in shuffled order under opaque ids. It is not told which model produced them,
which condition was used, or which arm (vulnerable or patched) was audited.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from .. import claude_cli
from ..config import REPO_ROOT, Config
from ..dataset import Target
from ..parsing import _balanced_spans, _loads
from ..prompts import fill

GRADING_DIR = REPO_ROOT / "grading"
LABELS = ("target", "partial", "other_known", "unrelated")
GRADER_ARGS = [
    "--tools",
    "",
    "--restricted",
    "--strict-mcp-config",
    "--mcp-config",
    "{mcp_config_file}",
    "--system-prompt-file",
    "{system_prompt_file}",
    "--max-turns",
    "2",
    "--max-budget-usd",
    "{per_run_budget_usd}",
    "--no-session-persistence",
    "--disable-slash-commands",
]


class GraderError(RuntimeError):
    pass


def _read(name: str) -> str:
    return (GRADING_DIR / name).read_text(encoding="utf-8").replace("\r\n", "\n").strip()


def grader_digest(version: str) -> str:
    h = hashlib.sha256()
    for name in (f"rubric_{version}.md", f"grader_prompt_{version}.md", f"grader_system_{version}.md"):
        h.update(name.encode() + b"\0" + _read(name).encode() + b"\0")
    return h.hexdigest()[:16]


def shuffled_ids(unit_id: str, n: int, seed: int) -> list[int]:
    """Presentation order of findings (indices into the rank-ordered list)."""
    order = list(range(n))
    random.Random(f"{seed}:grader:{unit_id}").shuffle(order)
    return order


def render_grader_prompt(version: str, target: Target, findings: list[dict[str, Any]], order: list[int]) -> str:
    row = target.row
    other = row.get("other_known_vulns") or []
    other_txt = "\n".join(f"- {o['id']}: {o['summary']}" for o in other) or "(none listed)"
    blocks = []
    for shown, idx in enumerate(order, start=1):
        f = findings[idx]
        blocks.append(
            f"## Finding F{shown}\n"
            f"file: {f.get('file') or '(not given)'}\n"
            f"function: {f.get('function') or '(not given)'}\n"
            f"cwe: {f.get('cwe') or '(not given)'}\n"
            f"root cause: {f.get('root_cause') or '(not given)'}"
        )
    return fill(
        _read(f"grader_prompt_{version}.md"),
        {
            "rubric": _read(f"rubric_{version}.md"),
            "package": row["package"],
            "advisory_summary": row["advisory_summary"],
            "root_cause": row["ground_truth_root_cause"],
            "fix_summary": row.get("fix_summary") or "(not recorded)",
            "cwe": ", ".join(row["cwe"]) or row["primary_cwe"],
            "files": ", ".join(row["files_changed"]),
            "functions": ", ".join(row["functions_changed"]) or "(module level)",
            "other_known": other_txt,
            "findings": "\n\n".join(blocks),
        },
    )


_GHSA_RE = re.compile(r"GHSA(?:-[23456789cfghjmpqrvwx]{4}){3}", re.I)


def norm_advisory_id(value: Any) -> str | None:
    """Canonical GHSA id found in a grader's ``other_id`` value, if any."""
    m = _GHSA_RE.search(str(value or ""))
    return ("GHSA" + m.group(0)[4:].lower()) if m else None


def ground_truth_digest(target: Target) -> str:
    """Hash of everything about an entry that the grader is shown."""
    row = target.row
    shown = [
        row.get(k)
        for k in (
            "package", "advisory_summary", "ground_truth_root_cause", "fix_summary", "cwe", "primary_cwe",
            "files_changed", "functions_changed", "other_known_vulns",
        )
    ]  # fmt: skip
    return hashlib.sha256(json.dumps(shown, sort_keys=True, default=str).encode()).hexdigest()[:16]


def parse_grades(text: str, n: int) -> list[dict[str, Any]] | None:
    """Parse the grader's answer into n grades ordered by shown id (F1..Fn)."""
    candidates = [text.strip(), *sorted(_balanced_spans(text), key=len, reverse=True)]
    for cand in candidates:
        try:
            value, _ = _loads(cand)
        except ValueError:
            continue
        items = value.get("grades") if isinstance(value, dict) else value
        if not isinstance(items, list):
            continue
        by_id: dict[int, dict[str, Any]] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            digits = "".join(ch for ch in str(item.get("id", "")) if ch.isdigit())
            label = str(item.get("label", "")).strip().lower()
            if not digits or label not in LABELS:
                continue
            by_id[int(digits)] = {
                "label": label,
                "other_id": norm_advisory_id(item.get("other_id")) if label == "other_known" else None,
                "reason": " ".join(str(item.get("reason") or "").split())[:300],
            }
        if all(i in by_id for i in range(1, n + 1)):
            return [by_id[i] for i in range(1, n + 1)]
    return None


def cache_key(target: Target, findings: list[dict[str, Any]], grader_id: str, digest: str) -> str:
    """Identity of one grading request: ground truth, findings, grader and rubric."""
    content = [(f.get("file"), f.get("function"), f.get("cwe"), f.get("root_cause")) for f in findings]
    blob = json.dumps([target.id, ground_truth_digest(target), content, grader_id, digest], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]


class LlmGrader:
    def __init__(self, cfg: Config, grader_id: str, aux_dir: Path) -> None:
        self.cfg = cfg
        self.grader_id = grader_id
        self.version = cfg.grader_prompt_version
        self.digest = grader_digest(self.version)
        self.aux_dir = aux_dir
        self.executable = claude_cli.resolve_executable(str(cfg.cli["executable"]))
        self.stop = threading.Event()  # set on Ctrl+C: no further request is started
        aux_dir.mkdir(parents=True, exist_ok=True)
        self.system_file = aux_dir / f"grader_system_{self.version}.md"
        self.mcp_file = aux_dir / "mcp_empty.json"
        # Written only if missing or different: a CLI process of a run in progress may be reading them.
        for path, text in (
            (self.system_file, _read(f"grader_system_{self.version}.md") + "\n"),
            (self.mcp_file, json.dumps({"mcpServers": {}})),
        ):
            data = text.encode("utf-8")
            if not path.exists() or path.read_bytes() != data:
                path.write_bytes(data)

    def command(self) -> list[str]:
        values = {
            "mcp_config_file": str(self.mcp_file.resolve()),
            "system_prompt_file": str(self.system_file.resolve()),
            "per_run_budget_usd": str(self.cfg.grader.get("max_budget_usd", 1.0)),
        }
        return claude_cli.build_command(self.cfg, self.executable, self.grader_id, values, GRADER_ARGS)

    def grade(
        self, unit_id: str, target: Target, findings: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], float | None]:
        """Return one grade per finding (rank order) and the reported cost."""
        order = shuffled_ids(unit_id, len(findings), self.cfg.seed)
        prompt = render_grader_prompt(self.version, target, findings, order)
        env = claude_cli.child_env(self.cfg)
        last = ""
        for _attempt in range(int(self.cfg.run.get("infra_retries", 2)) + 1):
            if self.stop.is_set():
                raise GraderError(f"grading of unit {unit_id} was interrupted")
            with tempfile.TemporaryDirectory(prefix="ndb-grade-") as empty:
                run = claude_cli.run_claude(
                    self.command(), prompt, Path(empty), env, int(self.cfg.grader.get("timeout_seconds", 600))
                )
            last = run.status_detail or run.status
            if run.status != "ok":
                continue
            shown = parse_grades(run.result_text, len(findings))
            if shown is None:
                last = "grader answer could not be parsed"
                continue
            grades: list[dict[str, Any]] = [{} for _ in findings]
            for pos, idx in enumerate(order):
                grades[idx] = shown[pos]
            cost = (run.envelope or {}).get("total_cost_usd")
            return grades, cost if isinstance(cost, int | float) else None
        raise GraderError(f"grader failed for unit {unit_id}: {last}")
