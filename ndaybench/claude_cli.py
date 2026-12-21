"""Wrapper around the ``claude -p`` command line.

The harness never talks to a model API itself and never handles credentials:
it starts the CLI, which uses the user's OAuth login. API-key variables are
removed from the child environment so a stray key can never be used.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Config

# Statuses that are final and scored. Anything else is an infrastructure
# problem: retried, never scored, and the run loop stops if it persists.
FINAL_STATUSES = ("ok", "max_turns", "budget", "timeout")
_INFRA_HINTS = re.compile(
    r"rate.?limit|usage limit|overloaded|quota|too many requests|\b(401|403|429|5\d\d)\b|"
    r"unauthori[sz]ed|authenticat|log ?in|credit balance|network|ECONN|ETIMEDOUT|ENOTFOUND|"
    r"socket hang up|fetch failed|invalid api key|oauth",
    re.I,
)


_USAGE_ERROR = re.compile(
    r"^\s*error: (unknown option|unknown command|option .* argument|missing required|too many arguments)",
    re.I | re.M,
)


class CliError(RuntimeError):
    pass


@dataclass
class CliRun:
    command: list[str]
    returncode: int | None
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool
    envelope: dict[str, Any] | None = None
    status: str = "infra_error"
    status_detail: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    models_used: dict[str, Any] = field(default_factory=dict)

    @property
    def result_text(self) -> str:
        if not self.envelope:
            return ""
        value = self.envelope.get("result")
        return value if isinstance(value, str) else ""


def resolve_executable(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise CliError(f"'{name}' not found on PATH. Install Claude Code and run `claude` once to log in.")
    return path


def cli_version(executable: str) -> str:
    try:
        proc = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CliError(f"cannot run {executable} --version: {exc}") from exc
    return proc.stdout.strip() or proc.stderr.strip()


def cli_help(executable: str) -> str:
    proc = subprocess.run(
        [executable, "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    return proc.stdout + proc.stderr


def child_env(cfg: Config) -> dict[str, str]:
    env = dict(os.environ)
    for name in cfg.cli.get("env_remove", []):
        env.pop(name, None)
    env.update({k: str(v) for k, v in cfg.cli.get("env", {}).items()})
    return env


def build_command(
    cfg: Config,
    executable: str,
    model_id: str,
    values: dict[str, str],
    extra_args: list[str] | None = None,
) -> list[str]:
    """Assemble the argv. ``values`` fills ``{placeholders}`` in config args."""
    cmd = [executable, "-p", "--model", model_id, "--output-format", "json"]
    for arg in extra_args if extra_args is not None else cfg.cli.get("args", []):
        text = str(arg)
        for key, val in values.items():
            text = text.replace("{" + key + "}", val)
        if re.search(r"\{[a-z_]+\}", text):
            raise CliError(f"unfilled placeholder in claude_cli.args: {arg}")
        cmd.append(text)
    effort = str(cfg.cli.get("effort") or "").strip()
    if effort:
        cmd += ["--effort", effort]
    return cmd


def parse_envelope(stdout: str) -> dict[str, Any] | None:
    """Extract the result object from ``--output-format json`` output."""
    text = stdout.strip()
    if not text:
        return None
    candidates: list[Any] = []
    try:
        candidates.append(json.loads(text))
    except ValueError:
        for line in reversed(text.splitlines()):
            line = line.strip()
            if line.startswith(("{", "[")):
                try:
                    candidates.append(json.loads(line))
                    break
                except ValueError:
                    continue
    for value in candidates:
        if isinstance(value, list):
            results = [v for v in value if isinstance(v, dict) and v.get("type") == "result"]
            if results:
                return results[-1]
        elif isinstance(value, dict) and ("result" in value or "subtype" in value):
            return value
    return None


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def extract_usage(envelope: dict[str, Any]) -> dict[str, int]:
    usage = envelope.get("usage") or {}
    return {
        "input_tokens": _int(usage.get("input_tokens")),
        "output_tokens": _int(usage.get("output_tokens")),
        "cache_creation_input_tokens": _int(usage.get("cache_creation_input_tokens")),
        "cache_read_input_tokens": _int(usage.get("cache_read_input_tokens")),
    }


def classify(run: CliRun) -> tuple[str, str]:
    """Map a finished CLI process to (status, detail)."""
    env = run.envelope
    if run.timed_out:
        return "timeout", "harness timeout"
    if env is None:
        text = (run.stderr.strip() or run.stdout.strip())[-300:] or "no output"
        # The CLI refused the command line itself (unknown flag, missing argument).
        # Retrying cannot help; the installed CLI and the configured flags disagree.
        if _USAGE_ERROR.search(run.stderr or ""):
            return "cli_error", text
        return "infra_error", text
    subtype = str(env.get("subtype") or "")
    if subtype == "error_max_turns":
        return "max_turns", subtype
    if subtype == "error_max_budget_usd":
        return "budget", subtype
    is_error = bool(env.get("is_error"))
    if subtype == "success" and not is_error:
        return "ok", ""
    blob = " ".join(str(x) for x in (env.get("result"), env.get("errors"), env.get("api_error_status"), run.stderr))
    detail = (subtype or "error") + ": " + blob.strip()[:300]
    if is_error or subtype.startswith("error") or _INFRA_HINTS.search(blob):
        return "infra_error", detail
    return "ok", ""


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    """Stop the CLI and anything it started (a .cmd shim would otherwise survive)."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=30, check=False
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    with contextlib.suppress(OSError):
        proc.kill()


