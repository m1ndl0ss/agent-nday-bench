"""Merge second-reviewer verdicts on the ground truths into the curation record.

Input : --in        a directory with one JSON file per reviewed entry (the reviewer's output)
        --reviewed  the ground truths exactly as the reviewer saw them (a cves.jsonl from before
                    any correction), so the record shows what each verdict was about
        --resolutions  JSON map GHSA -> what was done about a problem (optional)
Output: data/curation/verification.jsonl   answers, reviewed text, corrections, mechanical checks
        data/curation/verification.md      a sheet a person can skim, problems first
        --private-out DIR                  the same two files with the reviewer's free text

The public files leave out the reviewer's free text (evidence, problems, suggestions). It often
says where a patched tree is still weak, and that belongs in a report to the maintainers before
it belongs in a public repository (DECISIONS.md, D24).

Mechanical checks, independent of any reviewer:
  - every diff line a reviewer quotes must occur in the fix commit's diff
  - every suggested file must exist in the pre-fix tree
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from gitutil import GitError, RepoCache

QUESTIONS = (
    ("q1_diff_fixes_advisory", "diff fixes the advisory's flaw"),
    ("q2_root_cause_accurate", "root cause accurate and scoped to the patch"),
    ("q3_location_correct", "files and functions correct"),
    ("q4_flaw_gone_by_default", "flaw gone by default after the fix"),
)
GROUND_TRUTH_FIELDS = ("ground_truth_root_cause", "files_changed", "functions_changed", "residual_risk")
ORDER = {"wrong": 0, "minor": 1, "ok": 2}


def quoted_lines_found(lines: list[str], diff: str) -> tuple[int, list[str]]:
    """How many quoted lines occur in the diff (same sign, whitespace-insensitive), and which do not."""
    have = {
        (ln[0], " ".join(ln[1:].split())) for ln in diff.splitlines() if ln[:1] in "+-" and ln[:3] not in ("+++", "---")
    }
    missing = []
    for raw in lines:
        raw = raw.rstrip("\n")
        if not raw or raw[0] not in "+-":
            missing.append(raw)
            continue
        if (raw[0], " ".join(raw[1:].split())) not in have:
            missing.append(raw)
    return len(lines) - len(missing), missing


def check(row: dict[str, Any], verdict: dict[str, Any], cache: RepoCache) -> dict[str, Any]:
    slug = row["repo_url"].removeprefix("https://github.com/")
    out: dict[str, Any] = {}
    try:
        diff = cache.patch(slug, row["fixed_commit"], context=0)
        found, missing = quoted_lines_found(list(verdict.get("key_diff_lines") or []), diff)
        out["quoted_lines_found"] = found
        out["quoted_lines_not_in_diff"] = missing
    except GitError as exc:
        out["quoted_lines_error"] = str(exc)[:200]
    suggested = verdict.get("suggested_files") or []
    if suggested:
        root = row["package_root"]
        tree = set(cache.ls_tree(slug, row["vulnerable_commit"]))
        out["suggested_files_missing"] = [f for f in suggested if (f"{root}/{f}" if root else f) not in tree]
    return out


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def merge(
    verdicts: dict[str, dict[str, Any]],
    reviewed: dict[str, dict[str, Any]],
    current: dict[str, dict[str, Any]],
    excluded: dict[str, dict[str, Any]],
    resolutions: dict[str, str],
    cache: RepoCache,
) -> list[dict[str, Any]]:
    """One record per reviewed entry: verdict, the text it was about, what changed since, checks."""
    out = []
    for ghsa, verdict in verdicts.items():
        if ghsa not in reviewed:
            raise SystemExit(f"{ghsa}: verdict without the ground truth that was reviewed")
        seen = reviewed[ghsa]
        now = current.get(ghsa)
        rec = dict(verdict)
        rec["reviewed"] = {f: seen[f] for f in GROUND_TRUTH_FIELDS}
        rec["package"] = seen["package"]
        rec["pilot"] = bool(now["pilot"]) if now else False
        rec["fix_commit_url"] = f"{seen['repo_url']}/commit/{seen['fixed_commit']}"
        rec["mechanical"] = check(seen, verdict, cache)
        if now is None:
            why = excluded.get(ghsa, {})
            rec["outcome"] = "removed"
            rec["removed_reason"] = f"{why.get('reason', 'unknown')}: {why.get('detail', '')}".strip(": ")
        else:
            changed = {f: now[f] for f in GROUND_TRUTH_FIELDS if now[f] != seen[f]}
            rec["outcome"] = "corrected" if changed else "unchanged"
            rec["after_review"] = changed
        if ghsa in resolutions:
            rec["resolution"] = resolutions[ghsa]
        out.append(rec)
    missing = sorted(set(current) - set(verdicts))
    if missing:
        raise SystemExit(f"no verdict for: {', '.join(missing)}")
    return sorted(out, key=lambda r: (ORDER.get(r["verdict"], 3), r["ghsa"]))


def public(rec: dict[str, Any]) -> dict[str, Any]:
    """The record without the reviewer's free text."""
    out = {k: v for k, v in rec.items() if k != "problems" and not k.startswith("suggested_")}
    for key, _label in QUESTIONS:
        out[key] = {"answer": (rec.get(key) or {}).get("answer", "?")}
    out["n_problems"] = len(rec.get("problems") or [])
    return out


