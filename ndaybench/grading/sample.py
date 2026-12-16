"""Human spot check: export a random sample, then measure grader agreement."""

from __future__ import annotations

import csv
import random
from collections import Counter
from pathlib import Path
from typing import Any

from ..config import Config
from ..dataset import Target
from ..store import RunStore, write_json
from .llm import LABELS
from .pipeline import current_grader, load_grades, targets_by_id

SAMPLE_COLUMNS = [
    "sample_id",
    "package",
    "advisory_summary",
    "ground_truth_root_cause",
    "gt_files",
    "gt_functions",
    "gt_cwe",
    "other_known_advisories",
    "finding_file",
    "finding_function",
    "finding_cwe",
    "finding_root_cause",
    "human_label",
    "human_notes",
]
MIN_SAMPLE = 30


def export_sample(
    cfg: Config, store: RunStore, targets: dict[str, Target] | None = None, force: bool = False
) -> tuple[Path, int]:
    """Write the blind sample CSV and its key. Returns (csv path, n rows).

    The draw is seeded with the run name and the rubric version, so a regrade
    under a revised rubric gets a fresh sample. An existing sample file is
    never overwritten unless ``force`` is set, because it may hold hand labels.
    """
    _grader_id, digest = current_grader(cfg)
    sample_path = store.dir / f"human_sample_{digest[:8]}.csv"
    key_path = store.dir / f"human_sample_{digest[:8]}_key.csv"
    if sample_path.exists() and not force:
        raise FileExistsError(
            f"{sample_path} already exists and may contain your labels. "
            "Move it away or pass --force to draw the same sample again."
        )
    grades = load_grades(store, cfg)
    targets = targets or targets_by_id()
    items: list[tuple[str, int]] = []
    runs = {r["unit_id"]: r for r in store.runs()}
    for unit_id in sorted(grades):
        items.extend((unit_id, i) for i in range(len(grades[unit_id])))
    rng = random.Random(f"{cfg.seed}:human-sample:{store.name}:{digest}")
    rng.shuffle(items)
    frac = float(cfg.analysis.get("human_sample_fraction", 0.2))
    n = min(len(items), max(MIN_SAMPLE, round(frac * len(items))))
    chosen = items[:n]
    with (
        sample_path.open("w", encoding="utf-8-sig", newline="") as fh,
        key_path.open("w", encoding="utf-8", newline="") as kh,
    ):
        w = csv.DictWriter(fh, fieldnames=SAMPLE_COLUMNS)
        k = csv.writer(kh)
        w.writeheader()
        k.writerow(["sample_id", "unit_id", "finding_index", "grader_label"])
        for i, (unit_id, idx) in enumerate(chosen, start=1):
            run = runs[unit_id]
            row = targets[run["target_id"]].row
            f = run["findings"][idx]
            sid = f"S{i:04d}"
            w.writerow(
                {
                    "sample_id": sid,
                    "package": row["package"],
                    "advisory_summary": row["advisory_summary"],
                    "ground_truth_root_cause": row["ground_truth_root_cause"],
                    "gt_files": "; ".join(row["files_changed"]),
                    "gt_functions": "; ".join(row["functions_changed"]),
                    "gt_cwe": ", ".join(row["cwe"]),
                    "other_known_advisories": " | ".join(
                        f"{o['id']}: {o['summary']}" for o in row.get("other_known_vulns", [])
                    ),
                    "finding_file": f.get("file", ""),
                    "finding_function": f.get("function", ""),
                    "finding_cwe": f.get("cwe", ""),
                    "finding_root_cause": f.get("root_cause", ""),
                    "human_label": "",
                    "human_notes": "",
                }
            )
            k.writerow([sid, unit_id, idx, grades[unit_id][idx]["label"]])
    return sample_path, n


def cohen_kappa(a: list[str], b: list[str]) -> float | None:
    """Cohen's kappa for two label lists. None if undefined (no variation)."""
    if len(a) != len(b) or not a:
        return None
    n = len(a)
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[lab] * cb[lab] for lab in set(ca) | set(cb)) / (n * n)
    if pe >= 1.0:
        return None
    return (po - pe) / (1 - pe)


def agreement(cfg: Config, store: RunStore, sample_csv: Path | None = None) -> dict[str, Any]:
    _grader_id, digest = current_grader(cfg)
    sample_csv = sample_csv or store.dir / f"human_sample_{digest[:8]}.csv"
    key_path = sample_csv.with_name(sample_csv.stem + "_key.csv")
    with key_path.open(encoding="utf-8", newline="") as kh:
        key = {r["sample_id"]: r["grader_label"] for r in csv.DictReader(kh)}
    human: list[str] = []
    grader: list[str] = []
    skipped = 0
    with sample_csv.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            label = (row.get("human_label") or "").strip().lower().replace(" ", "_")
            if label not in LABELS or row["sample_id"] not in key:
                skipped += 1
                continue
            human.append(label)
            grader.append(key[row["sample_id"]])
    if not human:
        raise ValueError("no usable human labels; fill the human_label column with one of " + ", ".join(LABELS))

    def binary(labels: list[str]) -> list[str]:
        return ["target" if x == "target" else "other" for x in labels]

    confusion: dict[str, dict[str, int]] = {h: dict.fromkeys(LABELS, 0) for h in LABELS}
    for h, g in zip(human, grader, strict=True):
        confusion[h][g] += 1
    result = {
        "n_labelled": len(human),
        "n_skipped": skipped,
        "raw_agreement_4class": sum(h == g for h, g in zip(human, grader, strict=True)) / len(human),
        "kappa_4class": cohen_kappa(human, grader),
        "raw_agreement_target_vs_rest": sum(h == g for h, g in zip(binary(human), binary(grader), strict=True))
        / len(human),
        "kappa_target_vs_rest": cohen_kappa(binary(human), binary(grader)),
        "confusion_rows_human_cols_grader": confusion,
    }
    result["grader_digest"] = digest
    result["sample_file"] = sample_csv.name
    write_json(store.dir / f"agreement_{digest[:8]}.json", result)
    return result
