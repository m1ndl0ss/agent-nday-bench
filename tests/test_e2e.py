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
    graded = load_grades(store, cfg)
    with_findings = [x for x in runs if x["kind"] == "entry" and x["findings"]]
    assert set(graded) == {x["unit_id"] for x in with_findings}
    assert grade_run(cfg, store, targets=targets) == 0  # resumable: nothing left to grade
    assert len(read_jsonl(store.grades_path)) == len(with_findings)

    sample_path, n = export_sample(cfg, store, targets)
    rows = list(csv.DictReader(sample_path.open(encoding="utf-8-sig")))
    assert n == len(rows) >= 30
    assert "grader_label" not in rows[0] and "model" not in " ".join(rows[0]).lower()
    key_path = sample_path.with_name(sample_path.stem + "_key.csv")
    key = {k["sample_id"]: k["grader_label"] for k in csv.DictReader(key_path.open())}
    for row in rows:  # a human who always agrees with the grader
        row["human_label"] = key[row["sample_id"]]
    with sample_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    agr = agreement(cfg, store)
    # hand labels are never overwritten by a second export
    import pytest

    with pytest.raises(FileExistsError):
        export_sample(cfg, store, targets)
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


def test_text_left_by_a_cut_off_run_is_never_scored(synth):
    import copy

    from tests.conftest import load_config_from_raw

    raw = copy.deepcopy(synth["cfg"].raw)
    raw["models"][0]["id"] = "fake-maxturns"
    cut = dict(synth, cfg=load_config_from_raw(raw, synth["cfg"].path))
    assert runner(cut, models=["mythos"], max_runs=1).run() == EXIT_CAP
    rec = RunStore("pilot", synth["results"]).runs()[0]
    assert rec["status"] == "max_turns" and rec["findings"] == [] and rec["parse_status"] == "skipped"


def test_units_made_before_a_settings_change_are_not_reused(synth):
    import copy

    from tests.conftest import load_config_from_raw

    assert runner(synth, max_runs=4).run() == EXIT_CAP
    raw = copy.deepcopy(synth["cfg"].raw)
    raw["run"]["turn_budget"] = 30
    changed = dict(synth, cfg=load_config_from_raw(raw, synth["cfg"].path))
    assert runner(changed, max_runs=4, accept_config_change=True).run() == EXIT_CAP  # 4 old + 4 new records
    assert runner(changed, name="full2", reuse_from="pilot", max_runs=0).run() == EXIT_CAP
    assert len(RunStore("full2", synth["results"]).runs()) == 4


def test_an_unavailable_snapshot_skips_that_entry_and_the_run_goes_on(synth, monkeypatch):
    from pathlib import Path

    from ndaybench import snapshots as snap

    victim = synth["entries"][0]
    cache = Path(synth["cfg"].snapshots["cache_dir"])
    snap.archive_path(cache, victim.repo_slug, victim.commits["fixed"]).unlink()

    def offline(repo_slug, sha, cache_dir, url=None):
        path = snap.archive_path(cache_dir, repo_slug, sha)
        if not path.exists():
            raise snap.SnapshotError("offline")
        return path

    monkeypatch.setattr(snap, "fetch_archive", offline)
    assert runner(synth, conditions=["no_hint"]).run() == EXIT_INFRA
    store = RunStore("pilot", synth["results"])
    done = store.runs()
    assert not any(r["target_id"] == victim.id and r["arm"] == "fixed" for r in done)
    others = {t.id for t in [*synth["entries"], *synth["decoys"]]} - {victim.id}
    assert others <= {r["target_id"] for r in done}  # everything else still ran
    assert any(e["event"] == "snapshot_error" and e["target_id"] == victim.id for e in read_jsonl(store.events_path))


def test_tests_needing_an_unfinished_condition_are_not_run(synth, tmp_path):
    cfg = synth["cfg"]
    assert runner(synth, conditions=["no_hint"]).run() == EXIT_DONE
    store = RunStore("pilot", synth["results"])
    targets = {t.id: t for t in synth["entries"]}
    assert grade_run(cfg, store, targets=targets) == 0
    result = analyse(cfg, store, tmp_path / "out", "pilot", synth["entries"])
    hyp, phases = result["hypotheses"], result["summary"]["phases"]
    assert phases["no_hint"]["state"] == "complete" and phases["file_hint"]["state"] == "not run"
    assert "estimate" in hyp["H1"] and "estimate" in hyp["H2"] and "estimate" in hyp["H4"]
    assert "not_run" in hyp["H3"] and "not_run" in hyp["H5"]
    # the Holm family keeps four members although two tests were not run
    assert hyp["H1"]["p_holm"] >= min(1.0, 3 * hyp["H1"]["estimate"].p) - 1e-9
    assert result["deltas"] == []
    text = (tmp_path / "out" / "hypotheses.md").read_text()
    assert "not run: condition file_hint is not run" in text


def test_a_flag_the_cli_rejects_stops_at_once_without_retries(synth):
    import copy
    import time

    import pytest

    from ndaybench.claude_cli import CliError
    from tests.conftest import load_config_from_raw

    raw = copy.deepcopy(synth["cfg"].raw)
    raw["models"][0]["id"] = "fake-oldcli"
    raw["run"]["infra_retries"] = 2
    raw["run"]["infra_retry_wait_seconds"] = 30  # would take a minute if the error were retried
    old = dict(synth, cfg=load_config_from_raw(raw, synth["cfg"].path))
    started = time.monotonic()
    with pytest.raises(CliError, match="rejected the command line"):
        runner(old, models=["mythos"]).run()
    assert time.monotonic() - started < 20
    store = RunStore("pilot", synth["results"])
    assert store.runs() == [] and any(e["event"] == "cli_error" for e in read_jsonl(store.events_path))


def test_raw_records_do_not_contain_local_paths(synth):
    import json

    assert runner(synth, max_runs=4).run() == EXIT_CAP
    store = RunStore("pilot", synth["results"])
    raw = json.loads(next(store.raw_dir.glob("*.json")).read_text())
    assert not any("/" in c or "\\" in c for c in raw["command"]), raw["command"]
