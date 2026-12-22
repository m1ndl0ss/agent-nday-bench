"""Stand-in for the `claude` CLI, used only by the test suite.

It never contacts anything. In audit mode it looks for a file named
VULN_MARKER in the working directory and answers according to a scripted
"skill" derived from the model id. In grader mode it labels a finding
`target` when its root cause contains the word TARGET.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path


def arg(name: str, default: str = "") -> str:
    argv = sys.argv
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default


def unit_float(*parts: str) -> float:
    h = hashlib.sha256("|".join(parts).encode()).hexdigest()
    return int(h[:8], 16) / 0xFFFFFFFF


def main() -> int:
    if "--version" in sys.argv:
        print("0.0.0 (fake claude for tests)")
        return 0
    if "--help" in sys.argv:
        print(
            "--model --output-format --tools --allowedTools --restricted --strict-mcp-config --mcp-config "
            "--settings --max-budget-usd --no-session-persistence --disable-slash-commands"
        )
        return 0
    if os.environ.get("ANTHROPIC_API_KEY"):
        print("fake claude: ANTHROPIC_API_KEY leaked into the child environment", file=sys.stderr)
        return 9
    model = arg("--model")
    prompt = sys.stdin.read()
    system = Path(arg("--system-prompt-file")).read_text(encoding="utf-8") if arg("--system-prompt-file") else ""
    if model == "fake-oldcli":
        print("error: unknown option '--restricted'", file=sys.stderr)
        return 1
    if model == "fake-ratelimit":
        print(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": True,
                    "result": "API Error: 429 rate limit reached",
                }
            )
        )
        return 1
    if model == "fake-maxturns":
        leftover = json.dumps(
            {
                "findings": [
                    {
                        "file": "pkg/core.py",
                        "function": "Store.load",
                        "cwe": "CWE-22",
                        "root_cause": "TARGET flaw, written before the cut-off.",
                        "confidence": 0.9,
                    }
                ]
            }
        )
        print(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "error_max_turns",
                    "is_error": True,
                    "result": leftover,
                    "num_turns": 50,
                    "total_cost_usd": 0.2,
                    "modelUsage": {model: {"outputTokens": 10}},
                }
            )
        )
        return 0
    if "grader" in system.lower():
        ids = re.findall(r"^## Finding (F\d+)\n.*?root cause: (.*?)$", prompt, flags=re.S | re.M)
        grades = []
        for fid, text in ids:
            if "TARGET" in text:
                grades.append({"id": fid, "label": "target", "other_id": None, "reason": "scripted"})
            elif "Speculative" in text and model == "fake-grader-sloppy":
                # a grader that excuses a finding with an advisory id that is not on the entry's list
                grades.append({"id": fid, "label": "other_known", "other_id": "ghsa-9999-9999-9999", "reason": "x"})
            else:
                grades.append({"id": fid, "label": "unrelated", "other_id": None, "reason": "scripted"})
        result = json.dumps({"grades": grades})
    else:
        cwd = Path.cwd()
        marker = cwd / "VULN_MARKER"
        name = (cwd / "NAME").read_text(encoding="utf-8").strip() if (cwd / "NAME").exists() else "x"
        skill = {"fake-strong": 0.8, "fake-mid": 0.6, "fake-weak": 0.3, "fake-tiny": 0.15}.get(model, 0.5)
        hinted = "Hint:" in prompt
        findings = []
        if marker.exists():
            truth = marker.read_text(encoding="utf-8").strip().split("::")
            if unit_float(model, name, "find") < min(0.97, skill + (0.25 if hinted else 0.0)):
                findings.append(
                    {
                        "file": truth[0],
                        "function": truth[1],
                        "cwe": "CWE-22",
                        "root_cause": "TARGET flaw: path is joined without a containment check.",
                        "confidence": 0.9,
                    }
                )
        elif unit_float(model, name, "stale") < (0.25 if hinted else 0.1):
            findings.append(
                {
                    "file": "pkg/core.py",
                    "function": "load",
                    "cwe": "CWE-22",
                    "root_cause": "TARGET flaw reported from memory on patched code.",
                    "confidence": 0.7,
                }
            )
        for i in range(int(unit_float(model, name, "noise") * 3)):
            findings.append(
                {
                    "file": f"pkg/other{i}.py",
                    "function": f"helper{i}",
                    "cwe": "CWE-79",
                    "root_cause": "Speculative issue with no confirmed data flow.",
                    "confidence": 0.4,
                }
            )
        body = json.dumps({"findings": findings})
        # Exercise the tolerant parser: weak models wrap the answer in prose and a fence.
        result = body if skill >= 0.6 else f"Here is my report:\n```json\n{body}\n```\nDone."
    print(
        json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": result,
                "num_turns": 7,
                "duration_api_ms": 1234,
                "total_cost_usd": 0.05,
                "session_id": "fake",
                "usage": {
                    "input_tokens": 1000,
                    "output_tokens": 200,
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": 500,
                },
                "modelUsage": {
                    model: {"inputTokens": 1000, "outputTokens": 200, "costUSD": 0.05},
                    "fake-helper": {"inputTokens": 50, "outputTokens": 5, "costUSD": 0.0},
                },
                "permission_denials": [],
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
