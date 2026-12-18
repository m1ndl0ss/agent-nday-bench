"""Human spot check: terminal labelling and tolerant reading of the sample file."""

import csv

from ndaybench.grading.pipeline import grade_run
from ndaybench.grading.sample import (
    agreement,
    export_sample,
    label_interactively,
    labelled_count,
    norm_label,
    read_sample,
    stale_sample_ids,
)
from ndaybench.runner import Runner, RunOptions
from ndaybench.store import RunStore


def graded_store(synth):
    Runner(
        synth["cfg"], RunOptions(profile="pilot", max_runs=24), synth["entries"], synth["decoys"], synth["results"]
    ).run()
    store = RunStore("pilot", synth["results"])
    targets = {t.id: t for t in synth["entries"]}
    assert grade_run(synth["cfg"], store, targets=targets) == 0
    return store, targets


def test_label_shortcuts_and_spellings():
    assert norm_label("T") == "target" and norm_label(" p ") == "partial"
    assert norm_label("o") == "other_known" and norm_label("Other Known") == "other_known"
    assert norm_label("other-known") == "other_known" and norm_label("u") == "unrelated"
    assert norm_label("") is None and norm_label("maybe") is None and norm_label(None) is None


def test_terminal_labelling_is_blind_resumable_and_saved(synth):
    cfg = synth["cfg"]
    store, targets = graded_store(synth)
    path, n = export_sample(cfg, store, targets)
    assert n >= 4
    shown: list[str] = []
    answers = iter(["x", "l", "t", "s", "u", "q"])  # bad key, list, label, skip, label, quit
    ask = lambda _prompt: next(answers)  # noqa: E731
    done, total = label_interactively(cfg, store, ask=ask, show=shown.append, targets=targets)
    assert (done, total) == (2, n)
    text = "\n".join(shown)
    assert "GROUND TRUTH" in text and "FINDING" in text and "please type" in text
    for hidden in ("grader_label", "mythos", "opus", "sonnet", "haiku", "fake-"):
        assert hidden not in text  # neither the grader's verdict nor the model is shown
    rows, _ = read_sample(path)
    assert [r["human_label"] for r in rows[:3]] == ["target", "", "unrelated"]
    # resuming starts at the first unlabelled row and keeps earlier labels
    answers = iter(["p", "q"])
    done, _ = label_interactively(cfg, store, ask=ask, show=shown.append, targets=targets)
    rows, _ = read_sample(path)
    assert done == 3 and [r["human_label"] for r in rows[:3]] == ["target", "partial", "unrelated"]
    assert agreement(cfg, store, targets=targets)["n_labelled"] == 3

    # a hand label given against a ground truth that was later corrected is left out as stale
    import copy

    from tests.conftest import to_target

    first = rows[0]["package"]
    victim = next(t for t in targets.values() if t.package == first)
    row = copy.deepcopy(victim.row)
    row["ground_truth_root_cause"] += " Corrected."
    result = agreement(cfg, store, targets={**targets, victim.id: to_target(row)})
    assert result["n_stale_ground_truth"] >= 1 and result["n_labelled"] + result["n_stale_ground_truth"] == 3

    # so is one given before a correction of the function list only: the grader is shown that too
    row = copy.deepcopy(victim.row)
    row["functions_changed"] = [*row["functions_changed"], row["files_changed"][0] + "::added_after_review"]
    corrected = {**targets, victim.id: to_target(row)}
    result = agreement(cfg, store, targets=corrected)
    assert result["n_stale_ground_truth"] >= 1 and result["n_labelled"] + result["n_stale_ground_truth"] == 3
    # stale rows neither count as labelled nor are offered for labelling
    n_stale = len(stale_sample_ids(store, path, corrected))
    assert n_stale >= 1 and labelled_count(cfg, store, corrected) == (result["n_labelled"], n - n_stale)
    shown.clear()
    answers = iter(["q"])
    done, total = label_interactively(cfg, store, ask=ask, show=shown.append, targets=corrected)
    assert (done, total) == (result["n_labelled"], n - n_stale)
    assert f"{n_stale} rows are left out" in shown[0] and rows[0]["sample_id"] not in "\n".join(shown)


def test_agreement_survives_a_spreadsheet_that_rewrote_the_file(synth):
    cfg = synth["cfg"]
    store, targets = graded_store(synth)
    path, n = export_sample(cfg, store, targets)
    rows, fieldnames = read_sample(path)
    key_path = path.with_name(path.stem + "_key.csv")
    key = {k["sample_id"]: k["grader_label"] for k in csv.DictReader(key_path.open(encoding="utf-8"))}
    short = {"target": "T", "partial": "p", "other_known": "Other Known", "unrelated": "u"}
    for row in rows:
        row["human_label"] = short[key[row["sample_id"]]]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:  # semicolons, as Excel writes in many locales
        w = csv.DictWriter(fh, fieldnames=fieldnames, delimiter=";")
        w.writeheader()
        w.writerows(rows)
    result = agreement(cfg, store, targets=targets)
    assert result["n_labelled"] == n and result["raw_agreement_4class"] == 1.0
