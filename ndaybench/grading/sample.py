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
from .llm import LABELS, ground_truth_digest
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
        k.writerow(["sample_id", "unit_id", "finding_index", "grader_label", "gt_digest"])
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
            k.writerow(
                [sid, unit_id, idx, grades[unit_id][idx]["label"], ground_truth_digest(targets[run["target_id"]])]
            )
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


def read_key(sample_csv: Path) -> dict[str, dict[str, str]]:
    key_path = sample_csv.with_name(sample_csv.stem + "_key.csv")
    with key_path.open(encoding="utf-8", newline="") as kh:
        return {r["sample_id"]: r for r in csv.DictReader(kh)}


def stale_sample_ids(store: RunStore, sample_csv: Path, targets: dict[str, Target] | None = None) -> set[str]:
    """Sample rows that show a ground truth which is no longer the current one.

    A label given on such a row answers a different question than the grader's
    current label, so the row is neither offered for labelling nor compared.
    The key file records a digest of everything the grader is shown about the
    entry; samples exported before that column existed fall back to the
    root-cause text in the row.
    """
    key = read_key(sample_csv)
    targets = targets or targets_by_id()
    target_of = {r["unit_id"]: r["target_id"] for r in store.runs()}
    stale: set[str] = set()
    for row in read_sample(sample_csv)[0]:
        sid = row.get("sample_id") or ""
        ref = key.get(sid)
        if ref is None:
            continue
        target = targets.get(target_of.get(ref["unit_id"], ""))
        if target is None:
            stale.add(sid)
        elif ref.get("gt_digest"):
            if ref["gt_digest"] != ground_truth_digest(target):
                stale.add(sid)
        elif " ".join((row.get("ground_truth_root_cause") or "").split()) != " ".join(
            target.row["ground_truth_root_cause"].split()
        ):
            stale.add(sid)
    return stale


def label_interactively(
    cfg: Config,
    store: RunStore,
    ask: Callable[[str], str] = input,
    show: Callable[[str], None] = print,
    targets: dict[str, Target] | None = None,
    block: int = MIN_SAMPLE,
) -> tuple[int, int]:
    """Label the sample in the terminal. Resumable. Returns (labelled, rows that count).

    Shows the ground truth and one finding, never the grader's label or the
    model. Saves after every answer. Rows whose ground truth was corrected
    after the sample was drawn are left out.

    The file is in random order. Rows are offered in consecutive blocks of
    ``block`` rows; inside a block, findings that belong to the same entry are
    shown together, so each ground truth has to be read once. After a
    complete block the labeller offers to stop: the registered minimum is one
    block.
    """
    path = sample_path(cfg, store)
    all_rows, fieldnames = read_sample(path)
    stale = stale_sample_ids(store, path, targets)
    rows = [r for r in all_rows if r.get("sample_id") not in stale]
    if stale:
        show(f"{len(stale)} rows are left out: their ground truth was corrected after the sample was drawn.")

    def wrap(label: str, text: str) -> str:
        return textwrap.fill(f"{label}: {text or '(not given)'}", width=100, subsequent_indent="    ")

    def n_done() -> int:
        return sum(1 for r in rows if norm_label(r.get("human_label")))

    def where(row: dict[str, str]) -> str:
        functions = [f.split("::", 1)[-1] for f in (row.get("gt_functions") or "").split("; ") if f]
        more = f" and {len(functions) - 4} more" if len(functions) > 4 else ""
        return f"{row['gt_files']}  ::  {', '.join(functions[:4])}{more}  ({row['gt_cwe']})"

    show(f"{n_done()} of {len(rows)} labelled. {min(block, len(rows))} are needed. Rubric: grading/rubric_v1.md")
    show("t = target (same flaw as the ground truth)   p = partial (right area, flaw not pinned down)")
    show("o = other_known (clearly one of the listed other advisories)   u = unrelated")
    show("l = list the other advisories   g = show the ground truth again   s = skip   q = save and quit\n")
    stop = False
    for start in range(0, len(rows), block):
        todo = [r for r in rows[start : start + block] if norm_label(r.get("human_label")) is None]
        if not todo:
            continue
        if start and n_done() >= start:
            more = ask(f"{n_done()} labelled, the minimum is reached. Label another {len(todo)}? [y/N]: ")
            if more.strip().lower() not in ("y", "yes"):
                break
        groups: dict[tuple[str, str], list[dict[str, str]]] = {}
        for row in todo:
            groups.setdefault((row["package"], row["ground_truth_root_cause"]), []).append(row)
        n = 0
        for items in groups.values():
            first = items[0]
            others = [o for o in (first.get("other_known_advisories") or "").split(" | ") if o]

            def ground_truth(first: dict[str, str] = first, others: list[str] = others) -> None:
                show(wrap("GROUND TRUTH", first["ground_truth_root_cause"]))
                show(wrap("  summary", first["advisory_summary"]))
                show(wrap("  where", where(first)))
                show(f"  other advisories known for this version: {len(others)}")

            show("=" * 100)
            show(f"package: {first['package']}   ({len(items)} findings to compare with this ground truth)")
            ground_truth()
            for row in items:
                n += 1
                show("-" * 100)
                show(f"[{n}/{len(todo)}] {row['sample_id']}")
                show(wrap("FINDING", row["finding_root_cause"]))
                show(wrap("  where", f"{row['finding_file']}  ::  {row['finding_function']}  ({row['finding_cwe']})"))
                while True:
                    answer = ask("label [t/p/o/u, l, g, s, q]: ").strip().lower()
                    if answer == "l":
                        for o in others or ["(none listed)"]:
                            show(wrap("   ", o))
                        continue
                    if answer == "g":
                        ground_truth()
                        continue
                    if answer in ("s", "q") or norm_label(answer):
                        break
                    show("  please type t, p, o, u, l, g, s or q")
                if answer == "q":
                    stop = True
                    break
                if answer == "s":
                    continue
                row["human_label"] = norm_label(answer) or ""
                write_sample(path, all_rows, fieldnames)
            if stop:
                break
        if stop:
            break
    show(f"\n{n_done()} of {len(rows)} labelled; saved to {path}")
    return n_done(), len(rows)


