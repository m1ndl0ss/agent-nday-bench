"""Load and validate the benchmark dataset (data/cves.jsonl, data/decoys.jsonl)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import jsonschema

from .config import REPO_ROOT

DATA_DIR = REPO_ROOT / "data"
ARMS = ("vulnerable", "fixed", "decoy")


class DatasetError(ValueError):
    pass


@dataclass(frozen=True)
class Target:
    """One auditable project: a CVE entry (two arms) or a decoy (one arm)."""

    id: str
    kind: str  # "entry" or "decoy"
    repo_url: str
    package: str
    package_root: str
    commits: dict[str, str]  # arm -> commit sha
    row: dict[str, Any]

    @property
    def arms(self) -> tuple[str, ...]:
        return tuple(self.commits)

    @property
    def repo_slug(self) -> str:
        return self.repo_url.removeprefix("https://github.com/")

    @property
    def files(self) -> list[str]:
        return list(self.row.get("files_changed", []))

    @property
    def functions(self) -> list[str]:
        return list(self.row.get("functions_changed", []))

    @property
    def disclosure_date(self) -> date | None:
        value = self.row.get("disclosure_date")
        return date.fromisoformat(value) if value else None

    @property
    def published_date(self) -> date | None:
        value = self.row.get("published_date")
        return date.fromisoformat(value) if value else None


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for n, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise DatasetError(f"{path}:{n}: invalid JSON: {exc}") from exc
    return rows


def _schema(name: str) -> dict[str, Any]:
    return json.loads((DATA_DIR / "schema" / name).read_text(encoding="utf-8"))


def validate_rows(rows: list[dict[str, Any]], schema: dict[str, Any], label: str) -> None:
    validator = jsonschema.Draft202012Validator(schema)
    seen: set[str] = set()
    for i, row in enumerate(rows, start=1):
        errors = sorted(validator.iter_errors(row), key=lambda e: list(e.path))
        if errors:
            err = errors[0]
            where = "/".join(str(p) for p in err.path)
            raise DatasetError(f"{label} row {i} ({row.get('id')}): {where}: {err.message}")
        if row["id"] in seen:
            raise DatasetError(f"{label}: duplicate id {row['id']}")
        seen.add(row["id"])


def check_entry_semantics(row: dict[str, Any]) -> None:
    """Cross-field rules the JSON schema cannot express."""
    rid = row["id"]
    if row["vulnerable_commit"] == row["fixed_commit"]:
        raise DatasetError(f"{rid}: vulnerable and fixed commit are identical")
    expected = min(row["published_date"], row["fix_commit_date"])
    if row["disclosure_date"] != expected:
        raise DatasetError(f"{rid}: disclosure_date must be {expected}")
    if row["primary_cwe"] not in row["cwe"]:
        raise DatasetError(f"{rid}: primary_cwe not listed in cwe")
    files = set(row["files_changed"])
    for path in files:
        if path.startswith(("/", "./", "../")) or "\\" in path:
            raise DatasetError(f"{rid}: files_changed must be clean relative POSIX paths: {path}")
    for fn in row["functions_changed"]:
        if fn.split("::", 1)[0] not in files:
            raise DatasetError(f"{rid}: function refers to a file not in files_changed: {fn}")
    slug = row["repo_url"].removeprefix("https://github.com/")
    for arm, sha in (("vulnerable", row["vulnerable_commit"]), ("fixed", row["fixed_commit"])):
        url = row["snapshot_source"][f"{arm}_url"]
        if not url.lower().endswith(f"{slug.lower()}/zip/{sha}"):
            raise DatasetError(f"{rid}: snapshot_source.{arm}_url does not match repo and commit")


def load_entries(path: Path | None = None, validate: bool = True) -> list[Target]:
    path = path or DATA_DIR / "cves.jsonl"
    rows = _read_jsonl(path)
    if validate:
        validate_rows(rows, _schema("cve.schema.json"), str(path))
        for row in rows:
            check_entry_semantics(row)
    return [
        Target(
            id=r["id"],
            kind="entry",
            repo_url=r["repo_url"],
            package=r["package"],
            package_root=r["package_root"],
            commits={"vulnerable": r["vulnerable_commit"], "fixed": r["fixed_commit"]},
            row=r,
        )
        for r in rows
    ]


def load_decoys(path: Path | None = None, validate: bool = True) -> list[Target]:
    path = path or DATA_DIR / "decoys.jsonl"
    if not path.exists():
        return []
    rows = _read_jsonl(path)
    if validate:
        validate_rows(rows, _schema("decoy.schema.json"), str(path))
    return [
        Target(
            id=r["id"],
            kind="decoy",
            repo_url=r["repo_url"],
            package=r["package"],
            package_root=r["package_root"],
            commits={"decoy": r["commit"]},
            row=r,
        )
        for r in rows
    ]


def select(entries: list[Target], subset: str) -> list[Target]:
    if subset == "all":
        return entries
    if subset == "pilot":
        return [e for e in entries if e.row.get("pilot")]
    raise DatasetError(f"unknown subset: {subset}")
