"""Compute metrics, pre-registered tests, tables and charts for a graded run.

python analyze.py --pilot      ->  analysis/pilot/
python analyze.py --full       ->  analysis/full/
python analyze.py --pilot --first-grades   ->  analysis/pilot-first-grades/
    the same report with each unit's first grade, made before any correction of a ground truth
python analyze.py --full --without-pilot   ->  analysis/full-without-pilot/
    the same report on the entries outside the pilot subset only (no reused pilot units)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ndaybench.charts import make_all
from ndaybench.config import REPO_ROOT, ConfigError, load_config
from ndaybench.dataset import DatasetError
from ndaybench.grading.sample import MIN_SAMPLE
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
    ap.add_argument(
        "--first-grades", action="store_true", help="use each unit's first grade (before ground-truth corrections)"
    )
    ap.add_argument("--without-pilot", action="store_true", help="leave the pilot entries out (full run only)")
    ap.add_argument("--config", type=Path)
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config)
        profile = cfg.profile("full" if args.full else "pilot")
        store = RunStore(args.name or profile.name)
        if not store.runs():
            print(f"no runs found in {store.dir}", file=sys.stderr)
            return 1
        if args.without_pilot and profile.subset != "all":
            print("--without-pilot only makes sense with --full", file=sys.stderr)
            return 4
        suffix = ("-first-grades" if args.first_grades else "") + ("-without-pilot" if args.without_pilot else "")
        out = args.out or REPO_ROOT / "analysis" / (store.name + suffix)
        subset = "non_pilot" if args.without_pilot else profile.subset
        result = analyse(cfg, store, out, subset, grader_digest=args.grader_digest, first_grades=args.first_grades)
        plan = json.loads(store.plan_path.read_text(encoding="utf-8")) if store.plan_path.exists() else {}
        figures = make_all(cfg, result, out, synthetic=bool(plan.get("synthetic")))
    except (ConfigError, DatasetError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 4
    summary = result["summary"]
    if summary["ungraded_units"]:
        print(
            f"WARNING: {len(summary['ungraded_units'])} units have findings but no current grade "
            "(never graded, or their ground truth changed since); run grade.py first. "
            "They are left out of every number."
        )
    if summary["units_reused_from_another_run"] and not args.without_pilot:
        print(
            f"NOTE: {summary['units_reused_from_another_run']} units were taken over from the pilot run "
            "(PREREGISTRATION.md, Amendment 1). Add --without-pilot for the report on the other entries only."
        )
    if summary["units_regraded"] and not args.first_grades:
        print(
            f"NOTE: {summary['units_regraded']} units were graded again after a ground-truth correction. "
            "The pre-registration asks for results both ways: add --first-grades for the other report."
        )
    if not summary["grader_checks"]["human"]["meets_registered_minimum"]:
        n = summary["grader_checks"]["human"]["n_labelled"]
        print(
            f"WARNING: the grader was not checked against hand labels ({n} labelled, {MIN_SAMPLE} registered). "
            "Report every grader-based number as such; see grader_checks.md."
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
        f"wrote {out}/results_table.(md|csv), hypotheses.md, grader_checks.md, per_entry.csv, summary.json and "
        f"{len(figures)} figure files"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
