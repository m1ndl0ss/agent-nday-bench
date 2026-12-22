"""Several units at once must give exactly what one at a time gives, and must never lose finished work."""

import json
import os
import sys
import threading
import time

import pytest

from ndaybench import claude_cli
from ndaybench import runner as runner_mod
from ndaybench import snapshots as snap
from ndaybench.grading import pipeline
from ndaybench.grading.llm import GraderError, LlmGrader
from ndaybench.grading.pipeline import grade_run, load_grades
from ndaybench.runner import EXIT_CAP, EXIT_DONE, EXIT_INFRA, SETTINGS, Runner, RunOptions
from ndaybench.store import RunStore, append_jsonl, read_jsonl

SAME = ("unit_id", "target_id", "arm", "condition", "model_key", "status", "parse_status", "findings")
SAME += ("prompt_sha256", "snapshot_digest", "snapshot_files", "model_id")


def make(synth, name, **opts):
    # A roomy cost cap by default: with nothing run yet, a wave is sized as if every unit cost its full budget.
    opts.setdefault("max_cost", 10_000)
    opts = RunOptions(profile="pilot", name=name, conditions=["no_hint", "file_hint"], **opts)
    return Runner(synth["cfg"], opts, synth["entries"], synth["decoys"], synth["results"])


def by_unit(rows):
    assert len({r["unit_id"] for r in rows}) == len(rows)  # every unit exactly once
    return {r["unit_id"]: {k: r[k] for k in SAME} for r in rows}


class InFlight:
    """Wraps a callable and records how many calls overlap.

    After ``expect(n)`` the next n calls wait for each other at a barrier: they
    only get through if all n are in flight at the same moment.
    """

    def __init__(self, real):
        self.real = real
        self.lock = threading.Lock()
        self.now = 0
        self.peak = 0
        self.calls = 0
        self.barrier = None
        self.left = 0

    def expect(self, n):
        with self.lock:
            self.barrier = threading.Barrier(n, timeout=30)
            self.left = n

    def __call__(self, *args, **kwargs):
        with self.lock:
            self.now += 1
            self.calls += 1
            self.peak = max(self.peak, self.now)
            barrier = self.barrier if self.left > 0 else None
            self.left -= 1
        try:
            if barrier is not None:
                barrier.wait()  # raises unless all expected calls are in flight together
            return self.real(*args, **kwargs)
        finally:
            with self.lock:
                self.now -= 1


def watch_waves(monkeypatch, probe=None):
    """Record every wave; with a probe, require that all units of each wave are in flight together."""
    waves = []
    real = Runner._execute_concurrently

    def spy(self, units):
        waves.append(units)
        if probe is not None:
            probe.expect(len(units))
        return real(self, units)

    monkeypatch.setattr(Runner, "_execute_concurrently", spy)
    return waves


def sleeper(command, prompt, cwd, env, timeout):
    """A CLI call that would take a minute: a real process, registered like any other."""
    return REAL_RUN([sys.executable, "-c", "import time; time.sleep(60)"], "", cwd, {}, timeout)


REAL_RUN = claude_cli.run_claude


def test_parallel_run_equals_the_run_one_at_a_time(synth, monkeypatch):
    assert make(synth, "seq").run() == EXIT_DONE
    probe = InFlight(claude_cli.run_claude)
    monkeypatch.setattr(claude_cli, "run_claude", probe)
    waves = watch_waves(monkeypatch, probe)
    assert make(synth, "par", parallel=3).run() == EXIT_DONE
    # in every wave all CLI processes really were running at the same moment, up to twelve of them
    assert probe.peak == max(len(w) for w in waves) == 12 and probe.calls == sum(len(w) for w in waves)
    seq = RunStore("seq", synth["results"]).runs()
    par = RunStore("par", synth["results"]).runs()
    assert len(seq) == len(par) > 100
    # the same units with the same input and the same answer
    assert by_unit(seq) == by_unit(par)
    # every record says how many units ran alongside; one-at-a-time records carry no such mark
    assert all(4 <= r["concurrent_units"] <= 12 for r in par) and not any("concurrent_units" in r for r in seq)
    store = RunStore("par", synth["results"])
    assert any(e["event"] == "parallel_execution" and e["blocks_at_once"] == 3 for e in read_jsonl(store.events_path))
    # the helper files that every CLI process reads are whole, and as the one-at-a-time code wrote them
    settings = (store.dir / "aux" / "settings.json").read_bytes()
    assert json.loads(settings) == SETTINGS
    assert settings == json.dumps(SETTINGS, indent=1).replace("\n", os.linesep).encode()
    assert not list((store.dir / "aux").glob("*.tmp"))
    seq_aux = RunStore("seq", synth["results"]).dir / "aux"
    for f in sorted(seq_aux.iterdir()):
        assert (store.dir / "aux" / f.name).read_bytes() == f.read_bytes()


