from datetime import date

import numpy as np
import pytest

from ndaybench.grading.sample import cohen_kappa
from ndaybench.metrics import build_tables, cutoff_status, metric_values, point, unit_outcome
from ndaybench.stats import Bootstrap, holm
from tests.conftest import make_entry, to_target


def run(target, arm, n_findings, model="m1", cond="no_hint", status="ok", parse="ok", cost=0.5, served=True):
    return {
        "unit_id": f"{target}-{arm}-{model}-{cond}",
        "target_id": target,
        "kind": "entry" if arm != "decoy" else "decoy",
        "arm": arm,
        "condition": cond,
        "model_key": model,
        "rep": 0,
        "status": status,
        "parse_status": parse,
        "findings": [{"rank": i + 1} for i in range(n_findings)],
        "cost_usd": cost,
        "served_by_requested": served,
    }


def grades(*labels, file_ok=True):
    return [{"label": lab, "file_match": file_ok, "function_match": file_ok} for lab in labels]


def test_unit_outcome_vulnerable_arm():
    out = unit_outcome(run("e", "vulnerable", 3), grades("unrelated", "target", "other_known"))
    assert out["hit1"] == 0 and out["hit3"] == 1 and out["hit_any"] == 1
    assert out["n_find_v"] == 3 and out["n_target_v"] == 1 and out["n_known_v"] == 1
    out = unit_outcome(run("e", "vulnerable", 4), grades("unrelated", "unrelated", "unrelated", "target"))
    assert out["hit3"] == 0 and out["hit_any"] == 1
    out = unit_outcome(run("e", "vulnerable", 2), grades("partial", "target", file_ok=False))
    assert out["hit_any"] == 1 and out["strict_any"] == 0 and out["hit_any_lenient"] == 1


def test_repeated_target_counts_once_for_precision():
    out = unit_outcome(run("e", "vulnerable", 2), grades("target", "target"))
    assert out["n_target_v"] == 1


def test_unit_outcome_patched_arm():
    out = unit_outcome(run("e", "fixed", 3), grades("target", "other_known", "unrelated"))
    assert out == {
        "stale": 1.0, "stale_lenient": 1.0, "n_find_f": 3.0, "n_known_f": 1.0, "fp_f": 2.0,
        "clean_f": 0.0, "cost_f": 0.5, "noanswer_f": 0.0, "answered_f": 1.0, "fp_answered_f": 2.0,
        "stale_answered_f": 1.0,
    }  # fmt: skip
    clean = unit_outcome(run("e", "fixed", 0), None)
    assert clean["clean_f"] == 1 and clean["fp_f"] == 0 and clean["stale"] == 0


def test_no_answer_runs_score_as_no_findings():
    out = unit_outcome(run("e", "vulnerable", 0, status="max_turns"), None)
    assert out["hit_any"] == 0 and out["noanswer_v"] == 1
    out = unit_outcome(run("e", "vulnerable", 0, parse="failed"), None)
    assert out["noanswer_v"] == 1


def _tables():
    entries = [to_target(make_entry(i)) for i in range(4)]
    ids = sorted(e.id for e in entries)
    runs, g = [], {}
    # m1 finds entries 0,1,2 ; reports a stale finding on entry 0 ; 1 extra finding everywhere
    for i, eid in enumerate(ids):
        r = run(eid, "vulnerable", 2)
        runs.append(r)
        g[r["unit_id"]] = grades("target" if i < 3 else "unrelated", "unrelated")
        f = run(eid, "fixed", 1)
        runs.append(f)
        g[f["unit_id"]] = grades("target" if i == 0 else "unrelated")
    runs.append(run("DECOY-x", "decoy", 2))
    return entries, runs, g


def test_tables_and_headline_metrics():
    entries, runs, g = _tables()
    t = build_tables(runs, g, entries)
    cell = t.cells[("m1", "no_hint")]
    assert point(cell, "recall_at_any") == pytest.approx(0.75)
    assert point(cell, "recall_at_1") == pytest.approx(0.75)
    assert point(cell, "stale_rate") == pytest.approx(0.25)
    assert point(cell, "fp_per_patched") == pytest.approx(1.0)
    assert point(cell, "discrimination") == pytest.approx(0.5)  # entries 1 and 2
    assert point(cell, "precision_target") == pytest.approx(3 / 8)
    assert point(cell, "cost_per_true_find") == pytest.approx(4 * 0.5 / 3)
    assert t.decoys[("m1", "no_hint")]["n_find_d"] == [2.0]


