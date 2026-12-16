"""Whole pipeline against the scripted fake CLI: run, resume, grade, sample, analyse."""

import csv
import json

from ndaybench.charts import make_all
from ndaybench.grading.pipeline import grade_run, load_grades
from ndaybench.grading.sample import agreement, export_sample
from ndaybench.report import analyse
from ndaybench.runner import EXIT_CAP, EXIT_CONFIG, EXIT_DONE, EXIT_INFRA, Runner, RunOptions
from ndaybench.store import RunStore, read_jsonl


def runner(synth, **opts):
    return Runner(
        synth["cfg"], RunOptions(profile="pilot", **opts), synth["entries"], synth["decoys"], synth["results"]
    )


def test_run_resume_grade_analyse(synth, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-reach-the-child")
    cfg = synth["cfg"]
    r = runner(synth, max_runs=8)
    assert r.run() == EXIT_CAP
    store = RunStore("pilot", synth["results"])
    assert len(store.runs()) == 8  # two complete blocks, never a partial one
    assert len({(x["target_id"], x["arm"]) for x in store.runs()}) == 2

    assert runner(synth).run() == EXIT_DONE
    runs = store.runs()
    assert len(runs) == len(r.units)
    assert len(read_jsonl(store.runs_path)) == len(r.units)  # nothing ran twice
    assert all(x["status"] == "ok" and x["served_by_requested"] for x in runs)
    assert {x["parse_status"] for x in runs} == {"ok", "repaired"}
    assert not list((tmp_path / "work").glob("ndb-*"))  # workdirs cleaned up
    raw = json.loads((store.raw_dir / f"{runs[0]['unit_id']}.json").read_text())
    assert "must-not-reach-the-child" not in json.dumps(raw)
    # every model saw byte-identical content for the same target and arm
    digests = {}
    for x in runs:
        digests.setdefault((x["target_id"], x["arm"]), set()).add(x["snapshot_digest"])
    assert all(len(s) == 1 for s in digests.values())

    assert runner(synth).run() == EXIT_DONE  # idempotent
    assert len(read_jsonl(store.runs_path)) == len(r.units)

    targets = {t.id: t for t in synth["entries"]}
    assert grade_run(cfg, store, targets=targets) == 0
    graded = load_grades(store)
    with_findings = [x for x in runs if x["kind"] == "entry" and x["findings"]]
    assert set(graded) == {x["unit_id"] for x in with_findings}
    assert grade_run(cfg, store, targets=targets) == 0  # resumable: nothing left to grade
    assert len(read_jsonl(store.grades_path)) == len(with_findings)

    sample_path, n = export_sample(cfg, store, targets)
    rows = list(csv.DictReader(sample_path.open(encoding="utf-8-sig")))
    assert n == len(rows) >= 30
    assert "grader_label" not in rows[0] and "model" not in " ".join(rows[0]).lower()
    key = {k["sample_id"]: k["grader_label"] for k in csv.DictReader((store.dir / "human_sample_key.csv").open())}
    for row in rows:  # a human who always agrees with the grader
        row["human_label"] = key[row["sample_id"]]
    with sample_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    agr = agreement(store)
    assert agr["n_labelled"] == n and agr["raw_agreement_4class"] == 1.0

    out = tmp_path / "analysis"
    result = analyse(cfg, store, out, "pilot", synth["entries"])
    table = {(row["model"], row["condition"]): row for row in result["table"]}
    strong, tiny = table[("mythos", "no_hint")], table[("haiku", "no_hint")]
    assert strong["recall_at_any"].value > tiny["recall_at_any"].value
    assert strong["n_entries"] == 12 and strong["findings_per_decoy"] is not None
    assert set(result["hypotheses"]) == {"H1", "H2", "H3", "H4", "H5"}
    assert result["summary"]["frozen_parameter_changes"] == []
    assert result["summary"]["units_dropped_incomplete_block"] == 0
    assert result["summary"]["integrity"]["snapshot_digest_conflicts"] == []
    figs = make_all(cfg, result, out, synthetic=True)
    assert len(figs) == 6 and all(p.exists() and p.stat().st_size > 2000 for p in figs)
    for name in ("results_table.md", "results_table.csv", "hypotheses.md", "per_entry.csv", "summary.json"):
        assert (out / name).exists()


def test_changed_prompts_or_models_are_refused_on_resume(synth):
    import copy

    from tests.conftest import load_config_from_raw

    assert runner(synth, max_runs=4).run() == EXIT_CAP
    raw = copy.deepcopy(synth["cfg"].raw)
    raw["run"]["max_turns"] = 99
    changed = dict(synth, cfg=load_config_from_raw(raw, synth["cfg"].path))
    assert runner(changed, max_runs=4).run() == EXIT_CONFIG
    assert runner(changed, max_runs=4, accept_config_change=True).run() == EXIT_CAP
    events = read_jsonl(RunStore("pilot", synth["results"]).events_path)
    assert any(e["event"] == "config_change_accepted" for e in events)


def test_rate_limit_stops_the_run_and_scores_nothing(synth):
    import copy

    from tests.conftest import load_config_from_raw

    raw = copy.deepcopy(synth["cfg"].raw)
    raw["models"][0]["id"] = "fake-ratelimit"
    limited = dict(synth, cfg=load_config_from_raw(raw, synth["cfg"].path))
    r = runner(limited, models=["mythos"])
    assert r.run() == EXIT_INFRA
    store = RunStore("pilot", synth["results"])
    assert store.runs() == []
    assert any(e["event"] == "stopped_infra" for e in read_jsonl(store.events_path))


def test_cost_cap_and_unfilled_config(synth):
    assert runner(synth, max_cost=0.3).run() == EXIT_CAP  # 0.05 per unit: stops after two blocks
    assert len(RunStore("pilot", synth["results"]).runs()) == 8
    import copy

    from tests.conftest import load_config_from_raw

    raw = copy.deepcopy(synth["cfg"].raw)
    raw["models"][1]["id"] = ""
    empty = dict(synth, cfg=load_config_from_raw(raw, synth["cfg"].path))
    assert runner(empty).run() == EXIT_CONFIG
    raw = copy.deepcopy(synth["cfg"].raw)
    raw["models"][2]["training_cutoff"] = None  # cutoffs are frozen before the first run
    no_cutoff = dict(synth, cfg=load_config_from_raw(raw, synth["cfg"].path))
    assert runner(no_cutoff).run() == EXIT_CONFIG


def test_dry_run_calls_nothing(synth, capsys):
    assert runner(synth, dry_run=True).run() == EXIT_DONE
    out = capsys.readouterr().out
    assert "first unit" in out and "--allowedTools Read,Grep,Glob" in out
    assert not RunStore("pilot", synth["results"]).runs_path.exists()


def test_pilot_units_can_be_reused_only_under_identical_settings(synth):
    import copy

    from tests.conftest import load_config_from_raw

    assert runner(synth, max_runs=8).run() == EXIT_CAP
    r = runner(synth, name="second", reuse_from="pilot", max_runs=0)
    assert r.run() == EXIT_CAP
    second = RunStore("second", synth["results"])
    assert len(second.runs()) == 8 and all(x["reused_from"] == "pilot" for x in second.runs())

    raw = copy.deepcopy(synth["cfg"].raw)
    raw["run"]["turn_budget"] = 30
    changed = dict(synth, cfg=load_config_from_raw(raw, synth["cfg"].path))
    assert runner(changed, name="third", reuse_from="pilot", max_runs=0).run() == EXIT_CAP
    assert RunStore("third", synth["results"]).runs() == []
