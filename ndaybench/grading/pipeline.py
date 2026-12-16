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


def current_grader(cfg: Config, tag: str = "primary") -> tuple[str, str]:
    """(grader model id, digest of rubric and grader prompts) for a grader tag."""
    grader_id = str(cfg.grader.get("id" if tag == "primary" else "second_id") or "").strip()
    return grader_id, grader_digest(cfg.grader_prompt_version)


def load_grades(
    store: RunStore, cfg: Config, tag: str = "primary", digest: str | None = None
) -> dict[str, list[dict[str, Any]]]:
    """unit_id -> grades in rank order, from one grader and one rubric version only.

    Grades made with another grader model or another version of the rubric
    are never mixed in. ``digest`` selects an older rubric version for a
    side-by-side report; the default is the current one.
    """
    grader_id, current = current_grader(cfg, tag)
    wanted = digest or current
    out: dict[str, list[dict[str, Any]]] = {}
    for row in read_jsonl(store.grades_path):
        if row.get("grader_tag", "primary") != tag or row.get("grader_digest") != wanted:
            continue
        if digest is None and row.get("grader_id") != grader_id:
            continue
        out[row["unit_id"]] = row["grades"]
    return out


def validate_other_ids(grades: list[dict[str, Any]], target: Target) -> list[dict[str, Any]]:
    """Keep ``other_known`` only when it names an advisory listed for the entry.

    A label that cannot be tied to a listed advisory excuses nothing: it is
    recorded as ``unrelated`` and the original label is kept for the record.
    """
    listed = {o["id"] for o in target.row.get("other_known_vulns", [])}
    out = []
    for g in grades:
        if g["label"] == "other_known" and g.get("other_id") not in listed:
            g = {**g, "label": "unrelated", "other_id": None, "label_before_validation": "other_known"}
        out.append(g)
    return out


def grade_run(
    cfg: Config,
    store: RunStore,
    tag: str = "primary",
    dry_run: bool = False,
    max_units: int | None = None,
    targets: dict[str, Target] | None = None,
) -> int:
    grader_id, digest = current_grader(cfg, tag)
    targets = targets or targets_by_id()
    runs = [r for r in store.runs() if r["kind"] == "entry" and r["findings"]]
    done: dict[str, dict[str, Any]] = {}
    by_cache: dict[str, list[dict[str, Any]]] = {}
    for row in read_jsonl(store.grades_path):
        if (
            row.get("grader_tag", "primary") == tag
            and row.get("grader_digest") == digest
            and row.get("grader_id") == grader_id
        ):
            done[row["unit_id"]] = row
            by_cache[row["cache_key"]] = row["llm_grades"] if "llm_grades" in row else row["grades"]
    # A unit is done only if it was graded against the ground truth as it is now.
    keys = {r["unit_id"]: cache_key(targets[r["target_id"]], r["findings"], grader_id, digest) for r in runs}
    todo = [r for r in runs if done.get(r["unit_id"], {}).get("cache_key") != keys[r["unit_id"]]]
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
        key = keys[run["unit_id"]]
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
        for f, g in zip(findings, validate_other_ids(llm, target), strict=True):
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
                "llm_grades": llm,
                "grades": grades,
            },
        )
        spent += float(cost or 0)
        labels = ",".join(g["label"] for g in grades)
        print(f"[{n:4d}/{len(todo)}] {run['unit_id']} {labels}")
    print(f"grading complete; grader cost {spent:.2f} USD")
    return 0
