"""Build the candidate pool (sampling frame) from OSV bulk dumps.

Input : OSV per-ecosystem ``all.zip`` dumps (downloaded with --download or
        already present in --osv-dir).
Output: data/frame/candidates.jsonl  one row per in-scope reviewed advisory.
        data/build/osv/advisory_details.json  advisory free text, NOT committed.

Advisory free text often quotes proof-of-concept material. It is needed only
for the review packets, so it is written to an ignored file and kept out of
the committed frame.

No filtering by severity or fix availability happens here: this file is the
full frame, so later exclusions can be counted. Static data only; nothing from
the advisories is executed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

OSV_BULK = "https://storage.googleapis.com/osv-vulnerabilities/{eco}/all.zip"
COMMIT_RE = re.compile(r"github\.com/([\w.-]+)/([\w.-]+)/(?:pull/\d+/)?commits?/([0-9a-f]{7,40})", re.I)
PULL_RE = re.compile(r"github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)", re.I)
REPO_RE = re.compile(r"github\.com/([\w.-]+)/([\w.-]+)", re.I)
SEVERITY_ORDER = {"LOW": 1, "MODERATE": 2, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}


class Scope:
    """Package-name matcher built from data/scope.yaml."""

    def __init__(self, path: Path) -> None:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.ecosystems: list[str] = raw["ecosystems"]
        self.out_of_scope = {k.lower(): v for k, v in raw.get("out_of_scope", {}).items()}
        self._exact: dict[str, str] = {}
        self._regex: list[tuple[re.Pattern[str], str]] = []
        for tier, spec in raw["tiers"].items():
            for name in spec.get("exact", []):
                self._exact[name.lower()] = tier
            for pat in spec.get("regex", []):
                self._regex.append((re.compile(pat, re.I), tier))

    def tier(self, name: str) -> str | None:
        low = name.lower()
        if low in self.out_of_scope:
            return None
        if low in self._exact:
            return self._exact[low]
        for pat, tier in self._regex:
            if pat.search(low):
                return tier
        return None


def download(osv_dir: Path, ecosystems: list[str]) -> None:
    osv_dir.mkdir(parents=True, exist_ok=True)
    for eco in ecosystems:
        dest = osv_dir / f"{eco}.zip"
        if dest.exists():
            continue
        print(f"downloading {eco} ...", file=sys.stderr)
        urllib.request.urlretrieve(OSV_BULK.format(eco=eco), dest)


def iter_records(osv_dir: Path, eco: str) -> Iterator[dict[str, Any]]:
    with zipfile.ZipFile(osv_dir / f"{eco}.zip") as zf:
        for name in zf.namelist():
            if not name.endswith(".json") or name.startswith("MAL-"):
                continue
            yield json.loads(zf.read(name))


def _norm_repo(owner: str, repo: str) -> str:
    return f"{owner}/{repo.removesuffix('.git')}".lower()


def extract_fix_refs(rec: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return (commits, pulls) referenced by an OSV record."""
    commits: dict[tuple[str, str], dict[str, str]] = {}
    pulls: dict[tuple[str, str], dict[str, str]] = {}
    for ref in rec.get("references", []):
        url = ref.get("url", "")
        m = COMMIT_RE.search(url)
        if m:
            repo = _norm_repo(m.group(1), m.group(2))
            commits[(repo, m.group(3).lower())] = {
                "repo": repo,
                "sha": m.group(3).lower(),
                "ref_type": ref.get("type", ""),
            }
            continue
        m = PULL_RE.search(url)
        if m:
            repo = _norm_repo(m.group(1), m.group(2))
            pulls[(repo, m.group(3))] = {"repo": repo, "number": m.group(3)}
    for aff in rec.get("affected", []):
        for rng in aff.get("ranges", []):
            if rng.get("type") != "GIT":
                continue
            m = REPO_RE.search(rng.get("repo", ""))
            if not m:
                continue
            repo = _norm_repo(m.group(1), m.group(2))
            for ev in rng.get("events", []):
                sha = ev.get("fixed")
                if sha and re.fullmatch(r"[0-9a-f]{40}", sha):
                    commits.setdefault((repo, sha), {"repo": repo, "sha": sha, "ref_type": "GIT_RANGE"})
    return list(commits.values()), list(pulls.values())


