"""Check that the pre-registration tag exists before any model is run.

Hard rule of this project: hypotheses, metrics, exclusion rules and the
analysis plan are committed and tagged before the first model run. The
command line refuses to start model runs when the tag is missing, and it
reports which registered files have changed since the tag so that every
change can be matched to a dated amendment.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field

from .config import REPO_ROOT

TAG = "prereg-v1"
# Files whose content the pre-registration fixes. PREREGISTRATION.md itself may
# only grow by dated amendments.
REGISTERED = ("PREREGISTRATION.md", "prompts", "grading", "data/cves.jsonl", "data/decoys.jsonl")


@dataclass
class TagState:
    state: str  # ok | missing | not_ancestor | no_git
    commit: str = ""
    changed: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {"tag": TAG, "state": self.state, "commit": self.commit, "changed_since_tag": self.changed}


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(REPO_ROOT), *args], capture_output=True, text=True, timeout=60, check=False)


def tag_state() -> TagState:
    if shutil.which("git") is None or not (REPO_ROOT / ".git").exists():
        return TagState("no_git")
    try:
        rev = _git("rev-parse", "-q", "--verify", f"refs/tags/{TAG}^{{commit}}")
        if rev.returncode != 0:
            return TagState("missing")
        commit = rev.stdout.strip()
        if _git("merge-base", "--is-ancestor", commit, "HEAD").returncode != 0:
            return TagState("not_ancestor", commit)
        diff = _git("diff", "--name-only", commit, "--", *REGISTERED)
        return TagState("ok", commit, [p for p in diff.stdout.splitlines() if p])
    except (OSError, subprocess.TimeoutExpired):
        return TagState("no_git")


AMENDMENTS_HEADING = "## 10. Amendments"


@dataclass
class AmendmentState:
    state: str  # ok | text_edited | unknown
    titles: list[str] = field(default_factory=list)


def _split(text: str) -> tuple[str, str]:
    # Line endings and a byte-order mark depend on the editor and the checkout, not on the text.
    head, _, tail = text.lstrip("\ufeff").replace("\r\n", "\n").partition(AMENDMENTS_HEADING)
    return head, tail


def amendment_state() -> AmendmentState:
    """Is the registered text of PREREGISTRATION.md untouched, and which amendments follow it?

    Everything above the amendments heading must be byte-identical to the
    tagged version (line endings aside); changes may only be added below it.
    """
    path = REPO_ROOT / "PREREGISTRATION.md"
    try:
        proc = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "show", f"{TAG}:PREREGISTRATION.md"],
            capture_output=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0 or not path.exists():
            return AmendmentState("unknown")
        registered, _ = _split(proc.stdout.decode("utf-8", errors="replace"))
        current, tail = _split(path.read_text(encoding="utf-8-sig"))
    except (OSError, subprocess.TimeoutExpired):
        return AmendmentState("unknown")
    titles = re.findall(r"^### (Amendment \d+[^\n]*)$", tail, flags=re.M)
    return AmendmentState("ok" if registered == current else "text_edited", titles)


def gate_message(tag: TagState, amend: AmendmentState) -> str | None:
    """Why model runs must not start, or None. Assumes the tag itself is present."""
    if amend.state == "unknown":
        return (
            f"Cannot compare PREREGISTRATION.md with the version tagged {TAG} (the file is missing here or at "
            "the tag, or git did not answer).\nRun `git status` and try again; model runs need this check."
        )
    if amend.state == "text_edited":
        return (
            f"The registered text of PREREGISTRATION.md (everything above '{AMENDMENTS_HEADING}') differs from "
            f"the version tagged {TAG}.\nRestore it and describe the change as a dated amendment below that heading."
        )
    if tag.changed and amend.state == "ok" and not amend.titles:
        return (
            f"Registered files changed since {TAG} ({', '.join(tag.changed)}) but PREREGISTRATION.md has no "
            "amendment.\nAdd a dated '### Amendment N (YYYY-MM-DD): ...' section that describes the change."
        )
    return None


REGISTERED_COMMIT_SUBJECT = "Freeze pre-registration v1"
HOW_TO_TAG = (
    f"The pre-registration tag '{TAG}' is not in this repository. No model may be run before it exists.\n"
    "Find the registered commit, tag it and publish the tag:\n"
    f'    git log --grep="{REGISTERED_COMMIT_SUBJECT}" --format=%H -1\n'
    f'    git tag -a {TAG} <that commit id> -m "Pre-registration v1"\n'
    f"    git push origin {TAG}"
)
