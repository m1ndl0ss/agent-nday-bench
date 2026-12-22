"""Execute a run plan: resumable, capped, and blind to nothing it should not see."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import claude_cli, netwait, prereg, prompts, snapshots
from .config import REPO_ROOT, Config, Profile
from .dataset import DATA_DIR, Target, load_decoys, load_entries, select
from .parsing import ParseResult, parse_findings
from .plan import Unit, blocks, build_plan, plan_digest
from .store import RunStore, append_jsonl, now_iso, read_jsonl, write_json

EXIT_DONE, EXIT_INFRA, EXIT_CAP, EXIT_CONFIG = 0, 2, 3, 4
SETTINGS = {
    "permissions": {
        "blockReadsOutsideWorkingDirectories": True,
        "deny": ["Bash", "PowerShell", "WebFetch", "WebSearch", "Edit", "Write", "NotebookEdit"],
    }
}


@dataclass
class RunOptions:
    profile: str
    name: str | None = None
    dry_run: bool = False
    max_runs: int | None = None
    max_cost: float | None = None
    models: list[str] | None = None
    conditions: list[str] | None = None
    keep_workdirs: bool = False
    accept_config_change: bool = False
    reuse_from: str | None = None
    parallel: int = 1  # blocks run at the same time; 1 is the registered one-after-another order


def file_digest(*paths: Path) -> str:
    h = hashlib.sha256()
    for p in paths:
        if p.exists():
            h.update(p.name.encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def run_digest(cfg: Config) -> str:
    """Hash of everything in the config that can change what a model sees."""
    frozen = {
        "models": [(m.key, m.id) for m in cfg.models],
        "run": {k: v for k, v in cfg.run.items() if not k.startswith("infra_")},
        "prompts": cfg.raw["prompts"]["version"],
        "cli": {k: cfg.cli.get(k) for k in ("args", "env", "effort")},
        "max_file_bytes": cfg.snapshots.get("max_file_bytes"),
    }
    return hashlib.sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest()[:16]


def git_head() -> str:
    try:
        sha = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        ).stdout.strip()
        return f"{sha}{'-dirty' if dirty else ''}" if sha else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def relativise(path: str, workdir: Path) -> str:
    """Turn an absolute path inside the working directory into a relative one."""
    norm = path.replace("\\", "/")
    for base in {str(workdir), str(workdir.resolve())}:
        b = base.replace("\\", "/").rstrip("/")
        if norm.lower().startswith(b.lower() + "/"):
            return norm[len(b) + 1 :]
    marker = f"/{workdir.parent.name}/{workdir.name}/"
    if marker in norm:
        return norm.split(marker, 1)[1]
    return norm


UNAVAILABLE = "snapshot could not be rebuilt"
MAX_OUTAGES_PER_UNIT = 25


class Runner:
    def __init__(
        self,
        cfg: Config,
        opts: RunOptions,
        entries: list[Target] | None = None,
        decoys: list[Target] | None = None,
        results_root: Path | None = None,
    ) -> None:
        self.cfg = cfg
        self.opts = opts
        self.profile: Profile = cfg.profile(opts.profile)
        name = opts.name or self.profile.name
        self.store = RunStore(name, results_root) if results_root else RunStore(name)
        entries = select(load_entries() if entries is None else entries, self.profile.subset)
        decoys = load_decoys() if decoys is None else decoys
        self.targets: dict[str, Target] = {t.id: t for t in [*entries, *decoys]}
        self.units = build_plan(cfg, self.profile, entries, decoys)
        cache = Path(cfg.snapshots["cache_dir"])
        self.cache_dir = (cache if cache.is_absolute() else REPO_ROOT / cache).resolve()
        self.aux_dir = self.store.dir / "aux"
        self.retry_later = False  # set when a check failed for a transient reason
        self.stopping = threading.Event()  # set on Ctrl+C so that worker threads start nothing new
        self._aux_lock = threading.Lock()
        self._print_lock = threading.Lock()
        self.executable = ""
        self.cli_version = ""

    # ----- plan and bookkeeping -------------------------------------------------

    def selected(self, unit: Unit) -> bool:
        if self.opts.models and unit.model_key not in self.opts.models:
            return False
        return not (self.opts.conditions and unit.condition not in self.opts.conditions)

    def meta(self) -> dict[str, Any]:
        return {
            "profile": self.profile.name,
            "seed": self.cfg.seed,
            "plan_digest": plan_digest(self.units),
            "run_digest": run_digest(self.cfg),
            "prompts_digest": prompts.version_digest(self.cfg.prompt_version),
            "dataset_digest": file_digest(DATA_DIR / "cves.jsonl", DATA_DIR / "decoys.jsonl"),
        }

    def freeze_plan(self) -> bool:
        """Write plan.json on first use; on resume, refuse silent changes."""
        meta = self.meta()
        path = self.store.plan_path
        if not path.exists() and self.store.runs():
            print(
                f"{path} is missing although this run has finished units, so it cannot be shown that they were "
                "made under the current settings.\nRestore the file, or start a new run with --name <new>.",
                file=sys.stderr,
            )
            return False
        if not path.exists():
            write_json(
                path,
                {
                    **meta,
                    "created": now_iso(),
                    "frozen_parameters": self.cfg.frozen_parameters(),
                    "preregistration": prereg.tag_state().to_dict(),
                    "git_commit": git_head(),
                    "cli_version": self.cli_version,
                    "synthetic": any(m.id.startswith("fake-") for m in self.cfg.models),
                    "units": [u.to_dict() for u in self.units],
                },
            )
            return True
        old = json.loads(path.read_text(encoding="utf-8"))
        changed = [k for k, v in meta.items() if old.get(k) != v]
        if not changed:
            return True
        if changed == ["dataset_digest"]:
            if self.dataset_change_is_invisible(old, meta):
                return True
            if self.retry_later:
                return False
        msg = (
            f"This run ('{self.store.name}') was started with different {', '.join(changed)}.\n"
            "Mixing settings inside one run would break the pre-registered protocol.\n"
            "Either restore the original files, start a new run with --name <new>, or pass\n"
            "--accept-config-change to continue and record the change as a deviation."
        )
        if not self.opts.accept_config_change:
            print(msg, file=sys.stderr)
            return False
        self.store.event(
            "config_change_accepted",
            changed=changed,
            old={k: old.get(k) for k in changed},
            new={k: meta[k] for k in changed},
        )
        write_json(path, {**old, **meta, "units": [u.to_dict() for u in self.units]})
        return True

    def dataset_change_is_invisible(self, old: dict[str, Any], meta: dict[str, Any]) -> bool:
        """The dataset file changed, the plan did not: continue if no finished unit saw anything different.

        A correction of grader-only fields (root cause text, function lists) or of an
        entry outside this run changes the file's digest but not what any model was
        given. That is checked per finished unit, on the rendered prompt and on the
        content of the snapshot; the change is recorded either way.
        """
        digests: dict[tuple[str, str], str | None] = {}
        by_id = {u.unit_id: u for u in self.units}
        finished = [r for r in self.store.runs() if r["unit_id"] in by_id]
        differing: dict[str, int] = {}
        for rec in finished:
            reason = self.input_difference(rec, by_id[rec["unit_id"]], digests)
            if reason:
                differing[reason] = differing.get(reason, 0) + 1
        change = {"old": old.get("dataset_digest"), "new": meta["dataset_digest"], "finished_units": len(finished)}
        if set(differing) == {UNAVAILABLE}:
            self.retry_later = True
            print(
                "The dataset file changed since this run started. Before continuing, every finished unit is "
                f"checked against the snapshot it would get now, and {differing[UNAVAILABLE]} of them could not "
                "be checked because a snapshot could not be downloaded or extracted (network or disk).\n"
                "Nothing was changed. Run the same command again.",
                file=sys.stderr,
            )
            return False
        if differing:
            self.store.event("dataset_changed_inputs_differ", **change, differing=differing)
            print(
                "The dataset changed since this run started, and finished units saw something else than they "
                f"would now: {differing}.",
                file=sys.stderr,
            )
            return False
        self.store.event("dataset_changed_inputs_identical", **change)
        history = [*old.get("dataset_digest_history", []), old.get("dataset_digest")]
        write_json(
            self.store.plan_path, {**old, "dataset_digest": meta["dataset_digest"], "dataset_digest_history": history}
        )
        print(
            f"note: the dataset file changed since run '{self.store.name}' started. All {len(finished)} finished "
            "units were given exactly the prompt and snapshot they would be given now, so the run continues."
        )
        return True

    def input_difference(
        self, rec: dict[str, Any], unit: Unit, digests: dict[tuple[str, str], str | None]
    ) -> str | None:
        """Why a finished unit did not see what it would see now, or None if it saw exactly that."""
        target = self.targets[unit.target_id]
        rendered = prompts.render(
            self.cfg.prompt_version,
            unit.condition,
            target,
            int(self.cfg.run["turn_budget"]),
            int(self.cfg.run["max_findings"]),
        )
        if rendered.sha256 != rec.get("prompt_sha256"):
            return "prompt or hint changed"
        key = (unit.target_id, unit.arm)
        if key not in digests:
            digests[key] = self.current_snapshot_digest(target, unit.arm)
        if digests[key] is None:
            return UNAVAILABLE
        if digests[key] != rec.get("snapshot_digest"):
            return "snapshot changed"
        return None

    REUSE_SETTINGS = ("run_digest", "prompts_digest")

    def reuse_blockers(self, other_name: str) -> list[str]:
        """Run-wide settings that differ from another run (empty = its units may be reused).

        The dataset file is deliberately not compared here: whether a unit saw
        the same material is decided per unit, from the snapshot content and
        the rendered prompt (see ``reuse``).
        """
        other = RunStore(other_name, self.store.root)
        if not other.plan_path.exists():
            return ["no such run"]
        theirs = json.loads(other.plan_path.read_text(encoding="utf-8"))
        mine = self.meta()
        return [k for k in self.REUSE_SETTINGS if theirs.get(k) != mine[k]]

    def current_snapshot_digest(self, target: Target, arm: str) -> str | None:
        """Content digest of the tree a model would be given now, or None if it cannot be built."""
        try:
            archive = snapshots.fetch_archive_patiently(target.repo_slug, target.commits[arm], self.cache_dir)
            mat = snapshots.materialise(
                archive,
                target.package_root,
                self.cfg.snapshots.get("work_root") or None,
                int(self.cfg.snapshots.get("max_file_bytes", 1_000_000)),
            )
        except (snapshots.SnapshotError, OSError, KeyError):
            return None
        snapshots.remove_tree(mat.container)
        return mat.digest

    def reuse(self, other_name: str) -> int:
        """Copy finished units from another run whose models saw exactly the same input.

        A unit is reused only if all of these hold for that unit:
          - run settings and prompt files are unchanged (digests stored with the record)
          - the prompt that would be sent now, hints included, hashes to the one that was sent
          - the snapshot that would be extracted now has the same content digest
        So a correction to grader-only fields (root cause text, function lists) or to another
        entry does not discard runs, while any change to what a model sees does.
        """
        other = RunStore(other_name, self.store.root)
        blockers = self.reuse_blockers(other_name)
        if blockers == ["no such run"]:
            print(f"--reuse-from {other_name}: no such run; nothing reused", file=sys.stderr)
            return 0
        if blockers:
            print(
                f"--reuse-from {other_name}: settings differ ({', '.join(blockers)}); nothing reused", file=sys.stderr
            )
            return 0
        mine = self.meta()
        by_id = {u.unit_id: u for u in self.units}
        done = {r["unit_id"] for r in self.store.runs()}
        digests: dict[tuple[str, str], str | None] = {}
        skipped: dict[str, int] = {}
        n = 0
        for rec in other.runs():
            unit = by_id.get(rec["unit_id"])
            if unit is None or rec["unit_id"] in done:
                continue
            # Each record must itself have been made under the current settings: a run
            # whose settings were changed midway holds records of both kinds.
            if any(rec.get(k) != mine[k] for k in self.REUSE_SETTINGS):
                skipped["settings changed"] = skipped.get("settings changed", 0) + 1
                continue
            reason = self.input_difference(rec, unit, digests)
            if reason:
                skipped[reason] = skipped.get(reason, 0) + 1
                continue
            append_jsonl(self.store.runs_path, {**rec, **unit.to_dict(), "reused_from": other_name})
            n += 1
        if n or skipped:
            self.store.event("reused_units", source=other_name, units=n, skipped=skipped)
        print(f"reused {n} finished units from run '{other_name}'")
        for reason, count in sorted(skipped.items()):
            print(f"  not reused, {reason}: {count} (these will be run again)")
        return n

    def spent(self) -> float:
        return round(sum(float(r.get("cost_usd") or 0.0) for r in self.store.runs()), 6)

    # ----- one unit -------------------------------------------------------------

    def _write_once(self, path: Path, text: str) -> None:
        """Create a helper file, or leave it alone if it already holds exactly this text.

        Several CLI processes read these files while other units are being
        prepared, so a file is never truncated and rewritten in place: it is
        written under another name and moved into position, once.
        """
        with self._aux_lock:
            try:
                if path.exists() and path.read_bytes() == text.encode("utf-8"):
                    return
            except OSError:
                pass
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
            tmp.write_bytes(text.encode("utf-8"))
            tmp.replace(path)

    def aux_files(self) -> dict[str, str]:
        settings = self.aux_dir / "settings.json"
        mcp = self.aux_dir / "mcp_empty.json"
        self._write_once(settings, json.dumps(SETTINGS, indent=1).replace("\n", os.linesep))
        self._write_once(mcp, json.dumps({"mcpServers": {}}))
        return {"settings_file": str(settings.resolve()), "mcp_config_file": str(mcp.resolve())}

    def command_for(self, unit: Unit, system_prompt: str) -> list[str]:
        values = self.aux_files()
        sp = self.aux_dir / f"system_{hashlib.sha256(system_prompt.encode()).hexdigest()[:10]}.md"
        self._write_once(sp, system_prompt)
        values.update(
            system_prompt_file=str(sp.resolve()),
            max_turns=str(self.cfg.run["max_turns"]),
            per_run_budget_usd=str(self.cfg.run["per_run_budget_usd"]),
        )
        model_id = self.cfg.model(unit.model_key).id
        return claude_cli.build_command(self.cfg, self.executable or "claude", model_id, values)

    def execute(self, unit: Unit) -> dict[str, Any] | None:
        """Run one unit. Returns the record, or None on a persistent infra error."""
        target = self.targets[unit.target_id]
        model = self.cfg.model(unit.model_key)
        rendered = prompts.render(
            self.cfg.prompt_version,
            unit.condition,
            target,
            int(self.cfg.run["turn_budget"]),
            int(self.cfg.run["max_findings"]),
        )
        archive = snapshots.fetch_archive_patiently(target.repo_slug, target.commits[unit.arm], self.cache_dir)
        command = self.command_for(unit, rendered.system)
        env = claude_cli.child_env(self.cfg)
        retries = int(self.cfg.run.get("infra_retries", 2))
        wait = int(self.cfg.run.get("infra_retry_wait_seconds", 60))
        run: claude_cli.CliRun | None = None
        mat: snapshots.Materialised | None = None
        attempt = outages = 0
        while True:
            if self.stopping.is_set():
                return None
            mat = snapshots.materialise(
                archive,
                target.package_root,
                self.cfg.snapshots.get("work_root") or None,
                int(self.cfg.snapshots.get("max_file_bytes", 1_000_000)),
            )
            started = now_iso()
            try:
                if self.stopping.is_set():
                    return None  # asked to stop while the tree was being extracted: no call is made
                run = claude_cli.run_claude(
                    command, rendered.user, mat.workdir, env, int(self.cfg.run["timeout_seconds"])
                )
            finally:
                if not self.opts.keep_workdirs:
                    snapshots.remove_tree(mat.container)
            if self.stopping.is_set() and run.status not in claude_cli.FINAL_STATUSES:
                return None  # interrupted by the user: a call that was cut off is not recorded
            if run.status in claude_cli.FINAL_STATUSES and not (run.status == "timeout" and attempt < retries):
                break
            if run.status == "cli_error":
                self.store.event("cli_error", unit_id=unit.unit_id, detail=run.status_detail[:300])
                raise claude_cli.CliError(
                    f"the claude CLI rejected the command line: {run.status_detail.strip()[:200]}\n"
                    "Nothing was run or scored. Run `python run.py preflight`; if it names an unknown flag, "
                    "update Claude Code (`claude update`) and try again."
                )
            down = not netwait.network_up()
            self.store.event(
                "infra_error",
                unit_id=unit.unit_id,
                attempt=attempt,
                status=run.status,
                detail=run.status_detail[:300],
                network_down=down,
            )
            if down:
                # A failure with a cause the harness can wait out (Wi-Fi drop, sleeping laptop). It does not
                # use up a retry; the unit starts again from scratch once the network is back.
                outages += 1
                print(f"    {run.status}: {run.status_detail[:120]}", file=sys.stderr)
                if outages > MAX_OUTAGES_PER_UNIT or not netwait.wait_for_network(stop=self.stopping.is_set):
                    break
                continue
            if attempt >= retries:
                break
            print(f"    {run.status}: {run.status_detail[:120]} (retry in {wait}s)", file=sys.stderr)
            if self.stopping.wait(wait):
                return None
            attempt += 1
        assert run is not None and mat is not None
        if run.status not in claude_cli.FINAL_STATUSES:
            return None

        # Only a run that ended normally has an answer. Text left behind by a run
        # that was cut off (turn limit, time limit, cost cap) is never scored.
        if run.status == "ok":
            parsed = parse_findings(run.result_text, int(self.cfg.run["max_findings"]))
        else:
            parsed = ParseResult(status="skipped", notes=[f"no answer: run ended with status {run.status}"])
        findings = []
        for f in parsed.findings:
            d = f.to_dict()
            d["file"] = relativise(d["file"], mat.workdir)
            findings.append(d)
        env_obj = run.envelope or {}
        reported = env_obj.get("total_cost_usd")
        computed = claude_cli.computed_cost(run.usage, model.price)
        served, others, share = claude_cli.served_by(run.models_used, model.id)
        self.store.save_raw(
            unit.unit_id,
            {
                "unit": unit.to_dict(),
                "command": [Path(c).name if Path(c).is_absolute() else c for c in command],
                "returncode": run.returncode,
                "stdout": run.stdout,
                "stderr": run.stderr[-20000:],
                "started": started,
                "duration_s": run.duration_s,
                "skipped_files": mat.skipped[:200],
            },
        )
        return {
            **unit.to_dict(),
            "model_id": model.id,
            "status": run.status,
            "status_detail": run.status_detail[:300],
            "parse_status": parsed.status,
            "parse_notes": parsed.notes,
            "n_reported": parsed.n_reported,
            "findings": findings,
            "usage": run.usage,
            "cost_usd_reported": reported,
            "cost_usd_computed": computed,
            "cost_usd": reported if isinstance(reported, int | float) else computed,
            "num_turns": env_obj.get("num_turns"),
            "duration_s": run.duration_s,
            "duration_api_ms": env_obj.get("duration_api_ms"),
            "models_used": sorted(run.models_used),
            "served_by_requested": served,
            "other_models": others,
            "requested_output_share": share,
            "permission_denials": len(env_obj.get("permission_denials") or []),
            "snapshot_digest": mat.digest,
            "snapshot_files": mat.files,
            "prompt_sha256": rendered.sha256,
            "prompt_version": self.cfg.prompt_version,
            "cli_version": self.cli_version,
            "run_digest": run_digest(self.cfg),
            "prompts_digest": prompts.version_digest(self.cfg.prompt_version),
            "dataset_digest": file_digest(DATA_DIR / "cves.jsonl", DATA_DIR / "decoys.jsonl"),
            "started": started,
        }

    # ----- several blocks at once ------------------------------------------------

    def _execute_concurrently(self, units: list[Unit]) -> tuple[list[tuple[str, Any]], bool]:
        """Run the units at the same time. Returns one (kind, value) per unit and whether Ctrl+C was pressed.

        kind is "record" (the record, already saved), "failed" (persistent infrastructure error or
        interrupted; nothing saved), "snapshot" (value: the SnapshotError) or "error" (any other exception).
        A record is appended the moment its unit finishes, so a crash or a closed window costs at most the
        units that were still running.
        """

        def one(unit: Unit) -> tuple[str, Any]:
            try:
                record = self.execute(unit)
            except snapshots.SnapshotError as exc:
                return "snapshot", exc
            except Exception as exc:
                return "error", exc
            if record is None:
                return "failed", None
            record["concurrent_units"] = len(units)
            append_jsonl(self.store.runs_path, record)
            cost = record.get("cost_usd")
            with self._print_lock:
                print(
                    f"           {_label(unit)}  {record['status']}/{record['parse_status']}  "
                    f"{len(record['findings'])} findings  "
                    f"{'n/a' if cost is None else f'{cost:.3f} USD'}  {record['duration_s']:.0f}s",
                    flush=True,
                )
            return "record", record

        pool = ThreadPoolExecutor(max_workers=len(units), thread_name_prefix="unit")
        futures = [pool.submit(one, u) for u in units]
        interrupted = False
        previous: Any = None
        pending = set(futures)
        while pending:  # short timed waits: an untimed wait cannot be interrupted with Ctrl+C on Windows
            try:
                _finished, pending = wait(pending, timeout=0.5)
            except KeyboardInterrupt:
                interrupted = True
            if not interrupted:
                interrupted = any(
                    isinstance(f.exception(), KeyboardInterrupt) for f in futures if f.done() and not f.cancelled()
                )
            if interrupted:
                if not self.stopping.is_set():
                    self.stopping.set()
                    try:  # a second Ctrl+C must not cut the clean-up short and leave CLI processes behind
                        previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
                    except ValueError:  # not the main thread
                        previous = None
                # On every pass: a unit that was still extracting may have started its CLI in the meantime.
                claude_cli.kill_all()
        pool.shutdown(wait=True, cancel_futures=True)
        if previous is not None:
            signal.signal(signal.SIGINT, previous)

        def outcome(f: Any) -> tuple[str, Any]:
            if not f.done() or f.cancelled() or f.exception() is not None:
                return "failed", None  # never started, or interrupted: nothing was saved
            return f.result()

        return [outcome(f) for f in futures], interrupted

    def _unit_cost_bound(self) -> float:
        """What one more unit may cost, for the cost cap: twice the dearest unit so far, at most its own budget.

        Before anything has run there is nothing to go by and the budget itself is assumed.
        """
        budget = float(self.cfg.run["per_run_budget_usd"])
        seen = [float(r.get("cost_usd") or 0) for r in self.store.runs()]
        if not seen:
            return budget
        return min(budget, max(2 * max(seen), 0.5))

    def _run_parallel(self, todo_blocks: list[list[Unit]], total: int, cap: float | None, parallel: int) -> int:
        """Run up to ``parallel`` blocks at the same time, each block's units at the same time.

        Blocks are started in the planned order. A wave never mixes conditions
        and never holds two blocks of the same entry, so the vulnerable and the
        patched tree of an entry are never on disk at the same time. Every unit
        has its own copy of the tree and its own CLI process; nothing is shared
        between units. A record is written when its unit finishes.
        """
        self.store.event("parallel_execution", blocks_at_once=parallel)
        executed = 0
        unavailable: set[str] = set()
        pos = 0
        while pos < len(todo_blocks):
            spent = self.spent()
            if cap is not None and spent >= float(cap):
                self.store.event("stopped_cost_cap", spent=spent, cap=cap)
                print(
                    f"stopped: cost cap reached ({spent:.2f} >= {cap}). Resume with the same command "
                    "after raising the cap."
                )
                return EXIT_CAP
            wave: list[list[Unit]] = []
            n_units = 0
            hit_max = False
            # Near the cost cap a wave shrinks, so that the cap is not overshot by a whole wave.
            room = None if cap is None else int((float(cap) - spent) // self._unit_cost_bound())
            while pos < len(todo_blocks) and len(wave) < parallel:
                block = todo_blocks[pos]
                target = self.targets[block[0].target_id]
                if target.id in unavailable:
                    pos += 1
                    continue
                if wave and block[0].condition != wave[0][0].condition:
                    break
                if wave and target.id in {b[0].target_id for b in wave}:
                    break  # the other arm of an entry waits for the next wave
                if wave and room is not None and n_units + len(block) > room:
                    break
                if self.opts.max_runs is not None and executed + n_units + len(block) > self.opts.max_runs:
                    hit_max = True
                    break
                try:
                    # One at a time, before any thread starts: two units must never download the same archive.
                    for arm in sorted({u.arm for u in block}):
                        snapshots.fetch_archive_patiently(target.repo_slug, target.commits[arm], self.cache_dir)
                except snapshots.SnapshotError as exc:
                    unavailable.add(target.id)
                    self.store.event(
                        "snapshot_error", unit_id=block[0].unit_id, target_id=target.id, detail=str(exc)[:300]
                    )
                    print(f"           snapshot unavailable, skipping {target.id}: {exc}", file=sys.stderr)
                    pos += 1
                    continue
                wave.append(block)
                n_units += len(block)
                pos += 1
            if not wave:
                if hit_max:
                    self.store.event("stopped_max_runs", executed=executed)
                    print(f"stopped: --max-runs {self.opts.max_runs} reached after {executed} units.")
                    return EXIT_CAP
                continue
            units = [u for b in wave for u in b]
            for u in units:  # helper files exist, complete, before any CLI process can read them
                rendered = prompts.render(
                    self.cfg.prompt_version,
                    u.condition,
                    self.targets[u.target_id],
                    int(self.cfg.run["turn_budget"]),
                    int(self.cfg.run["max_findings"]),
                )
                self.command_for(u, rendered.system)
            what = ", ".join(f"{b[0].target_id} {b[0].arm}" for b in wave)
            print(
                f"[{executed + 1:4d}-{executed + len(units)}/{total}] {len(units)} units at once "
                f"({wave[0][0].condition}): {what} ...",
                flush=True,
            )
            results, interrupted = self._execute_concurrently(units)
            failed: list[Unit] = []
            error: BaseException | None = None
            for unit, (kind, value) in zip(units, results, strict=True):
                if kind == "record":
                    executed += 1
                elif kind == "failed":
                    failed.append(unit)
                elif kind == "snapshot":
                    unavailable.add(unit.target_id)
                    self.store.event(
                        "snapshot_error", unit_id=unit.unit_id, target_id=unit.target_id, detail=str(value)[:300]
                    )
                    print(f"           snapshot unavailable, skipping {unit.target_id}: {value}", file=sys.stderr)
                else:
                    error = error or value
            if interrupted:
                raise KeyboardInterrupt
            if error is not None:
                raise error
            if failed:
                self.store.event("stopped_infra", unit_id=failed[0].unit_id, units=len(failed))
                print(
                    f"stopped: repeated infrastructure error (rate limit, login or network) in {len(failed)} "
                    "unit(s).\nNothing was scored for them. Run the same command again later to resume.",
                    file=sys.stderr,
                )
                return EXIT_INFRA
        if unavailable:
            print(
                f"finished with {len(unavailable)} target(s) skipped because a snapshot could not be fetched: "
                f"{', '.join(sorted(unavailable))}.\nRun the same command again to retry them. "
                "An entry that stays unavailable is left out of the analysis.",
                file=sys.stderr,
            )
            return EXIT_INFRA
        print(f"done: plan complete. total spent {self.spent():.2f} USD")
        return EXIT_DONE

    # ----- the loop -------------------------------------------------------------

    def dry_run(self) -> int:
        units = [u for u in self.units if self.selected(u)]
        done = {r["unit_id"] for r in self.store.runs()}
        print(
            f"run '{self.store.name}' (profile {self.profile.name}): {len(units)} units in "
            f"{len(blocks(units))} blocks; {len(done & {u.unit_id for u in units})} already done"
        )
        by: dict[tuple[str, str], int] = {}
        for u in units:
            by[(u.condition, u.arm)] = by.get((u.condition, u.arm), 0) + 1
        for (cond, arm), n in sorted(by.items()):
            print(f"  {cond:10s} {arm:10s} {n:5d} units ({n // max(1, len({u.model_key for u in units}))} per model)")
        cap = self.opts.max_cost if self.opts.max_cost is not None else self.profile.max_total_cost_usd
        print(
            f"  cost cap: {cap} USD total, {self.cfg.run['per_run_budget_usd']} USD per run; "
            f"turn cap {self.cfg.run['max_turns']}; spent so far {self.spent():.2f} USD"
        )
        missing = self.cfg.missing_for_runs()
        if missing:
            print("  NOT READY: " + "; ".join(missing))
        if units:
            first = units[0]
            target = self.targets[first.target_id]
            rendered = prompts.render(
                self.cfg.prompt_version,
                first.condition,
                target,
                int(self.cfg.run["turn_budget"]),
                int(self.cfg.run["max_findings"]),
            )
            self.aux_dir = Path("<results>") / self.store.name / "aux"
            values = {
                "settings_file": "<settings.json>",
                "mcp_config_file": "<mcp_empty.json>",
                "system_prompt_file": "<system prompt file>",
                "max_turns": str(self.cfg.run["max_turns"]),
                "per_run_budget_usd": str(self.cfg.run["per_run_budget_usd"]),
            }
            model_id = self.cfg.model(first.model_key).id or "<model id not set>"
            cmd = claude_cli.build_command(self.cfg, self.cfg.cli["executable"], model_id, values)
            print("\nfirst unit:", first.target_id, first.arm, first.condition, first.model_key)
            print("command  :", " ".join(cmd))
            print("cwd      : <temp>/ndb-<random>/src  (fresh extraction of the snapshot)")
            print("--- system prompt ---\n" + rendered.system)
            print("--- user prompt (stdin) ---\n" + rendered.user)
        return EXIT_DONE

    def run(self) -> int:
        if self.opts.dry_run:
            return self.dry_run()
        missing = self.cfg.missing_for_runs()
        if missing:
            print("config.yaml is not ready:\n  " + "\n  ".join(missing), file=sys.stderr)
            return EXIT_CONFIG
        self.executable = claude_cli.resolve_executable(str(self.cfg.cli["executable"]))
        self.cli_version = claude_cli.cli_version(self.executable)
        if not self.freeze_plan():
            return EXIT_INFRA if self.retry_later else EXIT_CONFIG
        if self.opts.reuse_from:
            self.reuse(self.opts.reuse_from)
        done = {r["unit_id"] for r in self.store.runs()}
        cap = self.opts.max_cost if self.opts.max_cost is not None else self.profile.max_total_cost_usd
        todo_blocks = [[u for u in b if self.selected(u) and u.unit_id not in done] for b in blocks(self.units)]
        todo_blocks = [b for b in todo_blocks if b]
        total = sum(len(b) for b in todo_blocks)
        print(
            f"run '{self.store.name}': {total} units to do, {len(done)} done, spent {self.spent():.2f} USD, cap {cap}"
        )
        if max(1, int(self.opts.parallel or 1)) > 1:
            return self._run_parallel(todo_blocks, total, cap, int(self.opts.parallel))
        executed = 0
        unavailable: set[str] = set()
        for block in todo_blocks:
            if block[0].target_id in unavailable:
                continue
            spent = self.spent()
            if cap is not None and spent >= float(cap):
                self.store.event("stopped_cost_cap", spent=spent, cap=cap)
                print(
                    f"stopped: cost cap reached ({spent:.2f} >= {cap}). Resume with the same command "
                    "after raising the cap."
                )
                return EXIT_CAP
            if self.opts.max_runs is not None and executed + len(block) > self.opts.max_runs:
                self.store.event("stopped_max_runs", executed=executed)
                print(f"stopped: --max-runs {self.opts.max_runs} reached after {executed} units.")
                return EXIT_CAP
            for unit in block:
                label = f"{unit.target_id} {unit.arm:10s} {unit.condition:9s} {unit.model_key}"
                print(f"[{executed + 1:4d}/{total}] {label} ...", flush=True)
                try:
                    record = self.execute(unit)
                except snapshots.SnapshotError as exc:
                    # Skip every remaining unit of this target and carry on. An entry
                    # with a missing arm is left out of the analysis as a whole.
                    unavailable.add(unit.target_id)
                    self.store.event(
                        "snapshot_error", unit_id=unit.unit_id, target_id=unit.target_id, detail=str(exc)[:300]
                    )
                    print(f"           snapshot unavailable, skipping {unit.target_id}: {exc}", file=sys.stderr)
                    break
                if record is None:
                    self.store.event("stopped_infra", unit_id=unit.unit_id)
                    print(
                        "stopped: repeated infrastructure error (rate limit, login or network).\n"
                        "Nothing was scored for this unit. Run the same command again later to resume.",
                        file=sys.stderr,
                    )
                    return EXIT_INFRA
                append_jsonl(self.store.runs_path, record)
                executed += 1
                cost = record.get("cost_usd")
                print(
                    f"           {record['status']}/{record['parse_status']}  "
                    f"{len(record['findings'])} findings  "
                    f"{'n/a' if cost is None else f'{cost:.3f} USD'}  {record['duration_s']:.0f}s",
                    flush=True,
                )
        if unavailable:
            print(
                f"finished with {len(unavailable)} target(s) skipped because a snapshot could not be fetched: "
                f"{', '.join(sorted(unavailable))}.\nRun the same command again to retry them. "
                "An entry that stays unavailable is left out of the analysis.",
                file=sys.stderr,
            )
            return EXIT_INFRA
        print(f"done: plan complete. total spent {self.spent():.2f} USD")
        return EXIT_DONE


def _label(unit: Unit) -> str:
    return f"{unit.target_id} {unit.arm:10s} {unit.condition:9s} {unit.model_key}"


def load_runs(name: str) -> list[dict[str, Any]]:
    return RunStore(name).runs()


def load_plan(name: str) -> dict[str, Any]:
    path = RunStore(name).plan_path
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


__all__ = ["RunOptions", "Runner", "load_plan", "load_runs", "read_jsonl"]
