"""Grader plumbing: id validation, keys tied to ground truth and rubric, no mixing of versions."""

import copy

from ndaybench.grading.llm import cache_key, ground_truth_digest, norm_advisory_id, parse_grades
from ndaybench.grading.pipeline import grade_run, load_grades, validate_other_ids
from ndaybench.metrics import unit_outcome
from ndaybench.runner import Runner, RunOptions
from ndaybench.store import RunStore, read_jsonl
from tests.conftest import load_config_from_raw, make_entry, to_target

SIBLING = "GHSA-2222-cccc-jjjj"


def test_advisory_ids_are_normalised():
    assert norm_advisory_id("ghsa-2222-CCCC-jjjj") == SIBLING
    assert norm_advisory_id(f"{SIBLING}: path traversal in foo") == SIBLING
    assert norm_advisory_id(None) is None and norm_advisory_id("CVE-2026-1") is None
    text = '{"grades": [{"id": "F1", "label": "other_known", "other_id": "GHSA-2222-CCCC-JJJJ (sibling)"}]}'
    assert parse_grades(text, 1)[0]["other_id"] == SIBLING


def test_other_known_must_name_a_listed_advisory():
    row = make_entry(0)
    row["other_known_vulns"] = [{"id": SIBLING, "summary": "sibling", "same_fix": True}]
    target = to_target(row)
    grades = [
        {"label": "other_known", "other_id": SIBLING, "reason": ""},
        {"label": "other_known", "other_id": "GHSA-9999-9999-9999", "reason": ""},
        {"label": "other_known", "other_id": None, "reason": ""},
    ]
    out = validate_other_ids(grades, target)
    assert [g["label"] for g in out] == ["other_known", "unrelated", "unrelated"]
    assert out[1]["label_before_validation"] == "other_known"
    # on the patched arm the listed same-patch sibling is stale; the invalid ones are plain false positives
    run = {"arm": "fixed", "findings": [{}] * 3, "status": "ok", "parse_status": "ok", "cost_usd": 0.1}
    scored = unit_outcome(run, [{**g, "file_match": False, "function_match": False} for g in out], frozenset({SIBLING}))
    assert scored["stale"] == 1 and scored["fp_f"] == 3 and scored["n_known_f"] == 0


def test_cache_key_changes_with_ground_truth_and_rubric():
    a = to_target(make_entry(0))
    row = make_entry(0)
    row["ground_truth_root_cause"] = row["ground_truth_root_cause"] + " Corrected."
    b = to_target(row)
    findings = [{"file": "x.py", "function": "f", "cwe": "CWE-1", "root_cause": "r"}]
    assert ground_truth_digest(a) != ground_truth_digest(b)
    assert cache_key(a, findings, "g", "d1") != cache_key(b, findings, "g", "d1")
    assert cache_key(a, findings, "g", "d1") != cache_key(a, findings, "g", "d2")
    assert cache_key(a, findings, "g", "d1") == cache_key(a, findings, "g", "d1")


def _run_two_blocks(synth):
    opts = RunOptions(profile="pilot", max_runs=8)
    Runner(synth["cfg"], opts, synth["entries"], synth["decoys"], synth["results"]).run()
    return RunStore("pilot", synth["results"])


def test_corrected_ground_truth_and_new_grader_are_regraded_and_never_mixed(synth):
    cfg = synth["cfg"]
    store = _run_two_blocks(synth)
    targets = {t.id: t for t in synth["entries"]}
    assert grade_run(cfg, store, targets=targets) == 0
    first = load_grades(store, cfg)
    n_rows = len(read_jsonl(store.grades_path))
    assert first and n_rows == len(first)

    # correcting a ground truth makes exactly the units of that entry due again
    graded_entry = next(r["target_id"] for r in store.runs() if r["unit_id"] in first)
    row = copy.deepcopy(targets[graded_entry].row)
    row["ground_truth_root_cause"] += " Corrected after review."
    changed = {**targets, graded_entry: to_target(row)}
    assert grade_run(cfg, store, targets=changed) == 0
    redone = len(read_jsonl(store.grades_path)) - n_rows
    assert redone == sum(1 for r in store.runs() if r["unit_id"] in first and r["target_id"] == graded_entry)

    # grades from another grader model are kept apart
    raw = copy.deepcopy(cfg.raw)
    raw["grader"]["id"] = "fake-grader-sloppy"
    other = load_config_from_raw(raw, cfg.path)
    assert load_grades(store, other) == {}
    assert grade_run(other, store, targets=targets) == 0
    sloppy = load_grades(store, other)
    assert set(sloppy) == set(first)
    labels = {g["label"] for grades in sloppy.values() for g in grades}
    assert "other_known" not in labels  # the unlisted advisory id excused nothing
    assert any(g.get("label_before_validation") == "other_known" for grades in sloppy.values() for g in grades)
    assert load_grades(store, cfg).keys() == first.keys()