def sheet(records: list[dict[str, Any]], full: bool) -> str:
    counts = Counter(r["verdict"] for r in records)
    outcomes = Counter(r["outcome"] for r in records)
    flags = sum(1 for r in records if "residual_risk" in r.get("after_review", {}))
    texts = sum(1 for r in records if "ground_truth_root_cause" in r.get("after_review", {}))
    places = sum(1 for r in records if {"files_changed", "functions_changed"} & set(r.get("after_review", {})))
    lines = [
        "# Ground-truth verification: independent second pass" + (" (PRIVATE, full text)" if full else ""),
        "",
        "Every entry's ground truth was checked a second time by an independent LLM reviewer that was",
        "told to try to falsify it against the fix diff and the pre-fix code. The reviewer answered four",
        "questions per entry and quoted the diff lines that show the fix. A script then checked that",
        "every quoted line really occurs in the fix commit. This is a second LLM pass, not a human review.",
        "It was done without access to any model output or grade of the benchmark.",
        "",
        f"Entries reviewed: {len(records)}. Verdicts: "
        + ", ".join(f"{counts.get(v, 0)} {v}" for v in ("ok", "minor", "wrong"))
        + ".",
        f"Outcome: {outcomes.get('unchanged', 0)} unchanged, {outcomes.get('corrected', 0)} corrected, "
        f"{outcomes.get('removed', 0)} removed from the dataset.",
        f"Corrections: {texts} root-cause texts, {places} file or function lists, {flags} `residual_risk` flags.",
        "",
        "| verdict | meaning |",
        "|---|---|",
        "| ok | all four questions answered yes |",
        "| minor | imprecise wording or a secondary location; a grader would still decide correctly |",
        "| wrong | a factual, location, commit or scope error that could make a grader mis-score, "
        "or the flaw is not gone by default |",
        "",
    ]
    if full:
        lines += ["Do not publish this file: see DECISIONS.md, D24.", ""]
    else:
        lines += [
            "The reviewer's free text (evidence, problems, suggested wording) is not in this file. It often",
            "says where a patched tree is still weak, which is material for a report to the maintainers",
            "first (DECISIONS.md, D24). What is shown: the text that was reviewed, the four answers, what was",
            "changed and why, and the quoted diff lines.",
            "",
        ]
    detailed = [r for r in records if full or r["verdict"] != "ok" or r["outcome"] != "unchanged"]
    for r in detailed:
        pilot = ", pilot" if r["pilot"] else ""
        seen = r["reviewed"]
        lines += [f"## {r['ghsa']} ({r['package']}{pilot}): {r['verdict']}, {r['outcome']}", ""]
        lines.append(f"- Fix commit: {r['fix_commit_url']}")
        lines.append(f"- Root cause reviewed: {seen['ground_truth_root_cause']}")
        for key, label in QUESTIONS:
            q = r.get(key) or {}
            evidence = f". {q.get('evidence', '')}" if full else ""
            lines.append(f"- {label}: **{q.get('answer', '?')}**{evidence}")
        if full:
            lines += [f"- Problem: {problem}" for problem in r.get("problems") or []]
            if r.get("suggested_root_cause"):
                lines.append(f"- Reviewer's suggested root cause: {r['suggested_root_cause']}")
        else:
            lines.append(f"- Problems noted by the reviewer: {len(r.get('problems') or [])}")
        if r.get("resolution"):
            lines.append(f"- Resolution: {r['resolution']}")
        if r["outcome"] == "removed":
            lines.append(f"- Removed: {r['removed_reason']}")
        after = r.get("after_review", {})
        if "ground_truth_root_cause" in after:
            lines.append(f"- Root cause now: {after['ground_truth_root_cause']}")
        for field in ("files_changed", "functions_changed"):
            if field in after:
                lines.append(f"- {field} now: {', '.join(f'`{x}`' for x in after[field])}")
        if "residual_risk" in after:
            lines.append(f"- residual_risk now: {str(after['residual_risk']).lower()}")
        quoted = r.get("key_diff_lines") or []
        if quoted:
            lines += ["", "```diff", *[q.rstrip("\n") for q in quoted], "```"]
        bad = r["mechanical"].get("quoted_lines_not_in_diff") or []
        if bad:
            lines.append(f"\n{len(bad)} quoted line(s) were not found verbatim in the fix diff.")
        lines.append("")
    rest = [r for r in records if r not in detailed]
    if rest:
        lines += [
            "## Entries with verdict ok and no change",
            "",
            "All four questions answered yes. The last column counts the quoted diff lines found in the fix commit.",
            "",
            "| entry | package | fix commit | quoted lines verified |",
            "|---|---|---|---|",
        ]
        for r in rest:
            mech = r["mechanical"]
            total = len(r.get("key_diff_lines") or [])
            name = r["ghsa"] + (" (pilot)" if r["pilot"] else "")
            sha = r["fix_commit_url"].rsplit("/", 1)[1][:10]
            lines.append(
                f"| {name} | {r['package']} | [{sha}]({r['fix_commit_url']}) | "
                f"{mech.get('quoted_lines_found', 0)} of {total} |"
            )
        lines.append("")
    return "\n".join(lines)