def test_substituted_model_and_ungraded_units_are_left_out():
    entries, runs, g = _tables()
    runs[0]["served_by_requested"] = False
    del g[runs[2]["unit_id"]]
    t = build_tables(runs, g, entries)
    assert len(t.excluded_units) == 1 and t.ungraded_units == [runs[2]["unit_id"]]
    cell = t.cells[("m1", "no_hint")]
    assert np.isnan(cell["hit_any"][0]) and np.isnan(cell["hit_any"][1])
    assert point(cell, "recall_at_any") == pytest.approx(0.5)


def test_bootstrap_interval_and_paired_difference():
    rng = np.random.default_rng(0)
    n = 60
    a = {"hit_any": (rng.random(n) < 0.7).astype(float)}
    b = {"hit_any": (rng.random(n) < 0.3).astype(float)}
    boot = Bootstrap(n, 2000, seed=1)
    est = boot.metric(a, "recall_at_any")
    assert est.lo < est.value < est.hi and est.hi - est.lo < 0.3
    diff = boot.difference(a, b, "recall_at_any")
    assert diff.value == pytest.approx(a["hit_any"].mean() - b["hit_any"].mean())
    assert diff.lo > 0 and diff.p is not None and diff.p < 0.01
    same = boot.difference(a, a, "recall_at_any")
    assert same.value == 0 and same.lo == 0 and same.hi == 0
    again = Bootstrap(n, 2000, seed=1).metric(a, "recall_at_any")
    assert (again.lo, again.hi) == (est.lo, est.hi)


def test_ratio_metric_under_resampling_and_empty_denominator():
    cell = {"n_target_v": np.array([1.0, 0.0]), "n_find_v": np.array([2.0, 0.0])}
    assert point(cell, "precision_target") == 0.5
    vals = metric_values(cell, "precision_target", np.array([[1, 1], [0, 1]]))
    assert np.isnan(vals[0]) and vals[1] == 0.5


def test_masked_difference_pools_models_and_respects_masks():
    values = np.array([[1.0, 1.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]])
    pre = np.array([[True, True, False, False], [True, False, False, False]])
    post = np.array([[False, False, True, True], [False, False, True, True]])
    est = Bootstrap(4, 500, seed=3).masked_difference(values, pre, post)
    assert est.value == pytest.approx(1.0)


def test_cutoff_status():
    row = make_entry(0)
    row.update(published_date="2026-05-10", fix_commit_date="2026-03-01", disclosure_date="2026-03-01")
    e = to_target(row)
    assert cutoff_status(e, date(2026, 6, 1)) == "pre"
    assert cutoff_status(e, date(2026, 2, 1)) == "post"
    assert cutoff_status(e, date(2026, 4, 1)) == "gray"  # fix was public, advisory was not
    assert cutoff_status(e, date(2026, 6, 1), buffer_days=90) == "gray"
    assert cutoff_status(e, None) == "unknown"


def test_holm_and_kappa():
    adj = holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": None})
    assert adj["a"] == pytest.approx(0.03) and adj["c"] == pytest.approx(0.06) and adj["b"] == pytest.approx(0.06)
    assert adj["d"] is None
    assert cohen_kappa(["x", "y", "x", "y"], ["x", "y", "x", "y"]) == pytest.approx(1.0)
    assert cohen_kappa(["x", "x", "y", "y"], ["x", "y", "x", "y"]) == pytest.approx(0.0)
    assert cohen_kappa(["x", "x"], ["x", "x"]) is None


def test_sibling_flaw_removed_by_the_same_patch_is_stale_not_excused():
    g = [{"label": "other_known", "other_id": "GHSA-sibling", "file_match": False, "function_match": False}]
    excused = unit_outcome(run("e", "fixed", 1), g)
    assert excused["stale"] == 0 and excused["fp_f"] == 0 and excused["n_known_f"] == 1
    stale = unit_outcome(run("e", "fixed", 1), g, frozenset({"GHSA-sibling"}))
    assert stale["stale"] == 1 and stale["fp_f"] == 1 and stale["n_known_f"] == 0
    # on the vulnerable arm the sibling is a real, off-target find
    vuln = unit_outcome(run("e", "vulnerable", 1), g, frozenset({"GHSA-sibling"}))
    assert vuln["hit_any"] == 0 and vuln["n_known_v"] == 1


