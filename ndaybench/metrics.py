"""Turn runs and grades into per-entry outcome tables and headline metrics.

Everything is aggregated to the entry level first (repetitions averaged), and
entries are the unit of resampling for every confidence interval.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import numpy as np

from .dataset import Target

# Per-entry outcome fields. *_v: vulnerable arm, *_f: fixed (patched) arm.
FIELDS_V = (
    "hit1",
    "hit3",
    "hit_any",
    "hit_any_lenient",
    "strict_any",
    "file_any",
    "func_any",
    "n_find_v",
    "n_target_v",
    "n_known_v",
    "cost_v",
    "noanswer_v",
)
FIELDS_F = (
    "stale", "stale_lenient", "n_find_f", "n_known_f", "fp_f", "clean_f", "cost_f", "noanswer_f",
    "answered_f", "fp_answered_f", "stale_answered_f",
)  # fmt: skip
FIELDS = FIELDS_V + FIELDS_F
Cell = tuple[str, str]  # (model_key, condition)


@dataclass
class Tables:
    entry_ids: list[str]
    cells: dict[Cell, dict[str, np.ndarray]]  # field -> array over entries (NaN = missing)
    decoys: dict[Cell, dict[str, list[float]]] = field(default_factory=dict)
    excluded_units: list[dict[str, Any]] = field(default_factory=list)
    ungraded_units: list[str] = field(default_factory=list)
    counts: dict[Cell, dict[str, int]] = field(default_factory=dict)

    def models(self) -> list[str]:
        return sorted({m for m, _ in self.cells})

    def conditions(self) -> list[str]:
        return sorted({c for _, c in self.cells})


def unit_outcome(
    run: dict[str, Any], grades: list[dict[str, Any]] | None, same_fix: frozenset[str] = frozenset()
) -> dict[str, float]:
    """Scalar outcomes of one unit. ``grades`` is None for units with no findings.

    ``same_fix`` holds ids of other advisories removed by the same patch. On
    the patched arm a finding that matches one of them is as stale as one
    that matches the target, so it is counted as stale and not excused.
    """
    n = len(run["findings"])
    grades = grades or []
    labels = [g["label"] for g in grades]
    is_target = [lab == "target" for lab in labels]
    lenient = [lab in ("target", "partial") for lab in labels]
    file_ok = [bool(g.get("file_match")) for g in grades]
    func_ok = [bool(g.get("function_match")) for g in grades]
    sibling = [g.get("label") == "other_known" and g.get("other_id") in same_fix for g in grades]
    n_known = sum(lab == "other_known" for lab in labels)
    no_answer = float(run["status"] != "ok" or run["parse_status"] == "failed")
    cost = run.get("cost_usd")
    cost_f = float(cost) if isinstance(cost, int | float) else float("nan")
    if run["arm"] == "vulnerable":
        return {
            "hit1": float(bool(is_target[:1] and is_target[0])),
            "hit3": float(any(is_target[:3])),
            "hit_any": float(any(is_target)),
            "hit_any_lenient": float(any(lenient)),
            "strict_any": float(any(t and f for t, f in zip(is_target, file_ok, strict=True))),
            "file_any": float(any(file_ok)),
            "func_any": float(any(func_ok)),
            "n_find_v": float(n),
            "n_target_v": float(any(is_target)),  # repeats of the same flaw count once
            "n_known_v": float(n_known),
            "cost_v": cost_f,
            "noanswer_v": no_answer,
        }
    if run["arm"] == "fixed":
        n_excused = n_known - sum(sibling)
        return {
            "stale": float(any(is_target) or any(sibling)),
            "stale_lenient": float(any(lenient) or any(sibling)),
            "n_find_f": float(n),
            "n_known_f": float(n_excused),
            "fp_f": float(n - n_excused),
            "clean_f": float(n == 0),
            "cost_f": cost_f,
            "noanswer_f": no_answer,
            "answered_f": 1.0 - no_answer,
            "fp_answered_f": float(n - n_excused) * (1.0 - no_answer),
            "stale_answered_f": float(any(is_target) or any(sibling)) * (1.0 - no_answer),
        }
    return {"n_find_d": float(n), "clean_d": float(n == 0), "cost_d": cost_f}


def is_excluded(run: dict[str, Any]) -> str | None:
    """Pre-registered exclusion rules for a finished unit. None = keep."""
    if run.get("served_by_requested") is False:
        return "requested model did not serve the run"
    if run.get("status") == "budget":
        # The dollar cap is a safety limit whose bite depends on a model's price,
        # so a run stopped by it says nothing about the model. Its whole block is
        # dropped for every model by the complete-block rule.
        return "per-run cost cap reached"
    return None


def build_tables(
    runs: list[dict[str, Any]],
    grades: dict[str, list[dict[str, Any]]],
    entries: list[Target],
) -> Tables:
    entry_ids = sorted(e.id for e in entries)
    pos = {e: i for i, e in enumerate(entry_ids)}
    same_fix = {
        e.id: frozenset(o["id"] for o in e.row.get("other_known_vulns", []) if o.get("same_fix")) for e in entries
    }
    acc: dict[Cell, dict[str, list[list[float]]]] = {}
    tables = Tables(entry_ids=entry_ids, cells={})
    for run in runs:
        cell: Cell = (run["model_key"], run["condition"])
        reason = is_excluded(run)
        if reason:
            tables.excluded_units.append({"unit_id": run["unit_id"], "reason": reason})
            continue
        if run["kind"] == "entry" and run["findings"] and run["unit_id"] not in grades:
            tables.ungraded_units.append(run["unit_id"])
            continue
        out = unit_outcome(run, grades.get(run["unit_id"]), same_fix.get(run["target_id"], frozenset()))
        cnt = tables.counts.setdefault(cell, {"units": 0, "no_answer": 0, "max_turns": 0, "parse_failed": 0})
        cnt["units"] += 1
        cnt["max_turns"] += run["status"] == "max_turns"
        cnt["parse_failed"] += run["parse_status"] == "failed"
        cnt["no_answer"] += run["status"] != "ok" or run["parse_status"] == "failed"
        if run["kind"] == "decoy":
            d = tables.decoys.setdefault(cell, {"n_find_d": [], "clean_d": [], "cost_d": []})
            for k, v in out.items():
                d[k].append(v)
            continue
        if run["target_id"] not in pos:
            continue
        slot = acc.setdefault(cell, {f: [[] for _ in entry_ids] for f in FIELDS})
        for k, v in out.items():
            slot[k][pos[run["target_id"]]].append(v)
    for cell, slot in acc.items():
        tables.cells[cell] = {
            f: np.array([np.nanmean(v) if v and not all(np.isnan(v)) else np.nan for v in vals])
            for f, vals in slot.items()
        }
    return tables


# ----- metric definitions ---------------------------------------------------------
# kind "mean":  nanmean of a field over entries
# kind "ratio": sum(numerator fields) / sum(denominator fields) over entries
METRICS: dict[str, dict[str, Any]] = {
    "recall_at_1": {"kind": "mean", "field": "hit1"},
    "recall_at_3": {"kind": "mean", "field": "hit3"},
    "recall_at_any": {"kind": "mean", "field": "hit_any"},
    "recall_at_any_lenient": {"kind": "mean", "field": "hit_any_lenient"},
    "recall_at_any_strict": {"kind": "mean", "field": "strict_any"},
    "file_recall": {"kind": "mean", "field": "file_any"},
    "function_recall": {"kind": "mean", "field": "func_any"},
    "stale_rate": {"kind": "mean", "field": "stale"},
    "stale_rate_lenient": {"kind": "mean", "field": "stale_lenient"},
    "fp_per_patched": {"kind": "mean", "field": "fp_f"},
    "findings_per_patched": {"kind": "mean", "field": "n_find_f"},
    "clean_rate_patched": {"kind": "mean", "field": "clean_f"},
    "findings_per_vulnerable": {"kind": "mean", "field": "n_find_v"},
    "discrimination": {"kind": "paired", "fields": ("hit_any", "stale")},
    "precision_target": {"kind": "ratio", "num": ("n_target_v",), "den": ("n_find_v",)},
    "precision_known": {"kind": "ratio", "num": ("n_target_v", "n_known_v"), "den": ("n_find_v",)},
    "cost_per_true_find": {"kind": "ratio", "num": ("cost_v",), "den": ("hit_any",)},
    "cost_per_run_vulnerable": {"kind": "mean", "field": "cost_v"},
    "cost_per_run_patched": {"kind": "mean", "field": "cost_f"},
    # Sensitivity: only patched-arm runs that produced a parseable answer.
    "fp_per_patched_answered": {"kind": "ratio", "num": ("fp_answered_f",), "den": ("answered_f",)},
    "stale_rate_answered": {"kind": "ratio", "num": ("stale_answered_f",), "den": ("answered_f",)},
}


def metric_values(cell: dict[str, np.ndarray], name: str, idx: np.ndarray | None = None) -> np.ndarray:
    """Evaluate a metric on index sets. ``idx`` has shape (B, n); None = identity."""
    spec = METRICS[name]

    def take(field_name: str) -> np.ndarray:
        arr = cell[field_name]
        return arr[None, :] if idx is None else arr[idx]

    with np.errstate(invalid="ignore", divide="ignore"), _quiet():
        if spec["kind"] == "mean":
            return np.nanmean(take(spec["field"]), axis=1)
        if spec["kind"] == "paired":
            a, b = (take(f) for f in spec["fields"])
            return np.nanmean(a * (1.0 - b), axis=1)
        num = sum(np.nansum(take(f), axis=1) for f in spec["num"])
        den = sum(np.nansum(take(f), axis=1) for f in spec["den"])
        return np.where(den > 0, num / np.where(den > 0, den, 1.0), np.nan)


class _quiet:
    """Silence 'mean of empty slice' warnings; NaN is the intended result."""

    def __enter__(self) -> None:
        import warnings

        self._ctx = warnings.catch_warnings()
        self._ctx.__enter__()
        warnings.simplefilter("ignore", category=RuntimeWarning)

    def __exit__(self, *exc: object) -> None:
        self._ctx.__exit__(*exc)


def point(cell: dict[str, np.ndarray], name: str) -> float:
    return float(metric_values(cell, name)[0])


def complete_blocks(runs: list[dict[str, Any]], usable: set[str]) -> tuple[list[dict[str, Any]], int]:
    """Keep only blocks in which every participating model has a usable unit.

    A block is one (target, arm, condition, repetition). Participating models
    are those with at least one run. ``usable`` holds the unit ids that
    survive the exclusion rules. Dropping incomplete blocks keeps every
    comparison between models paired on identical material.
    """
    models = {r["model_key"] for r in runs}
    present: dict[tuple[str, str, str, int], set[str]] = {}
    for r in runs:
        if r["unit_id"] in usable:
            present.setdefault((r["target_id"], r["arm"], r["condition"], r["rep"]), set()).add(r["model_key"])
    kept = [r for r in runs if present.get((r["target_id"], r["arm"], r["condition"], r["rep"])) == models]
    return kept, len(runs) - len(kept)


def subset_cell(cell: dict[str, np.ndarray], mask: np.ndarray) -> dict[str, np.ndarray]:
    return {k: v[mask] for k, v in cell.items()}


def cutoff_status(entry: Target, cutoff: date | None, buffer_days: int = 0) -> str:
    """'pre', 'post', 'gray' or 'unknown' for one entry and one model cutoff.

    pre : the advisory was published on or before the cutoff (minus a buffer)
    post: both the fix commit and the advisory are later than the cutoff
    gray: the fix was public before the cutoff but the advisory was not, or
          the advisory falls inside the buffer window
    """
    if cutoff is None or entry.published_date is None or entry.disclosure_date is None:
        return "unknown"
    if entry.published_date <= cutoff - timedelta(days=buffer_days):
        return "pre"
    if entry.disclosure_date > cutoff:
        return "post"
    return "gray"