_LIVE: set[subprocess.Popen[str]] = set()
_LIVE_LOCK = threading.Lock()


def kill_all() -> None:
    """Stop every CLI process this module started and has not seen finish (used on Ctrl+C)."""
    with _LIVE_LOCK:
        live = list(_LIVE)
    for proc in live:
        _kill_tree(proc)


def run_claude(command: list[str], prompt: str, cwd: Path, env: dict[str, str], timeout: int) -> CliRun:
    started = time.monotonic()
    timed_out = False
    group: dict[str, Any] = (
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    proc = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(cwd),
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        **group,
    )
    with _LIVE_LOCK:
        _LIVE.add(proc)
    try:
        out, err = proc.communicate(prompt, timeout=timeout)
        rc: int | None = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        rc = None
        _kill_tree(proc)
        try:
            out, err = proc.communicate(timeout=30)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            out, err = "", ""
    except KeyboardInterrupt:
        _kill_tree(proc)  # the child has its own process group and would otherwise run on
        raise
    finally:
        with _LIVE_LOCK:
            _LIVE.discard(proc)
    out, err = out or "", err or ""
    run = CliRun(
        command=command,
        returncode=rc,
        stdout=out,
        stderr=err,
        duration_s=round(time.monotonic() - started, 2),
        timed_out=timed_out,
    )
    run.envelope = parse_envelope(out)
    run.status, run.status_detail = classify(run)
    if run.envelope:
        run.usage = extract_usage(run.envelope)
        mu = run.envelope.get("modelUsage") or run.envelope.get("model_usage") or {}
        run.models_used = mu if isinstance(mu, dict) else {}
    return run


_DATE_SUFFIX = re.compile(r"-\d{8}$")
_BRACKET_SUFFIX = re.compile(r"\[[^\]]*\]$")


def canonical_model(name: str) -> str:
    """Model id without a trailing date stamp or a bracketed variant suffix."""
    return _DATE_SUFFIX.sub("", _BRACKET_SUFFIX.sub("", name.strip().lower()))


def _output_tokens(entry: Any) -> int | None:
    if not isinstance(entry, dict):
        return None
    for key in ("outputTokens", "output_tokens"):
        if key in entry:
            return _int(entry[key])
    return None


def served_by(models_used: dict[str, Any], requested_id: str) -> tuple[bool | None, list[str], float | None]:
    """Did the requested model do the work of this run?

    Returns (served, other_models, share), where share is the requested
    model's fraction of all output tokens. served is True only if the
    requested id is present (exact match after removing a date stamp or a
    bracketed suffix) and, when token counts are available, it produced at
    least half of the output tokens. A helper model that writes a title does
    not change the verdict; a fallback model that writes the answer does.
    served is None when the CLI gave no per-model breakdown.
    """
    if not models_used:
        return None, [], None
    req = canonical_model(requested_id)
    mine = [k for k in models_used if canonical_model(str(k)) == req]
    others = [str(k) for k in models_used if canonical_model(str(k)) != req]
    if not mine:
        return False, others, 0.0
    tokens = {str(k): _output_tokens(v) for k, v in models_used.items()}
    if any(v is None for v in tokens.values()):
        return True, others, None
    total = sum(v or 0 for v in tokens.values())
    if total == 0:
        return True, others, None
    share = sum(tokens[str(k)] or 0 for k in mine) / total
    return share >= 0.5, others, round(share, 4)


def computed_cost(usage: dict[str, int], price: dict[str, float | None]) -> float | None:
    """Cost from token counts and configured prices (USD per million tokens)."""
    needed = ("input", "output", "cache_write", "cache_read")
    if any(price.get(k) is None for k in needed):
        return None
    total = (
        usage.get("input_tokens", 0) * float(price["input"])  # type: ignore[arg-type]
        + usage.get("output_tokens", 0) * float(price["output"])  # type: ignore[arg-type]
        + usage.get("cache_creation_input_tokens", 0) * float(price["cache_write"])  # type: ignore[arg-type]
        + usage.get("cache_read_input_tokens", 0) * float(price["cache_read"])  # type: ignore[arg-type]
    )
    return round(total / 1_000_000, 6)
