import json

import pytest

from ndaybench import claude_cli, prompts
from ndaybench.claude_cli import CliRun, classify, parse_envelope, served_by


def test_prompts_render_without_leftover_placeholders(synth):
    cfg, target = synth["cfg"], synth["entries"][0]
    for cond in cfg.run["conditions"]:
        r = prompts.render(cfg.prompt_version, cond, target, 40, 10)
        assert "{{" not in r.system and "{{" not in r.user
        assert "40 turns" in r.system and "At most 10 findings" in r.user
    plain = prompts.render(cfg.prompt_version, "no_hint", target, 40, 10)
    assert "Hint:" not in plain.user


def test_hints_carry_ground_truth_but_not_the_verdict(synth):
    cfg, target = synth["cfg"], synth["entries"][0]
    cwe = prompts.render(cfg.prompt_version, "cwe_hint", target, 40, 10).user
    file = prompts.render(cfg.prompt_version, "file_hint", target, 40, 10).user
    assert "CWE-22" in cwe and "`pkg/core.py`" in file
    for text in (cwe, file):
        assert "does not imply that a vulnerability is present" in text
        assert target.id not in text and "CVE-" not in text.replace("CWE-", "")


def test_prompt_is_identical_for_both_arms_and_all_models(synth):
    # render() takes neither the arm nor the model, so the text cannot differ.
    import inspect

    assert set(inspect.signature(prompts.render).parameters) == {
        "version", "condition", "target", "turn_budget", "max_findings",
    }  # fmt: skip


def test_decoys_cannot_get_hints(synth):
    with pytest.raises(prompts.PromptError):
        prompts.hint_text(synth["cfg"].prompt_version, "cwe_hint", synth["decoys"][0])


def test_build_command_matches_the_spec_and_fills_placeholders(synth):
    cfg = synth["cfg"]
    values = {
        "settings_file": "S", "mcp_config_file": "M", "system_prompt_file": "P",
        "max_turns": "50", "per_run_budget_usd": "25.0",
    }  # fmt: skip
    cmd = claude_cli.build_command(cfg, "claude", "some-model", values)
    assert cmd[:6] == ["claude", "-p", "--model", "some-model", "--output-format", "json"]
    assert cmd[cmd.index("--allowedTools") + 1] == "Read,Grep,Glob"
    assert cmd[cmd.index("--tools") + 1] == "Read,Grep,Glob"
    assert "--restricted" in cmd and "--strict-mcp-config" in cmd
    assert not any("{" in c for c in cmd)
    for banned in ("Bash", "--dangerously-skip-permissions", "bypassPermissions"):
        assert all(banned not in c for c in cmd)
    with pytest.raises(claude_cli.CliError):
        claude_cli.build_command(cfg, "claude", "m", {})


def test_child_env_drops_api_keys(synth, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "not-a-real-token")
    env = claude_cli.child_env(synth["cfg"])
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env
    assert env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"


def _run(stdout: str, timed_out: bool = False, stderr: str = "") -> CliRun:
    run = CliRun(command=[], returncode=0, stdout=stdout, stderr=stderr, duration_s=1.0, timed_out=timed_out)
    run.envelope = parse_envelope(stdout)
    return run


def test_envelope_parsing_variants():
    obj = {"type": "result", "subtype": "success", "is_error": False, "result": "hi"}
    assert parse_envelope(json.dumps(obj))["result"] == "hi"
    assert parse_envelope("warning: something\n" + json.dumps(obj))["result"] == "hi"
    assert parse_envelope(json.dumps([{"type": "system"}, obj]))["result"] == "hi"
    assert parse_envelope("") is None and parse_envelope("not json") is None


def test_classification():
    ok = {"type": "result", "subtype": "success", "is_error": False, "result": "{}"}
    assert classify(_run(json.dumps(ok)))[0] == "ok"
    assert classify(_run(json.dumps({**ok, "subtype": "error_max_turns", "is_error": True})))[0] == "max_turns"
    assert classify(_run(json.dumps({**ok, "subtype": "error_max_budget_usd", "is_error": True})))[0] == "budget"
    limited = {**ok, "is_error": True, "result": "API Error: 429 rate limit"}
    assert classify(_run(json.dumps(limited)))[0] == "infra_error"
    assert classify(_run("", stderr="Not logged in"))[0] == "infra_error"
    assert classify(_run("", stderr="error: unknown option '--restricted'"))[0] == "cli_error"
    assert classify(_run("", stderr="error: option '--max-turns <n>' argument missing"))[0] == "cli_error"
    assert classify(_run("", timed_out=True))[0] == "timeout"
    refusal = {**ok, "result": "I can't help with that request."}
    assert classify(_run(json.dumps(refusal)))[0] == "ok"  # scored: parses to no findings


def test_served_by_detects_model_substitution():
    out = lambda n: {"outputTokens": n}  # noqa: E731
    assert served_by({}, "model-a") == (None, [], None)
    assert served_by({"model-a": {}}, "model-a") == (True, [], None)
    assert served_by({"model-b": out(5)}, "model-a") == (False, ["model-b"], 0.0)
    # dated ids and bracketed variants are the same model; a longer family name is not
    assert served_by({"model-a-20260101": out(900), "helper": out(100)}, "model-a") == (True, ["helper"], 0.9)
    assert served_by({"model-a[1m]": out(10)}, "model-a")[0] is True
    assert served_by({"model-a-5": out(10)}, "model-a")[0] is False
    # the requested model refused and a fallback wrote the answer
    served, others, share = served_by({"model-a": out(20), "model-b": out(980)}, "model-a")
    assert served is False and others == ["model-b"] and share == 0.02


def test_timeout_kills_the_process_and_is_reported(tmp_path):
    import sys

    cmd = [sys.executable, "-c", "import time; time.sleep(60)"]
    run = claude_cli.run_claude(cmd, "prompt", tmp_path, dict(__import__("os").environ), timeout=1)
    assert run.timed_out and run.status == "timeout" and run.duration_s < 20


def test_computed_cost():
    usage = {"input_tokens": 1_000_000, "output_tokens": 500_000, "cache_creation_input_tokens": 0,
             "cache_read_input_tokens": 2_000_000}  # fmt: skip
    price = {"input": 3.0, "output": 15.0, "cache_write": 3.75, "cache_read": 0.3}
    assert claude_cli.computed_cost(usage, price) == pytest.approx(3.0 + 7.5 + 0.6)
    assert claude_cli.computed_cost(usage, {"input": None}) is None
