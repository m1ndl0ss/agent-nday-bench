"""Grade all findings of a run: automatic checks plus the LLM grader."""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any

from .. import claude_cli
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


def grade_rows(
    store: RunStore, cfg: Config, tag: str = "primary", digest: str | None = None, first: bool = False
) -> dict[str, dict[str, Any]]:
    """unit_id -> grade record, from one grader and one rubric version only.

    Grades made with another grader model or another version of the rubric
    are never mixed in. ``digest`` selects an older rubric version for a
    side-by-side report; the default is the current one. A unit is graded
    again when its ground truth is corrected: the latest record is returned,
    or with ``first`` the earliest, which is the grade as it was made before
    any correction.
    """
    grader_id, current = current_grader(cfg, tag)
    wanted = digest or current
    out: dict[str, dict[str, Any]] = {}
    for row in read_jsonl(store.grades_path):
        if row.get("grader_tag", "primary") != tag or row.get("grader_digest") != wanted:
            continue
        if digest is None and row.get("grader_id") != grader_id:
            continue
        if first and row["unit_id"] in out:
            continue
        out[row["unit_id"]] = row
    return out


def load_grades(
    store: RunStore, cfg: Config, tag: str = "primary", digest: str | None = None, first: bool = False
) -> dict[str, list[dict[str, Any]]]:
    """unit_id -> grades in rank order (see ``grade_rows``)."""
    return {unit: row["grades"] for unit, row in grade_rows(store, cfg, tag, digest, first).items()}


def regraded_units(store: RunStore, cfg: Config, tag: str = "primary") -> set[str]:
    """Units graded more than once by the current grader and rubric: their ground truth was corrected."""
    latest = grade_rows(store, cfg, tag)
    first = grade_rows(store, cfg, tag, first=True)
    return {unit for unit, row in latest.items() if first[unit].get("cache_key") != row.get("cache_key")}


def stale_units(store: RunStore, cfg: Config, targets: dict[str, Target], tag: str = "primary") -> set[str]:
    """Units whose latest grade was made against a ground truth that has changed since."""
    grader_id, digest = current_grader(cfg, tag)
    rows = grade_rows(store, cfg, tag)
    out = set()
    for run in store.runs():
        row = rows.get(run["unit_id"])
        target = targets.get(run["target_id"])
        if row and target and row.get("cache_key") != cache_key(target, run["findings"], grader_id, digest):
            out.add(run["unit_id"])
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
    workers: int = 1,
) -> int:
    """Grade every unit that has findings and no current grade.

    With ``workers`` above 1 that many grading requests are made at the same
    time. Requests are independent of each other and rows are written in the
    same order either way.
    """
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
    # Units taken over from another run keep the grades made there: the same findings against the same
    # ground truth, grader and rubric are one grading request, wherever the unit is stored.
    for source in sorted({r["reused_from"] for r in store.runs() if r.get("reused_from")}):
        for row in read_jsonl(RunStore(source, store.root).grades_path):
            if (
                row.get("grader_tag", "primary") == tag
                and row.get("grader_digest") == digest
                and row.get("grader_id") == grader_id
                and "llm_grades" in row
            ):
                by_cache.setdefault(row["cache_key"], row["llm_grades"])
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
    workers = max(1, workers)
    n = 0
    for start in range(0, len(todo), workers):
        chunk = todo[start : start + workers]
        if max_units is not None:
            chunk = chunk[: max(0, max_units - n)]
            if not chunk:
                print(f"stopped after --max-units {max_units}")
                return 3
        # one request per distinct grading task in this chunk that is not answered yet
        need: dict[str, dict[str, Any]] = {}
        for run in chunk:
            if keys[run["unit_id"]] not in by_cache:
                need.setdefault(keys[run["unit_id"]], run)

        def ask(run: dict[str, Any]) -> tuple[list[dict[str, Any]], float | None] | GraderError:
            try:
                return grader.grade(run["unit_id"], targets[run["target_id"]], run["findings"])
            except GraderError as exc:
                return exc

        answers: dict[str, Any] = {}
        interrupted = False
        if len(need) > 1:
            pool = ThreadPoolExecutor(max_workers=len(need), thread_name_prefix="grade")
            futures = {key: pool.submit(ask, run) for key, run in need.items()}
            pending = set(futures.values())
            while pending:  # timed waits, so that Ctrl+C is noticed on Windows
                try:
                    _finished, pending = wait(pending, timeout=0.5)
                except KeyboardInterrupt:
                    interrupted = True
                if interrupted:
                    grader.stop.set()
                    claude_cli.kill_all()
            pool.shutdown(wait=True, cancel_futures=True)
            for key, f in futures.items():
                if f.done() and not f.cancelled():
                    answers[key] = f.result()  # an unexpected exception in a request surfaces here
        else:
            answers = {key: ask(run) for key, run in need.items()}
        costs: dict[str, float | None] = {}
        for key, answer in answers.items():
            if not isinstance(answer, GraderError):
                by_cache[key], costs[key] = answer
        # Every unit of the chunk that has an answer gets its row, also when another request failed:
        # an answer that was paid for is never thrown away.
        failed: list[str] = []
        for run in chunk:
            target = targets[run["target_id"]]
            findings = run["findings"]
            key = keys[run["unit_id"]]
            if key not in by_cache:
                failed.append(str(answers.get(key, "not attempted")))
                continue
            n += 1
            llm = by_cache[key]
            cost = costs.pop(key, 0.0)  # the first unit that needed the request carries its cost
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
        if interrupted:
            raise KeyboardInterrupt
        if failed:
            print(
                f"stopped: {failed[0]}"
                + (f" (and {len(failed) - 1} more)" if len(failed) > 1 else "")
                + "\nRun the same command again to resume.",
                file=sys.stderr,
            )
            return 2
    if max_units is not None and n >= max_units and n < len(todo):
        print(f"stopped after --max-units {max_units}")
        return 3
    print(f"grading complete; grader cost {spent:.2f} USD")
    return 0
