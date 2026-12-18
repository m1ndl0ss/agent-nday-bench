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
    agr = agreement(cfg, store, targets=targets)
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

    # the same analysis on the entries outside the pilot subset only
    import copy

    from tests.conftest import to_target

    mixed = []
    for i, e in enumerate(synth["entries"]):
        row = copy.deepcopy(e.row)
        row["pilot"] = i < 4
        mixed.append(to_target(row))
    rest = analyse(cfg, store, tmp_path / "rest", "non_pilot", mixed)
    assert rest["summary"]["subset"] == "non_pilot" and rest["summary"]["n_entries"] == len(mixed) - 4
    assert {r["n_entries"] for r in rest["table"] if r["condition"] == "no_hint"} == {len(mixed) - 4}
    assert "estimate" in rest["hypotheses"]["H1"]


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


def test_reuse_follows_what_the_model_saw_not_the_dataset_file(synth, monkeypatch):
    """A grader-only correction keeps runs; a changed hint or snapshot discards exactly the affected units."""
    import copy

    from ndaybench import runner as runner_mod
    from tests.conftest import to_target, write_archive

    data = synth["results"].parent / "data"
    data.mkdir()
    (data / "cves.jsonl").write_text("as it was for the pilot\n", encoding="utf-8")
    monkeypatch.setattr(runner_mod, "DATA_DIR", data)
    assert runner(synth, max_runs=10_000).run() == EXIT_DONE
    n_units = len(RunStore("pilot", synth["results"]).runs())
    victim = synth["entries"][0]
    # from here on the dataset file is a different one: reuse must not depend on its digest
    (data / "cves.jsonl").write_text("corrected after the pilot\n", encoding="utf-8")
    pilot_plan = json.loads(RunStore("pilot", synth["results"]).plan_path.read_text(encoding="utf-8"))
    assert runner(synth, name="probe").meta()["dataset_digest"] != pilot_plan["dataset_digest"]

    # 1. a correction to the root-cause text: nothing a model sees changes, everything is reused
    row = copy.deepcopy(victim.row)
    row["ground_truth_root_cause"] += " Corrected wording after a second review."
    edited = dict(synth, entries=[to_target(row), *synth["entries"][1:]])
    assert runner(edited, name="a", reuse_from="pilot", max_runs=0).run() == EXIT_DONE
    assert len(RunStore("a", synth["results"]).runs()) == n_units

    # 2. a changed ground-truth file changes the file hint: only that entry's file_hint units are run again
    row = copy.deepcopy(victim.row)
    row["files_changed"] = ["pkg/other0.py"]
    row["functions_changed"] = ["pkg/other0.py::helper0"]
    hinted = dict(synth, entries=[to_target(row), *synth["entries"][1:]])
    assert runner(hinted, name="b", reuse_from="pilot", max_runs=0).run() == EXIT_CAP
    kept = RunStore("b", synth["results"]).runs()
    n_models = len(synth["cfg"].models)
    assert len(kept) == n_units - 2 * n_models
    assert not any(r["target_id"] == victim.id and r["condition"] == "file_hint" for r in kept)

    # 3. different snapshot content for one arm: every unit of that arm is run again
    write_archive(
        synth["cfg"].snapshots["cache_dir"] and __import__("pathlib").Path(synth["cfg"].snapshots["cache_dir"]),
        victim.repo_slug,
        victim.commits["fixed"],
        victim.id + "-changed",
        False,
    )
    assert runner(synth, name="c", reuse_from="pilot", max_runs=0).run() == EXIT_CAP
    kept = RunStore("c", synth["results"]).runs()
    assert len(kept) == n_units - 3 * n_models
    assert not any(r["target_id"] == victim.id and r["arm"] == "fixed" for r in kept)


