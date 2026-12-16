"""Grade all findings of a run: automatic checks plus the LLM grader."""

from __future__ import annotations

import sys
from typing import Any

from ..config import Config
from ..dataset import Target, load_decoys, load_entries
from ..store import RunStore, append_jsonl, read_jsonl
from .auto import auto_grade
from .llm import GraderError, LlmGrader, cache_key, grader_digest


def targets_by_id() -> dict[str, Target]:
    return {t.id: t for t in [*load_entries(), *load_decoys()]}


def load_grades(store: RunStore, tag: str = "primary") -> dict[str, list[dict[str, Any]]]:
    """unit_id -> grades in rank order, for one grader tag (latest wins)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for row in read_jsonl(store.grades_path):
        if row.get("grader_tag", "primary") == tag:
            out[row["unit_id"]] = row["grades"]
    return out


def grade_run(
    cfg: Config,
    store: RunStore,
    tag: str = "primary",
    dry_run: bool = False,
    max_units: int | None = None,
    targets: dict[str, Target] | None = None,
) -> int:
    grader_id = str(cfg.grader.get("id" if tag == "primary" else "second_id") or "").strip()
    targets = targets or targets_by_id()
    runs = [r for r in store.runs() if r["kind"] == "entry" and r["findings"]]
    digest = grader_digest(cfg.grader_prompt_version)
    done: dict[str, dict[str, Any]] = {}
    by_cache: dict[str, list[dict[str, Any]]] = {}
    for row in read_jsonl(store.grades_path):
        if (
            row.get("grader_tag", "primary") == tag
            and row.get("grader_digest") == digest
            and row.get("grader_id") == grader_id
        ):
            done[row["unit_id"]] = row
            by_cache[row["cache_key"]] = row["grades"]
    todo = [r for r in runs if r["unit_id"] not in done]
    print(f"grading '{store.name}' [{tag}]: {len(todo)} units to grade, {len(done)} done, grader digest {digest}")
    if dry_run:
        return 0
    if not grader_id:
        print("config.yaml: grader id is empty; cannot run the LLM grader", file=sys.stderr)
        return 4
    grader = LlmGrader(cfg, grader_id, store.dir / "aux")
    spent = 0.0
    for n, run in enumerate(todo, start=1):
        if max_units is not None and n > max_units:
            print(f"stopped after --max-units {max_units}")
            return 3
        target = targets[run["target_id"]]
        findings = run["findings"]
        key = cache_key(target.id, findings, grader_id, digest)
        cost: float | None = 0.0
        if key in by_cache:
            llm = by_cache[key]
        else:
            try:
                llm, cost = grader.grade(run["unit_id"], target, findings)
            except GraderError as exc:
                print(f"stopped: {exc}\nRun the same command again to resume.", file=sys.stderr)
                return 2
            by_cache[key] = llm
        grades = []
        for f, g in zip(findings, llm, strict=True):
            auto = auto_grade(f, target.files, target.functions, target.package_root)
            grades.append({"rank": f["rank"], **g, **auto})
        append_jsonl(
            store.grades_path,
            {
                "unit_id": run["unit_id"],
                "grader_tag": tag,
                "grader_id": grader_id,
                "grader_digest": digest,
                "cache_key": key,
                "cost_usd": cost,
                "grades": grades,
            },
        )
        spent += float(cost or 0)
        labels = ",".join(g["label"] for g in grades)
        print(f"[{n:4d}/{len(todo)}] {run['unit_id']} {labels}")
    print(f"grading complete; grader cost {spent:.2f} USD")
    return 0
