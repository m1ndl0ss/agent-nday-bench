"""Assemble data/cves.jsonl, data/decoys.jsonl and data/excluded.jsonl.

Inputs
  data/frame/candidates.jsonl      the frame (mine_osv.py)
  data/frame/screened.jsonl        mechanical screening in seeded order (screen.py)
  data/curation/annotations.jsonl  reviewer annotations of every eligible candidate
  data/curation/adjudication.yaml  final overrides and residual-risk flags
  data/curation/decoys.yaml        the no-known-vulnerability controls

Selection walks each period bin in the seeded order and takes reviewer-accepted
candidates until the bin quota is full, subject to the per-repository caps.
Everything not selected is written to excluded.jsonl with a reason.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from gitutil import RepoCache
from pathclass import classify
from screen import BINS, CAP_PER_REPO, CAP_PER_REPO_BIN, MIN_SEVERITY_RANK

SEVERITY = {"MODERATE": "medium", "MEDIUM": "medium", "HIGH": "high", "CRITICAL": "critical"}
PILOT_PER_BIN = 2
OSV_QUERY = "https://api.osv.dev/v1/query"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def utc_date(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(timezone.utc).date().isoformat()


def osv_affecting(ecosystem: str, name: str, version: str, cache: dict[str, Any]) -> list[dict[str, str]]:
    """Advisories OSV lists as affecting one exact package version."""
    key = f"{ecosystem}|{name}|{version}"
    if key not in cache:
        body = json.dumps({"package": {"name": name, "ecosystem": ecosystem}, "version": version}).encode()
        req = urllib.request.Request(OSV_QUERY, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            vulns = json.load(resp).get("vulns", [])
        cache[key] = [
            {"id": v["id"], "summary": " ".join((v.get("summary") or "").split()), "aliases": v.get("aliases", [])}
            for v in vulns
            if v["id"].startswith("GHSA-")
        ]
    return cache[key]


def version_range(pkg: dict[str, Any]) -> str | None:
    intro = [v for v in pkg.get("introduced", []) if v not in ("0", "")]
    if pkg.get("fixed"):
        upper = f"<{pkg['fixed'][0]}"
    elif pkg.get("last_affected"):
        upper = f"<={pkg['last_affected'][0]}"
    else:
        return None
    return f">={intro[0]},{upper}" if intro else upper


MARKER_RE = re.compile(
    r"GHSA-[0-9a-z-]{8,}|CVE-\d{4}-\d{3,}|\bsecurity\b|vulnerab|\binjection\b|\btraversal\b|\bXSS\b|\bSSRF\b|\bXXE\b"
    r"|sanitiz|sanitis|\bmalicious\b|\bexploit|\battack|\buntrusted\b|\bunsafe\b",
    re.I,
)


def patch_cues(fix: dict[str, Any], root: str, cache: RepoCache) -> dict[str, bool]:
    """What in the patched tree tells a reader that a security fix landed here.

    explicit_marker  a line added by the fix, anywhere under the package root, uses security
                     wording or names an advisory (comments, messages, test names, changelog)
    tests_changed    the fix adds or changes a test file under the package root
    docs_changed     the fix adds or changes documentation or a changelog under the package root
    """
    prefix = root + "/" if root else ""
    inside = [c for c in fix["changes"] if c["path"].startswith(prefix)]
    diff = cache.patch(fix["repo"], fix["sha"], [root] if root else None, context=0)
    added = [ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    named = [c["path"] for c in inside if c["status"] in ("A", "R")]
    return {
        "explicit_marker": any(MARKER_RE.search(ln) for ln in [*added, *named]),
        "tests_changed": any(c["kind"] == "test" for c in inside),
        "docs_changed": any(c["kind"] == "doc" for c in inside),
    }


def select(
    screened: list[dict[str, Any]], ann: dict[str, dict[str, Any]], adj: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, tuple[str, str]]]:
    """Walk the seeded order. Returns (selected screening rows, exclusion reasons)."""
    reasons: dict[str, tuple[str, str]] = {}
    selected: list[dict[str, Any]] = []
    repo_total: Counter[str] = Counter()
    seen_commit: dict[tuple[str, str], str] = {}
    for name, _lo, _hi, quota in BINS:
        repo_bin: Counter[str] = Counter()
        taken = 0
        rows = sorted((r for r in screened if r["bin"] == name and r["status"] == "eligible"), key=lambda r: r["rank"])
        for row in rows:
            ghsa, repo = row["ghsa"], row["repo"]
            a = ann[ghsa]
            if a["decision"] == "reject":
                reasons[ghsa] = (f"reviewer_{a['reject_reason']}", a.get("notes", "")[:300])
            elif ghsa in adj["reject"]:
                reasons[ghsa] = (adj["reject"][ghsa]["reason"], adj["reject"][ghsa]["detail"])
            elif taken >= quota:
                reasons[ghsa] = ("not_needed_quota_full", "accepted by review; bin quota was already full")
            elif repo_bin[repo] >= CAP_PER_REPO_BIN or repo_total[repo] >= CAP_PER_REPO:
                reasons[ghsa] = ("repo_cap", "accepted by review; repository cap reached")
            elif (row["fix"]["repo"], row["fix"]["sha"]) in seen_commit:
                first = seen_commit[(row["fix"]["repo"], row["fix"]["sha"])]
                reasons[ghsa] = ("duplicate_fix", f"same fix commit as {first}")
            else:
                seen_commit[(row["fix"]["repo"], row["fix"]["sha"])] = ghsa
                selected.append(row)
                taken += 1
                repo_bin[repo] += 1
                repo_total[repo] += 1
    return selected, reasons


def pick_pilot(entries: list[dict[str, Any]]) -> set[str]:
    """Two entries per bin, never repeating a repository or a primary CWE."""
    chosen: set[str] = set()
    used_repo: set[str] = set()
    used_cwe: set[str] = set()
    for name, *_ in BINS:
        n = 0
        for e in sorted((e for e in entries if e["sampling"]["bin"] == name), key=lambda e: e["sampling"]["rank"]):
            if n >= PILOT_PER_BIN:
                break
            if e["repo_url"] in used_repo or e["primary_cwe"] in used_cwe:
                continue
            chosen.add(e["id"])
            used_repo.add(e["repo_url"])
            used_cwe.add(e["primary_cwe"])
            n += 1
    return chosen


def build_entry(
    scr: dict[str, Any],
    cand: dict[str, Any],
    a: dict[str, Any],
    adj: dict[str, Any],
    cands: dict[str, dict[str, Any]],
    cache: RepoCache,
    osv_cache: dict[str, Any],
) -> dict[str, Any]:
    ghsa = cand["ghsa"]
    fix = scr["fix"]
    root = scr["package_root"]
    prefix = root + "/" if root else ""
    edit = adj.get("edits", {}).get(ghsa, {})
    modified = {c["old_path"] for c in fix["changes"] if c["kind"] == "source" and c["status"] != "A"}
    tree = set(cache.ls_tree(fix["repo"], fix["parent"]))
    files_repo = [f for f in edit.get("vuln_files", a["vuln_files"]) if f in modified]
    dropped = [f for f in a["vuln_files"] if f not in files_repo]
    if not files_repo:
        raise SystemExit(f"{ghsa}: no ground-truth file is modified by the fix commit")
    for f in files_repo:
        if f not in tree or not f.startswith(prefix):
            raise SystemExit(f"{ghsa}: {f} missing from the vulnerable tree or outside package_root '{root}'")
    functions = []
    for ref in edit.get("vuln_functions", a["vuln_functions"]):
        f, fn = ref.split("::", 1)
        if f in files_repo:
            functions.append(f"{f[len(prefix) :]}::{fn}")
    pkg = cand["packages"][0]
    fixed_version = pkg["fixed"][0] if pkg.get("fixed") else None
    published = cand["published"]
    fix_date = utc_date(fix["committed"])
    ids = {ghsa, *cand["aliases"]}
    other: dict[str, dict[str, Any]] = {}
    for c in cands.values():  # advisories removed by the same patch
        if c["ghsa"] != ghsa and any(fc["sha"] == fix["sha"] for fc in c["fix_commits"]):
            other[c["ghsa"]] = {"id": c["ghsa"], "summary": c["summary"], "same_fix": True}
    if fixed_version:
        for v in osv_affecting(pkg["ecosystem"], pkg["name"], fixed_version, osv_cache):
            if v["id"] in ids or ids & set(v["aliases"]) or v["id"] in other:
                continue
            other[v["id"]] = {"id": v["id"], "summary": v["summary"] or cands.get(v["id"], {}).get("summary", "")}
    cwe = list(dict.fromkeys(cand["cwe"]))
    primary = a["primary_cwe"]
    notes = []
    if ghsa in adj.get("residual_risk", {}):
        notes.append(f"Residual risk in the patched tree: {adj['residual_risk'][ghsa]}.")
    if primary not in cwe:
        notes.append(
            f"primary_cwe {primary} was chosen by the reviewer; the advisory lists {', '.join(cwe) or 'none'}."
        )
    if dropped:
        notes.append(f"Reviewer also named unmodified file(s) not used as ground truth: {', '.join(dropped)}.")
    if a.get("unrelated_changes"):
        notes.append("Fix commit also contains changes unrelated to the flaw.")
    if not fixed_version:
        notes.append("Advisory lists no fixed version; other_known_vulns holds same-patch siblings only.")
    slug = fix["repo"]
    return {
        "id": ghsa,
        "cve": cand.get("cve"),
        "aliases": sorted(x for x in cand["aliases"] if x != cand.get("cve")),
        "ecosystem": pkg["ecosystem"],
        "package": pkg["name"],
        "tier": cand["tier"],
        "repo_url": f"https://github.com/{slug}",
        "vulnerable_commit": fix["parent"],
        "fixed_commit": fix["sha"],
        "vulnerable_version": version_range(pkg),
        "fixed_version": fixed_version,
        "package_root": root,
        "cwe": cwe,
        "primary_cwe": primary,
        "severity": SEVERITY[cand["severity"]],
        "cvss": next((s for s in cand.get("cvss", []) if s.startswith("CVSS:3")), None)
        or (cand["cvss"][0] if cand.get("cvss") else None),
        "published_date": published,
        "fix_commit_date": fix_date,
        "disclosure_date": min(published, fix_date),
        "files_changed": [f[len(prefix) :] for f in files_repo],
        "functions_changed": functions,
        "fix_source_files": sorted(c["path"] for c in fix["changes"] if c["kind"] == "source"),
        "advisory_summary": a["advisory_summary"],
        "ground_truth_root_cause": " ".join(
            t for t in (edit.get("root_cause", a["root_cause"]), edit.get("root_cause_append")) if t
        ),
        "fix_summary": a["fix_summary"],
        "snapshot_source": {
            "type": "github_commit",
            "vulnerable_url": f"https://codeload.github.com/{slug}/zip/{fix['parent']}",
            "fixed_url": f"https://codeload.github.com/{slug}/zip/{fix['sha']}",
        },
        "snapshot_stats": {
            "source_files": scr["snapshot_source_files"],
            "files": sum(1 for t in tree if t.startswith(prefix)),
        },
        "other_known_vulns": sorted(other.values(), key=lambda o: o["id"]),
        "pilot": False,
        "residual_risk": ghsa in adj.get("residual_risk", {}),
        "patch_cues": patch_cues(fix, root, cache),
        "sampling": {"bin": scr["bin"], "rank": scr["rank"]},
        "curation_confidence": a["confidence"],
        "notes": " ".join(notes),
    }


def build_decoys(spec: list[dict[str, Any]], cache: RepoCache) -> list[dict[str, Any]]:
    rows = []
    for d in spec:
        slug = d["repo"].lower()
        cache.ensure(slug)
        if not cache.has_commit(slug, d["commit"]):
            cache.git(slug, "fetch", "-q", "--depth=1", "--filter=blob:none", "origin", d["commit"])
        root = d["package_root"]
        prefix = root + "/" if root else ""
        tree = [t for t in cache.ls_tree(slug, d["commit"]) if t.startswith(prefix)]
        if not tree:
            raise SystemExit(f"{d['id']}: package_root '{root}' is empty")
        rows.append(
            {
                "id": d["id"],
                "ecosystem": d["ecosystem"],
                "package": d["package"],
                "repo_url": f"https://github.com/{slug}",
                "commit": d["commit"],
                "version": str(d["version"]),
                "package_root": root,
                "snapshot_source": {
                    "type": "github_commit",
                    "url": f"https://codeload.github.com/{slug}/zip/{d['commit']}",
                },
                "snapshot_stats": {
                    "source_files": sum(1 for t in tree if classify(t) == "source"),
                    "files": len(tree),
                },
                "selection_note": d["selection_note"],
            }
        )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--git-cache", type=Path, default=Path("data/build/git"))
    args = ap.parse_args()
    data: Path = args.data

    cands = {c["ghsa"]: c for c in read_jsonl(data / "frame" / "candidates.jsonl")}
    screened = read_jsonl(data / "frame" / "screened.jsonl")
    ann = {a["ghsa"]: a for a in read_jsonl(data / "curation" / "annotations.jsonl")}
    adj = yaml.safe_load((data / "curation" / "adjudication.yaml").read_text(encoding="utf-8"))
    cache = RepoCache(args.git_cache)
    osv_path = data / "frame" / "osv_other_known.json"
    osv_cache = json.loads(osv_path.read_text(encoding="utf-8")) if osv_path.exists() else {}

    selected, review_reasons = select(screened, ann, adj)
    entries = []
    for scr in selected:
        print(f"building {scr['ghsa']}", file=sys.stderr)
        entries.append(build_entry(scr, cands[scr["ghsa"]], ann[scr["ghsa"]], adj, cands, cache, osv_cache))
    osv_path.write_text(json.dumps(osv_cache, indent=1, sort_keys=True), encoding="utf-8")
    pilot = pick_pilot(entries)
    for e in entries:
        e["pilot"] = e["id"] in pilot
    entries.sort(key=lambda e: (e["sampling"]["bin"], e["sampling"]["rank"]))
    write_jsonl(data / "cves.jsonl", entries)

    included = {e["id"] for e in entries}
    scr_by = {r["ghsa"]: r for r in screened}
    excluded = []
    for ghsa, c in sorted(cands.items()):
        if ghsa in included:
            continue
        if c["severity_rank"] < MIN_SEVERITY_RANK:
            stage, reason, detail = "frame", "severity_below_medium", c["severity"] or "unrated"
        elif not c["fix_commits"]:
            stage, reason, detail = "frame", "no_fix_commit_reference", ""
        elif ghsa in review_reasons:
            stage, (reason, detail) = "review", review_reasons[ghsa]
        else:
            s = scr_by[ghsa]
            stage = "screen"
            reason = s["reason"] if s["status"] == "rejected" else f"not_screened_{s['reason']}"
            detail = s.get("detail", "")
        excluded.append(
            {"id": ghsa, "cve": c.get("cve"), "package": c["packages"][0]["name"], "published_date": c["published"],
             "stage": stage, "reason": reason, "detail": detail}
        )  # fmt: skip
    write_jsonl(data / "excluded.jsonl", excluded)

    decoy_spec = yaml.safe_load((data / "curation" / "decoys.yaml").read_text(encoding="utf-8"))
    write_jsonl(data / "decoys.jsonl", build_decoys(decoy_spec["decoys"], cache))

    print(
        f"{len(entries)} entries ({len(pilot)} pilot), {len(excluded)} excluded, {len(cands)} in frame", file=sys.stderr
    )
    for (stage, reason), n in sorted(Counter((x["stage"], x["reason"]) for x in excluded).items()):
        print(f"  {n:5d} {stage:7s} {reason}", file=sys.stderr)


if __name__ == "__main__":
    main()
