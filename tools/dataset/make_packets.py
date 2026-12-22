"""Write one review packet per mechanically eligible candidate.

A packet holds the advisory text, the fix-commit metadata and the source diff
so a curator can (a) confirm the entry meets the manual criteria and (b) write
the ground-truth root cause. Packets are scratch material and are not committed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from funcs import functions_for
from gitutil import GitError, RepoCache

MAX_DIFF_LINES = 260


def packet(cand: dict[str, Any], scr: dict[str, Any], cache: RepoCache) -> tuple[str, dict[str, Any]]:
    fix = scr["fix"]
    repo, sha, parent = fix["repo"], fix["sha"], fix["parent"]
    src = [c for c in fix["changes"] if c["kind"] == "source"]
    funcs: dict[str, list[str]] = {}
    for c in src:
        if c["status"] == "A":
            continue
        try:
            old = cache.show_file(repo, parent, c["old_path"])
            patch0 = cache.patch(repo, sha, [c["old_path"], c["path"]], context=0)
        except GitError:
            continue
        funcs[c["old_path"]] = functions_for(c["old_path"], old, patch0)
    diff = cache.patch(repo, sha, [p for c in src for p in {c["path"], c["old_path"]}], context=4)
    diff_lines = [ln[:400] for ln in diff.splitlines()]
    truncated = len(diff_lines) > MAX_DIFF_LINES
    pkgs = ", ".join(f"{p['ecosystem']}:{p['name']} (fixed {p['fixed']})" for p in cand["packages"])
    files = "\n".join(
        f"  [{c['kind']:8s}] {c['status']} {c['path']} (+{c['added']}/-{c['deleted']})" for c in fix["changes"]
    )
    text = f"""# {cand["ghsa"]} ({cand.get("cve")})
bin: {scr["bin"]}  rank: {scr["rank"]}  repo: {repo}
packages: {pkgs}
severity: {cand["severity"]}  cwe: {cand["cwe"]}  published: {cand["published"]}
package_root (auto): '{scr["package_root"]}'  source files in root: {scr["snapshot_source_files"]}

## Advisory summary
{cand["summary"]}

## Advisory details (truncated)
{cand["details"][:3000]}

## Fix commit {sha}
subject: {fix["subject"]}
committed: {fix["committed"]}
files:
{files}

## Auto-extracted enclosing functions (pre-fix side, heuristic)
{json.dumps(funcs, indent=1)}

## Source diff (tests/docs omitted{", TRUNCATED" if truncated else ""})
```diff
{chr(10).join(diff_lines[:MAX_DIFF_LINES])}
```
"""
    return text, {"functions_auto": funcs}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--candidates", type=Path, default=Path("data/frame/candidates.jsonl"))
    ap.add_argument("--screened", type=Path, default=Path("data/frame/screened.jsonl"))
    ap.add_argument("--git-cache", type=Path, default=Path("data/build/git"))
    ap.add_argument("--details", type=Path, default=Path("data/build/osv/advisory_details.json"))
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    cands = {r["ghsa"]: r for r in map(json.loads, args.candidates.open(encoding="utf-8"))}
    details = json.loads(args.details.read_text(encoding="utf-8")) if args.details.exists() else {}
    for ghsa, cand in cands.items():
        cand.setdefault("details", details.get(ghsa, "(advisory text not available; re-run mine_osv.py)"))
    cache = RepoCache(args.git_cache)
    auto: dict[str, Any] = {}
    for scr in map(json.loads, args.screened.open(encoding="utf-8")):
        if scr["status"] != "eligible":
            continue
        text, extra = packet(cands[scr["ghsa"]], scr, cache)
        d = args.out / scr["bin"]
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{scr['rank']:03d}_{scr['ghsa']}.md").write_text(text, encoding="utf-8")
        auto[scr["ghsa"]] = extra
    (args.out / "auto.json").write_text(json.dumps(auto, indent=1), encoding="utf-8")
    print(f"{len(auto)} packets -> {args.out}")


if __name__ == "__main__":
    main()
