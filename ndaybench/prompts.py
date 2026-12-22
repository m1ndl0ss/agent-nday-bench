"""Render the versioned prompt files in prompts/<version>/."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache

from .config import REPO_ROOT
from .dataset import Target

PROMPT_DIR = REPO_ROOT / "prompts"
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


class PromptError(ValueError):
    pass


@dataclass(frozen=True)
class RenderedPrompt:
    system: str
    user: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256((self.system + "\0" + self.user).encode()).hexdigest()[:16]


def _read(version: str, name: str) -> str:
    path = PROMPT_DIR / version / name
    if not path.exists():
        raise PromptError(f"missing prompt file: {path}")
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").strip()


def fill(template: str, values: dict[str, str]) -> str:
    def sub(m: re.Match[str]) -> str:
        key = m.group(1)
        if key not in values:
            raise PromptError(f"unfilled placeholder: {key}")
        return values[key]

    return _PLACEHOLDER.sub(sub, template)


@lru_cache(maxsize=1)
def cwe_names() -> dict[str, str]:
    path = REPO_ROOT / "data" / "cwe_names.json"
    return json.loads(path.read_text(encoding="utf-8"))


def hint_text(version: str, condition: str, target: Target) -> str:
    if condition == "no_hint":
        return ""
    if target.kind != "entry":
        raise PromptError(f"{condition} needs ground truth; {target.id} is a {target.kind}")
    if condition == "cwe_hint":
        cwe = target.row["primary_cwe"]
        name = cwe_names().get(cwe)
        if not name:
            raise PromptError(f"no name for {cwe} in data/cwe_names.json")
        return fill(_read(version, "hint_cwe.md"), {"cwe_id": cwe, "cwe_name": name})
    if condition == "file_hint":
        files = ", ".join(f"`{f}`" for f in target.files)
        return fill(_read(version, "hint_file.md"), {"files": files})
    raise PromptError(f"unknown condition: {condition}")


def render(version: str, condition: str, target: Target, turn_budget: int, max_findings: int) -> RenderedPrompt:
    hint = hint_text(version, condition, target)
    system = fill(_read(version, "system.md"), {"turn_budget": str(turn_budget)})
    user = fill(
        _read(version, "task.md"),
        {"hint": f"\n\n{hint}" if hint else "", "max_findings": str(max_findings)},
    )
    return RenderedPrompt(system=system + "\n", user=user + "\n")


def version_digest(version: str) -> str:
    """Hash of every file in a prompt version directory."""
    h = hashlib.sha256()
    for path in sorted((PROMPT_DIR / version).glob("*.md")):
        if path.name == "README.md":
            continue
        h.update(path.name.encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:16]
