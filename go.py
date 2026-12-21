"""One command per stage. Each stage does every step it can, skips what is done, and resumes.

python go.py pilot     finish the pilot: run, grade, checks of the grader, labels, agreement, analysis, paper
python go.py full      the full benchmark, same steps; takes over the pilot's runs when their input is unchanged

Run the same command again whenever it stops (usage limit, Ctrl+C, labelling break).
The only step that needs you is labelling 30 findings in the terminal. Add --no-human-check to go on
without it; the reports and the paper then say that the grader was not checked by a person.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import analyze
import grade
from ndaybench import cli, netwait
from ndaybench.config import ConfigError, load_config
from ndaybench.grading.pipeline import load_grades, regraded_units
from ndaybench.grading.sample import labelled_count, sample_path
from ndaybench.runner import EXIT_CAP, EXIT_DONE, EXIT_INFRA, Runner, RunOptions
from ndaybench.store import RunStore

MIN_LABELS = 30
# After an interruption the run step is tried again by itself: soon at first (a Wi-Fi drop),
# then every half hour (a usage limit resets within hours). About 12 hours in total.
RESUME_WAITS_MINUTES = (2, 5, 10, 15, 30, *([30] * 22))
KAPPA_FLOOR = 0.6  # PREREGISTRATION.md section 6


def step(n: int, text: str) -> None:
    print(f"\n===== step {n}: {text} =====", flush=True)


def sample_is_outdated(sample: Path, grades: Path) -> bool:
    """True if there is no sample, or grades were written after it was drawn."""
    if not sample.exists():
        return True
    return grades.exists() and grades.stat().st_mtime > sample.stat().st_mtime


def build_paper(run: str) -> int:
    """Write paper/generated/ from analysis/<run>/ (and the PDF where LaTeX is installed)."""
    script = Path(__file__).resolve().parent / "tools" / "paper" / "build_paper.py"
    return subprocess.run([sys.executable, str(script), "--run", run], check=False).returncode


def stop(message: str, code: int) -> int:
    print(f"\nSTOPPED: {message}", flush=True)
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["pilot", "full"])
    ap.add_argument("--no-reuse", action="store_true", help="full: run the pilot entries again instead of reusing them")
    ap.add_argument("--skip-second-grader", action="store_true")
    ap.add_argument(
        "--no-human-check",
        action="store_true",
        help="do not stop for hand labels; the reports then say that the grader was not checked by a person",
    )
    ap.add_argument("--conditions", help="comma-separated conditions to run (default: all)")
    ap.add_argument(
        "--parallel",
        type=int,
        default=1,
        metavar="N",
        help="run N blocks of 4 units at the same time, and grade 4*N units at a time (PREREGISTRATION.md, "
        "Amendment 3). 1 is the registered one-after-another order",
    )
    ap.add_argument(
        "--no-wait",
        action="store_true",
        help="stop at a usage limit or network problem instead of waiting and continuing automatically",
    )
    args = ap.parse_args(argv)
    flag = f"--{args.stage}"
    try:
        cfg = load_config()
    except ConfigError as exc:
        return stop(str(exc), 4)
    store = RunStore(args.stage)

    if netwait.keep_awake():
        print("Windows will not go to sleep while this runs. Keep the charger plugged in and the lid open.")

    step(1, "check the machine, the CLI and the configuration")
    if cli.main(["preflight"]) != 0:
        return stop("preflight failed. Fix the lines marked FAIL and run this command again.", 4)

    step(2, "download the snapshots (skips what is cached)")
    for attempt in range(3):
        if cli.main(["fetch", flag]) == 0:
            break
        if attempt < 2:
            print("some snapshots could not be fetched; trying those again in a minute")
            netwait.pause(60)
            netwait.wait_for_network()
    else:
        print("some snapshots could not be fetched; their entries are retried during the runs")

    step(3, "model runs (resumable)")
    run_args = ["run", flag]
    if args.conditions:
        run_args += ["--conditions", args.conditions]
    if args.parallel > 1:
        run_args += ["--parallel", str(args.parallel)]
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
    waits = [] if args.no_wait else list(RESUME_WAITS_MINUTES)
    while code == EXIT_INFRA and waits:
        minutes = waits.pop(0)
        print(
            f"\nThe runs were interrupted (usage limit, login or network). Nothing is lost.\n"
            f"Waiting {minutes} min, then continuing automatically ({len(waits)} more attempts after this one). "
            "Ctrl+C stops; running this command again later also continues.",
            flush=True,
        )
        netwait.pause(minutes * 60)
        netwait.wait_for_network()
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
    fast = ["--workers", str(4 * args.parallel)] if args.parallel > 1 else []
    code = grade.main([flag, *fast])
    if code != 0:
        return stop(f"grading was interrupted. Run `python go.py {args.stage}` again to continue.", code)

    step(5, "automated checks of the grader (no human needed)")
    if str(cfg.grader.get("second_id") or "").strip() and not args.skip_second_grader:
        if grade.main([flag, "--second", *fast]) == 0 and load_grades(store, cfg, "second"):
            grade.main([flag, "compare"])
        else:
            print("second grader did not finish; continuing without it (it is exploratory)")
    else:
        print("second grader: skipped")
    if grade.main([flag, "control"]) != 0:
        print("the mismatch control did not finish; continuing without it (run this command again to complete it)")

    step(6, "human spot check: label a random sample by hand (about 30 findings)")
    try:
        done, total = labelled_count(cfg, store)
        if done == 0 and sample_is_outdated(sample_path(cfg, store), store.grades_path):
            # No usable label yet and the grades are newer than the sample (or there is none): draw it.
            if grade.main([flag, "sample", "--force"]) != 0:
                return stop("could not export the sample; see the message above.", 4)
            done, total = labelled_count(cfg, store)
        need = min(MIN_LABELS, total)
        if done < need and not args.no_human_check:
            print(f"{done} of {total} labelled; {need} are needed.")
            if sys.stdin.isatty():
                grade.main([flag, "label"])
                done, total = labelled_count(cfg, store)
            if done < need:
                return stop(
                    f"{done} of {need} required labels done. Run `python go.py {args.stage}` again to go on "
                    f"labelling,\nor `python go.py {args.stage} --no-human-check` to go on without hand labels "
                    "(the reports will say so).",
                    5,
                )
    except OSError as exc:
        return stop(
            f"could not read or write the sample file ({exc}).\n"
            f"If it is open in a spreadsheet program, close it and run `python go.py {args.stage}` again.",
            4,
        )
    checked = done >= need > 0
    if checked:
        if total < MIN_LABELS:
            print(f"note: only {total} rows of the sample count; the registered minimum is {MIN_LABELS}.")
        print(f"{done} of {total} findings labelled")
    else:
        print(
            "NOT DONE: no hand labels. Every grader-based number will be reported as not checked by a person\n"
            "(PREREGISTRATION.md, Amendment 2). The sample stays in place; labelling it later updates the reports."
        )

    step(7, "agreement between your labels and the grader")
    if checked:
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
        print(
            "agreement is above the registered floor" if kappa is not None else "kappa undefined (labels do not vary)"
        )
    else:
        print("skipped: there are no hand labels to compare")

    step(8, "metrics, tests, tables and charts")
    code = analyze.main([flag])
    if code != 0:
        return stop("analysis failed; see the message above.", code)
    if regraded_units(store, cfg):
        # Pre-registration, section 5: after a ground-truth correction, results are shown both ways.
        print("\n----- the same report with each unit's first grade (before ground-truth corrections) -----")
        code = analyze.main([flag, "--first-grades"])
        if code != 0:
            return stop("the report with the first grades failed; see the message above.", code)
    if args.stage == "full" and any(r.get("reused_from") for r in store.runs()):
        # Amendment 1: pilot units were taken over, so every test is also reported without the pilot entries.
        print("\n----- the same report without the pilot entries (no reused units) -----")
        code = analyze.main([flag, "--without-pilot"])
        if code != 0:
            return stop("the report without the pilot entries failed; see the message above.", code)
    step(9, "fill the paper with these numbers")
    if build_paper(args.stage) != 0:
        print(
            "the paper could not be filled; the results above are complete. Run tools/paper/build_paper.py to see why."
        )
    print(f"\nDONE: stage '{args.stage}' is complete. Tables and charts are in analysis/{args.stage}/")
    if args.stage == "pilot":
        print("Next: python go.py full")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\ninterrupted. Everything finished so far is saved; run the same command again to continue.")
        sys.exit(130)
