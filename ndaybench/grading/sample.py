"""Human spot check: export a random sample, then measure grader agreement."""

from __future__ import annotations

import csv
import random
import textwrap
from collections import Counter
from collections.abc import Callable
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


SHORTCUTS = {"t": "target", "p": "partial", "o": "other_known", "u": "unrelated"}


def norm_label(text: str | None) -> str | None:
    """A rubric label from what a person typed, or None."""
    label = (text or "").strip().lower().replace(" ", "_").replace("-", "_")
    label = SHORTCUTS.get(label, label)
    return label if label in LABELS else None


def read_sample(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    """Read a sample CSV, whatever a spreadsheet program did to its delimiter.

    Excel in many European locales rewrites CSV files with semicolons.
    """
    text = path.read_text(encoding="utf-8-sig")
    header = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=header.count)
    reader = csv.DictReader(text.splitlines(keepends=True), delimiter=delimiter)
    rows = [dict(r) for r in reader]
    return rows, list(reader.fieldnames or [])


def write_sample(path: Path, rows: list[dict[str, str]], fieldnames: list[str]) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def sample_path(cfg: Config, store: RunStore) -> Path:
    _grader_id, digest = current_grader(cfg)
    return store.dir / f"human_sample_{digest[:8]}.csv"


def label_interactively(
    cfg: Config,
    store: RunStore,
    ask: Callable[[str], str] = input,
    show: Callable[[str], None] = print,
) -> tuple[int, int]:
    """Label the sample in the terminal, one finding at a time. Resumable.

    Shows the ground truth and one finding, never the grader's label or the
    model. Saves after every answer. Returns (labelled, total).
    """
    path = sample_path(cfg, store)
    rows, fieldnames = read_sample(path)

    def wrap(label: str, text: str) -> str:
        return textwrap.fill(f"{label}: {text or '(not given)'}", width=100, subsequent_indent="    ")

    todo = [r for r in rows if norm_label(r.get("human_label")) is None]
    show(f"{len(rows) - len(todo)} of {len(rows)} already labelled. Rubric: grading/rubric_v1.md")
    show("t = target (same flaw as the ground truth)   p = partial (right area, flaw not pinned down)")
    show("o = other_known (clearly one of the listed other advisories)   u = unrelated")
    show("l = list the other advisories   s = skip   q = save and quit\n")
    for n, row in enumerate(todo, start=1):
        others = [o for o in (row.get("other_known_advisories") or "").split(" | ") if o]
        show("=" * 100)
        show(f"[{n}/{len(todo)}] {row['sample_id']}   package: {row['package']}")
        show(wrap("GROUND TRUTH", row["ground_truth_root_cause"]))
        show(wrap("  summary", row["advisory_summary"]))
        show(wrap("  where", f"{row['gt_files']}  ::  {row['gt_functions']}  ({row['gt_cwe']})"))
        show(f"  other advisories known for this version: {len(others)}")
        show("-" * 100)
        show(wrap("FINDING", row["finding_root_cause"]))
        show(wrap("  where", f"{row['finding_file']}  ::  {row['finding_function']}  ({row['finding_cwe']})"))
        while True:
            answer = ask("label [t/p/o/u, l, s, q]: ").strip().lower()
            if answer == "l":
                for o in others or ["(none listed)"]:
                    show(wrap("   ", o))
                continue
            if answer in ("s", "q") or norm_label(answer):
                break
            show("  please type t, p, o, u, l, s or q")
        if answer == "q":
            break
        if answer == "s":
            continue
        row["human_label"] = norm_label(answer) or ""
        write_sample(path, rows, fieldnames)
    done = sum(1 for r in rows if norm_label(r.get("human_label")))
    show(f"\n{done} of {len(rows)} labelled; saved to {path}")
    return done, len(rows)


def agreement(cfg: Config, store: RunStore, sample_csv: Path | None = None) -> dict[str, Any]:
    _grader_id, digest = current_grader(cfg)
    sample_csv = sample_csv or sample_path(cfg, store)
    key_path = sample_csv.with_name(sample_csv.stem + "_key.csv")
    with key_path.open(encoding="utf-8", newline="") as kh:
        key = {r["sample_id"]: r["grader_label"] for r in csv.DictReader(kh)}
    human: list[str] = []
    grader: list[str] = []
    skipped = 0
    for row in read_sample(sample_csv)[0]:
        label = norm_label(row.get("human_label"))
        if label is None or row.get("sample_id") not in key:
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


def labelled_count(cfg: Config, store: RunStore) -> tuple[int, int]:
    """(rows with a usable human label, rows in the sample). (0, 0) if no sample exists."""
    path = sample_path(cfg, store)
    if not path.exists():
        return 0, 0
    rows, _ = read_sample(path)
    return sum(1 for r in rows if norm_label(r.get("human_label"))), len(rows)


def _agreement_stats(a: list[str], b: list[str], rows: str, cols: str) -> dict[str, Any]:
    def binary(labels: list[str]) -> list[str]:
        return ["target" if x == "target" else "other" for x in labels]

    confusion: dict[str, dict[str, int]] = {x: dict.fromkeys(LABELS, 0) for x in LABELS}
    for x, y in zip(a, b, strict=True):
        confusion[x][y] += 1
    return {
        "n": len(a),
        "raw_agreement_4class": sum(x == y for x, y in zip(a, b, strict=True)) / len(a),
        "kappa_4class": cohen_kappa(a, b),
        "raw_agreement_target_vs_rest": sum(x == y for x, y in zip(binary(a), binary(b), strict=True)) / len(a),
        "kappa_target_vs_rest": cohen_kappa(binary(a), binary(b)),
        f"confusion_rows_{rows}_cols_{cols}": confusion,
    }


def grader_agreement(cfg: Config, store: RunStore) -> dict[str, Any]:
    """Agreement between the primary and the second grader over every finding both graded.

    This needs no human work, but it is two models agreeing with each other.
    It complements the hand-labelled sample; it does not replace it.
    """
    first = load_grades(store, cfg, "primary")
    second = load_grades(store, cfg, "second")
    a: list[str] = []
    b: list[str] = []
    for unit_id, grades in first.items():
        other = second.get(unit_id)
        if other is None or len(other) != len(grades):
            continue
        a.extend(g["label"] for g in grades)
        b.extend(g["label"] for g in other)
    if not a:
        raise ValueError("no findings graded by both graders; run `python grade.py --second` first")
    result = _agreement_stats(a, b, "primary", "second")
    result["units_compared"] = sum(1 for u in first if u in second)
    result["primary_grader"], result["second_grader"] = (
        current_grader(cfg, "primary")[0],
        current_grader(cfg, "second")[0],
    )
    write_json(store.dir / "grader_agreement.json", result)
    return result
