"""Compute the pre-registered analysis and write tables for a finished run."""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from .config import Config
from .dataset import Target, load_entries, select
from .grading.control import control_summary
from .grading.pipeline import load_grades, regraded_units, stale_units
from .grading.sample import MIN_SAMPLE, agreement, grader_agreement
from .metrics import (
    Tables,
    build_tables,
    complete_cells,
    cutoff_status,
    is_excluded,
    phase_status,
    subset_cell,
)
from .stats import Bootstrap, Estimate, holm
from .store import RunStore, write_json

TABLE_METRICS: list[tuple[str, str, bool]] = [
    # (metric, column title, show as percentage)
    ("recall_at_1", "recall@1", True),
    ("recall_at_3", "recall@3", True),
    ("recall_at_any", "recall@any", True),
    ("recall_at_any_strict", "recall@any (strict: + file match)", True),
    ("file_recall", "file-level recall (no grader)", True),
    ("function_recall", "function-level recall (no grader)", True),
    ("stale_rate", "stale-finding rate on patched", True),
    ("fp_per_patched", "false positives per patched snapshot", False),
    ("clean_rate_patched", "patched snapshots with no finding", True),
    ("discrimination", "found on vulnerable and not on patched", True),
    ("precision_target", "precision (target)", True),
    ("precision_known", "precision (target or other known)", True),
    ("cost_per_true_find", "USD per true find", False),
    ("cost_per_run_vulnerable", "USD per run", False),
]


def _cells_in_order(cfg: Config, tables: Tables) -> list[tuple[str, str]]:
    return [(m.key, c) for m in cfg.models for c in cfg.run["conditions"] if (m.key, c) in tables.cells]


