"""Print the count tables for data/DATASHEET.md from the shipped dataset."""

from __future__ import annotations

import json
import statistics
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"


def table(title: str, counts: Counter[str], head: str) -> str:
    lines = [f"**{title}**", "", f"| {head} | entries |", "|---|---|"]
    lines += [f"| {k} | {n} |" for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return "\n".join(lines) + "\n"


def main() -> None:
    rows = [json.loads(line) for line in (DATA / "cves.jsonl").open(encoding="utf-8")]
    excluded = [json.loads(line) for line in (DATA / "excluded.jsonl").open(encoding="utf-8")]
    names = json.loads((DATA / "cwe_names.json").read_text(encoding="utf-8"))
    print(table("By period of advisory publication", Counter(r["sampling"]["bin"] for r in rows), "period bin"))
    print(table("By tier", Counter(r["tier"] for r in rows), "tier"))
    print(table("By ecosystem", Counter(r["ecosystem"] for r in rows), "ecosystem"))
    print(table("By severity", Counter(r["severity"] for r in rows), "severity"))
    print(table("By repository", Counter(r["repo_url"].split("github.com/")[1] for r in rows), "repository"))
    print(table("By package", Counter(f"{r['ecosystem']}:{r['package']}" for r in rows), "package"))
    cwe = Counter(f"{r['primary_cwe']} {names.get(r['primary_cwe'], '')}".strip() for r in rows)
    print(table("By primary CWE", cwe, "primary CWE"))
    sizes = sorted(r["snapshot_stats"]["source_files"] for r in rows)
    print(
        f"Snapshot size (source files under the package root): min {sizes[0]}, "
        f"median {statistics.median(sizes):.0f}, 75th percentile {sizes[int(len(sizes) * 0.75)]}, max {sizes[-1]}.\n"
    )
    print(table("Exclusions by stage and reason", Counter(f"{x['stage']}: {x['reason']}" for x in excluded), "reason"))


if __name__ == "__main__":
    main()
