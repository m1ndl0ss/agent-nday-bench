"""Run diagnostics for `run.py status`: are the models actually reading the code,
were tool calls denied, was anything excluded, and what would the full run cost?

Read-only. Nothing here affects how units are run or scored.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from .claude_cli import parse_envelope
from .config import Config
from .metrics import is_excluded
from .plan import Unit

Key = tuple[str, str]  # (model_key, condition)


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def health_rows(cfg: Config, runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per model and condition, in config order."""
    groups: dict[Key, list[dict[str, Any]]] = {}
    for r in runs:
        groups.setdefault((r["model_key"], r["condition"]), []).append(r)
    rows = []
    for m in cfg.models:
        for cond in cfg.run["conditions"]:
            rs = groups.get((m.key, cond))
            if not rs:
                continue
            turns = [float(r["num_turns"]) for r in rs if isinstance(r.get("num_turns"), int | float)]
            costs = [float(r["cost_usd"]) for r in rs if isinstance(r.get("cost_usd"), int | float)]
            rows.append(
                {
                    "model": m.key,
                    "condition": cond,
                    "units": len(rs),
                    "turns_median": _median(turns),
                    "turns_max": max(turns) if turns else None,
                    "seconds_median": _median([float(r.get("duration_s") or 0) for r in rs]),
                    "usd_mean": sum(costs) / len(costs) if costs else None,
                    "findings_mean": sum(len(r["findings"]) for r in rs) / len(rs),
                    "zero_findings": sum(1 for r in rs if not r["findings"]),
                    "denials": sum(int(r.get("permission_denials") or 0) for r in rs),
                    "no_answer": sum(1 for r in rs if r["status"] != "ok" or r["parse_status"] == "failed"),
                    "excluded": sum(1 for r in rs if is_excluded(r)),
                    "substitution_unknown": sum(1 for r in rs if r.get("served_by_requested") is None),
                }
            )
    return rows


def health_warnings(cfg: Config, rows: list[dict[str, Any]], runs: list[dict[str, Any]]) -> list[str]:
    out = []
    for row in rows:
        who = f"{row['model']}/{row['condition']}"
        if row["turns_median"] is not None and row["turns_median"] <= 2:
            out.append(
                f"{who}: median of {row['turns_median']:g} steps. The model is answering almost without reading. "
                "Open one raw output and check that tool calls happen."
            )
        if row["denials"]:
            out.append(
                f"{who}: {row['denials']} tool call(s) were denied (a read outside the snapshot, or a tool the "
                "model does not have). Run status with --denials to see what was attempted."
            )
        if row["no_answer"]:
            out.append(f"{who}: {row['no_answer']} run(s) gave no usable answer (scored as zero findings).")
        if row["excluded"]:
            out.append(f"{who}: {row['excluded']} run(s) excluded (model substitution, cost cap or time limit).")
    if runs and all(r.get("num_turns") is None for r in runs):
        out.append("The CLI did not report num_turns; turn counts are unavailable.")
    if runs and all(r.get("served_by_requested") is None for r in runs):
        out.append("The CLI gave no per-model usage, so model substitution cannot be detected.")
    reasons = Counter(is_excluded(r) for r in runs if is_excluded(r))
    for reason, n in sorted(reasons.items()):
        out.append(f"excluded in total: {n} x {reason}")
    return out


def projection(rows: list[dict[str, Any]], plan: list[Unit]) -> tuple[dict[str, float], dict[str, int], list[str]]:
    """Projected cost of a plan per condition at this run's mean cost per model and condition.

    Returns (usd per condition, units per condition, cells without data).
    """
    mean = {(r["model"], r["condition"]): r["usd_mean"] for r in rows}
    usd: dict[str, float] = {}
    units: dict[str, int] = {}
    missing: set[str] = set()
    for u in plan:
        units[u.condition] = units.get(u.condition, 0) + 1
        cost = mean.get((u.model_key, u.condition))
        if cost is None:
            missing.add(f"{u.model_key}/{u.condition}")
            continue
        usd[u.condition] = usd.get(u.condition, 0.0) + cost
    return usd, units, sorted(missing)


def format_health(rows: list[dict[str, Any]]) -> list[str]:
    def num(x: float | None, fmt: str) -> str:
        return "n/a" if x is None else format(x, fmt)

    head = (
        f"  {'model':8s} {'condition':10s} {'units':>5s} {'steps med/max':>14s} {'sec med':>8s} "
        f"{'USD/unit':>9s} {'findings':>9s} {'zero':>5s} {'denied':>6s} {'no ans':>6s} {'excl':>5s}"
    )
    lines = [head]
    for r in rows:
        turns = f"{num(r['turns_median'], 'g')}/{num(r['turns_max'], 'g')}"
        secs, usd = num(r["seconds_median"], ".0f"), num(r["usd_mean"], ".3f")
        lines.append(
            f"  {r['model']:8s} {r['condition']:10s} {r['units']:5d} {turns:>14s} {secs:>8s} {usd:>9s} "
            f"{r['findings_mean']:9.2f} {r['zero_findings']:5d} {r['denials']:6d} {r['no_answer']:6d} "
            f"{r['excluded']:5d}"
        )
    return lines


_SNAPSHOT_DIR = re.compile(r"ndb-[0-9a-f]{12}[\\/]+src(?:[\\/]|$)", re.I)
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/]|~)")


def classify_target(value: str) -> str:
    """Where a denied path points: inside the snapshot, outside it, or unclear."""
    if not value:
        return "no path"
    if _SNAPSHOT_DIR.search(value):
        return "INSIDE the snapshot"
    if _ABSOLUTE.match(value) or ".." in re.split(r"[\\/]", value):
        return "outside the snapshot"
    return "relative path"


def denial_details(runs: list[dict[str, Any]], raw_dir: Path) -> list[dict[str, str]]:
    """Every denied tool call of a run, read from the raw CLI output."""
    out: list[dict[str, str]] = []
    for r in runs:
        if not r.get("permission_denials"):
            continue
        path = raw_dir / f"{r['unit_id']}.json"
        if not path.exists():
            continue
        envelope = parse_envelope(json.loads(path.read_text(encoding="utf-8")).get("stdout", "")) or {}
        for d in envelope.get("permission_denials") or []:
            tool_input = d.get("tool_input") if isinstance(d, dict) else None
            tool_input = tool_input if isinstance(tool_input, dict) else {}
            target = next(
                (
                    str(tool_input[k])
                    for k in ("file_path", "path", "notebook_path", "url", "command")
                    if tool_input.get(k)
                ),
                "",
            )
            out.append(
                {
                    "model": r["model_key"],
                    "condition": r["condition"],
                    "target_id": r["target_id"],
                    "arm": r["arm"],
                    "tool": str(d.get("tool_name", "?")) if isinstance(d, dict) else "?",
                    "where": classify_target(target),
                    "target": target[:160],
                    "pattern": str(tool_input.get("pattern", ""))[:80],
                }
            )
    return out
