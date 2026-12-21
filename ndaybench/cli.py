"""Command line for running the benchmark: run (default), preflight, fetch, status."""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

from . import claude_cli, health, netwait, prereg, prompts, snapshots
from .config import REPO_ROOT, Config, ConfigError, load_config
from .dataset import DatasetError, load_decoys, load_entries, select
from .runner import Runner, RunOptions
from .store import RunStore

COMMANDS = ("run", "preflight", "fetch", "status")


def _profile(args: argparse.Namespace) -> str:
    if getattr(args, "full", False):
        return "full"
    if getattr(args, "pilot", False):
        return "pilot"
    return args.profile


def _add_profile(p: argparse.ArgumentParser) -> None:
    g = p.add_mutually_exclusive_group()
    g.add_argument("--pilot", action="store_true", help="the 10-entry pilot subset")
    g.add_argument("--full", action="store_true", help="the full dataset")
    g.add_argument("--profile", default="pilot", help="profile name from config.yaml")
    p.add_argument("--config", type=Path, default=None, help="path to config.yaml")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="run.py", description="agent-nday-bench harness")
    sub = ap.add_subparsers(dest="command")

    run = sub.add_parser("run", help="execute model runs (default command)")
    _add_profile(run)
    run.add_argument("--name", help="result directory name (default: profile name)")
    run.add_argument("--dry-run", action="store_true", help="show the plan; call nothing")
    run.add_argument("--max-runs", type=int, help="stop after this many units in this invocation")
    run.add_argument("--max-cost", type=float, help="override the profile's total cost cap (USD)")
    run.add_argument("--models", help="comma-separated model keys to run (default: all)")
    run.add_argument("--conditions", help="comma-separated conditions to run (default: all)")
    run.add_argument("--keep-workdirs", action="store_true", help="do not delete snapshot dirs")
    run.add_argument("--reuse-from", metavar="RUN", help="reuse finished units of a run with identical settings")
    run.add_argument(
        "--parallel",
        type=int,
        default=1,
        metavar="N",
        help="run N blocks (4 units each) at the same time; 1 is the registered one-after-another order",
    )
    run.add_argument("--accept-config-change", action="store_true", help=argparse.SUPPRESS)

    pre = sub.add_parser("preflight", help="check the machine, the CLI and the config")
    pre.add_argument("--config", type=Path, default=None)

    fetch = sub.add_parser("fetch", help="download and verify all snapshots for a profile")
    _add_profile(fetch)

    status = sub.add_parser("status", help="progress and cost of a run")
    _add_profile(status)
    status.add_argument("--name")
    status.add_argument("--denials", action="store_true", help="list every denied tool call")
    return ap


def _split(value: str | None) -> list[str] | None:
    return [v.strip() for v in value.split(",") if v.strip()] if value else None


def cmd_run(cfg: Config, args: argparse.Namespace) -> int:
    opts = RunOptions(
        profile=_profile(args),
        name=args.name,
        dry_run=args.dry_run,
        max_runs=args.max_runs,
        max_cost=args.max_cost,
        models=_split(args.models),
        conditions=_split(args.conditions),
        keep_workdirs=args.keep_workdirs,
        accept_config_change=args.accept_config_change,
        reuse_from=args.reuse_from,
        parallel=max(1, args.parallel),
    )
    for key in opts.models or []:
        cfg.model(key)
    if not opts.dry_run:
        tag = prereg.tag_state()
        if tag.state in ("missing", "not_ancestor"):
            print(prereg.HOW_TO_TAG, file=sys.stderr)
            if tag.state == "not_ancestor":
                print(f"(the tag exists but this checkout is not based on it: {tag.commit})", file=sys.stderr)
            return 4
        if tag.state == "no_git":
            print(f"warning: cannot verify the '{prereg.TAG}' tag (no git repository here)", file=sys.stderr)
        else:
            amend = prereg.amendment_state()
            refusal = prereg.gate_message(tag, amend)
            if refusal:
                print(refusal, file=sys.stderr)
                return 4
            if tag.changed:
                print(
                    f"note: changed since {prereg.TAG}: {', '.join(tag.changed)}. "
                    f"Amendments on record: {'; '.join(amend.titles) or 'none'}.",
                    file=sys.stderr,
                )
    return Runner(cfg, opts).run()