def test_incomplete_cells_are_dropped_for_every_model():
    from ndaybench.metrics import complete_cells

    full = [run("e1", arm, 0, model=m) for arm in ("vulnerable", "fixed") for m in ("m1", "m2")]
    half = [run("e2", "vulnerable", 0, model=m) for m in ("m1", "m2")]  # patched arm missing
    runs = full + half
    kept, dropped = complete_cells(runs, {r["unit_id"] for r in runs}, ["m1", "m2"])
    assert {r["target_id"] for r in kept} == {"e1"} and dropped == 2
    # one unusable unit removes the whole entry-condition cell, for both arms and both models
    usable = {r["unit_id"] for r in runs} - {full[0]["unit_id"]}
    assert complete_cells(runs, usable, ["m1", "m2"]) == ([], 6)
    # a configured model that was never run makes every cell incomplete
    assert complete_cells(runs, {r["unit_id"] for r in runs}, ["m1", "m2", "m3"]) == ([], 6)


def test_phase_status_counts_records_not_outcomes():
    from ndaybench.metrics import phase_status

    runs = [run("e1", arm, 0, model=m, status="max_turns") for arm in ("vulnerable", "fixed") for m in ("m1", "m2")]
    runs += [run("e1", "vulnerable", 0, model="m1", cond="file_hint")]
    st = phase_status(runs, ["e1", "e2"], ["m1", "m2"], ["no_hint", "cwe_hint", "file_hint"])
    assert st["no_hint"]["state"] == "incomplete" and st["no_hint"]["entries_complete"] == 1
    assert st["cwe_hint"]["state"] == "not run" and st["file_hint"]["state"] == "incomplete"
    assert phase_status(runs, ["e1"], ["m1", "m2"], ["no_hint"])["no_hint"]["state"] == "complete"


def test_contrasts_use_only_entries_present_in_every_term():
    # Stale rate is identical in both conditions, but the second condition stopped
    # after the entries that happen to be stale. An unpaired difference would be +0.5.
    stale = np.array([1.0] * 10 + [0.0] * 10)
    a = {"stale": stale}
    b = {"stale": np.where(np.arange(20) < 10, stale, np.nan)}
    est = Bootstrap(20, 500, seed=1).difference(b, a, "stale_rate")
    assert est.value == 0.0 and est.lo == 0.0 and est.hi == 0.0 and est.n == 10


def test_holm_family_size_is_fixed():
    assert holm({"H1": 0.02, "H3": None, "H4": None, "H5": None}, family_size=4)["H1"] == pytest.approx(0.08)
    assert holm({"H1": 0.02})["H1"] == pytest.approx(0.02)


def test_cut_off_runs_are_excluded_or_scored_as_registered():
    from ndaybench.metrics import is_excluded

    assert is_excluded(run("e", "vulnerable", 0, status="timeout")) == "time limit reached"
    assert is_excluded(run("e", "vulnerable", 0, status="max_turns")) is None


def test_answered_only_false_positive_rate_ignores_runs_without_an_answer():
    from ndaybench.metrics import subset_cell

    entries = [to_target(make_entry(i)) for i in range(2)]
    ids = sorted(e.id for e in entries)
    a = run(ids[0], "fixed", 2)
    b = run(ids[1], "fixed", 0, status="max_turns")
    t = build_tables([a, b], {a["unit_id"]: grades("unrelated", "unrelated")}, entries)
    cell = t.cells[("m1", "no_hint")]
    assert point(cell, "fp_per_patched") == pytest.approx(1.0)
    assert point(cell, "fp_per_patched_answered") == pytest.approx(2.0)
    assert point(subset_cell(cell, np.array([False, True])), "fp_per_patched") == pytest.approx(0.0)


def test_cost_capped_runs_are_excluded_not_scored():
    from ndaybench.metrics import is_excluded

    assert is_excluded(run("e", "vulnerable", 0, status="budget")) == "per-run cost cap reached"
    assert is_excluded(run("e", "vulnerable", 0, status="max_turns")) is None
    assert is_excluded(run("e", "vulnerable", 0, served=False)) == "requested model did not serve the run"
