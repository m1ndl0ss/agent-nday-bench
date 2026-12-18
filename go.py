"""One command per stage. Each stage does every step it can, skips what is done, and resumes.

python go.py pilot     finish the pilot: run, grade, second grader, sample, labels, agreement, analysis
python go.py full      the full benchmark, same steps; reuses the pilot's runs when nothing changed

Run the same command again whenever it stops (usage limit, Ctrl+C, labelling break).
The only step that needs you is labelling: at least 30 findings of the sample, in the terminal.
"""

from __future__ import annotations

import argparse
import json
import sys

import analyze
import grade
from ndaybench import cli
from ndaybench.config import ConfigError, load_config
from ndaybench.grading.pipeline import load_grades
from ndaybench.grading.sample import labelled_count, sample_path
from ndaybench.runner import EXIT_CAP, EXIT_DONE, EXIT_INFRA, Runner, RunOptions
from ndaybench.store import RunStore

MIN_LABELS = 30
KAPPA_FLOOR = 0.6  # PREREGISTRATION.md section 6


def step(n: int, text: str) -> None:
    print(f"\n===== step {n}: {text} =====", flush=True)


def stop(message: str, code: int) -> int:
    print(f"\nSTOPPED: {message}", flush=True)
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["pilot", "full"])
    ap.add_argument("--no-reuse", action="store_true", help="full: run the pilot entries again instead of reusing them")
    ap.add_argument("--skip-second-grader", action="store_true")
    ap.add_argument("--conditions", help="comma-separated conditions to run (default: all)")
    args = ap.parse_args(argv)
    flag = f"--{args.stage}"
    try:
        cfg = load_config()
    except ConfigError as exc:
        return stop(str(exc), 4)
    store = RunStore(args.stage)

    step(1, "check the machine, the CLI and the configuration")
    if cli.main(["preflight"]) != 0:
        return stop("preflight failed. Fix the lines marked FAIL and run this command again.", 4)

    step(2, "download the snapshots (skips what is cached)")
    if cli.main(["fetch", flag]) != 0:
        print("some snapshots could not be fetched; those entries will be skipped and reported")

    step(3, "model runs (resumable)")
    run_args = ["run", flag]
    if args.conditions:
        run_args += ["--conditions", args.conditions]
    if args.stage == "full" and not args.no_reuse:
        blockers = Runner(cfg, RunOptions(profile="full")).reuse_blockers("pilot")
        if blockers == ["no such run"]:
            print("no pilot run found; nothing to reuse")
        elif blockers:
            return stop(
                f"the pilot runs cannot be reused because these changed since the pilot: {', '.join(blockers)}.\n"
                "If that is intended, record it as an amendment in PREREGISTRATION.md and run\n"
                "    python go.py full --no-reuse\n"
                "which runs the pilot entries again.",
                4,
            )
        else:
            run_args += ["--reuse-from", "pilot"]
    code = cli.main(run_args)
    if code == EXIT_INFRA:
        return stop("a usage limit, login or network problem interrupted the runs. Nothing is lost.\n"
                    f"Run `python go.py {args.stage}` again later; it continues where it stopped.", code)  # fmt: skip
    if code == EXIT_CAP:
        return stop("the cost cap was reached. Raise profiles." + args.stage + ".max_total_cost_usd in config.yaml\n"
                    f"(a cap change is allowed) and run `python go.py {args.stage}` again.", code)  # fmt: skip
    if code != EXIT_DONE:
        return stop("the run step did not finish; see the message above.", code)

    step(4, "grade every finding (blind LLM grader)")
    code = grade.main([flag])
    if code != 0:
        return stop(f"grading was interrupted. Run `python go.py {args.stage}` again to continue.", code)

    if str(cfg.grader.get("second_id") or "").strip() and not args.skip_second_grader:
        step(5, "second grader and grader-to-grader agreement (no human needed)")
        if grade.main([flag, "--second"]) == 0 and load_grades(store, cfg, "second"):
            grade.main([flag, "compare"])
        else:
            print("second grader did not finish; continuing without it (it is exploratory)")
    else:
        step(5, "second grader: skipped")

    step(6, "human spot check: label a random sample by hand")
    if not sample_path(cfg, store).exists() and grade.main([flag, "sample"]) != 0:
        return stop("could not export the sample; see the message above.", 4)
    done, total = labelled_count(cfg, store)
    need = min(MIN_LABELS, total)
    if done < need:
        print(f"{done} of {total} labelled; at least {need} are needed, more is better.")
        if sys.stdin.isatty():
            grade.main([flag, "label"])
            done, total = labelled_count(cfg, store)
        if done < need:
            return stop(
                f"{done} of {need} required labels done. Run `python go.py {args.stage}` again to go on labelling.", 5
            )
    print(f"{done} of {total} findings labelled")

    step(7, "agreement between your labels and the grader")
    if grade.main([flag, "agreement"]) != 0:
        return stop("could not compute agreement; see the message above.", 4)
    digest = sample_path(cfg, store).stem.rsplit("_", 1)[-1]
    result = json.loads((store.dir / f"agreement_{digest}.json").read_text(encoding="utf-8"))
    kappa = result.get("kappa_target_vs_rest")
    if kappa is not None and kappa < KAPPA_FLOOR:
        return stop(
            f"kappa for target-vs-rest is {kappa:.2f}, below the registered floor of {KAPPA_FLOOR}.\n"
            "By the pre-registration the rubric has to be revised (an amendment) and everything regraded.\n"
            "Do not start the full run; share the agreement output first.",
            6,
        )
    print("agreement is above the registered floor" if kappa is not None else "kappa undefined (labels do not vary)")

    step(8, "metrics, tests, tables and charts")
    code = analyze.main([flag])
    if code != 0:
        return stop("analysis failed; see the message above.", code)
    print(f"\nDONE: stage '{args.stage}' is complete. Tables and charts are in analysis/{args.stage}/")
    if args.stage == "pilot":
        print("Next: python go.py full")
    return 0


if __name__ == "__main__":
    sys.exit(main())