def version_events(aff: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    introduced: list[str] = []
    fixed: list[str] = []
    last_affected: list[str] = []
    for rng in aff.get("ranges", []):
        if rng.get("type") not in ("ECOSYSTEM", "SEMVER"):
            continue
        for ev in rng.get("events", []):
            if "introduced" in ev:
                introduced.append(ev["introduced"])
            if "fixed" in ev:
                fixed.append(ev["fixed"])
            if "last_affected" in ev:
                last_affected.append(ev["last_affected"])
    return introduced, fixed, last_affected


def build(osv_dir: Path, scope: Scope) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    alias_refs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for eco in scope.ecosystems:
        for rec in iter_records(osv_dir, eco):
            if rec.get("withdrawn"):
                continue
            pkgs = []
            for aff in rec.get("affected", []):
                pkg = aff.get("package", {})
                if pkg.get("ecosystem", "").split(":")[0] != eco:
                    continue
                tier = scope.tier(pkg.get("name", ""))
                if tier is None:
                    continue
                intro, fixed, last = version_events(aff)
                pkgs.append(
                    {
                        "ecosystem": eco,
                        "name": pkg["name"],
                        "tier": tier,
                        "introduced": intro,
                        "fixed": fixed,
                        "last_affected": last,
                    }
                )
            if not pkgs:
                continue
            rid = rec["id"]
            if not rid.startswith("GHSA-"):
                # Non-GHSA duplicates (PYSEC, ...) only contribute extra fix references.
                for alias in rec.get("aliases", []):
                    alias_refs[alias].append(rec)
                continue
            entry = by_id.setdefault(
                rid,
                {
                    "ghsa": rid,
                    "cve": next((a for a in rec.get("aliases", []) if a.startswith("CVE-")), None),
                    "aliases": rec.get("aliases", []),
                    "published": rec.get("published", "")[:10],
                    "modified": rec.get("modified", "")[:10],
                    "summary": rec.get("summary", ""),
                    "details": rec.get("details", ""),
                    "severity": (rec.get("database_specific", {}).get("severity") or "").upper(),
                    "cvss": [s.get("score", "") for s in rec.get("severity", [])],
                    "cwe": rec.get("database_specific", {}).get("cwe_ids", []),
                    "github_reviewed": rec.get("database_specific", {}).get("github_reviewed"),
                    "packages": [],
                    "references": [r.get("url", "") for r in rec.get("references", [])],
                    "_recs": [],
                },
            )
            known = {(p["ecosystem"], p["name"]) for p in entry["packages"]}
            entry["packages"].extend(p for p in pkgs if (p["ecosystem"], p["name"]) not in known)
            entry["_recs"].append(rec)

    out: list[dict[str, Any]] = []
    for rid, entry in by_id.items():
        recs = entry.pop("_recs")
        extra = alias_refs.get(rid, [])
        for alias in entry["aliases"]:
            extra.extend(alias_refs.get(alias, []))
        commits: dict[tuple[str, str], dict[str, str]] = {}
        pulls: dict[tuple[str, str], dict[str, str]] = {}
        for rec in [*recs, *extra]:
            c, p = extract_fix_refs(rec)
            for item in c:
                commits.setdefault((item["repo"], item["sha"]), item)
            for item in p:
                pulls.setdefault((item["repo"], item["number"]), item)
        entry["fix_commits"] = sorted(commits.values(), key=lambda x: (x["repo"], x["sha"]))
        entry["fix_pulls"] = sorted(pulls.values(), key=lambda x: (x["repo"], x["number"]))
        repos = [m for u in entry["references"] if (m := REPO_RE.search(u))]
        entry["repo"] = (
            entry["fix_commits"][0]["repo"]
            if entry["fix_commits"]
            else (_norm_repo(repos[0].group(1), repos[0].group(2)) if repos else None)
        )
        entry["tier"] = entry["packages"][0]["tier"]
        entry["severity_rank"] = SEVERITY_ORDER.get(entry["severity"], 0)
        out.append(entry)
    out.sort(key=lambda e: e["ghsa"])
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--osv-dir", type=Path, default=Path("data/build/osv"))
    ap.add_argument("--scope", type=Path, default=Path("data/scope.yaml"))
    ap.add_argument("--out", type=Path, default=Path("data/frame/candidates.jsonl"))
    ap.add_argument("--details-out", type=Path, default=Path("data/build/osv/advisory_details.json"))
    ap.add_argument("--download", action="store_true", help="fetch missing OSV dumps")
    args = ap.parse_args()

    scope = Scope(args.scope)
    if args.download:
        download(args.osv_dir, scope.ecosystems)
    rows = build(args.osv_dir, scope)
    details = {row["ghsa"]: row.pop("details") for row in rows}
    args.details_out.parent.mkdir(parents=True, exist_ok=True)
    args.details_out.write_text(json.dumps(details, ensure_ascii=False), encoding="utf-8")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    print(f"{len(rows)} in-scope advisories -> {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
