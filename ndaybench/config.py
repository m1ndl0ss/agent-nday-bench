"""Load and validate config.yaml."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CONDITIONS = ("no_hint", "cwe_hint", "file_hint")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ModelSpec:
    key: str
    label: str
    id: str
    training_cutoff: date | None
    price: dict[str, float | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Profile:
    name: str
    subset: str
    max_total_cost_usd: float | None
    repetitions: int


@dataclass(frozen=True)
class Config:
    raw: dict[str, Any]
    path: Path
    seed: int
    models: tuple[ModelSpec, ...]

    @property
    def run(self) -> dict[str, Any]:
        return self.raw["run"]

    @property
    def cli(self) -> dict[str, Any]:
        return self.raw["claude_cli"]

    @property
    def grader(self) -> dict[str, Any]:
        return self.raw["grader"]

    @property
    def analysis(self) -> dict[str, Any]:
        return self.raw["analysis"]

    @property
    def snapshots(self) -> dict[str, Any]:
        return self.raw["snapshots"]

    @property
    def prompt_version(self) -> str:
        return str(self.raw["prompts"]["version"])

    @property
    def grader_prompt_version(self) -> str:
        return str(self.raw["prompts"]["grader_version"])

    def model(self, key: str) -> ModelSpec:
        for m in self.models:
            if m.key == key:
                return m
        raise ConfigError(f"unknown model key: {key}")

    def profile(self, name: str) -> Profile:
        try:
            p = self.raw["profiles"][name]
        except KeyError as exc:
            raise ConfigError(f"unknown profile: {name}") from exc
        return Profile(
            name=name,
            subset=p["subset"],
            max_total_cost_usd=p.get("max_total_cost_usd"),
            repetitions=int(p.get("repetitions", self.run.get("repetitions", 1))),
        )

    def digest(self) -> str:
        """Stable hash of the whole configuration, recorded with every run."""
        blob = json.dumps(self.raw, sort_keys=True, default=str).encode()
        return hashlib.sha256(blob).hexdigest()[:16]

    def missing_for_runs(self) -> list[str]:
        """Values that must be filled in and committed before the first model run.

        Cutoffs and the grader are included on purpose: the pre-registration
        freezes them before any result exists.
        """
        problems = [f"models[{m.key}].id is empty" for m in self.models if not m.id.strip()]
        problems += self.missing_for_analysis()
        if not str(self.grader.get("id") or "").strip():
            problems.append("grader.id is empty")
        return problems

    def missing_for_analysis(self) -> list[str]:
        return [f"models[{m.key}].training_cutoff is not set" for m in self.models if m.training_cutoff is None]

    def frozen_parameters(self) -> dict[str, Any]:
        """Parameters the pre-registration fixes before the first run."""
        return {
            "training_cutoffs": {
                m.key: m.training_cutoff.isoformat() if m.training_cutoff else None for m in self.models
            },
            "grader_id": str(self.grader.get("id") or ""),
            "grader_prompt_version": self.grader_prompt_version,
            "roles": dict(self.analysis.get("roles", {})),
            "h2_margin_findings": self.analysis.get("h2_margin_findings"),
        }


def _parse_date(value: Any, where: str) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ConfigError(f"{where}: expected YYYY-MM-DD, got {value!r}") from exc


def load_config(path: Path | None = None) -> Config:
    path = path or REPO_ROOT / "config.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    for section in ("models", "grader", "prompts", "run", "profiles", "snapshots", "claude_cli"):
        if section not in raw:
            raise ConfigError(f"{path}: missing section '{section}'")
    models: list[ModelSpec] = []
    seen: set[str] = set()
    for i, m in enumerate(raw["models"]):
        key = str(m.get("key", "")).strip()
        if not key or key in seen:
            raise ConfigError(f"models[{i}]: key missing or duplicated")
        seen.add(key)
        models.append(
            ModelSpec(
                key=key,
                label=str(m.get("label", key)),
                id=str(m.get("id") or ""),
                training_cutoff=_parse_date(m.get("training_cutoff"), f"models[{key}]"),
                price=dict(m.get("price") or {}),
            )
        )
    if not models:
        raise ConfigError("no models configured")
    for cond in [*raw["run"]["conditions"], *raw["run"].get("decoy_conditions", [])]:
        if cond not in CONDITIONS:
            raise ConfigError(f"unknown condition: {cond}")
    if int(raw["run"]["turn_budget"]) > int(raw["run"]["max_turns"]):
        raise ConfigError("run.turn_budget must not exceed run.max_turns")
    return Config(raw=raw, path=path, seed=int(raw["seed"]), models=tuple(models))