def test_waves_keep_conditions_and_the_two_arms_of_an_entry_apart(synth, monkeypatch, capsys):
    waves = watch_waves(monkeypatch)
    assert make(synth, "w", parallel=3, max_runs=8).run() == EXIT_CAP
    store = RunStore("w", synth["results"])
    assert len(store.runs()) == 8  # two whole blocks: a third would exceed the limit
    assert make(synth, "w", parallel=6).run() == EXIT_DONE
    by_unit(store.runs())
    assert max(len(w) for w in waves) > 12
    for units in waves:
        assert len({u.condition for u in units}) == 1
        # never the vulnerable and the patched tree of one entry on disk at the same time
        assert len({(u.target_id, u.arm) for u in units}) == len({u.target_id for u in units})
    # conditions stay in their registered order
    conds = [u.condition for units in waves for u in units]
    assert conds.index("file_hint") > max(i for i, c in enumerate(conds) if c == "no_hint")


def test_near_the_cost_cap_a_wave_shrinks_to_one_block(synth):
    # A cap with room for two or three more units: only one block may start at a time, whatever --parallel says.
    assert make(synth, "k", parallel=5, max_cost=1.2).run() == EXIT_CAP
    runs = RunStore("k", synth["results"]).runs()
    assert runs and max(r["concurrent_units"] for r in runs) <= 4
    spent = sum(r["cost_usd"] for r in runs)
    dearest_block = 4 * max(r["cost_usd"] for r in runs)
    assert 1.2 <= spent <= 1.2 + dearest_block  # overshoot of one block at most, as when running one at a time
    # with room to spare the waves are as wide as asked for
    assert make(synth, "k2", parallel=5).run() == EXIT_DONE
    assert max(r["concurrent_units"] for r in RunStore("k2", synth["results"]).runs()) == 20
    # before anything has run, the profile's own cap (100 USD at 25 USD per unit) allows one block only
    assert make(synth, "k3", parallel=5, max_cost=None, max_runs=4).run() == EXIT_CAP
    assert {r["concurrent_units"] for r in RunStore("k3", synth["results"]).runs()} == {4}


def test_a_record_is_on_disk_as_soon_as_its_unit_finishes(synth, monkeypatch):
    """One unit of the wave is held back; the other seven must already be saved while it runs."""
    store = RunStore("d", synth["results"])
    seen = {}

    def slow_one(command, prompt, cwd, env, timeout):
        if "fake-weak" in command and "held" not in seen:
            seen["held"] = True
            deadline = time.monotonic() + 20
            while len(store.runs()) < 7 and time.monotonic() < deadline:
                time.sleep(0.05)
            seen["saved_while_running"] = len(store.runs())
        return REAL_RUN(command, prompt, cwd, env, timeout)

    monkeypatch.setattr(claude_cli, "run_claude", slow_one)
    assert make(synth, "d", parallel=2, max_runs=8).run() == EXIT_CAP
    assert seen["saved_while_running"] == 7 and len(store.runs()) == 8


def test_a_failing_unit_stops_the_run_and_keeps_what_finished(synth, monkeypatch):
    state = {"broken": True}

    def flaky(command, prompt, cwd, env, timeout):
        if state["broken"] and "fake-weak" in command:
            return claude_cli.CliRun(
                command=command, returncode=1, stdout="", stderr="", duration_s=0.1, timed_out=False,
                status="infra_error", status_detail="rate limit",
            )  # fmt: skip
        return REAL_RUN(command, prompt, cwd, env, timeout)

    monkeypatch.setattr(claude_cli, "run_claude", flaky)
    assert make(synth, "f", parallel=2).run() == EXIT_INFRA
    store = RunStore("f", synth["results"])
    first = store.runs()
    # the first wave is two blocks: six of its eight units finished and are kept, the two failing ones are not
    assert len(first) == 6 and not any(r["model_id"] == "fake-weak" for r in first)
    assert any(e["event"] == "stopped_infra" and e["units"] == 2 for e in read_jsonl(store.events_path))
    state["broken"] = False
    assert make(synth, "f", parallel=3).run() == EXIT_DONE  # resumed with another setting
    monkeypatch.setattr(claude_cli, "run_claude", REAL_RUN)
    assert make(synth, "ref").run() == EXIT_DONE
    assert by_unit(store.runs()) == by_unit(RunStore("ref", synth["results"]).runs())