def test_a_run_continues_after_a_grader_only_dataset_correction(synth, tmp_path, monkeypatch, capsys):
    """The dataset file may change under a started run only if no finished unit saw anything different."""
    import copy
    from pathlib import Path

    from ndaybench import runner as runner_mod
    from tests.conftest import to_target, write_archive

    data = tmp_path / "data"
    data.mkdir()
    (data / "cves.jsonl").write_text("as registered\n", encoding="utf-8")
    (data / "decoys.jsonl").write_text("decoys\n", encoding="utf-8")
    monkeypatch.setattr(runner_mod, "DATA_DIR", data)
    assert runner(synth, max_runs=8).run() == EXIT_CAP
    store = RunStore("pilot", synth["results"])
    finished = store.runs()
    first_digest = json.loads(store.plan_path.read_text(encoding="utf-8"))["dataset_digest"]

    # 1. corrected root cause: the file digest changes, nothing a model was given does
    (data / "cves.jsonl").write_text("root cause corrected\n", encoding="utf-8")
    victim = next(e for e in synth["entries"] if e.id == finished[0]["target_id"])
    row = copy.deepcopy(victim.row)
    row["ground_truth_root_cause"] += " Corrected wording after a second review."
    edited = dict(synth, entries=[to_target(row) if e.id == victim.id else e for e in synth["entries"]])
    assert runner(edited, max_runs=0).run() == EXIT_CAP  # went on to the cap check: not refused
    plan = json.loads(store.plan_path.read_text(encoding="utf-8"))
    assert plan["dataset_digest"] != first_digest and plan["dataset_digest_history"] == [first_digest]
    assert len(plan["units"]) == len(runner(synth).units)
    events = [e["event"] for e in read_jsonl(store.events_path)]
    assert "dataset_changed_inputs_identical" in events
    assert "finished units were given exactly the prompt and snapshot" in capsys.readouterr().out
    assert len(store.runs()) == len(finished)

    # 2. a change that a finished unit would have seen is refused
    (data / "cves.jsonl").write_text("snapshot changed\n", encoding="utf-8")
    arm = finished[0]["arm"]
    write_archive(
        Path(synth["cfg"].snapshots["cache_dir"]), victim.repo_slug, victim.commits[arm], "other content", False
    )
    assert runner(edited, max_runs=0).run() == EXIT_CONFIG
    assert "dataset_changed_inputs_differ" in [e["event"] for e in read_jsonl(store.events_path)]
    assert "snapshot changed" in capsys.readouterr().err

    # 3. a snapshot that cannot be rebuilt right now is a reason to try again, not a changed dataset
    def broken(*_a, **_k):
        raise snap.SnapshotError("network down")

    import ndaybench.snapshots as snap

    monkeypatch.setattr(snap, "fetch_archive", broken)
    n_events = len(read_jsonl(store.events_path))
    assert runner(edited, max_runs=0).run() == EXIT_INFRA
    err = capsys.readouterr().err
    assert "Run the same command again" in err and "--accept-config-change" not in err
    assert len(read_jsonl(store.events_path)) == n_events  # nothing recorded, nothing changed
    monkeypatch.undo()

    # 4. finished units without the plan they were made under are not adopted
    store.plan_path.unlink()
    assert runner(synth, max_runs=0).run() == EXIT_CONFIG
    assert "is missing although this run has finished units" in capsys.readouterr().err


def test_report_without_the_pilot_holds_no_unit_taken_over(synth, tmp_path):
    """Full run that takes over the pilot: the second report must not contain one reused unit."""
    import copy

    import pytest

    from tests.conftest import to_target

    cfg = synth["cfg"]
    mixed = []
    for i, e in enumerate(synth["entries"]):
        row = copy.deepcopy(e.row)
        row["pilot"] = i < 4
        mixed.append(to_target(row))
    world = dict(synth, entries=mixed)
    targets = {t.id: t for t in mixed}

    def make(profile, **opts):
        opts = RunOptions(profile=profile, conditions=["no_hint"], **opts)
        return Runner(cfg, opts, mixed, synth["decoys"], synth["results"])

    assert make("pilot").run() == EXIT_DONE
    assert make("full", reuse_from="pilot").run() == EXIT_DONE
    store = RunStore("full", world["results"])
    runs = store.runs()
    n_models = len(cfg.models)
    reused = [r for r in runs if r.get("reused_from")]
    assert len(reused) == (4 * 2 + 1) * n_models  # four pilot entries on two arms, and the decoy
    assert any(r["kind"] == "decoy" for r in reused)
    assert grade_run(cfg, store, targets=targets) == 0

    whole = analyse(cfg, store, tmp_path / "whole", "all", mixed)
    rest = analyse(cfg, store, tmp_path / "rest", "non_pilot", mixed)
    assert whole["summary"]["units_total"] == len(runs)
    assert rest["summary"]["units_total"] == len(runs) - len(reused)
    assert rest["summary"]["n_entries"] == 8 and rest["summary"]["units_reused_from_another_run"] == len(reused)
    for row in rest["table"]:
        assert row["n_entries"] == 8
        assert row["findings_per_decoy"] is None and row["decoy_runs"] == 0  # the decoy runs were taken over
    assert all(r["decoy_runs"] == 1 for r in whole["table"])
    counts = rest["tables"].counts
    assert sum(c["units"] for c in counts.values()) == len(runs) - len(reused)

    # a subset without entries is an error with a message, not a crash
    with pytest.raises(ValueError, match="no entries in subset"):
        analyse(cfg, store, tmp_path / "none", "non_pilot", [t for t in mixed if t.row["pilot"]])