def cmd_preflight(cfg: Config, _args: argparse.Namespace) -> int:
    ok = True

    def line(good: bool | None, text: str) -> None:
        nonlocal ok
        mark = {True: "ok  ", False: "FAIL", None: "warn"}[good]
        if good is False:
            ok = False
        print(f"[{mark}] {text}")

    line(sys.version_info >= (3, 10), f"Python {platform.python_version()} on {platform.system()}")
    try:
        entries = load_entries()
        decoys = load_decoys()
        pilot = select(entries, "pilot")
        line(True, f"dataset valid: {len(entries)} entries ({len(pilot)} pilot), {len(decoys)} decoys")
        for t in entries:
            for cond in cfg.run["conditions"]:
                prompts.render(cfg.prompt_version, cond, t, 1, 1)
        line(True, f"prompts '{cfg.prompt_version}' render for every entry and condition")
    except (DatasetError, prompts.PromptError, OSError) as exc:
        line(False, f"dataset/prompts: {exc}")

    exe = shutil.which(str(cfg.cli["executable"]))
    if exe is None:
        line(False, "claude CLI not found on PATH (install Claude Code, then run `claude` to log in)")
    else:
        line(True, f"claude CLI: {exe} ({claude_cli.cli_version(exe)})")
        help_text = claude_cli.cli_help(exe)
        hidden_ok = {"--max-turns", "--system-prompt-file"}  # accepted but not listed in --help
        flags = ["--model", "--output-format", *[a for a in cfg.cli["args"] if str(a).startswith("--")]]
        for flag in dict.fromkeys(flags):
            if re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", help_text):
                continue
            if flag in hidden_ok:
                line(None, f"{flag} is not listed in `claude --help` (expected: it is an unlisted flag)")
            else:
                line(
                    False,
                    f"{flag} is not known to this CLI version; update Claude Code or remove it "
                    "from claude_cli.args and note the deviation",
                )
    line(shutil.which("git") is not None or None, "git available (only needed as download fallback)")

    tag = prereg.tag_state()
    if tag.state == "ok":
        line(True, f"pre-registration tag {prereg.TAG} present ({tag.commit[:10]})")
        amend = prereg.amendment_state()
        refusal = prereg.gate_message(tag, amend)
        if refusal:
            line(False, refusal.replace("\n", " "))
        elif amend.state == "ok":
            line(True, f"registered text of PREREGISTRATION.md unchanged; amendments: {len(amend.titles)}")
        if tag.changed and not refusal:
            line(
                None,
                f"changed since {prereg.TAG}: {', '.join(tag.changed)} "
                f"(covered by: {'; '.join(amend.titles) or 'check the amendments'})",
            )
    elif tag.state == "no_git":
        line(None, f"cannot verify the {prereg.TAG} tag: not a git checkout")
    else:
        line(False, f"pre-registration tag {prereg.TAG} missing or not an ancestor of this checkout; see PROGRESS.md")

    leaked = [k for k in cfg.cli.get("env_remove", []) if os.environ.get(k)]
    if leaked:
        line(None, f"{', '.join(leaked)} set in this shell; removed for model runs so OAuth is used")
    for problem in cfg.missing_for_runs():
        line(False, f"config.yaml: {problem} (fill in and commit before the first run)")

    root = cfg.snapshots.get("work_root") or tempfile.gettempdir()
    try:
        container, _ = snapshots.new_workdir(root)
        snapshots.remove_tree(container)
        line(True, f"work directory writable: {root}")
        if os.name == "nt" and len(str(root)) > 40:
            line(None, "work_root is long; set snapshots.work_root to a short path such as C:\\ndb")
    except OSError as exc:
        line(False, f"cannot create work directory under {root}: {exc}")
    print("\npreflight " + ("passed" if ok else "FAILED"))
    return 0 if ok else 1


def cmd_fetch(cfg: Config, args: argparse.Namespace) -> int:
    profile = cfg.profile(_profile(args))
    targets = [*select(load_entries(), profile.subset), *load_decoys()]
    cache = (REPO_ROOT / cfg.snapshots["cache_dir"]).resolve()
    failures = 0
    for t in targets:
        for arm, sha in t.commits.items():
            try:
                archive = snapshots.fetch_archive_patiently(t.repo_slug, sha, cache)
                names = set(snapshots.list_archive(archive, t.package_root))
                if not names:
                    raise snapshots.SnapshotError(f"package_root '{t.package_root}' is empty")
                missing = [f for f in t.files if f not in names] if arm == "vulnerable" else []
                if missing:
                    raise snapshots.SnapshotError(f"ground-truth file missing: {missing[0]}")
                print(f"ok   {t.id} {arm:10s} {len(names):5d} files")
            except (snapshots.SnapshotError, OSError) as exc:
                failures += 1
                print(f"FAIL {t.id} {arm}: {exc}")
    print(f"\n{len(targets)} targets, {failures} failures; cache: {cache}")
    return 1 if failures else 0