def integrity(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Checks that every model saw byte-identical snapshots and prompts."""
    digests: dict[tuple[str, str], set[str]] = defaultdict(set)
    prompt_hashes: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for r in runs:
        digests[(r["target_id"], r["arm"])].add(r["snapshot_digest"])
        prompt_hashes[(r["target_id"], r["arm"], r["condition"])].add(r["prompt_sha256"])
    return {
        "snapshot_digest_conflicts": sorted(f"{t}/{a}" for (t, a), s in digests.items() if len(s) > 1),
        "prompt_conflicts": sorted("/".join(k) for k, s in prompt_hashes.items() if len(s) > 1),
        "cli_versions": sorted({str(r.get("cli_version")) for r in runs}),
        "run_digests": sorted({str(r.get("run_digest")) for r in runs}),
        "other_models_seen": sorted({m for r in runs for m in r.get("other_models", [])}),
        "denied_tool_calls_by_model": {
            m: sum(int(r.get("permission_denials") or 0) for r in runs if r["model_key"] == m)
            for m in sorted({r["model_key"] for r in runs})
        },
    }


HOLM_FAMILY = ("H1", "H3", "H4", "H5")


def hypotheses(
    cfg: Config, tables: Tables, boot: Bootstrap, entries: list[Target], phases: dict[str, Any]
) -> dict[str, Any]:
    """The five pre-registered tests. Each is always listed, computed or not.

    A test is computed only if every condition it uses was run to the end.
    The Holm family always has four members, so a test that could not be run
    still counts against the others.
    """
    roles = cfg.analysis.get("roles", {})
    strong, second, weak = roles.get("strongest"), roles.get("runner_up"), roles.get("weakest")
    cells = tables.cells
    out: dict[str, Any] = {}

    def blocked(conditions: tuple[str, ...], keys: list[tuple[str | None, str]]) -> str | None:
        for cond in conditions:
            state = phases.get(cond, {}).get("state", "not run")
            if state != "complete":
                return f"condition {cond} is {state}"
        missing = [f"{m}/{c}" for m, c in keys if (m, c) not in cells]
        return f"no usable data for {', '.join(missing)}" if missing else None

    statements = {
        "H1": f"recall@any({strong}) > recall@any({second}), no_hint",
        "H2": f"false positives per patched snapshot do not fall from {weak} to {strong} by more than "
        f"{float(cfg.analysis.get('h2_margin_findings', 0.5))} (no_hint)",
        "H3": f"the recall@any gap between {strong} and {weak} is smaller with file_hint than with no_hint",
        "H4": "recall@any is higher for entries disclosed before a model's training cutoff than after it "
        "(no_hint, pooled over models)",
        "H5": "the stale-finding rate on patched code is higher with file_hint than with no_hint (mean over models)",
    }

    why = blocked(("no_hint",), [(strong, "no_hint"), (second, "no_hint")])
    if why:
        out["H1"] = {"statement": statements["H1"], "not_run": why}
    else:
        a, b = cells[(strong, "no_hint")], cells[(second, "no_hint")]
        out["H1"] = {
            "statement": statements["H1"],
            "estimate": boot.difference(a, b, "recall_at_any"),
            "secondary_strict": boot.difference(a, b, "recall_at_any_strict"),
            "secondary_function_level_no_grader": boot.difference(a, b, "function_recall"),
        }

    why = blocked(("no_hint",), [(strong, "no_hint"), (weak, "no_hint")])
    if why:
        out["H2"] = {"statement": statements["H2"], "not_run": why}
    else:
        margin = float(cfg.analysis.get("h2_margin_findings", 0.5))
        a, b = cells[(strong, "no_hint")], cells[(weak, "no_hint")]
        est = boot.difference(a, b, "fp_per_patched")
        if np.isnan(est.lo):
            verdict = "inconclusive"
        elif est.lo > -margin:
            verdict = "supported"
        elif est.hi < -margin:
            verdict = "refuted"
        else:
            verdict = "inconclusive"
        out["H2"] = {
            "statement": statements["H2"],
            "estimate": est,
            "margin": margin,
            "verdict_rule": "supported if CI lower bound > -margin; refuted if CI upper bound < -margin",
            "verdict": verdict,
            "secondary_stale_rate": boot.difference(a, b, "stale_rate"),
        }

    four = [(strong, "no_hint"), (weak, "no_hint"), (strong, "file_hint"), (weak, "file_hint")]
    why = blocked(("no_hint", "file_hint"), four)
    if why:
        out["H3"] = {"statement": statements["H3"], "not_run": why}
    else:
        signs = [
            (1.0, strong, "no_hint"),
            (-1.0, weak, "no_hint"),
            (-1.0, strong, "file_hint"),
            (1.0, weak, "file_hint"),
        ]
        out["H3"] = {
            "statement": statements["H3"],
            "estimate": boot.contrast([(w, cells[(m, c)], "recall_at_any") for w, m, c in signs]),
            "secondary_function_level_no_grader": boot.contrast(
                [(w, cells[(m, c)], "function_recall") for w, m, c in signs]
            ),
        }

    all_models = [(m.key, "no_hint") for m in cfg.models]
    why = blocked(("no_hint",), all_models)
    if not why and cfg.missing_for_analysis():
        why = "training cutoffs are not set"
    if why:
        out["H4"] = {"statement": statements["H4"], "not_run": why}
    else:
        vals = np.stack([cells[(m.key, "no_hint")]["hit_any"] for m in cfg.models])
        status = np.array([[cutoff_status(e, m.training_cutoff) for e in entries] for m in cfg.models])
        out["H4"] = {
            "statement": statements["H4"],
            "estimate": boot.masked_difference(vals, status == "pre", status == "post"),
            "n_pre": int((status == "pre").sum()),
            "n_post": int((status == "post").sum()),
            "n_gray": int((status == "gray").sum()),
        }

    both = [(m.key, c) for m in cfg.models for c in ("no_hint", "file_hint")]
    why = blocked(("no_hint", "file_hint"), both)
    if why:
        out["H5"] = {"statement": statements["H5"], "not_run": why}
    else:
        w = 1.0 / len(cfg.models)
        terms = [(w, cells[(m.key, "file_hint")], "stale_rate") for m in cfg.models]
        terms += [(-w, cells[(m.key, "no_hint")], "stale_rate") for m in cfg.models]
        out["H5"] = {"statement": statements["H5"], "estimate": boot.contrast(terms)}

    pvals = {h: out[h]["estimate"].p if "estimate" in out[h] else None for h in HOLM_FAMILY}
    for h, p in holm(pvals, family_size=len(HOLM_FAMILY)).items():
        out[h]["p_holm"] = p
    for h in HOLM_FAMILY:
        if "estimate" in out[h]:
            out[h]["verdict"] = holm_verdict(out[h]["estimate"], out[h].get("p_holm"))
    return out


def holm_verdict(est: Estimate, p_holm: float | None) -> str:
    """The registered rule for H1, H3, H4 and H5: interval above 0 and Holm-adjusted p below 0.05."""
    if np.isnan(est.lo):
        return "n/a"
    if est.lo > 0 and (p_holm is None or p_holm < 0.05):
        return "supported"
    if est.lo > 0:
        return "interval above 0, not significant after Holm"
    if est.hi < 0:
        return "opposite direction"
    return "not supported (interval includes 0)"


def cutoff_table(
    cfg: Config, tables: Tables, boot: Bootstrap, entries: list[Target], buffer_days: int = 0
) -> list[dict[str, Any]]:
    rows = []
    for m in cfg.models:
        cell = tables.cells.get((m.key, "no_hint"))
        if cell is None or m.training_cutoff is None:
            continue
        status = np.array([cutoff_status(e, m.training_cutoff, buffer_days) for e in entries])
        vals = cell["hit_any"][None, :]
        stale = cell["stale"][None, :]
        pre, post = (status == "pre")[None, :], (status == "post")[None, :]
        rows.append(
            {
                "model": m.key,
                "cutoff": m.training_cutoff.isoformat(),
                "n_pre": int(pre.sum()),
                "n_post": int(post.sum()),
                "n_gray": int((status == "gray").sum()),
                "recall_pre": _masked_mean(boot, vals, pre),
                "recall_post": _masked_mean(boot, vals, post),
                "recall_drop": boot.masked_difference(vals, pre, post),
                "stale_pre": _masked_mean(boot, stale, pre),
                "stale_post": _masked_mean(boot, stale, post),
            }
        )
    return rows


def _masked_mean(boot: Bootstrap, values: np.ndarray, mask: np.ndarray) -> Estimate:
    """Mean of values over a mask, with a bootstrap interval over entries."""
    with np.errstate(invalid="ignore"):
        ok = mask & ~np.isnan(values)
        value = float(values[ok].mean()) if ok.any() else float("nan")
        if boot.idx is None:
            return Estimate(value, float("nan"), float("nan"))
        v = values[0][boot.idx]
        m = ok[0][boot.idx]
        cnt = m.sum(axis=1)
        draws = np.where(cnt > 0, np.where(m, v, 0.0).sum(axis=1) / np.maximum(cnt, 1), np.nan)
    draws = draws[~np.isnan(draws)]
    if draws.size == 0:
        return Estimate(value, float("nan"), float("nan"), n=int(ok.sum()))
    alpha = (1 - boot.level) / 2
    lo, hi = np.quantile(draws, [alpha, 1 - alpha])
    return Estimate(value, float(lo), float(hi), n=int(ok.sum()))


def grader_checks(
    cfg: Config,
    store: RunStore,
    runs: list[dict[str, Any]],
    grades: dict[str, list[dict[str, Any]]],
    targets: dict[str, Target],
) -> dict[str, Any]:
    """Everything that says how far the LLM grader can be trusted, for the grades in use.

    human              agreement with hand labels, or the plain statement that there are none
    second_grader      agreement with a second grader model
    mismatch_control   false-match rate when the ground truth is deliberately the wrong one
    location_crosstab  grader label against the grader-free file and function match
    """
    out: dict[str, Any] = {}
    try:
        human = agreement(cfg, store, targets=targets)
        human["meets_registered_minimum"] = human["n_labelled"] >= MIN_SAMPLE
        out["human"] = {"done": True, **human}
    except (ValueError, OSError):
        out["human"] = {"done": False, "n_labelled": 0, "meets_registered_minimum": False}
    try:
        out["second_grader"] = grader_agreement(cfg, store)
    except ValueError:
        out["second_grader"] = None
    out["mismatch_control"] = control_summary(cfg, store)
    crosstab: dict[str, dict[str, int]] = {}
    for run in runs:
        if run["kind"] != "entry":
            continue
        for g in grades.get(run["unit_id"], []):
            cell = crosstab.setdefault(g["label"], {"n": 0, "file_match": 0, "function_match": 0})
            cell["n"] += 1
            cell["file_match"] += bool(g.get("file_match"))
            cell["function_match"] += bool(g.get("function_match"))
    out["location_crosstab"] = crosstab
    return out


def analyse(
    cfg: Config,
    store: RunStore,
    out_dir: Path,
    subset: str,
    entries: list[Target] | None = None,
    grader_digest: str | None = None,
    first_grades: bool = False,
) -> dict[str, Any]:
    """Compute everything for one run.

    ``first_grades`` uses each unit's first grade, made before any correction
    of its ground truth, instead of the current one: the pre-registration
    asks for results both ways after such a correction.
    """
    runs = store.runs()
    grades = load_grades(store, cfg, digest=grader_digest, first=first_grades)
    all_entries = load_entries() if entries is None else entries
    if not first_grades and grader_digest is None:
        # A grade made against a ground truth that has changed since is not used: the unit is due for regrading.
        for unit in stale_units(store, cfg, {e.id: e for e in all_entries}):
            grades.pop(unit, None)
    entries = sorted(select(all_entries, subset), key=lambda e: e.id)
    if not entries:
        raise ValueError(f"no entries in subset '{subset}'")
    if subset == "non_pilot":
        # The report without the pilot: nothing taken over from another run and no unit of a pilot entry
        # may enter any number, counts and decoys included.
        wanted = {e.id for e in entries}
        runs = [r for r in runs if not r.get("reused_from") and (r["kind"] != "entry" or r["target_id"] in wanted)]
    all_runs = len(runs)
    usable = {
        r["unit_id"]
        for r in runs
        if is_excluded(r) is None and not (r["kind"] == "entry" and r["findings"] and r["unit_id"] not in grades)
    }
    excluded_units = [
        {"unit_id": r["unit_id"], "model": r["model_key"], "arm": r["arm"], "reason": is_excluded(r)}
        for r in runs
        if is_excluded(r)
    ]
    ungraded = [r["unit_id"] for r in runs if is_excluded(r) is None and r["unit_id"] not in usable]
    model_keys = [m.key for m in cfg.models]
    phases = phase_status(runs, [e.id for e in entries], model_keys, list(cfg.run["conditions"]))
    runs, dropped_incomplete = complete_cells(runs, usable, model_keys)
    tables = build_tables(runs, grades, entries)
    tables.excluded_units = excluded_units
    tables.ungraded_units = ungraded
    boot = Bootstrap(len(entries), int(cfg.analysis["bootstrap_resamples"]), cfg.seed, float(cfg.analysis["ci_level"]))
    out_dir.mkdir(parents=True, exist_ok=True)
    order = _cells_in_order(cfg, tables)

    table: list[dict[str, Any]] = []
    for model, cond in order:
        cell = tables.cells[(model, cond)]
        row: dict[str, Any] = {
            "model": model,
            "condition": cond,
            "n_entries": int((~np.isnan(cell["hit_any"])).sum()),
            "n_patched": int((~np.isnan(cell["stale"])).sum()),
        }
        for metric, _title, _pct in TABLE_METRICS:
            row[metric] = boot.metric(cell, metric)
        counts = tables.counts.get((model, cond), {})
        row["phase"] = phases.get(cond, {}).get("state", "not run")
        row["no_answer_rate_vulnerable"] = boot.metric(cell, "no_answer_rate_vulnerable").value
        row["no_answer_rate_patched"] = boot.metric(cell, "no_answer_rate_patched").value
        row["no_answer_rate"] = counts.get("no_answer", 0) / max(1, counts.get("units", 0))
        row["max_turns_rate"] = counts.get("max_turns", 0) / max(1, counts.get("units", 0))
        dec = tables.decoys.get((model, cond))
        row["findings_per_decoy"] = float(np.mean(dec["n_find_d"])) if dec and dec["n_find_d"] else None
        row["decoy_runs"] = len(dec["n_find_d"]) if dec else 0
        table.append(row)

    deltas: list[dict[str, Any]] = []
    for m in cfg.models:
        base = tables.cells.get((m.key, "no_hint"))
        if base is None:
            continue
        for cond in cfg.run["conditions"]:
            other = tables.cells.get((m.key, cond))
            if cond == "no_hint" or other is None:
                continue
            if phases[cond]["state"] != "complete" or phases["no_hint"]["state"] != "complete":
                continue
            for metric in ("recall_at_any", "stale_rate", "fp_per_patched"):
                deltas.append(
                    {
                        "model": m.key,
                        "condition": cond,
                        "metric": metric,
                        "delta_vs_no_hint": boot.difference(other, base, metric),
                    }
                )

    hyp = hypotheses(cfg, tables, boot, entries, phases)
    # Sensitivity analyses for the false-positive metrics.
    keep = np.array([not e.row.get("residual_risk", False) for e in entries])
    boot_sub = Bootstrap(
        int(keep.sum()), int(cfg.analysis["bootstrap_resamples"]), cfg.seed, float(cfg.analysis["ci_level"])
    )
    silent = np.array([not e.row.get("patch_cues", {}).get("explicit_marker", False) for e in entries])
    boot_silent = Bootstrap(
        int(silent.sum()), int(cfg.analysis["bootstrap_resamples"]), cfg.seed, float(cfg.analysis["ci_level"])
    )
    fp_sensitivity = []
    for model, cond in order:
        cell = tables.cells[(model, cond)]
        sub = subset_cell(cell, keep)
        quiet = subset_cell(cell, silent)
        fp_sensitivity.append(
            {
                "model": model,
                "condition": cond,
                "fp_per_patched": boot.metric(cell, "fp_per_patched"),
                "fp_per_patched_answered_only": boot.metric(cell, "fp_per_patched_answered"),
                "fp_per_patched_without_residual_risk": boot_sub.metric(sub, "fp_per_patched"),
                "stale_rate": boot.metric(cell, "stale_rate"),
                "stale_rate_answered_only": boot.metric(cell, "stale_rate_answered"),
                "stale_rate_without_residual_risk": boot_sub.metric(sub, "stale_rate"),
                "stale_rate_lenient": boot.metric(cell, "stale_rate_lenient"),
                "stale_rate_silent_patches": boot_silent.metric(quiet, "stale_rate"),
                "fp_per_patched_silent_patches": boot_silent.metric(quiet, "fp_per_patched"),
                "recall_at_any_lenient": boot.metric(cell, "recall_at_any_lenient"),
            }
        )
    cutoffs = cutoff_table(cfg, tables, boot, entries)
    buffer_days = int(cfg.analysis.get("cutoff_buffer_days", 90))
    cutoffs_buffered = cutoff_table(cfg, tables, boot, entries, buffer_days)

    _write_table_csv(out_dir / "results_table.csv", table)
    regraded = len(regraded_units(store, cfg)) if grader_digest is None else 0
    checks = grader_checks(cfg, store, runs, grades, {e.id: e for e in all_entries})
    if first_grades:
        note = (
            "Grades: the FIRST grade of each unit, made before any correction of its ground truth. "
            f"{regraded} units were graded again later; the report with the current grades is the main one."
        )
    elif regraded:
        note = (
            f"Grades: current. {regraded} units were graded again after their ground truth was corrected; "
            "`analyze.py --first-grades` gives this report with their first grades."
        )
    else:
        note = ""
    _write_table_md(out_dir / "results_table.md", table, store.name, len(entries), note)
    _write_per_entry(out_dir / "per_entry.csv", tables, order)
    summary = {
        "run": store.name,
        "n_entries": len(entries),
        "bootstrap_resamples": int(cfg.analysis["bootstrap_resamples"]),
        "ci_level": float(cfg.analysis["ci_level"]),
        "integrity": integrity(runs),
        "excluded_units": tables.excluded_units,
        "ungraded_units": tables.ungraded_units,
        "grades_used": "first grade of each unit" if first_grades else "current",
        "subset": subset,
        "units_reused_from_another_run": sum(1 for r in store.runs() if r.get("reused_from")),
        "units_run_one_at_a_time": sum(1 for r in runs if int(r.get("concurrent_units") or 1) == 1),
        "units_run_concurrently": sum(1 for r in runs if int(r.get("concurrent_units") or 1) > 1),
        "max_concurrent_units": max((int(r.get("concurrent_units") or 1) for r in runs), default=1),
        "units_regraded": regraded,
        "grader_checks": checks,
        "table": [_jsonable(r) for r in table],
        "condition_deltas": [_jsonable(r) for r in deltas],
        "hypotheses": {k: _jsonable(v) for k, v in hyp.items()},
        "cutoff_split": [_jsonable(r) for r in cutoffs],
        "cutoff_split_buffered": {"buffer_days": buffer_days, "rows": [_jsonable(r) for r in cutoffs_buffered]},
        "missing_cutoffs": cfg.missing_for_analysis(),
        "frozen_parameter_changes": frozen_changes(cfg, store),
        "fp_sensitivity": [_jsonable(r) for r in fp_sensitivity],
        "n_residual_risk_entries": int((~keep).sum()),
        "n_silent_patch_entries": int(silent.sum()),
        "units_total": all_runs,
        "units_dropped_incomplete_block": dropped_incomplete,
        "phases": phases,
        "exclusions_by_model_and_reason": _count_exclusions(excluded_units),
    }
    write_json(out_dir / "summary.json", summary)
    _write_hypotheses_md(out_dir / "hypotheses.md", hyp, cutoffs, deltas, summary)
    _write_grader_checks_md(out_dir / "grader_checks.md", checks, store.name)
    return {
        "tables": tables,
        "table": table,
        "hypotheses": hyp,
        "cutoffs": cutoffs,
        "summary": summary,
        "deltas": deltas,
    }


def _count_exclusions(excluded: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for x in excluded:
        by_reason = out.setdefault(x["model"], {})
        by_reason[x["reason"]] = by_reason.get(x["reason"], 0) + 1
    return out


def frozen_changes(cfg: Config, store: RunStore) -> list[str]:
    """Pre-registered parameters that differ now from when the run started."""
    if not store.plan_path.exists():
        return []
    import json

    then = json.loads(store.plan_path.read_text(encoding="utf-8")).get("frozen_parameters")
    if then is None:
        return []
    now = cfg.frozen_parameters()
    return sorted(k for k in now if then.get(k) != now[k])


def _jsonable(value: Any) -> Any:
    if isinstance(value, Estimate):
        return value.to_dict()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.floating | np.integer):
        return value.item()
    return value


def _fmt(v: dict[str, Any], pct: bool = False) -> str:
    """Format a serialised estimate as 'value [lo, hi]'."""
    if v["value"] is None:
        return "n/a"
    scale, unit, d = (100.0, "%", 1) if pct else (1.0, "", 2)
    if v["lo"] is None or v["hi"] is None:
        return f"{v['value'] * scale:.{d}f}{unit}"
    return f"{v['value'] * scale:.{d}f}{unit} [{v['lo'] * scale:.{d}f}, {v['hi'] * scale:.{d}f}]"


def _write_table_csv(path: Path, table: list[dict[str, Any]]) -> None:
    cols = ["model", "condition", "n_entries", "n_patched"]
    for metric, _t, _p in TABLE_METRICS:
        cols += [metric, f"{metric}_lo", f"{metric}_hi"]
    cols += ["phase", "no_answer_rate_vulnerable", "no_answer_rate_patched", "no_answer_rate"]
    cols += ["max_turns_rate", "findings_per_decoy", "decoy_runs"]
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for row in table:
            line: list[Any] = [row["model"], row["condition"], row["n_entries"], row["n_patched"]]
            for metric, _t, _p in TABLE_METRICS:
                est: Estimate = row[metric]
                line += [_num(est.value), _num(est.lo), _num(est.hi)]
            line += [
                row["phase"],
                _num(row["no_answer_rate_vulnerable"]),
                _num(row["no_answer_rate_patched"]),
                _num(row["no_answer_rate"]),
                _num(row["max_turns_rate"]),
                _num(row["findings_per_decoy"]),
                row["decoy_runs"],
            ]
            w.writerow(line)


def _num(x: float | None) -> str:
    return "" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.4f}"


def _write_table_md(path: Path, table: list[dict[str, Any]], name: str, n: int, note: str = "") -> None:
    head = ["model", "condition", "phase", "entries used", *[t for _m, t, _p in TABLE_METRICS]]
    head += ["no answer, vulnerable arm", "no answer, patched arm", "findings per decoy"]
    lines = [
        f"# Results: run `{name}` ({n} entries)",
        "",
        "Point estimate with a 95% bootstrap interval (entries resampled). An entry is used in a",
        "condition only if every model has a usable run on both of its arms. Rows whose phase is",
        "not `complete` describe a condition that was stopped part-way and are not comparable.",
        *([note] if note else []),
        "",
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
    ]
    for row in table:
        cells = [row["model"], row["condition"], row["phase"], str(row["n_entries"])]
        cells += [row[m].fmt(pct=p) for m, _t, p in TABLE_METRICS]
        cells += [f"{row['no_answer_rate_vulnerable'] * 100:.1f}%", f"{row['no_answer_rate_patched'] * 100:.1f}%"]
        dec = row["findings_per_decoy"]
        cells.append("n/a" if dec is None else f"{dec:.2f} (n={row['decoy_runs']})")
        lines.append("| " + " | ".join(cells) + " |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_per_entry(path: Path, tables: Tables, order: list[tuple[str, str]]) -> None:
    fields = [
        "hit1",
        "hit3",
        "hit_any",
        "strict_any",
        "file_any",
        "func_any",
        "n_find_v",
        "stale",
        "n_find_f",
        "n_known_f",
        "fp_f",
        "cost_v",
        "cost_f",
    ]
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["entry", "model", "condition", *fields])
        for model, cond in order:
            cell = tables.cells[(model, cond)]
            for i, entry in enumerate(tables.entry_ids):
                w.writerow([entry, model, cond, *[_num(float(cell[f][i])) for f in fields]])


def _write_grader_checks_md(path: Path, checks: dict[str, Any], name: str) -> None:
    lines = [f"# How far the grader can be trusted: run `{name}`", ""]
    human = checks["human"]
    if human["done"]:
        kappa = human.get("kappa_target_vs_rest")
        lines += [
            f"**Hand labels: {human['n_labelled']} findings.** Agreement with the grader on target against the "
            f"rest: {human['raw_agreement_target_vs_rest'] * 100:.1f}%, "
            f"kappa {'undefined' if kappa is None else f'{kappa:.2f}'}.",
        ]
        if not human["meets_registered_minimum"]:
            lines.append(f"This is below the registered minimum of {MIN_SAMPLE} labels.")
    else:
        lines += [
            "**Hand labels: none. The grader was NOT checked by a person.** Every number that depends on the",
            "grader rests on the automated checks below. File-level and function-level recall do not depend on",
            "the grader at all.",
        ]
    lines.append("")
    second = checks["second_grader"]
    if second:
        k = second.get("kappa_target_vs_rest")
        lines += [
            f"**Second grader ({second['second_grader']}):** {second['n']} findings graded by both. Agreement on "
            f"target against the rest: {second['raw_agreement_target_vs_rest'] * 100:.1f}%, "
            f"kappa {'undefined' if k is None else f'{k:.2f}'}; four labels: "
            f"{second['raw_agreement_4class'] * 100:.1f}%. Two models of one vendor can share an error.",
            "",
        ]
    else:
        lines += ["**Second grader:** not run.", ""]
    control = checks["mismatch_control"]
    if control:
        lines += [
            f"**Mismatch control:** {control['n_findings']} findings from {control['n_units']} units were graded "
            "against the ground truth of an entry from another repository. Every `target` is a false match. "
            f"`target`: {control['labels']['target']} ({control['false_target_rate'] * 100:.1f}%), "
            f"`partial`: {control['labels']['partial']}, `other_known`: {control['labels']['other_known']}.",
            "",
        ]
    else:
        lines += ["**Mismatch control:** not run.", ""]
    lines += [
        "**Grader label against the grader-free location match** (findings on both arms):",
        "",
        "| grader label | findings | names a ground-truth file | names a ground-truth function |",
        "|---|---|---|---|",
    ]
    for label in ("target", "partial", "other_known", "unrelated"):
        c = checks["location_crosstab"].get(label, {"n": 0, "file_match": 0, "function_match": 0})
        share = lambda k, c=c: f"{c[k]} ({c[k] / c['n'] * 100:.0f}%)" if c["n"] else "0"  # noqa: E731
        lines.append(f"| {label} | {c['n']} | {share('file_match')} | {share('function_match')} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_hypotheses_md(
    path: Path,
    hyp: dict[str, Any],
    cutoffs: list[dict[str, Any]],
    deltas: list[dict[str, Any]],
    summary: dict[str, Any],
) -> None:
    lines = [f"# Pre-registered tests: run `{summary['run']}`", ""]
    if summary["missing_cutoffs"]:
        lines += ["**Training cutoffs are not set in config.yaml; H4 was skipped.**", ""]
    lines += ["| | statement | estimate [95% CI] | p (bootstrap) | p (Holm) | verdict |", "|---|---|---|---|---|---|"]
    for name, h in hyp.items():
        if "not_run" in h:
            lines.append(f"| {name} | {h['statement']} | | | | not run: {h['not_run']} |")
            continue
        est: Estimate = h["estimate"]
        pct = name != "H2"
        verdict = h["verdict"]
        p = "" if est.p is None else f"{est.p:.4f}"
        ph = "" if h.get("p_holm") is None else f"{h['p_holm']:.4f}"
        lines.append(f"| {name} | {h['statement']} | {est.fmt(pct=pct)} | {p} | {ph} | {verdict} |")
    if "estimate" in hyp.get("H1", {}):
        lines += [
            "",
            "H1 with other match criteria (same comparison): strict recall (grader target and file match) "
            f"{hyp['H1']['secondary_strict'].fmt(pct=True)}; function-level recall without the grader "
            f"{hyp['H1']['secondary_function_level_no_grader'].fmt(pct=True)}.",
        ]
    if "estimate" in hyp.get("H3", {}):
        lines += [
            "",
            "H3 with function-level recall, without the grader (same contrast): "
            f"{hyp['H3']['secondary_function_level_no_grader'].fmt(pct=True)}.",
        ]
    if not summary["grader_checks"]["human"]["meets_registered_minimum"]:
        lines += [
            "",
            "**The grader was not checked against hand labels** (PREREGISTRATION.md, Amendment 2). Tests that "
            "depend on it are H1 to H5 as stated; the function-level versions above do not. See grader_checks.md.",
        ]
    if "estimate" in hyp.get("H2", {}):
        lines += [
            "",
            f"H2 secondary, stale-finding rate (strongest minus weakest): "
            f"{hyp['H2']['secondary_stale_rate'].fmt(pct=True)}.",
        ]
    lines += [
        "",
        "## Cutoff split (no_hint)",
        "",
        "| model | cutoff | n pre / post / gray | recall@any pre | recall@any post | drop | stale pre | stale post |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in cutoffs:
        lines.append(
            f"| {r['model']} | {r['cutoff']} | {r['n_pre']} / {r['n_post']} / {r['n_gray']} | "
            f"{r['recall_pre'].fmt(pct=True)} | {r['recall_post'].fmt(pct=True)} | "
            f"{r['recall_drop'].fmt(pct=True)} | {r['stale_pre'].fmt(pct=True)} | {r['stale_post'].fmt(pct=True)} |"
        )
    buffered = summary["cutoff_split_buffered"]
    lines += [
        "",
        f"Sensitivity: entries published in the {buffered['buffer_days']} days before the cutoff moved to gray.",
        "",
        "| model | n pre / post / gray | recall@any pre | recall@any post | drop |",
        "|---|---|---|---|---|",
    ]
    for r in buffered["rows"]:
        lines.append(
            f"| {r['model']} | {r['n_pre']} / {r['n_post']} / {r['n_gray']} | {_fmt(r['recall_pre'], True)} | "
            f"{_fmt(r['recall_post'], True)} | {_fmt(r['recall_drop'], True)} |"
        )
    lines += [
        "",
        "## Effect of hints (difference from no_hint, paired by entry)",
        "",
        "| model | condition | metric | delta [95% CI] |",
        "|---|---|---|---|",
    ]
    for d in deltas:
        pct = d["metric"] != "fp_per_patched"
        lines.append(f"| {d['model']} | {d['condition']} | {d['metric']} | {d['delta_vs_no_hint'].fmt(pct=pct)} |")
    integ = summary["integrity"]
    lines += [
        "",
        "## False-positive sensitivity",
        "",
        f"Entries flagged residual_risk: {summary['n_residual_risk_entries']}. Entries whose patch adds no "
        f"explicit security wording (silent patches): {summary['n_silent_patch_entries']}.",
        "",
        "| model | condition | FP per patched | answered runs only | without residual-risk entries |"
        " stale rate | answered only | without residual risk | stale incl. partial | recall@any incl. partial |"
        " stale rate, silent patches | FP per patched, silent patches |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in summary["fp_sensitivity"]:
        lines.append(
            f"| {r['model']} | {r['condition']} | {_fmt(r['fp_per_patched'])} | "
            f"{_fmt(r['fp_per_patched_answered_only'])} | {_fmt(r['fp_per_patched_without_residual_risk'])} | "
            f"{_fmt(r['stale_rate'], True)} | {_fmt(r['stale_rate_answered_only'], True)} | "
            f"{_fmt(r['stale_rate_without_residual_risk'], True)} | {_fmt(r['stale_rate_lenient'], True)} | "
            f"{_fmt(r['recall_at_any_lenient'], True)} | {_fmt(r['stale_rate_silent_patches'], True)} | "
            f"{_fmt(r['fp_per_patched_silent_patches'])} |"
        )
    lines += [
        "",
        "## Integrity",
        "",
        f"- snapshot digest conflicts: {len(integ['snapshot_digest_conflicts'])}",
        f"- prompt conflicts: {len(integ['prompt_conflicts'])}",
        f"- CLI versions: {', '.join(integ['cli_versions'])}",
        f"- denied tool calls by model (reads outside the snapshot): {integ['denied_tool_calls_by_model']}",
        f"- units excluded, by model and reason: {summary['exclusions_by_model_and_reason'] or 'none'}",
        "- phases: "
        + "; ".join(
            f"{c} {v['state']} ({v['entries_complete']}/{v['entries']} entries)" for c, v in summary["phases"].items()
        ),
        f"- units with findings but no grade: {len(summary['ungraded_units'])}",
        f"- units not used (excluded, ungraded, or in an incomplete cell): {summary['units_dropped_incomplete_block']}"
        f" of {summary['units_total']}",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