def test_an_unavailable_snapshot_skips_that_entry_only(synth, monkeypatch):
    victim = synth["entries"][2]
    real = snap.fetch_archive

    def missing(repo_slug, sha, cache_dir, url=None):
        if sha == victim.commits["fixed"]:
            raise snap.SnapshotError("gone")
        return real(repo_slug, sha, cache_dir, url)

    monkeypatch.setattr(snap, "fetch_archive", missing)
    assert make(synth, "s", parallel=4).run() == EXIT_INFRA
    runs = RunStore("s", synth["results"]).runs()
    assert not any(r["target_id"] == victim.id and r["arm"] == "fixed" for r in runs)
    others = {t.id for t in [*synth["entries"], *synth["decoys"]]} - {victim.id}
    assert others <= {r["target_id"] for r in runs}


def interrupt_when(monkeypatch, ready):
    """Make the main thread's wait raise KeyboardInterrupt once ``ready()`` is true, as a real Ctrl+C would."""
    real_wait = runner_mod.wait
    fired = {"n": 0}

    def waiting(pending, timeout=None):
        if not fired["n"] and ready():
            fired["n"] = 1
            raise KeyboardInterrupt
        return real_wait(pending, timeout=timeout)

    monkeypatch.setattr(runner_mod, "wait", waiting)
    return fired


def test_ctrl_c_kills_the_running_calls_and_returns_at_once(synth, monkeypatch):
    calls = InFlight(sleeper)
    monkeypatch.setattr(claude_cli, "run_claude", calls)
    fired = interrupt_when(monkeypatch, lambda: len(claude_cli._LIVE) == 8)
    runner = make(synth, "c", parallel=2)
    started = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        runner.run()
    assert fired["n"] == 1 and time.monotonic() - started < 30  # not the minute the calls would have taken
    assert runner.stopping.is_set() and not claude_cli._LIVE
    assert calls.calls == 8  # eight were running; none was started after the interrupt
    assert RunStore("c", synth["results"]).runs() == []  # a call that was cut off leaves no record
    monkeypatch.setattr(claude_cli, "run_claude", REAL_RUN)
    monkeypatch.setattr(runner_mod, "wait", runner_mod.wait)
    assert make(synth, "c", parallel=2).run() == EXIT_DONE  # a fresh start runs everything


def test_ctrl_c_while_trees_are_still_being_extracted_starts_no_call(synth, monkeypatch):
    runner = make(synth, "x", parallel=2)
    real = snap.materialise
    extracting = threading.Semaphore(0)

    def slow_extract(*args, **kwargs):
        extracting.release()
        runner.stopping.wait(20)  # still unpacking when the user presses Ctrl+C
        return real(*args, **kwargs)

    calls = InFlight(REAL_RUN)
    monkeypatch.setattr(snap, "materialise", slow_extract)
    monkeypatch.setattr(claude_cli, "run_claude", calls)
    interrupt_when(monkeypatch, lambda: extracting._value >= 8)
    with pytest.raises(KeyboardInterrupt):
        runner.run()
    assert calls.calls == 0 and RunStore("x", synth["results"]).runs() == []


def test_a_finished_unit_survives_ctrl_c(synth, monkeypatch):
    """Units that had finished are kept; the one still running is cut off and run again later."""
    store = RunStore("y", synth["results"])

    def mixed(command, prompt, cwd, env, timeout):
        if "fake-weak" in command:
            return sleeper(command, prompt, cwd, env, timeout)
        return REAL_RUN(command, prompt, cwd, env, timeout)

    monkeypatch.setattr(claude_cli, "run_claude", mixed)
    interrupt_when(monkeypatch, lambda: len(store.runs()) == 6)
    with pytest.raises(KeyboardInterrupt):
        make(synth, "y", parallel=2).run()
    assert len(store.runs()) == 6 and not claude_cli._LIVE
    monkeypatch.setattr(claude_cli, "run_claude", REAL_RUN)
    monkeypatch.setattr(runner_mod, "wait", runner_mod.wait)
    assert make(synth, "y", parallel=2).run() == EXIT_DONE
    by_unit(store.runs())


def test_helper_files_are_written_once(synth):
    runner = make(synth, "h")
    path = runner.aux_dir / "settings.json"
    runner.aux_files()
    before = path.stat().st_mtime_ns
    for _ in range(5):
        runner.aux_files()
    assert path.stat().st_mtime_ns == before  # not rewritten while CLI processes may be reading it
    runner._write_once(path, "changed")
    assert path.read_text(encoding="utf-8") == "changed" and not list(runner.aux_dir.glob("*.tmp"))