def cmd_status(cfg: Config, args: argparse.Namespace) -> int:
    profile = cfg.profile(_profile(args))
    store = RunStore(args.name or profile.name)
    runs = store.runs()
    runner = Runner(cfg, RunOptions(profile=profile.name, name=args.name))
    total = len(runner.units)
    done_ids = {r["unit_id"] for r in runs}
    done = sum(1 for u in runner.units if u.unit_id in done_ids)
    spent = sum(float(r.get("cost_usd") or 0) for r in runs)
    print(f"run '{store.name}': {done}/{total} units done, {spent:.2f} USD reported")
    by_model: Counter[str] = Counter()
    cost_model: Counter[str] = Counter()
    for r in runs:
        by_model[r["model_key"]] += 1
        cost_model[r["model_key"]] += float(r.get("cost_usd") or 0)
    for key in sorted(by_model):
        n = by_model[key]
        print(f"  {key:8s} {n:5d} units  {cost_model[key]:8.2f} USD  ({cost_model[key] / n:.3f} per unit)")
    statuses = Counter((r["status"], r["parse_status"]) for r in runs)
    for (st, ps), n in sorted(statuses.items()):
        print(f"  status {st}/{ps}: {n}")
    if done and done < total:
        print(f"  projected total at the current average: {spent / done * total:.2f} USD")
    if not runs:
        return 0

    rows = health.health_rows(cfg, runs)
    print("\nper model and condition (steps = num_turns as reported by the CLI; it is not the quantity that")
    print("--max-turns limits, so it can exceed the turn cap; a run stopped by the cap shows under 'no ans'):")
    for text in health.format_health(rows):
        print(text)
    notes = health.health_warnings(cfg, rows, runs)
    if notes:
        print("\ncheck:")
        for note in notes:
            print(f"  - {note}")

    if args.denials:
        details = health.denial_details(runs, store.raw_dir)
        print(f"\ndenied tool calls ({len(details)}):")
        for d in details:
            extra = f"  pattern={d['pattern']}" if d["pattern"] else ""
            print(
                f"  {d['model']:7s} {d['condition']:9s} {d['target_id']} {d['arm']:10s} {d['tool']:6s} "
                f"{d['where']}: {d['target']}{extra}"
            )
        inside = sum(1 for d in details if d["where"] == "INSIDE the snapshot")
        if inside:
            print(f"  {inside} denied call(s) point INSIDE the snapshot. That should not happen; report it.")

    full = Runner(cfg, RunOptions(profile="full"))
    usd, units, missing = health.projection(rows, full.units)
    print(f"\nfull run at this run's mean cost per model and condition ({len(full.units)} units):")
    for cond in cfg.run["conditions"]:
        if cond in units:
            print(f"  {cond:10s} {units[cond]:5d} units  about {usd.get(cond, 0.0):8.2f} USD")
    print(f"  total      {len(full.units):5d} units  about {sum(usd.values()):8.2f} USD")
    if missing:
        print(f"  no data yet for: {', '.join(missing)} (not included above)")
    print("  These are the CLI's API-price estimates. Units already run can be reused with --reuse-from.")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in (*COMMANDS, "-h", "--help"):
        argv.insert(0, "run")
    args = build_parser().parse_args(argv)
    try:
        cfg = load_config(getattr(args, "config", None))
        handler = {"run": cmd_run, "preflight": cmd_preflight, "fetch": cmd_fetch, "status": cmd_status}
        if args.command in ("run", "fetch") and not getattr(args, "dry_run", False):
            netwait.keep_awake()  # long-running: an idle laptop must not go to sleep underneath
        return handler[args.command](cfg, args)
    except (ConfigError, DatasetError, claude_cli.CliError, prompts.PromptError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 4
    except KeyboardInterrupt:
        print("\ninterrupted; finished units are saved, run the same command to resume", file=sys.stderr)
        return 130
