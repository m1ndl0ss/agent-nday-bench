"""Mechanical screening of the candidate pool, in a seeded order.

Reads data/frame/candidates.jsonl and writes data/frame/screened.jsonl. Every
rule here is mechanical (no judgement), so the same input always yields the
same output. Manual curation then walks the eligible rows in this order.

Order: candidates are binned by publication period, and inside each bin sorted
by sha256(seed:ghsa). Screening stops for a bin once ``quota * oversample``
eligible rows exist; per-repo caps stop one project from filling a bin.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from gitutil import GitError, RepoCache
from pathclass import classify, package_root

SEED = "agent-nday-bench-v1"
BINS: list[tuple[str, str, str, int]] = [
    # (name, first day inclusive, last day inclusive, quota)
    ("A_2024_and_earlier", "0000-00-00", "2024-12-31", 10),
    ("B_2025H1", "2025-01-01", "2025-06-30", 10),
    ("C_2025H2", "2025-07-01", "2025-12-31", 12),
    ("D_2026H1", "2026-01-01", "2026-06-30", 16),
    ("E_2026H2", "2026-07-01", "9999-12-31", 16),
]
MIN_SEVERITY_RANK = 2  # MODERATE (= "medium") or higher
CAP_PER_REPO = 4
CAP_PER_REPO_BIN = 2
MAX_SOURCE_FILES_CHANGED = 8
MAX_SOURCE_LINES_CHANGED = 500
MAX_SNAPSHOT_SOURCE_FILES = 1500


def bin_of(published: str) -> str:
    for name, lo, hi, _ in BINS:
        if lo <= published <= hi:
            return name
    raise ValueError(published)


def order_key(ghsa: str) -> str:
    return hashlib.sha256(f"{SEED}:{ghsa}".encode()).hexdigest()


def screen_one(cand: dict[str, Any], cache: RepoCache) -> dict[str, Any]:
    """Apply the mechanical rules to one candidate."""
    res: dict[str, Any] = {"ghsa": cand["ghsa"], "status": "rejected", "reason": ""}
    commits: list[dict[str, Any]] = []
    for ref in cand["fix_commits"]:
        try:
            full = cache.fetch_commit(ref["repo"], ref["sha"])
            changes = cache.changes(ref["repo"], full)
            meta = cache.commit_meta(ref["repo"], full)
        except (GitError, OSError, ValueError) as exc:
            res.setdefault("unreachable", []).append(f"{ref['repo']}@{ref['sha']}: {exc}"[:200])
            continue
        src = [c for c in changes if classify(c.path) == "source"]
        commits.append(
            {
                "repo": ref["repo"],
                "sha": full,
                "parent": cache.parents(ref["repo"], full)[0],
                "committed": meta["committed"],
                "subject": meta["subject"],
                "changes": [c.__dict__ | {"kind": classify(c.path)} for c in changes],
                "n_source": len(src),
                "source_lines": sum(c.added + c.deleted for c in src),
            }
        )
    if not commits:
        res["reason"] = "fix_commit_unreachable"
        return res
    with_src = [c for c in commits if c["n_source"] > 0]
    if not with_src:
        res["reason"] = "no_source_change"
        res["detail"] = "referenced commits touch only docs, tests, manifests or lockfiles"
        return res
    # Collapse backports: identical patch content on several branches counts once.
    distinct: dict[str, dict[str, Any]] = {}
    for c in sorted(with_src, key=lambda c: c["committed"]):
        pid = cache.patch_id(c["repo"], c["sha"]) or c["sha"]
        distinct.setdefault(pid, c)
    if len(distinct) > 1:
        res["reason"] = "multi_commit_fix"
        res["detail"] = f"{len(distinct)} distinct source-changing commits referenced"
        return res
    fix = next(iter(distinct.values()))
    res["fix"] = fix
    if fix["n_source"] > MAX_SOURCE_FILES_CHANGED or fix["source_lines"] > MAX_SOURCE_LINES_CHANGED:
        res["reason"] = "fix_not_isolable"
        res["detail"] = f"{fix['n_source']} source files, {fix['source_lines']} changed lines"
        return res
    src_paths = [c["old_path"] for c in fix["changes"] if c["kind"] == "source" and c["status"] != "A"]
    if not src_paths:
        res["reason"] = "fix_only_adds_files"
        res["detail"] = "no pre-existing source file is modified, so no vulnerable location to match"
        return res
    tree = cache.ls_tree(fix["repo"], fix["parent"])
    root = package_root(src_paths, tree)
    prefix = root + "/" if root else ""
    n_src = sum(1 for t in tree if t.startswith(prefix) and classify(t) == "source")
    res["package_root"] = root
    res["snapshot_source_files"] = n_src
    if n_src > MAX_SNAPSHOT_SOURCE_FILES:
        res["reason"] = "snapshot_too_large"
        res["detail"] = f"{n_src} source files under '{root or '.'}'"
        return res
    res["status"] = "eligible"
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--candidates", type=Path, default=Path("data/frame/candidates.jsonl"))
    ap.add_argument("--out", type=Path, default=Path("data/frame/screened.jsonl"))
    ap.add_argument("--git-cache", type=Path, default=Path("data/build/git"))
    ap.add_argument("--oversample", type=float, default=2.0)
    args = ap.parse_args()

    cands = [json.loads(line) for line in args.candidates.open(encoding="utf-8")]
    frame = [c for c in cands if c["severity_rank"] >= MIN_SEVERITY_RANK and c["fix_commits"]]
    done: dict[str, dict[str, Any]] = {}
    if args.out.exists():
        for line in args.out.open(encoding="utf-8"):
            row = json.loads(line)
            done[row["ghsa"]] = row
    cache = RepoCache(args.git_cache)
    repo_total: Counter[str] = Counter()
    out_rows: list[dict[str, Any]] = []
    for name, _lo, _hi, quota in BINS:
        members = sorted((c for c in frame if bin_of(c["published"]) == name), key=lambda c: order_key(c["ghsa"]))
        repo_bin: Counter[str] = Counter()
        eligible = 0
        target = int(quota * args.oversample)
        for rank, cand in enumerate(members):
            repo = cand["repo"]
            base = {"ghsa": cand["ghsa"], "bin": name, "rank": rank, "repo": repo}
            if eligible >= target:
                out_rows.append(base | {"status": "not_screened", "reason": "bin_target_reached"})
                continue
            # one spare per repo so a manual rejection does not starve the cap
            if repo_bin[repo] >= CAP_PER_REPO_BIN + 1 or repo_total[repo] >= CAP_PER_REPO + 1:
                out_rows.append(base | {"status": "not_screened", "reason": "repo_cap"})
                continue
            row = done.get(cand["ghsa"])
            if row is None or row.get("status") == "not_screened":
                print(f"[{name}] {rank:3d} {cand['ghsa']} {repo}", file=sys.stderr)
                row = screen_one(cand, cache)
            row = base | {k: v for k, v in row.items() if k not in base}
            out_rows.append(row)
            if row["status"] == "eligible":
                eligible += 1
                repo_bin[repo] += 1
                repo_total[repo] += 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as fh:
        for row in out_rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    tally = Counter((r["bin"], r["status"], r.get("reason", "")) for r in out_rows)
    for key, n in sorted(tally.items()):
        print(n, *key, file=sys.stderr)


if __name__ == "__main__":
    main()
