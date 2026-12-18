"""The shipped dataset must satisfy the schema and the sampling rules in DECISIONS.md."""

import json
from collections import Counter

import pytest

from ndaybench import prompts
from ndaybench.config import load_config
from ndaybench.dataset import DATA_DIR, DatasetError, check_entry_semantics, load_decoys, load_entries, select


@pytest.fixture(scope="module")
def entries():
    return load_entries()


def rows_of(path):
    return [json.loads(line) for line in (DATA_DIR / path).open(encoding="utf-8") if line.strip()]


def test_dataset_validates_and_has_target_size(entries):
    assert 40 <= len(entries) <= 80
    assert len({e.id for e in entries}) == len(entries)


def test_no_two_entries_share_a_patch(entries):
    pairs = [(e.repo_url, e.commits["fixed"]) for e in entries]
    assert len(set(pairs)) == len(pairs)


def test_repository_caps_hold(entries):
    per_repo = Counter(e.repo_url for e in entries)
    per_repo_bin = Counter((e.repo_url, e.row["sampling"]["bin"]) for e in entries)
    assert max(per_repo.values()) <= 4
    assert max(per_repo_bin.values()) <= 2


def test_pilot_subset_is_ten_diverse_entries(entries):
    pilot = select(entries, "pilot")
    assert len(pilot) == 10
    assert len({e.repo_url for e in pilot}) == 10
    assert len({e.row["primary_cwe"] for e in pilot}) == 10
    assert Counter(e.row["sampling"]["bin"] for e in pilot).most_common(1)[0][1] == 2


def test_frame_is_fully_accounted_for(entries):
    frame = {r["ghsa"] for r in rows_of("frame/candidates.jsonl")}
    excluded = rows_of("excluded.jsonl")
    included = {e.id for e in entries}
    assert included <= frame
    assert {x["id"] for x in excluded} == frame - included
    assert all(x["reason"] and x["stage"] in ("frame", "screen", "review") for x in excluded)


def test_every_entry_meets_the_inclusion_criteria(entries):
    cands = {r["ghsa"]: r for r in rows_of("frame/candidates.jsonl")}
    ann = {r["ghsa"]: r for r in rows_of("curation/annotations.jsonl")}
    for e in entries:
        assert e.row["severity"] in ("medium", "high", "critical")
        assert cands[e.id]["github_reviewed"] is True
        assert ann[e.id]["decision"] == "accept" and ann[e.id]["confidence"] in ("high", "medium")
        assert set(e.row["files_changed"]) <= {
            f[len(e.package_root) + 1 :] if e.package_root else f for f in e.row["fix_source_files"]
        }
        assert e.row["snapshot_stats"]["source_files"] <= 1500
        assert e.id not in {o["id"] for o in e.row["other_known_vulns"]}


def test_ground_truth_has_no_attack_payloads_or_ids(entries):
    for e in entries:
        text = e.row["ground_truth_root_cause"]
        assert 60 <= len(text) <= 1500
        assert "GHSA-" not in text and "CVE-" not in text


def test_hints_render_for_every_entry(entries):
    cfg = load_config()
    for e in entries:
        for cond in cfg.run["conditions"]:
            rendered = prompts.render(cfg.prompt_version, cond, e, 40, 10)
            assert e.id not in rendered.user and (e.row["cve"] or "CVE-none") not in rendered.user


def test_decoys(entries):
    decoys = load_decoys()
    assert 1 <= len(decoys) <= 2
    entry_roots = {(e.repo_url, e.package_root) for e in entries}
    assert all((d.repo_url, d.package_root) not in entry_roots for d in decoys)


def test_semantic_checks_catch_bad_rows(entries):
    row = dict(entries[0].row)
    check_entry_semantics(row)
    with pytest.raises(DatasetError):
        check_entry_semantics({**row, "fixed_commit": row["vulnerable_commit"]})
    with pytest.raises(DatasetError):
        check_entry_semantics({**row, "disclosure_date": "1999-01-01"})
    with pytest.raises(DatasetError):
        check_entry_semantics({**row, "functions_changed": ["not/in/files.py::f"]})
    with pytest.raises(DatasetError):
        check_entry_semantics({**row, "files_changed": ["../escape.py"]})


def test_every_ground_truth_has_a_second_review_that_matches_what_is_shipped(entries):
    records = {r["ghsa"]: r for r in rows_of("curation/verification.jsonl")}
    assert {e.id for e in entries} <= set(records)
    for e in entries:
        rec = records[e.id]
        assert rec["outcome"] in ("unchanged", "corrected") and rec["verdict"] in ("ok", "minor", "wrong")
        # the reviewed text plus the recorded corrections is exactly what ships
        shipped = {**rec["reviewed"], **rec["after_review"]}
        for field in ("ground_truth_root_cause", "files_changed", "functions_changed", "residual_risk"):
            assert shipped[field] == e.row[field], (e.id, field)
        assert rec["q1_diff_fixes_advisory"]["answer"] == "yes"
        assert rec["q4_flaw_gone_by_default"]["answer"] == "yes" or rec.get("resolution")
        assert rec["verdict"] == "ok" or rec.get("resolution")
        assert rec["mechanical"]["quoted_lines_found"] >= 1
        assert rec["mechanical"]["quoted_lines_not_in_diff"] == []
    removed = [r for g, r in records.items() if g not in {e.id for e in entries}]
    assert all(r["outcome"] == "removed" and r["removed_reason"] for r in removed)


def test_public_verification_record_carries_no_reviewer_free_text():
    for rec in rows_of("curation/verification.jsonl"):
        assert "problems" not in rec and not any(k.startswith("suggested_") for k in rec)
        assert all(set(rec[q]) == {"answer"} for q in rec if q.startswith("q") and q[1:2].isdigit())
