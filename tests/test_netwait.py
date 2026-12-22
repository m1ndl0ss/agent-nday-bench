"""Network drops and a sleeping laptop are waited out; they are never scored and never crash the run."""

import subprocess

import pytest

from ndaybench import netwait
from ndaybench import snapshots as snap
from ndaybench.runner import EXIT_CAP, EXIT_DONE, EXIT_INFRA, Runner, RunOptions
from ndaybench.store import RunStore, read_jsonl


class Outage:
    """A network that stays down until the harness has waited ``seconds`` in total."""

    def __init__(self, monkeypatch, seconds):
        self.seconds = seconds
        self.slept = 0.0
        monkeypatch.setattr(netwait, "network_up", self.up)
        monkeypatch.setattr(netwait, "pause", self.pause)

    def up(self, *_a, **_k):
        return self.slept >= self.seconds

    def pause(self, seconds):
        self.slept += seconds


def test_wait_for_network_polls_until_it_is_back(monkeypatch, capsys):
    out = Outage(monkeypatch, 70)
    assert netwait.wait_for_network(max_wait=3600, poll=20) is True
    assert out.slept >= 70 and "network is back" in capsys.readouterr().out
    out = Outage(monkeypatch, 10_000)
    assert netwait.wait_for_network(max_wait=100, poll=20) is False  # gives up after the limit


def test_a_hung_git_is_an_error_message_not_a_traceback(monkeypatch, tmp_path):
    def hang(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    monkeypatch.setattr(snap.subprocess, "run", hang)
    monkeypatch.setattr(snap.shutil, "which", lambda _name: "git")
    with pytest.raises(snap.SnapshotError, match="did not finish"):
        snap._git_archive("owner/repo", "a" * 40, tmp_path / "x.zip")


def test_a_download_waits_for_the_network_and_then_succeeds(monkeypatch, tmp_path):
    out = Outage(monkeypatch, 50)
    calls = []

    def flaky(repo_slug, sha, cache_dir, url=None):
        calls.append(sha)
        if not out.up():
            raise snap.SnapshotError("getaddrinfo failed")
        return tmp_path / "ok.zip"

    monkeypatch.setattr(snap, "fetch_archive", flaky)
    assert snap.fetch_archive_patiently("o/r", "b" * 40, tmp_path) == tmp_path / "ok.zip"
    assert len(calls) == 2 and out.slept > 0

    # network up and the fetch still fails: three attempts, then the error
    calls.clear()
    monkeypatch.setattr(snap, "fetch_archive", lambda *_a, **_k: (_ for _ in ()).throw(snap.SnapshotError("404")))
    Outage(monkeypatch, 0)
    with pytest.raises(snap.SnapshotError, match="404"):
        snap.fetch_archive_patiently("o/r", "b" * 40, tmp_path)


def test_an_outage_during_a_run_is_waited_out_and_uses_no_retry(synth, monkeypatch, capsys):
    """The first calls fail while the network is down; the unit is then run and scored normally."""
    from ndaybench import claude_cli

    real = claude_cli.run_claude
    out = Outage(monkeypatch, 50)
    state = {"broken": False, "failed": 0}

    def flaky(command, prompt, cwd, env, timeout):
        if state["broken"] or not out.up():
            state["failed"] += 1
            return claude_cli.CliRun(
                command=command,
                returncode=1,
                stdout="",
                stderr="",
                duration_s=0.1,
                timed_out=False,
                status="infra_error",
                status_detail="API Error: ENOTFOUND",
            )
        return real(command, prompt, cwd, env, timeout)

    monkeypatch.setattr(claude_cli, "run_claude", flaky)
    args = (synth["cfg"], RunOptions(profile="pilot", max_runs=4), synth["entries"], synth["decoys"], synth["results"])
    assert Runner(*args).run() in (EXIT_CAP, EXIT_DONE)
    store = RunStore("pilot", synth["results"])
    assert len(store.runs()) == 4 and all(r["status"] == "ok" for r in store.runs())
    events = [e for e in read_jsonl(store.events_path) if e["event"] == "infra_error"]
    assert state["failed"] == 1 and len(events) == 1 and events[0]["network_down"] is True
    assert out.slept >= 50  # it waited instead of giving up (infra_retries is 0 in the test configuration)

    # with the network up, the same failure stops the run as before
    state["broken"] = True
    more = RunOptions(profile="pilot", max_runs=8)
    assert Runner(synth["cfg"], more, synth["entries"], synth["decoys"], synth["results"]).run() == EXIT_INFRA
    assert read_jsonl(store.events_path)[-1].get("network_down") is False or any(
        e["event"] == "infra_error" and e["network_down"] is False for e in read_jsonl(store.events_path)
    )


def test_keep_awake_is_harmless_off_windows():
    assert netwait.keep_awake() in (True, False)