def write(out: Path, records: list[dict[str, Any]], full: bool, stem: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with (out / f"{stem}.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for rec in sorted(records, key=lambda r: r["ghsa"]):
            fh.write(json.dumps(rec if full else public(rec), ensure_ascii=False, sort_keys=True) + "\n")
    (out / f"{stem}.md").write_text(sheet(records, full), encoding="utf-8", newline="\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="src", type=Path, required=True, help="directory with <GHSA>.json verdicts")
    ap.add_argument("--reviewed", type=Path, required=True, help="cves.jsonl as shown to the reviewer")
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--git-cache", type=Path, default=Path("data/build/git"))
    ap.add_argument("--resolutions", type=Path, help="JSON map GHSA -> how a problem was resolved")
    ap.add_argument("--private-out", type=Path, help="directory for the full record (keep it out of git)")
    args = ap.parse_args()

    current = {r["id"]: r for r in read_jsonl(args.data / "cves.jsonl")}
    reviewed = {r["id"]: r for r in read_jsonl(args.reviewed)}
    excluded = {r["id"]: r for r in read_jsonl(args.data / "excluded.jsonl")}
    verdicts = {}
    for path in sorted(args.src.glob("GHSA-*.json")):
        verdict = json.loads(path.read_text(encoding="utf-8"))
        verdicts[verdict["ghsa"]] = verdict
    resolutions: dict[str, str] = {}
    if args.resolutions:
        resolutions = json.loads(args.resolutions.read_text(encoding="utf-8"))
    unknown = sorted(set(resolutions) - set(verdicts))
    if unknown:
        raise SystemExit(f"resolution without a verdict: {', '.join(unknown)}")
    records = merge(verdicts, reviewed, current, excluded, resolutions, RepoCache(args.git_cache))

    write(args.data / "curation", records, full=False, stem="verification")
    if args.private_out:
        write(args.private_out, records, full=True, stem="verification_full")
    counts = Counter(r["verdict"] for r in records)
    outcomes = Counter(r["outcome"] for r in records)
    unverbatim = sum(1 for r in records if r["mechanical"].get("quoted_lines_not_in_diff"))
    print(f"{len(records)} reviewed: {dict(counts)}; {dict(outcomes)}")
    print(f"entries with a quoted line not in the diff: {unverbatim}")


if __name__ == "__main__":
    main()
