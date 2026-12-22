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


def presentation(rows):
    """Order in which the labeller offers the unlabelled rows of one block: grouped by entry."""
    groups: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        if not norm_label(r["human_label"]):
            groups.setdefault((r["package"], r["ground_truth_root_cause"]), []).append(r["sample_id"])
    return [sid for ids in groups.values() for sid in ids], len(groups)


def test_terminal_labelling_is_blind_resumable_and_saved(synth):
    cfg = synth["cfg"]
    store, targets = graded_store(synth)
    path, n = export_sample(cfg, store, targets)
    assert 4 <= n <= 30  # one block
    order, n_groups = presentation(read_sample(path)[0])
    assert sorted(order) == sorted(r["sample_id"] for r in read_sample(path)[0]) and n_groups < n
    shown: list[str] = []
    answers = iter(["x", "l", "g", "t", "s", "u", "q"])  # bad key, list, ground truth again, label, skip, label, quit
    ask = lambda _prompt: next(answers)  # noqa: E731
    done, total = label_interactively(cfg, store, ask=ask, show=shown.append, targets=targets)
    assert (done, total) == (2, n)
    text = "\n".join(shown)
    assert "GROUND TRUTH" in text and "FINDING" in text and "please type" in text
    for hidden in ("grader_label", "mythos", "opus", "sonnet", "haiku", "fake-"):
        assert hidden not in text  # neither the grader's verdict nor the model is shown
    labels = {r["sample_id"]: r["human_label"] for r in read_sample(path)[0]}
    assert [labels[sid] for sid in order[:4]] == ["target", "", "unrelated", ""]
    # findings of one entry are shown together, under one copy of its ground truth (plus the one asked for with g)
    offered = [line.split("] ")[1] for line in shown if line.startswith("[")]
    assert offered == order[:4]
    headers = sum(1 for line in shown if line.startswith("GROUND TRUTH"))
    assert headers == len(_groups_of(read_sample(path)[0], order[:4])) + 1

    # resuming offers what is still unlabelled, in the same grouped order, and keeps earlier labels
    order2, _ = presentation(read_sample(path)[0])
    answers = iter(["p", "q"])
    done, _ = label_interactively(cfg, store, ask=ask, show=shown.append, targets=targets)
    rows, _ = read_sample(path)
    labels = {r["sample_id"]: r["human_label"] for r in rows}
    assert done == 3 and labels[order2[0]] == "partial" and labels[order[0]] == "target"
    assert agreement(cfg, store, targets=targets)["n_labelled"] == 3

    # a hand label given against a ground truth that was later corrected is left out as stale
    import copy

    from tests.conftest import to_target

    by_id = {r["sample_id"]: r for r in rows}
    victim = next(t for t in targets.values() if t.package == by_id[order[0]]["package"])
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
    stale = stale_sample_ids(store, path, corrected)
    assert order[0] in stale and labelled_count(cfg, store, corrected) == (result["n_labelled"], n - len(stale))
    shown.clear()
    answers = iter(["q"])
    done, total = label_interactively(cfg, store, ask=ask, show=shown.append, targets=corrected)
    assert (done, total) == (result["n_labelled"], n - len(stale))
    assert f"{len(stale)} rows are left out" in shown[0]
    assert not any(line.startswith("[") and line.split("] ")[1] in stale for line in shown)


def _groups_of(rows, ids):
    by_id = {r["sample_id"]: r for r in rows}
    return {(by_id[i]["package"], by_id[i]["ground_truth_root_cause"]) for i in ids}


def test_labelling_stops_at_the_minimum_and_offers_more(synth, monkeypatch):
    cfg = synth["cfg"]
    store, targets = graded_store(synth)
    path, n = export_sample(cfg, store, targets)
    assert n > 6
    shown: list[str] = []
    # blocks of three: label the first block, decline the offer to go on
    answers = iter(["u", "u", "u", ""])
    ask = lambda _prompt: next(answers)  # noqa: E731
    done, _ = label_interactively(cfg, store, ask=ask, show=shown.append, targets=targets, block=3)
    assert done == 3
    rows, _ = read_sample(path)
    assert [bool(r["human_label"]) for r in rows[:4]] == [True, True, True, False]  # exactly the first block
    # accepting labels the next block of the file, not more
    answers = iter(["y", "t", "t", "t", "n"])
    done, _ = label_interactively(cfg, store, ask=ask, show=shown.append, targets=targets, block=3)
    rows, _ = read_sample(path)
    assert done == 6 and [bool(r["human_label"]) for r in rows[:7]] == [True] * 6 + [False]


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
