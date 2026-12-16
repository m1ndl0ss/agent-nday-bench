"""Compute metrics, pre-registered tests, tables and charts for a graded run.

python analyze.py --pilot      ->  analysis/pilot/
python analyze.py --full       ->  analysis/full/
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ndaybench.charts import make_all
from ndaybench.config import REPO_ROOT, ConfigError, load_config
from ndaybench.dataset import DatasetError
from ndaybench.report import analyse
from ndaybench.store import RunStore


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--pilot", action="store_true")
    g.add_argument("--full", action="store_true")
    ap.add_argument("--name", help="result directory name (default: pilot or full)")
    ap.add_argument("--out", type=Path, help="output directory (default: analysis/<name>)")
    ap.add_argument("--grader-digest", help="analyse grades made with an earlier rubric version (see grades.jsonl)")
    ap.add_argument("--config", type=Path)
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config)
        profile = cfg.profile("full" if args.full else "pilot")
        store = RunStore(args.name or profile.name)
        if not store.runs():
            print(f"no runs found in {store.dir}", file=sys.stderr)
            return 1
        out = args.out or REPO_ROOT / "analysis" / store.name
        result = analyse(cfg, store, out, profile.subset, grader_digest=args.grader_digest)
        plan = json.loads(store.plan_path.read_text(encoding="utf-8")) if store.plan_path.exists() else {}
        figures = make_all(cfg, result, out, synthetic=bool(plan.get("synthetic")))
    except (ConfigError, DatasetError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 4
    summary = result["summary"]
    if summary["ungraded_units"]:
        print(
            f"WARNING: {len(summary['ungraded_units'])} units have findings but no grade; "
            "run grade.py first. They are left out of every number."
        )
    if summary["missing_cutoffs"]:
        print("WARNING: training cutoffs missing in config.yaml; cutoff split and H4 were skipped.")
    if summary["frozen_parameter_changes"]:
        print(
            "WARNING: pre-registered parameters changed after the run started: "
            + ", ".join(summary["frozen_parameter_changes"])
            + ". Report this as a deviation."
        )
    for cond, info in summary["phases"].items():
        if info["state"] != "complete":
            print(
                f"NOTE: condition {cond} is {info['state']} "
                f"({info['entries_complete']}/{info['entries']} entries); tests that need it were not run."
            )
    integ = summary["integrity"]
    if integ["snapshot_digest_conflicts"] or integ["prompt_conflicts"]:
        print("WARNING: models did not all see identical snapshots or prompts; see summary.json")
    print((out / "results_table.md").read_text(encoding="utf-8"))
    print(
        f"wrote {out}/results_table.(md|csv), hypotheses.md, per_entry.csv, summary.json and "
        f"{len(figures)} figure files"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
