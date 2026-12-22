"""Negative control for the LLM grader: findings graded against the wrong ground truth.

The findings of a sampled unit are shown to the grader together with the
ground truth of a different entry from a different repository. Nothing in
such a list is about that ground truth, so every ``target`` is a false match.
The right answer is known without a human label and without a second model,
which makes this a check of the grader's specificity that can run unattended.
It says nothing about sensitivity (whether real matches are recognised).

Control grades are kept in their own file and never enter any result.
"""

from __future__ import annotations

import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from ..config import Config
from ..dataset import Target, load_entries
from ..store import RunStore, append_jsonl, read_jsonl
from .llm import GraderError, LlmGrader
from .pipeline import current_grader, validate_other_ids

CONTROL_UNITS = 60


def control_path(store: RunStore) -> Path:
    return store.dir / "grader_control.jsonl"


def plan_control(
    cfg: Config, store: RunStore, targets: dict[str, Target], n_units: int
) -> list[tuple[dict[str, Any], Target]]:
    """Seeded sample of units with findings, each paired with an entry from another repository."""
    _grader_id, digest = current_grader(cfg)
    runs = sorted(
        (r for r in store.runs() if r["kind"] == "entry" and r["findings"] and r["target_id"] in targets),
        key=lambda r: r["unit_id"],
    )
    pool = sorted({r["target_id"] for r in runs})
    rng = random.Random(f"{cfg.seed}:grader-control:{store.name}:{digest}")
    rng.shuffle(runs)
    plan = []
    for run in runs:
        if len(plan) >= n_units:
            break
        own = targets[run["target_id"]]
        others = [targets[t] for t in pool if targets[t].repo_url != own.repo_url]
        if others:
            plan.append((run, rng.choice(others)))
    return plan


def _mine(row: dict[str, Any], grader_id: str, digest: str) -> bool:
    return row.get("grader_id") == grader_id and row.get("grader_digest") == digest


def run_control(
    cfg: Config,
    store: RunStore,
    n_units: int = CONTROL_UNITS,
    dry_run: bool = False,
    targets: dict[str, Target] | None = None,
) -> int:
    grader_id, digest = current_grader(cfg)
    targets = targets or {t.id: t for t in load_entries()}
    plan = plan_control(cfg, store, targets, n_units)
    done = {row["unit_id"] for row in read_jsonl(control_path(store)) if _mine(row, grader_id, digest)}
    todo = [(run, other) for run, other in plan if run["unit_id"] not in done]
    print(f"grader control '{store.name}': {len(todo)} units to grade, {len(plan) - len(todo)} done")
    if dry_run or not todo:
        return 0
    if not grader_id:
        print("config.yaml: grader id is empty; cannot run the LLM grader", file=sys.stderr)
        return 4
    grader = LlmGrader(cfg, grader_id, store.dir / "aux")
    for n, (run, other) in enumerate(todo, start=1):
        try:
            llm, cost = grader.grade("control:" + run["unit_id"], other, run["findings"])
        except GraderError as exc:
            print(f"stopped: {exc}\nRun the same command again to resume.", file=sys.stderr)
            return 2
        labels = [g["label"] for g in validate_other_ids(llm, other)]
        append_jsonl(
            control_path(store),
            {
                "unit_id": run["unit_id"],
                "true_target": run["target_id"],
                "control_target": other.id,
                "grader_id": grader_id,
                "grader_digest": digest,
                "cost_usd": cost,
                "labels": labels,
            },
        )
        print(f"[{n:4d}/{len(todo)}] {run['unit_id']} {','.join(labels)}")
    return 0


def control_summary(cfg: Config, store: RunStore) -> dict[str, Any] | None:
    """False-match rates of the current grader on mismatched ground truths, or None if not run."""
    grader_id, digest = current_grader(cfg)
    rows = {r["unit_id"]: r for r in read_jsonl(control_path(store)) if _mine(r, grader_id, digest)}
    labels = Counter(label for r in rows.values() for label in r["labels"])
    n = sum(labels.values())
    if not n:
        return None
    return {
        "n_units": len(rows),
        "n_findings": n,
        "labels": {k: labels.get(k, 0) for k in ("target", "partial", "other_known", "unrelated")},
        "false_target_rate": labels.get("target", 0) / n,
        "false_target_or_partial_rate": (labels.get("target", 0) + labels.get("partial", 0)) / n,
        "units_with_a_false_target": sum(1 for r in rows.values() if "target" in r["labels"]),
        "grader_id": grader_id,
        "grader_digest": digest,
    }
