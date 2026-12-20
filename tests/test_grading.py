"""Grader plumbing: id validation, keys tied to ground truth and rubric, no mixing of versions."""

import copy

from ndaybench.grading.llm import cache_key, ground_truth_digest, norm_advisory_id, parse_grades
from ndaybench.grading.pipeline import (
    grade_rows,
    grade_run,
    load_grades,
    regraded_units,
    stale_units,
    validate_other_ids,
)
from ndaybench.metrics import unit_outcome
from ndaybench.report import analyse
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


def test_results_can_be_shown_both_ways_after_a_ground_truth_correction(synth, tmp_path):
    cfg = synth["cfg"]
    store = _run_two_blocks(synth)
    targets = {t.id: t for t in synth["entries"]}
    assert grade_run(cfg, store, targets=targets) == 0
    before = grade_rows(store, cfg)
    assert regraded_units(store, cfg) == set() and stale_units(store, cfg, targets) == set()

    entry = next(r["target_id"] for r in store.runs() if r["unit_id"] in before)
    row = copy.deepcopy(targets[entry].row)
    row["ground_truth_root_cause"] += " Corrected after review."
    changed = {**targets, entry: to_target(row)}
    due = {r["unit_id"] for r in store.runs() if r["unit_id"] in before and r["target_id"] == entry}

    # until they are graded again, grades made against the old text are not used
    assert stale_units(store, cfg, changed) == due
    pending = analyse(cfg, store, tmp_path / "pending", "pilot", list(changed.values()))
    assert set(pending["summary"]["ungraded_units"]) == due

    assert grade_run(cfg, store, targets=changed) == 0
    assert stale_units(store, cfg, changed) == set() and regraded_units(store, cfg) == due
    # the first grades stay on record for the second report
    first = grade_rows(store, cfg, first=True)
    latest = grade_rows(store, cfg)
    assert all(first[u]["cache_key"] == before[u]["cache_key"] != latest[u]["cache_key"] for u in due)
    assert all(first[u] == latest[u] for u in set(latest) - due)

    current = analyse(cfg, store, tmp_path / "current", "pilot", list(changed.values()))
    original = analyse(cfg, store, tmp_path / "first", "pilot", list(changed.values()), first_grades=True)
    assert current["summary"]["ungraded_units"] == [] and current["summary"]["units_regraded"] == len(due)
    assert current["summary"]["grades_used"] == "current"
    assert original["summary"]["grades_used"] == "first grade of each unit"
    assert "graded again" in (tmp_path / "current" / "results_table.md").read_text(encoding="utf-8")
    assert "FIRST grade" in (tmp_path / "first" / "results_table.md").read_text(encoding="utf-8")


def test_units_taken_over_from_the_pilot_keep_their_grades(synth):
    cfg = synth["cfg"]
    pilot = _run_two_blocks(synth)
    targets = {t.id: t for t in synth["entries"]}
    assert grade_run(cfg, pilot, targets=targets) == 0
    made = {r["unit_id"]: r for r in read_jsonl(pilot.grades_path)}
    assert made and sum(r["cost_usd"] for r in made.values()) > 0

    opts = RunOptions(profile="pilot", name="next", reuse_from="pilot", max_runs=0)
    Runner(cfg, opts, synth["entries"], synth["decoys"], synth["results"]).run()
    nxt = RunStore("next", synth["results"])
    assert {r["unit_id"] for r in nxt.runs()} == {r["unit_id"] for r in pilot.runs()}
    assert grade_run(cfg, nxt, targets=targets) == 0
    copied = {r["unit_id"]: r for r in read_jsonl(nxt.grades_path)}
    assert set(copied) == set(made)
    # no new grader call was made, and the labels are the ones given in the pilot
    assert all(r["cost_usd"] == 0 for r in copied.values())
    assert all(copied[u]["llm_grades"] == made[u]["llm_grades"] for u in made)

    # a corrected ground truth is a different request: that entry is graded afresh
    entry = next(r["target_id"] for r in nxt.runs() if r["unit_id"] in made)
    row = copy.deepcopy(targets[entry].row)
    row["ground_truth_root_cause"] += " Corrected after review."
    assert grade_run(cfg, nxt, targets={**targets, entry: to_target(row)}) == 0
    again = read_jsonl(nxt.grades_path)[len(copied) :]
    assert again and all(r["unit_id"] in made for r in again) and sum(r["cost_usd"] for r in again) > 0


def test_mismatch_control_is_separate_resumable_and_counts_false_matches(synth, tmp_path, capsys):
    from ndaybench.grading.control import control_path, control_summary, plan_control, run_control

    cfg = synth["cfg"]
    opts = RunOptions(profile="pilot", conditions=["no_hint"])  # one complete condition
    Runner(cfg, opts, synth["entries"], synth["decoys"], synth["results"]).run()
    store = RunStore("pilot", synth["results"])
    targets = {t.id: t for t in synth["entries"]}
    assert grade_run(cfg, store, targets=targets) == 0
    n_grades = len(read_jsonl(store.grades_path))
    assert control_summary(cfg, store) is None

    plan = plan_control(cfg, store, targets, 3)
    assert len(plan) == 3 and plan == plan_control(cfg, store, targets, 3)  # seeded
    for run, other in plan:  # always the ground truth of another repository
        assert other.id != run["target_id"] and other.repo_url != targets[run["target_id"]].repo_url

    assert run_control(cfg, store, 3, targets=targets) == 0
    rows = read_jsonl(control_path(store))
    assert [r["unit_id"] for r in rows] == [run["unit_id"] for run, _ in plan]
    assert all(r["control_target"] != r["true_target"] for r in rows)
    assert len(read_jsonl(store.grades_path)) == n_grades  # control grades never join the real ones
    summary = control_summary(cfg, store)
    n_findings = sum(len(run["findings"]) for run, _ in plan)
    assert summary["n_units"] == 3 and summary["n_findings"] == n_findings == sum(summary["labels"].values())
    # the scripted grader ignores the ground truth, so it calls its usual targets: those are the false matches
    n_target = sum(r["labels"].count("target") for r in rows)
    assert summary["labels"]["target"] == n_target and summary["false_target_rate"] == n_target / n_findings

    # resumable: a second call grades only what is new
    capsys.readouterr()
    assert run_control(cfg, store, 3, targets=targets) == 0
    assert "0 units to grade, 3 done" in capsys.readouterr().out
    assert run_control(cfg, store, 5, targets=targets) == 0
    assert len(read_jsonl(control_path(store))) == min(5, len(plan_control(cfg, store, targets, 5)))

    # the analysis reports it, and says plainly that no person checked the grader
    result = analyse(cfg, store, tmp_path / "out", "pilot", synth["entries"])
    checks = result["summary"]["grader_checks"]
    assert checks["human"] == {"done": False, "n_labelled": 0, "meets_registered_minimum": False}
    assert checks["mismatch_control"]["n_units"] == len(read_jsonl(control_path(store)))
    assert checks["second_grader"] is None
    crosstab = checks["location_crosstab"]
    assert sum(c["n"] for c in crosstab.values()) == sum(len(g) for g in load_grades(store, cfg).values())
    assert all(c["function_match"] <= c["file_match"] <= c["n"] for c in crosstab.values())
    text = (tmp_path / "out" / "grader_checks.md").read_text(encoding="utf-8")
    assert "NOT checked by a person" in text and "Mismatch control" in text
