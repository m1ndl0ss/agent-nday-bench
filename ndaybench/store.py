"""Result files for one named run (pilot, full, ...).

results/<name>/plan.json      frozen plan and the digests it was built from
results/<name>/runs.jsonl     one line per finished unit (append only)
results/<name>/events.jsonl   infrastructure errors, stops, config changes
results/<name>/grades.jsonl   grader output, one line per graded finding
results/raw/<name>/<unit>.json  raw CLI output per unit
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import REPO_ROOT


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                # A crash can leave a half-written last line; ignore it so the
                # unit is simply run again.
                continue
    return rows


_APPEND_LOCK = threading.Lock()


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    """Append one record as one line. Safe to call from several threads of one process."""
    line = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
    with _APPEND_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)
            fh.flush()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


@dataclass(frozen=True)
class RunStore:
    name: str
    root: Path = REPO_ROOT / "results"

    @property
    def dir(self) -> Path:
        return self.root / self.name

    @property
    def raw_dir(self) -> Path:
        return self.root / "raw" / self.name

    @property
    def plan_path(self) -> Path:
        return self.dir / "plan.json"

    @property
    def runs_path(self) -> Path:
        return self.dir / "runs.jsonl"

    @property
    def events_path(self) -> Path:
        return self.dir / "events.jsonl"

    @property
    def grades_path(self) -> Path:
        return self.dir / "grades.jsonl"

    def runs(self) -> list[dict[str, Any]]:
        """Finished units, last record wins if a unit was ever re-run."""
        latest: dict[str, dict[str, Any]] = {}
        for row in read_jsonl(self.runs_path):
            latest[row["unit_id"]] = row
        return list(latest.values())

    def event(self, kind: str, **fields: Any) -> None:
        append_jsonl(self.events_path, {"time": now_iso(), "event": kind, **fields})

    def save_raw(self, unit_id: str, payload: dict[str, Any]) -> Path:
        path = self.raw_dir / f"{unit_id}.json"
        write_json(path, payload)
        return path
