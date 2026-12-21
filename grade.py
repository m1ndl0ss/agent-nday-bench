"""Grade a finished run.

python grade.py --pilot              automatic checks + blind LLM grader
python grade.py --pilot sample       export the 20% human spot-check CSV (results/<run>/human_sample_<rubric>.csv)
python grade.py --pilot label        label that sample in the terminal, one finding at a time (resumable)
python grade.py --pilot agreement    grader-vs-human agreement from the labelled sample
python grade.py --pilot --second     run the optional second grader
python grade.py --pilot compare      agreement between the primary and the second grader (no human needed)
python grade.py --pilot control      grade findings against the wrong ground truth: every `target` is a false match
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ndaybench.claude_cli import CliError
from ndaybench.config import ConfigError, load_config
from ndaybench.dataset import DatasetError
from ndaybench.grading.control import CONTROL_UNITS, control_summary, run_control
from ndaybench.grading.pipeline import grade_run
from ndaybench.grading.sample import agreement, export_sample, grader_agreement, label_interactively
from ndaybench.store import RunStore


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "action",
        nargs="?",
        default="grade",
        choices=["grade", "sample", "label", "agreement", "compare", "control"],
    )
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--pilot", action="store_true")
    g.add_argument("--full", action="store_true")
    ap.add_argument("--name", help="result directory name (default: pilot or full)")
    ap.add_argument("--second", action="store_true", help="use grader.second_id (sensitivity analysis)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="overwrite an existing sample file")
    ap.add_argument("--max-units", type=int)
    ap.add_argument("--workers", type=int, default=1, help="grading requests made at the same time")
    ap.add_argument("--units", type=int, default=CONTROL_UNITS, help="units in the mismatch control")
    ap.add_argument("--csv", type=Path, help="filled sample CSV for 'agreement'")
    ap.add_argument("--config", type=Path)
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # model text may hold characters a Windows console cannot print
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        cfg = load_config(args.config)
        store = RunStore(args.name or ("full" if args.full else "pilot"))
        if args.action == "sample":
            path, n = export_sample(cfg, store, force=args.force)
            print(
                f"wrote {n} findings to {path}\nFill the human_label column with one of: "
                "target, partial, other_known, unrelated (rubric: grading/rubric_v1.md).\n"
                "Easiest: python grade.py label  (same options), which asks one finding at a time.\n"
                "Work from the top; any prefix of the file is a random sample.\n"
                f"Do not open {path.stem}_key.csv until you are done."
            )
            return 0
        if args.action == "label":
            label_interactively(cfg, store)
            return 0
        if args.action == "control":
            code = run_control(cfg, store, args.units, args.dry_run)
            summary = control_summary(cfg, store)
            if summary:
                print(json.dumps(summary, indent=1))
            return code
        if args.action == "compare":
            print(json.dumps(grader_agreement(cfg, store), indent=1))
            return 0
        if args.action == "agreement":
            print(json.dumps(agreement(cfg, store, args.csv), indent=1))
            return 0
        return grade_run(
            cfg, store, "second" if args.second else "primary", args.dry_run, args.max_units, workers=args.workers
        )
    except (ConfigError, DatasetError, CliError, ValueError, FileNotFoundError, FileExistsError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