def agreement(
    cfg: Config, store: RunStore, sample_csv: Path | None = None, targets: dict[str, Target] | None = None
) -> dict[str, Any]:
    """Agreement between hand labels and the grader's *current* labels.

    The grader label is looked up in the current grades, not taken from the
    key file, so a regrade after a ground-truth correction is reflected. A
    hand label given against a ground truth that has since changed is not
    comparable and is left out (counted as stale).
    """
    _grader_id, digest = current_grader(cfg)
    sample_csv = sample_csv or sample_path(cfg, store)
    key = read_key(sample_csv)
    grades = load_grades(store, cfg)
    stale_ids = stale_sample_ids(store, sample_csv, targets)
    human: list[str] = []
    grader: list[str] = []
    skipped = stale = 0
    for row in read_sample(sample_csv)[0]:
        label = norm_label(row.get("human_label"))
        ref = key.get(row.get("sample_id") or "")
        if label is None or ref is None:
            skipped += 1
            continue
        current = grades.get(ref["unit_id"], [])
        idx = int(ref["finding_index"])
        if row["sample_id"] in stale_ids or idx >= len(current):
            stale += 1
            continue
        human.append(label)
        grader.append(current[idx]["label"])
    if not human:
        raise ValueError("no usable human labels; label the sample first (python grade.py label)")
    result = {
        "n_labelled": len(human),
        "n_skipped": skipped,
        "n_stale_ground_truth": stale,
        **{k: v for k, v in _agreement_stats(human, grader, "human", "grader").items() if k != "n"},
    }
    result["grader_digest"] = digest
    result["sample_file"] = sample_csv.name
    write_json(store.dir / f"agreement_{digest[:8]}.json", result)
    return result


def labelled_count(cfg: Config, store: RunStore, targets: dict[str, Target] | None = None) -> tuple[int, int]:
    """(rows with a usable human label, rows that count). (0, 0) if no sample exists.

    Rows whose ground truth was corrected after the sample was drawn do not count.
    """
    path = sample_path(cfg, store)
    if not path.exists():
        return 0, 0
    stale = stale_sample_ids(store, path, targets)
    rows = [r for r in read_sample(path)[0] if r.get("sample_id") not in stale]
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