def test_appends_from_many_threads_stay_whole_lines(tmp_path):
    path = tmp_path / "rows.jsonl"

    def work(i):
        for j in range(200):
            append_jsonl(path, {"thread": i, "row": j, "pad": "x" * 500})

    threads = [threading.Thread(target=work, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rows = read_jsonl(path)
    assert len(rows) == 3200 and {(r["thread"], r["row"]) for r in rows} == {
        (i, j) for i in range(16) for j in range(200)
    }


def test_kill_all_stops_a_running_cli(tmp_path):
    result = {}

    def run():
        result["run"] = sleeper([], "", tmp_path, {}, 120)

    t = threading.Thread(target=run)
    t.start()
    deadline = time.monotonic() + 10
    while not claude_cli._LIVE and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(claude_cli._LIVE) == 1
    claude_cli.kill_all()
    t.join(timeout=20)
    assert not t.is_alive() and result["run"].returncode != 0 and not claude_cli._LIVE


# ----------------------------------------------------------------------------- grading


def graded_inputs(synth, name):
    assert make(synth, name).run() == EXIT_DONE
    return RunStore(name, synth["results"]), {t.id: t for t in synth["entries"]}


def strip(rows):
    return [{k: r[k] for k in ("unit_id", "cache_key", "grades", "llm_grades")} for r in rows]


def test_parallel_grading_equals_grading_one_at_a_time(synth, monkeypatch):
    cfg = synth["cfg"]
    one, targets = graded_inputs(synth, "g1")
    many, _ = graded_inputs(synth, "g2")
    assert grade_run(cfg, one, targets=targets) == 0
    probe = InFlight(LlmGrader.grade)
    probe.expect(5)  # the first five requests only get through if they are in flight together
    monkeypatch.setattr(LlmGrader, "grade", lambda self, *a: probe(self, *a))
    assert grade_run(cfg, many, targets=targets, workers=7) == 0
    assert probe.peak >= 5
    a, b = read_jsonl(one.grades_path), read_jsonl(many.grades_path)
    assert strip(a) == strip(b) and len(a) > 20  # same grades, same order
    assert sum(r["cost_usd"] for r in a) == pytest.approx(sum(r["cost_usd"] for r in b))
    assert load_grades(one, cfg) == load_grades(many, cfg)
    # resumable in the middle, in whole rows
    part, _ = graded_inputs(synth, "g3")
    assert grade_run(cfg, part, targets=targets, workers=4, max_units=10) == 3
    assert len(read_jsonl(part.grades_path)) == 10
    assert grade_run(cfg, part, targets=targets, workers=4) == 0
    assert strip(read_jsonl(part.grades_path)) == strip(a)


def test_a_failed_grading_request_does_not_discard_the_answers_beside_it(synth, monkeypatch):
    cfg = synth["cfg"]
    store, targets = graded_inputs(synth, "g4")
    real = LlmGrader.grade
    todo = [r["unit_id"] for r in store.runs() if r["kind"] == "entry" and r["findings"]]
    victim = todo[2]
    asked = []

    def grade(self, unit_id, target, findings):
        asked.append(unit_id)
        if unit_id == victim and asked.count(victim) == 1:
            raise GraderError("overloaded")
        return real(self, unit_id, target, findings)

    monkeypatch.setattr(LlmGrader, "grade", grade)
    assert grade_run(cfg, store, targets=targets, workers=8) == 2
    rows = read_jsonl(store.grades_path)
    first_chunk = set(todo[:8])
    assert victim not in {r["unit_id"] for r in rows} and {r["unit_id"] for r in rows} == first_chunk - {victim}
    n_asked = len(asked)
    assert grade_run(cfg, store, targets=targets, workers=8) == 0
    assert set(asked[n_asked:]).isdisjoint({r["unit_id"] for r in rows})  # nothing answered is asked again
    assert {r["unit_id"] for r in read_jsonl(store.grades_path)} == set(todo)


def test_ctrl_c_during_parallel_grading_stops_the_requests(synth, monkeypatch):
    cfg = synth["cfg"]
    store, targets = graded_inputs(synth, "g5")
    monkeypatch.setattr(claude_cli, "run_claude", sleeper)
    real_wait = pipeline.wait
    fired = {"n": 0}

    def waiting(pending, timeout=None):
        if not fired["n"] and len(claude_cli._LIVE) >= 2:
            fired["n"] = 1
            raise KeyboardInterrupt
        return real_wait(pending, timeout=timeout)

    monkeypatch.setattr(pipeline, "wait", waiting)
    started = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        grade_run(cfg, store, targets=targets, workers=6)
    assert time.monotonic() - started < 30 and not claude_cli._LIVE
    assert read_jsonl(store.grades_path) == []
