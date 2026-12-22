"""Fill the paper with numbers and build it.

python tools/paper/build_paper.py              the full run if it was analysed, else the pilot, else "pending"
python tools/paper/build_paper.py --run pilot  force one run

Every number in the paper comes from files: dataset counts from data/, results from
analysis/<run>/summary.json. Nothing is typed by hand, so the paper cannot drift from the data.

Writes   paper/generated/*.tex and *.txt, paper/figures/*.png
Builds   paper/main.pdf if pdflatex is installed
Packs    paper/agent-nday-bench-paper.zip (upload to Overleaf or arXiv)
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import statistics
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ndaybench.config import load_config  # noqa: E402

PAPER = ROOT / "paper"
GEN = PAPER / "generated"
FIG = PAPER / "figures"
CONDITIONS = {"no_hint": "no hint", "cwe_hint": "CWE hint", "file_hint": "file hint"}
BINS = {
    "A_2024_and_earlier": "2024 and earlier",
    "B_2025H1": "2025, first half",
    "C_2025H2": "2025, second half",
    "D_2026H1": "2026, first half",
    "E_2026H2": "2026, second half",
}
FIGURES = ("fig1_recall_vs_false_positives.png", "fig2_recall_by_condition.png", "fig3_cutoff_split.png")
HYPOTHESES = {
    "H1": "The strongest model finds more known vulnerabilities than the runner-up",
    "H2": "False positives do not fall with capability",
    "H3": "A file hint shrinks the gap between the strongest and the weakest model",
    "H4": "Recall is higher for vulnerabilities disclosed before the training cutoff",
    "H5": "A file hint raises the stale-finding rate on patched code",
}


# ----------------------------------------------------------------------------- formatting


_TEX = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def tex(text: Any) -> str:
    """Escape text for LaTeX."""
    return "".join(_TEX.get(ch, ch) for ch in str(text))


def num(value: float | None, pct: bool = True, digits: int | None = None) -> str:
    if value is None or value != value:  # NaN
        return "n/a"
    text = (
        f"{value * 100:.{1 if digits is None else digits}f}" if pct else f"{value:.{2 if digits is None else digits}f}"
    )
    if text.lstrip("-0.") == "":  # no negative zero
        text = text.lstrip("-")
    return text.replace("-", "$-$")


def est(e: dict[str, Any] | None, pct: bool = True) -> str:
    """Point estimate with its interval, e.g. 41.9 [29.0, 54.8]."""
    if not e or e.get("value") is None or e["value"] != e["value"]:
        return "n/a"
    if e.get("lo") is None or e["lo"] != e["lo"]:
        return num(e["value"], pct)
    return f"{num(e['value'], pct)} [{num(e['lo'], pct)}, {num(e['hi'], pct)}]"


def table(columns: str, head: list[str], rows: list[list[str]], caption: str, label: str, size: str = "small") -> str:
    lines = [
        "\\begin{table}[!htb]",
        "\\centering",
        f"\\{size}",
        # shrink to the text width only if the table would be wider
        "\\resizebox{\\ifdim\\width>\\linewidth\\linewidth\\else\\width\\fi}{!}{%",
        f"\\begin{{tabular}}{{{columns}}}",
        "\\toprule",
        " & ".join(head) + " \\\\",
        "\\midrule",
        *[" & ".join(r) + " \\\\" for r in rows],
        "\\bottomrule",
        "\\end{tabular}}",
        f"\\caption{{{caption}}}",
        f"\\label{{{label}}}",
        "\\end{table}",
    ]
    return "\n".join(lines) + "\n"


def macro(name: str, value: Any) -> str:
    return f"\\newcommand{{\\{name}}}{{{value}}}"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def thousands(n: int) -> str:
    return f"{n:,}".replace(",", "{,}")


# ----------------------------------------------------------------------------- dataset


def dataset_tex(cfg: Any) -> tuple[str, str]:
    """(macros, tables) describing the dataset, computed from data/."""
    data = ROOT / "data"
    rows = read_jsonl(data / "cves.jsonl")
    decoys = read_jsonl(data / "decoys.jsonl")
    excluded = read_jsonl(data / "excluded.jsonl")
    frame = read_jsonl(data / "frame" / "candidates.jsonl")
    annotations = read_jsonl(data / "curation" / "annotations.jsonl")
    review = read_jsonl(data / "curation" / "verification.jsonl")
    names = json.loads((data / "cwe_names.json").read_text(encoding="utf-8"))
    stage = Counter(x["stage"] for x in excluded)
    reason = Counter(x["reason"] for x in excluded)
    cues = [r["patch_cues"] for r in rows]
    sizes = sorted(r["snapshot_stats"]["source_files"] for r in rows)
    verdicts = Counter(r["verdict"] for r in review)
    outcomes = Counter(r["outcome"] for r in review)
    n_models, n_cond = len(cfg.models), len(cfg.run["conditions"])
    m = [
        macro("NEntries", len(rows)),
        macro("NPilot", sum(bool(r["pilot"]) for r in rows)),
        macro("NNonPilot", sum(not r["pilot"] for r in rows)),
        macro("NDecoys", len(decoys)),
        macro("NFrame", thousands(len(frame))),
        macro("NAfterFrameFilters", thousands(len(frame) - stage["frame"])),
        macro("NNoFixCommit", thousands(reason["no_fix_commit_reference"])),
        macro("NScreenedEligible", len(annotations)),
        macro("NReviewAccepted", sum(a["decision"] == "accept" for a in annotations)),
        macro("NExcluded", thousands(len(excluded))),
        macro("NRepos", len({r["repo_url"] for r in rows})),
        macro("NResidual", sum(bool(r["residual_risk"]) for r in rows)),
        macro("NExplicitMarker", sum(c["explicit_marker"] for c in cues)),
        macro("NSilentPatch", sum(not c["explicit_marker"] for c in cues)),
        macro("NTestsChanged", sum(c["tests_changed"] for c in cues)),
        macro("NNoFixedVersion", sum(r["fixed_version"] is None for r in rows)),
        macro("NFunctions", sum(len(r["functions_changed"]) for r in rows)),
        macro("SnapshotMedian", f"{statistics.median(sizes):.0f}"),
        macro("SnapshotMax", thousands(sizes[-1])),
        macro("NReviewed", len(review)),
        macro("NReviewOk", verdicts["ok"]),
        macro("NReviewMinor", verdicts["minor"]),
        macro("NReviewWrong", verdicts["wrong"]),
        macro("NReviewCorrected", outcomes["corrected"]),
        macro("NReviewRemoved", outcomes["removed"]),
        macro("NModels", n_models),
        macro("NUnitsFull", thousands(len(rows) * 2 * n_cond * n_models + len(decoys) * n_models)),
        macro("NUnitsPilot", sum(bool(r["pilot"]) for r in rows) * 2 * n_cond * n_models + len(decoys) * n_models),
        macro("Seed", cfg.seed),
        macro("TurnBudget", cfg.run["turn_budget"]),
        macro("MaxTurns", cfg.run["max_turns"]),
        macro("MaxFindings", cfg.run["max_findings"]),
        macro("BootstrapResamples", thousands(int(cfg.analysis["bootstrap_resamples"]))),
        macro("HTwoMargin", cfg.analysis.get("h2_margin_findings", 0.5)),
        macro(
            "GraderModel", tex(next((x.label for x in cfg.models if x.id == cfg.grader.get("id")), cfg.grader["id"]))
        ),
        macro(
            "SecondGraderModel",
            tex(next((x.label for x in cfg.models if x.id == cfg.grader.get("second_id")), "a second model")),
        ),
        macro("ModelList", tex(", ".join(x.label for x in cfg.models))),
        macro("CutoffList", tex(", ".join(sorted({str(x.training_cutoff) for x in cfg.models})))),
    ]

    def count_rows(
        counter: Counter[str], rename: dict[str, str] | None = None, top: int | None = None
    ) -> list[list[str]]:
        items = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
        rest = sum(n for _k, n in items[top:]) if top else 0
        out = [[tex((rename or {}).get(k, k)), str(n)] for k, n in items[:top]]
        return [*out, ["other", str(rest)]] if rest else out

    bins = Counter(r["sampling"]["bin"] for r in rows)
    t = [
        table(
            "lr",
            ["Advisory published", "Entries"],
            [[BINS[b], str(bins[b])] for b in BINS],
            "Entries by publication period of the advisory. Periods are sampling strata.",
            "tab:bins",
        ),
        table(
            "lr@{\\qquad}lr",
            ["Tier", "Entries", "Ecosystem", "Entries"],
            _side_by_side(
                count_rows(
                    Counter(r["tier"] for r in rows),
                    {"mcp": "MCP servers and SDKs", "framework": "agent frameworks", "builder": "agent builders"}
                    | {"coding_agent": "coding agents"},
                ),
                count_rows(Counter(r["ecosystem"] for r in rows)),
            ),
            "Entries by kind of project and by package ecosystem.",
            "tab:tiers",
        ),
        table(
            "lr",
            ["Primary weakness (CWE)", "Entries"],
            count_rows(
                Counter(f"{r['primary_cwe']} {short_cwe(names.get(r['primary_cwe'], ''))}".strip() for r in rows), top=9
            ),
            "Most frequent primary weakness classes.",
            "tab:cwe",
        ),
    ]
    entries = [
        "\\begin{longtable}{llllc}",
        "\\caption{All entries. R marks entries flagged \\texttt{residual\\_risk}; P marks the pilot subset.}"
        "\\label{tab:entries}\\\\",
        "\\toprule",
        "Advisory & Package & Weakness & Period & Flags \\\\",
        "\\midrule",
        "\\endfirsthead",
        "\\toprule",
        "Advisory & Package & Weakness & Period & Flags \\\\",
        "\\midrule",
        "\\endhead",
        "\\bottomrule",
        "\\endfoot",
    ]
    for r in sorted(rows, key=lambda r: (r["sampling"]["bin"], r["id"])):
        flags = ("R" if r["residual_risk"] else "") + ("P" if r["pilot"] else "")
        package = r["package"] if len(r["package"]) <= 34 else r["package"][:31] + "..."
        entries.append(
            f"\\texttt{{{r['id']}}} & {tex(package)} & {r['primary_cwe']} & {r['sampling']['bin'][0]} & {flags} \\\\"
        )
    entries.append("\\end{longtable}")
    (GEN / "entries_table.tex").write_text("\n".join(entries) + "\n", encoding="utf-8")
    return "\n".join(m) + "\n", "\n".join(t)


def short_cwe(name: str) -> str:
    """The common short name of a weakness class where the official one carries it in brackets."""
    if "('" in name and name.endswith("')"):
        return name.rsplit("('", 1)[1][:-2]
    return name


def _side_by_side(left: list[list[str]], right: list[list[str]]) -> list[list[str]]:
    n = max(len(left), len(right))
    pad = lambda rows: rows + [["", ""]] * (n - len(rows))  # noqa: E731
    return [a + b for a, b in zip(pad(left), pad(right), strict=True)]


# ----------------------------------------------------------------------------- results


def load_summary(run: str) -> dict[str, Any] | None:
    path = ROOT / "analysis" / run / "summary.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def by_cell(summary: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(r["model"], r["condition"]): r for r in summary["table"]}


def results_tex(cfg: Any, run: str, s: dict[str, Any], source: Path | None = None) -> str:
    labels = {m.key: m.label for m in cfg.models}
    models = [m.key for m in cfg.models]
    cells = by_cell(s)
    pilot = s["subset"] == "pilot"
    out: list[str] = []
    n = s["n_entries"]

    # ---- status ------------------------------------------------------------
    if pilot:
        out.append(
            "\\paragraph{Status.} The numbers below come from the \\emph{pilot}: "
            f"{n} of the \\NEntries{{}} entries. The pre-registration does not allow the pilot to carry the "
            "hypothesis tests on its own, so intervals are wide and the test table is shown for orientation "
            "only. The full run replaces this section.\n"
        )
    excl = s["exclusions_by_model_and_reason"]
    n_excl = len(s["excluded_units"])
    incomplete = [c for c, p in s["phases"].items() if p["state"] != "complete"]
    sentence = (
        f"The analysed run comprises {thousands(s['units_total'])} units over {n} entries. "
        f"{n_excl} unit{'s were' if n_excl != 1 else ' was'} excluded under the registered rules"
    )
    if n_excl:
        parts = [f"{labels.get(m, m)}: " + ", ".join(f"{k} {v}" for k, v in r.items()) for m, r in sorted(excl.items())]
        sentence += " (" + tex("; ".join(parts)) + ")"
    sentence += ". "
    if incomplete:
        sentence += (
            "Conditions that were not run to the end and are therefore not used in any test: "
            + ", ".join(CONDITIONS.get(c, c) for c in incomplete)
            + ". "
        )
    if s["units_reused_from_another_run"]:
        sentence += f"{s['units_reused_from_another_run']} units were taken over from the pilot (Amendment 1). "
    if s.get("units_run_concurrently"):
        sentence += (
            f"{thousands(s['units_run_one_at_a_time'])} of the analysed units were run one at a time and "
            f"{thousands(s['units_run_concurrently'])} with up to {s['max_concurrent_units']} units at the same "
            "time (Amendment 3). "
        )
    denied = {m: n for m, n in (s.get("integrity", {}).get("denied_tool_calls_by_model") or {}).items() if n}
    if denied:
        sentence += (
            f"The client refused {sum(denied.values())} tool calls that pointed outside the working directory ("
            + ", ".join(f"{tex(labels.get(m, m))} {denied[m]}" for m in models if m in denied)
            + (")" if len(denied) == len(models) else "); the other models issued none")
            + ". "
        )
    elif "integrity" in s:
        sentence += "No model issued a tool call that pointed outside the working directory. "
    out.append("\\FloatBarrier\n\\subsection{Run accounting}\n" + sentence + "\n")
    na = [
        [
            tex(labels[m]),
            num(cells[(m, "no_hint")]["no_answer_rate_vulnerable"]),
            num(cells[(m, "no_hint")]["no_answer_rate_patched"]),
        ]
        for m in models
        if (m, "no_hint") in cells
    ]
    if na:
        out.append(
            "Runs that gave no usable answer (turn limit, refusal or unparseable output) are scored as zero "
            "findings. Without hints their share was: "
            + "; ".join(f"{r[0]} {r[1]}\\% on vulnerable and {r[2]}\\% on patched trees" for r in na)
            + ".\n"
        )

    # ---- main table ---------------------------------------------------------
    rows = []
    for m in models:
        c = cells.get((m, "no_hint"))
        if c:
            rows.append(
                [
                    tex(labels[m]),
                    est(c["recall_at_any"]),
                    est(c["function_recall"]),
                    est(c["stale_rate"]),
                    est(c["fp_per_patched"], pct=False),
                    est(c["discrimination"]),
                ]
            )
    out.append("\\FloatBarrier\n\\subsection{Detection and false alarms without hints}\n")
    out.append(
        table(
            "lccccc",
            ["Model", "Recall@any", "Function recall", "Stale rate", "FP per patched", "Discrimination"],
            rows,
            f"No-hint condition, {n} entries. Percentages with 95\\% bootstrap intervals, except FP per patched "
            "snapshot, which is a count of findings. Recall@any uses the LLM grader; function recall uses names "
            "only. Stale rate: the removed flaw is reported on the patched tree. FP per patched snapshot is an "
            "upper bound, because an unlisted real flaw would be counted. Discrimination: found on the vulnerable "
            "tree and not reported on the patched one.",
            "tab:main",
        )
    )
    have = [m for m in models if (m, "no_hint") in cells]
    if have:
        rec = sorted(have, key=lambda m: cells[(m, "no_hint")]["recall_at_any"]["value"])
        fp = sorted(have, key=lambda m: cells[(m, "no_hint")]["fp_per_patched"]["value"])
        stale = sorted(have, key=lambda m: cells[(m, "no_hint")]["stale_rate"]["value"])
        g = lambda m, k, pct=True: num(cells[(m, "no_hint")][k]["value"], pct)  # noqa: E731
        out.append(
            f"Without hints, recall@any ranged from {g(rec[0], 'recall_at_any')}\\% ({tex(labels[rec[0]])}) to "
            f"{g(rec[-1], 'recall_at_any')}\\% ({tex(labels[rec[-1]])}). On the patched trees the models "
            f"reported between {g(fp[0], 'fp_per_patched', False)} ({tex(labels[fp[0]])}) and "
            f"{g(fp[-1], 'fp_per_patched', False)} ({tex(labels[fp[-1]])}) findings per snapshot, and repeated "
            f"the removed flaw in {g(stale[0], 'stale_rate')}\\% ({tex(labels[stale[0]])}) to "
            f"{g(stale[-1], 'stale_rate')}\\% ({tex(labels[stale[-1]])}) of them "
            "(Table~\\ref{tab:main}, Figure~\\ref{fig:tradeoff}).\n"
        )
        decoy = [(m, cells[(m, "no_hint")]) for m in have if cells[(m, "no_hint")].get("decoy_runs")]
        if decoy:
            out.append(
                f"The decoy packages, which have no known advisory, were audited without hints "
                f"({decoy[0][1]['decoy_runs']} per model). Findings per decoy: "
                + ", ".join(f"{tex(labels[m])} {num(c['findings_per_decoy'], False)}" for m, c in decoy)
                + ". A run without an answer counts as zero findings.\n"
            )
        pe = per_entry_facts(source, have) if source else None
        if pe:
            only = [f"{pe['only'][m]} by {tex(labels[m])} alone" for m in have if pe["only"][m]]
            out.append(
                f"Counted over entries, {pe['all']} of the {pe['n']} published flaws were found by all "
                f"{len(have)} models without hints and {pe['none']} by none"
                + ("; " + ", ".join(only) if only else "")
                + ". Counting every finding on a patched tree, whatever its label, the models returned "
                + ", ".join(f"{num(pe['find_f'][(m, 'no_hint')], False)} ({tex(labels[m])})" for m in have)
                + " findings per snapshot; this bound does not depend on the grader.\n"
            )
    out.append(
        figure(
            FIGURES[0],
            "Recall on vulnerable trees against false positives per patched snapshot, no hint.",
            "fig:tradeoff",
        )
    )

    # ---- conditions ---------------------------------------------------------
    rows = []
    for m in models:
        for cond in CONDITIONS:
            c = cells.get((m, cond))
            if c:
                state = "" if c["phase"] == "complete" else "$^{*}$"
                rows.append(
                    [
                        tex(labels[m]) if cond == "no_hint" else "",
                        CONDITIONS[cond] + state,
                        est(c["recall_at_any"]),
                        est(c["stale_rate"]),
                        est(c["fp_per_patched"], pct=False),
                        num(c["cost_per_run_vulnerable"]["value"], pct=False),
                    ]
                )
    out.append("\\FloatBarrier\n\\subsection{Effect of hints}\n")
    out.append(
        table(
            "llcccc",
            ["Model", "Condition", "Recall@any", "Stale rate", "FP per patched", "USD per run"],
            rows,
            "All conditions. Cost is the CLI's estimate at list prices per run on a vulnerable tree. "
            "$^{*}$ marks a condition that was not run to the end.",
            "tab:conditions",
        )
    )
    out.append(figure(FIGURES[1], "Recall@any by condition.", "fig:conditions"))

    # ---- hypotheses ---------------------------------------------------------
    out.append("\\FloatBarrier\n\\subsection{Pre-registered tests}\n")
    rows = []
    for name, text in HYPOTHESES.items():
        h = s["hypotheses"].get(name, {})
        if "estimate" not in h:
            rows.append([name, text, "", "", "", "not run: " + tex(h.get("not_run", "no data"))])
            continue
        e = h["estimate"]
        p = "" if e.get("p") is None else f"{e['p']:.3f}"
        ph = "" if h.get("p_holm") is None else f"{h['p_holm']:.3f}"
        rows.append([name, text, est(e, pct=name != "H2"), p, ph, tex(h.get("verdict", ""))])
    out.append(
        table(
            "lp{5.2cm}cccp{2.9cm}",
            ["", "Hypothesis", "Estimate [95\\% CI]", "$p$", "Holm $p$", "Verdict"],
            rows,
            "The five pre-registered tests"
            + (" (pilot only: not the registered tests)" if pilot else "")
            + ". Differences in percentage points, except H2 (findings per patched snapshot; margin "
            "\\HTwoMargin, no Holm correction). The Holm family is H1, H3, H4, H5.",
            "tab:hypotheses",
            size="footnotesize",
        )
    )
    h1, h2, h3 = (s["hypotheses"].get(k, {}) for k in ("H1", "H2", "H3"))
    extra = []
    if "estimate" in h1:
        extra.append(
            f"H1 with strict recall: {est(h1['secondary_strict'])}; with function-level recall, which involves "
            f"no grader: {est(h1['secondary_function_level_no_grader'])}."
        )
    if "estimate" in h3 and "secondary_function_level_no_grader" in h3:
        extra.append(f"H3 with function-level recall: {est(h3['secondary_function_level_no_grader'])}.")
    if "estimate" in h2:
        extra.append(f"H2 for the stale-finding rate (strongest minus weakest): {est(h2['secondary_stale_rate'])}.")
    if extra:
        out.append("Secondary estimates for the same comparisons. " + " ".join(extra) + "\n")

    # ---- false-positive sensitivity ----------------------------------------
    fps = {(r["model"], r["condition"]): r for r in s["fp_sensitivity"]}
    rows = []
    for m in models:
        r = fps.get((m, "no_hint"))
        if r:
            rows.append(
                [
                    tex(labels[m]),
                    est(r["fp_per_patched"], pct=False),
                    est(r["fp_per_patched_answered_only"], pct=False),
                    est(r["fp_per_patched_without_residual_risk"], pct=False),
                    est(r["fp_per_patched_silent_patches"], pct=False),
                ]
            )
    out.append("\\FloatBarrier\n\\subsection{How robust are the false-positive numbers}\n")
    out.append(
        table(
            "lcccc",
            ["Model", "All", "Answered runs only", "Without narrow patches", "Silent patches only"],
            rows,
            f"False positives per patched snapshot without hints under the registered sensitivity analyses. "
            f"Narrow patches are the {s['n_residual_risk_entries']} entries flagged \\texttt{{residual\\_risk}}; "
            f"silent patches are the {s['n_silent_patch_entries']} entries whose fix adds no security wording.",
            "tab:fpsens",
        )
    )
    rows = []
    for m in models:
        r = fps.get((m, "no_hint"))
        if r:
            rows.append(
                [
                    tex(labels[m]),
                    est(r["stale_rate"]),
                    est(r["stale_rate_without_residual_risk"]),
                    est(r["stale_rate_silent_patches"]),
                    est(r["stale_rate_lenient"]),
                ]
            )
    out.append(
        table(
            "lcccc",
            ["Model", "All", "Without narrow patches", "Silent patches only", "Partial counted"],
            rows,
            "Stale-finding rate without hints under the same analyses. The last column also counts findings the "
            "grader labelled \\texttt{partial}.",
            "tab:stalesens",
        )
    )

    # ---- cutoff ----------------------------------------------------------------
    out.append("\\FloatBarrier\n\\subsection{Training cutoff}\n")
    if s["cutoff_split"]:
        rows = [
            [
                tex(labels.get(r["model"], r["model"])),
                str(r["cutoff"]),
                f"{r['n_pre']} / {r['n_post']} / {r['n_gray']}",
                est(r["recall_pre"]),
                est(r["recall_post"]),
                est(r["recall_drop"]),
            ]
            for r in s["cutoff_split"]
        ]
        out.append(
            table(
                "llcccc",
                ["Model", "Cutoff", "Pre / post / gray", "Recall pre", "Recall post", "Pre minus post"],
                rows,
                "Recall@any without hints for entries disclosed before and after each model's training cutoff.",
                "tab:cutoff",
            )
        )
        if len({str(r["cutoff"]) for r in s["cutoff_split"]}) == 1:
            out.append(
                "All models share one cutoff date, so this is a comparison between two groups of entries and is "
                "confounded with project and bug type, as the pre-registration notes.\n"
            )
        out.append(figure(FIGURES[2], "Recall@any before and after the training cutoff, no hint.", "fig:cutoff"))
    else:
        out.append("The cutoff split was not computed for this run.\n")

    # ---- grader ----------------------------------------------------------------
    out.append("\\FloatBarrier\n\\subsection{How far the grader can be trusted}\n")
    out.append(grader_tex(s["grader_checks"]))
    return "\n".join(out)


def kappa(value: float | None) -> str:
    return "undefined" if value is None else f"{value:.2f}"


def grader_tex(g: dict[str, Any]) -> str:
    parts = []
    human = g["human"]
    if human["done"] and human["meets_registered_minimum"]:
        k = human.get("kappa_target_vs_rest")
        parts.append(
            f"The author labelled {human['n_labelled']} findings by hand with the same rubric, blind to the "
            f"grader's label and to the model. Agreement with the grader on \\texttt{{target}} against the rest "
            f"was {num(human['raw_agreement_target_vs_rest'])}\\% (Cohen's $\\kappa$ "
            f"{kappa(k)}); over four labels "
            f"{num(human['raw_agreement_4class'])}\\%."
        )
    else:
        parts.append(
            "\\textbf{The grader was not checked against hand labels.} The registered spot check was not carried "
            "out (Amendment 2), so every grader-based number rests on the automated checks that follow and "
            "should be read with that in mind."
        )
    second = g.get("second_grader")
    if second:
        k = second.get("kappa_target_vs_rest")
        parts.append(
            f"A second grader model graded all {second['n']} findings again. The two graders agreed on "
            f"\\texttt{{target}} against the rest in {num(second['raw_agreement_target_vs_rest'])}\\% of findings "
            f"($\\kappa$ {kappa(k)}) and on all four labels in "
            f"{num(second['raw_agreement_4class'])}\\% ($\\kappa$ {kappa(second.get('kappa_4class'))}). "
            "Both are models of one vendor and can share an error."
        )
    control = g.get("mismatch_control")
    if control:
        parts.append(
            f"In the mismatch control, {control['n_findings']} findings from {control['n_units']} units were "
            "graded against the ground truth of an entry from another repository. The grader labelled "
            f"{control['labels']['target']} of them \\texttt{{target}} "
            f"({num(control['false_target_rate'])}\\%) and {control['labels']['partial']} \\texttt{{partial}}; "
            "every one of these is a false match. This bounds false matches, not missed ones."
        )
    ct = g.get("location_crosstab") or {}
    if ct.get("target", {}).get("n"):
        t, u = ct["target"], ct.get("unrelated", {"n": 0, "function_match": 0})
        sentence = (
            f"Of the {t['n']} findings labelled \\texttt{{target}}, {num(t['file_match'] / t['n'])}\\% name a "
            f"ground-truth file and {num(t['function_match'] / t['n'])}\\% a ground-truth function by the "
            "grader-free match"
        )
        if u["n"]:
            sentence += (
                f"; of the {u['n']} labelled \\texttt{{unrelated}}, {num(u['function_match'] / u['n'])}\\% name a "
                "ground-truth function"
            )
        parts.append(sentence + ".")
    return "\n\n".join(parts) + "\n"


def figure(name: str, caption: str, label: str) -> str:
    if not (FIG / name).exists():
        return ""
    return (
        "\\begin{figure}[!htb]\n\\centering\n"
        f"\\includegraphics[width=0.82\\linewidth]{{figures/{name}}}\n"
        f"\\caption{{{caption}}}\n\\label{{{label}}}\n\\end{{figure}}\n"
    )


def robustness_tex(cfg: Any, main: dict[str, Any]) -> str:
    """Results both ways, as Amendment 1 requires: without the pilot entries, and with first grades."""
    out = []
    rest = load_summary("full-without-pilot") if main["subset"] == "all" else None
    if rest:
        rows = []
        for name in HYPOTHESES:
            a, b = main["hypotheses"].get(name, {}), rest["hypotheses"].get(name, {})
            pct = name != "H2"
            rows.append(
                [
                    name,
                    est(a.get("estimate"), pct),
                    tex(a.get("verdict", "not run")),
                    est(b.get("estimate"), pct),
                    tex(b.get("verdict", "not run")),
                ]
            )
        out.append(
            table(
                "lcp{3.1cm}cp{3.1cm}",
                [
                    "",
                    f"All {main['n_entries']} entries",
                    "Verdict",
                    f"{rest['n_entries']} non-pilot entries",
                    "Verdict",
                ],
                rows,
                "The pre-registered tests with and without the pilot entries, whose runs were taken over from "
                "the pilot (Amendment 1).",
                "tab:withoutpilot",
                size="footnotesize",
            )
        )
    first = load_summary("pilot-first-grades")
    current = load_summary("pilot")
    if first and current:
        labels = {m.key: m.label for m in cfg.models}
        a, b = by_cell(current), by_cell(first)
        rows = [
            [
                tex(labels[m.key]),
                est(a[(m.key, "no_hint")]["recall_at_any"]),
                est(b[(m.key, "no_hint")]["recall_at_any"]),
                est(a[(m.key, "no_hint")]["stale_rate"]),
                est(b[(m.key, "no_hint")]["stale_rate"]),
            ]
            for m in cfg.models
            if (m.key, "no_hint") in a and (m.key, "no_hint") in b
        ]
        out.append(
            table(
                "lcccc",
                ["Model", "Recall, corrected", "Recall, first grades", "Stale, corrected", "Stale, first grades"],
                rows,
                f"Pilot entries without hints, graded against the corrected ground truths and as first graded "
                f"({current['units_regraded']} units were graded again after Amendment 1).",
                "tab:firstgrades",
            )
        )
    if not out:
        return "The comparisons required by Amendment 1 are added once the corresponding reports exist.\n"
    return "\n".join(out)


def abstract_tex(cfg: Any, s: dict[str, Any] | None) -> str:
    if s is None:
        return (
            "This version describes the pre-registered design, the dataset and the harness. "
            "Results are pending and no number in it comes from a model run."
        )
    labels = {m.key: m.label for m in cfg.models}
    cells = by_cell(s)
    have = [m.key for m in cfg.models if (m.key, "no_hint") in cells]
    if not have:
        return "Results for the no-hint condition are pending."
    g = lambda m, k, pct=True: num(cells[(m, "no_hint")][k]["value"], pct)  # noqa: E731
    first, rest = have[0], have[1:]
    recall = "".join(f", {tex(labels[m])} in {g(m, 'recall_at_any')}\\%" for m in rest)
    fp = sorted(have, key=lambda m: cells[(m, "no_hint")]["fp_per_patched"]["value"])
    stale = sorted(have, key=lambda m: cells[(m, "no_hint")]["stale_rate"]["value"])
    text = (
        f"Without hints, {tex(labels[first])} found the published vulnerability in "
        f"{g(first, 'recall_at_any')}\\% of the {s['n_entries']} vulnerable trees{recall}. On the patched trees "
        f"the same models still reported {g(fp[0], 'fp_per_patched', False)} to "
        f"{g(fp[-1], 'fp_per_patched', False)} findings per snapshot, and repeated the removed flaw in "
        f"{g(stale[0], 'stale_rate')}\\% to {g(stale[-1], 'stale_rate')}\\% of them."
    )
    if s["subset"] != "pilot" and len(have) > 1 and s["hypotheses"].get("H1", {}).get("verdict") == "supported":
        top = max(have, key=lambda m: cells[(m, "no_hint")]["recall_at_any"]["value"])
        if top == fp[-1]:
            text += (
                f" {tex(labels[top])} found the most,"
                f" {num(s['hypotheses']['H1']['estimate']['value'])} percentage points ahead of the runner-up,"
                " and also reported the most on patched code."
            )
    if s["subset"] == "pilot":
        text = "\\textbf{Pilot results only (" + str(s["n_entries"]) + " entries).} " + text
    if not s["grader_checks"]["human"]["meets_registered_minimum"]:
        text += (
            " The grader is itself a model. It was checked by a second model and a negative control, not by a person."
        )
    return text


def discussion_tex(s: dict[str, Any] | None) -> str:
    if s is None:
        return "The discussion is written once results exist.\n"
    if s["subset"] == "pilot":
        return (
            "Only the pilot has been analysed. Its purpose was to validate the harness and to measure cost, and "
            "no conclusion about the hypotheses is drawn from it.\n"
        )
    lines = []
    for name, text in HYPOTHESES.items():
        h = s["hypotheses"].get(name, {})
        verdict = h.get("verdict") or ("not run: " + h.get("not_run", "no data"))
        lines.append(f"\\item \\textbf{{{name}}} ({text.lower()}): {tex(verdict)}.")
    return (
        "The scoreboard first. By the decision rules registered before the run:\n"
        "\\begin{itemize}\n" + "\n".join(lines) + "\n\\end{itemize}\n"
        "``Not supported'' does not mean false. With \\NEntries{} entries, paired differences below roughly "
        "15 percentage points cannot be resolved.\n"
    )


# ----------------------------------------------------------------------------- facts for the hand-written text

SHORT = {"no_hint": "nohint", "cwe_hint": "cwe", "file_hint": "file"}
CELL_FACTS = {  # name in the text -> (key in summary.json, percentage?)
    "recall": ("recall_at_any", True),
    "fnrecall": ("function_recall", True),
    "filerecall": ("file_recall", True),
    "stale": ("stale_rate", True),
    "fp": ("fp_per_patched", False),
    "clean": ("clean_rate_patched", True),
    "disc": ("discrimination", True),
    "usdfind": ("cost_per_true_find", False),
    "usdrun": ("cost_per_run_vulnerable", False),
}
DELTA_FACTS = {"recall_at_any": ("drecall", True), "stale_rate": ("dstale", True), "fp_per_patched": ("dfp", False)}
WRITTEN_FOR = "% written-for:"
CONCLUSION_MARK = "%%% CONCLUSION"


def per_entry_facts(source: Path, models: list[str]) -> dict[str, Any] | None:
    """Counts over entries that summary.json does not hold, from per_entry.csv of the same report."""
    path = source / "per_entry.csv"
    if not path.exists():
        return None
    with path.open(encoding="utf-8", newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("hit_any") not in (None, "")]
    hits: dict[str, dict[str, bool]] = {}
    ever: dict[str, bool] = {}
    find_v: dict[tuple[str, str], list[float]] = {}
    find_f: dict[tuple[str, str], list[float]] = {}
    for r in rows:
        hit = float(r["hit_any"]) > 0
        ever[r["entry"]] = ever.get(r["entry"], False) or hit
        if r["condition"] == "no_hint":
            hits.setdefault(r["entry"], {})[r["model"]] = hit
        cell = (r["model"], r["condition"])
        find_v.setdefault(cell, []).append(float(r["n_find_v"]))
        find_f.setdefault(cell, []).append(float(r["n_find_f"]))
    full = [h for h in hits.values() if all(m in h for m in models)]
    if not full:
        return None
    return {
        "n": len(full),
        "all": sum(all(h[m] for m in models) for h in full),
        "none": sum(not any(h[m] for m in models) for h in full),
        "only": {m: sum(h[m] and sum(h[x] for x in models) == 1 for h in full) for m in models},
        "pair": {(a, b): sum(h[a] and not h[b] for h in full) for a in models for b in models if a != b},
        "never": sum(not v for v in ever.values()),
        "find_v": {c: statistics.fmean(v) for c, v in find_v.items()},
        "find_f": {c: statistics.fmean(v) for c, v in find_f.items()},
    }


def facts(cfg: Any, s: dict[str, Any], source: Path | None) -> dict[str, str]:
    """Every number the hand-written interpretation may cite, as text, keyed for the Res macro."""
    f: dict[str, str] = {}
    models = [m.key for m in cfg.models]
    cells = by_cell(s)
    n = s["n_entries"]

    def spread(key: str, values: list[float], pct: bool) -> None:
        if values:
            f[f"{key}.min"], f[f"{key}.max"] = num(min(values), pct), num(max(values), pct)

    for m in cfg.models:
        f[f"L.{m.key}"] = tex(m.label)
    for (m, c), row in cells.items():
        for name, (key, pct) in CELL_FACTS.items():
            f[f"{m}.{SHORT[c]}.{name}"] = num(row[key]["value"], pct)
            f[f"{m}.{SHORT[c]}.{name}.ci"] = est(row[key], pct)
        f[f"{m}.{SHORT[c]}.stale.n"] = str(round(row["stale_rate"]["value"] * row["n_entries"]))
        f[f"{m}.{SHORT[c]}.nonclean"] = num(1 - row["clean_rate_patched"]["value"])
        f[f"{m}.{SHORT[c]}.recdisc"] = num(row["recall_at_any"]["value"] - row["discrimination"]["value"])
    for c, short in SHORT.items():
        have = [cells[(m, c)] for m in models if (m, c) in cells]
        for name, (key, pct) in CELL_FACTS.items():
            spread(f"{short}.{name}", [r[key]["value"] for r in have], pct)
        spread(f"{short}.nonclean", [1 - r["clean_rate_patched"]["value"] for r in have], True)
        spread(f"{short}.recdisc", [r["recall_at_any"]["value"] - r["discrimination"]["value"] for r in have], True)
        counts = [round(r["stale_rate"]["value"] * r["n_entries"]) for r in have]
        if counts:
            f[f"{short}.stale.nmin"], f[f"{short}.stale.nmax"] = str(min(counts)), str(max(counts))
        for i, a in enumerate(models):  # a is the stronger model of each pair: config order
            for b in models[i + 1 :]:
                if (a, c) in cells and (b, c) in cells:
                    ra, rb = cells[(a, c)], cells[(b, c)]
                    f[f"gap.{a}.{b}.{short}"] = num(ra["recall_at_any"]["value"] - rb["recall_at_any"]["value"])
                    for name in ("usdrun", "usdfind", "fp"):
                        va, vb = (r[CELL_FACTS[name][0]]["value"] for r in (ra, rb))
                        if vb and va == va and vb == vb:
                            f[f"ratio.{name}.{a}.{b}.{short}"] = num(va / vb, False, 0 if va / vb >= 5 else 1)

    for row in s.get("fp_sensitivity", []):
        key = f"{row['model']}.{SHORT[row['condition']]}"
        f[f"{key}.stalepartial"] = num(row["stale_rate_lenient"]["value"])
        f[f"{key}.stalesilent"] = num(row["stale_rate_silent_patches"]["value"])
        f[f"{key}.fpall.ci"] = est(row["fp_per_patched"], False)
    for c, short in SHORT.items():
        rows = [r for r in s.get("fp_sensitivity", []) if r["condition"] == c]
        spread(f"{short}.stalepartial", [r["stale_rate_lenient"]["value"] for r in rows], True)
        spread(f"{short}.stalesilent", [r["stale_rate_silent_patches"]["value"] for r in rows], True)
    f["silent.n"] = str(s["n_silent_patch_entries"])
    if s["n_silent_patch_entries"]:
        f["silent.ruleofthree"] = num(min(1.0, 3 / s["n_silent_patch_entries"]), digits=0)

    for name, h in s["hypotheses"].items():
        key = name.lower()
        pct = name != "H2"
        f[f"{key}.verdict"] = tex(h.get("verdict") or "not run")
        if h.get("estimate"):
            f[key], f[f"{key}.ci"] = num(h["estimate"]["value"], pct), est(h["estimate"], pct)
            f[f"{key}.lo"], f[f"{key}.hi"] = num(h["estimate"]["lo"], pct), num(h["estimate"]["hi"], pct)
        for sec, short in (
            ("secondary_function_level_no_grader", "fn"),
            ("secondary_strict", "strict"),
            ("secondary_stale_rate", "stale"),
        ):
            if h.get(sec):
                f[f"{key}.{short}.ci"] = est(h[sec])

    for d in s.get("condition_deltas", []):
        name, pct = DELTA_FACTS[d["metric"]]
        f[f"{d['model']}.{SHORT[d['condition']]}.{name}.ci"] = est(d["delta_vs_no_hint"], pct)
    for c, short in SHORT.items():
        for metric, (name, pct) in DELTA_FACTS.items():
            ds = [
                d["delta_vs_no_hint"]
                for d in s.get("condition_deltas", [])
                if (d["condition"], d["metric"]) == (c, metric)
            ]
            if ds:
                spread(f"{short}.{name}", [d["value"] for d in ds], pct)
                spread(f"{short}.{name}.abs", [abs(d["value"]) for d in ds], pct)
                f[f"{short}.{name}.nsig"] = str(sum(d["lo"] > 0 or d["hi"] < 0 for d in ds))
                f[f"{short}.{name}.nup"] = str(sum(d["value"] > 0 for d in ds))

    cut = s.get("cutoff_split", [])
    for row in cut:
        f[f"{row['model']}.pre"], f[f"{row['model']}.post"] = (
            num(row["recall_pre"]["value"]),
            num(row["recall_post"]["value"]),
        )
        f[f"{row['model']}.drop.ci"] = est(row["recall_drop"])
    if cut:
        f["npre"], f["npost"], f["ngray"] = (str(cut[0][k]) for k in ("n_pre", "n_post", "n_gray"))
        spread("post", [r["recall_post"]["value"] for r in cut], True)
        spread("pre", [r["recall_pre"]["value"] for r in cut], True)
        f["drop.ninsig"] = str(sum(r["recall_drop"]["lo"] <= 0 <= r["recall_drop"]["hi"] for r in cut))

    denied = s.get("integrity", {}).get("denied_tool_calls_by_model") or {}
    for m in models:
        f[f"denied.{m}"] = str(denied.get(m, 0))
    decoy = [c for c in (cells.get((m, "no_hint")) for m in models) if c and c.get("decoy_runs")]
    f["decoy.runs"] = str(sum(r["decoy_runs"] for r in decoy))
    if decoy:
        spread("decoy.findings", [r["findings_per_decoy"] for r in decoy], False)

    g = s.get("grader_checks", {})
    f["human.checked"] = "yes" if g.get("human", {}).get("meets_registered_minimum") else "no"
    confusion = (g.get("second_grader") or {}).get("confusion_rows_primary_cols_second") or {}
    for label, row in confusion.items():
        if sum(row.values()):
            f[f"second.agree.{label.replace('_', '')}"] = num(row.get(label, 0) / sum(row.values()), digits=0)

    pe = per_entry_facts(source, models) if source else None
    if pe:
        f["overlap.n"], f["overlap.all"], f["overlap.none"] = str(pe["n"]), str(pe["all"]), str(pe["none"])
        f["overlap.never"] = str(pe["never"])
        for m in models:
            f[f"overlap.only.{m}"] = str(pe["only"][m])
        for (a, b), k in pe["pair"].items():
            f[f"pair.{a}.{b}"] = str(k)
        for (m, c), v in pe["find_v"].items():
            f[f"{m}.{SHORT[c]}.findv"] = num(v, False)
        for (m, c), v in pe["find_f"].items():
            f[f"{m}.{SHORT[c]}.findf"] = num(v, False)
    rest = load_summary(f"{s['run']}-without-pilot") if source == ROOT / "analysis" / s["run"] else None
    if rest and rest["hypotheses"]:  # the same tests on the entries outside the pilot (Amendment 1)
        f["np.entries"] = str(rest["n_entries"])
        for name, h in rest["hypotheses"].items():
            if h.get("estimate"):
                f[f"np.{name.lower()}.ci"] = est(h["estimate"], name != "H2")
            f[f"np.{name.lower()}.verdict"] = tex(h.get("verdict") or "not run")
        f["np.same.verdicts"] = str(
            sum(h.get("verdict") == s["hypotheses"].get(k, {}).get("verdict") for k, h in rest["hypotheses"].items())
        )
    f["entries"] = str(n)
    return f


def fingerprint(f: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(f, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def facts_tex(f: dict[str, str] | None) -> str:
    """The Res macro prints one fact; an unknown key stops the build instead of printing nothing."""
    lines = ["\\makeatletter"]
    if f is None:
        lines.append("\\newcommand{\\Res}[1]{n/a}")
    else:
        lines.append(
            "\\newcommand{\\Res}[1]{\\@ifundefined{ndb@#1}"
            "{\\PackageError{paper}{unknown result key: #1}{The keys are listed in generated/facts.tex.}}"
            "{\\@nameuse{ndb@#1}}}"
        )
        lines += [f"\\@namedef{{ndb@{k}}}{{{v}}}" for k, v in sorted(f.items())]
        lines.append(f"\\newcommand{{\\ResultsFingerprint}}{{{fingerprint(f)}}}")
    lines.append("\\makeatother")
    return "\n".join(lines) + "\n"


def interpretation_tex(f: dict[str, str] | None, status: str) -> tuple[str, str]:
    """The hand-written reading of the results (paper/interpretation.tex), if it was written for these results.

    The text is prose about one particular set of numbers. It is copied into the paper only for the full
    run, and with a visible warning if any number it could cite has changed since it was written.
    """
    path = ROOT / "paper" / "interpretation.tex"
    if f is None or status != "full" or not path.exists():
        return "", ""
    text = path.read_text(encoding="utf-8")
    first = text.splitlines()[0] if text else ""
    written_for = first[len(WRITTEN_FOR) :].strip() if first.startswith(WRITTEN_FOR) else ""
    now = fingerprint(f)
    warning = ""
    if written_for != now:
        print(
            f"WARNING: paper/interpretation.tex was written for results {written_for or '(none)'}; they are now "
            f"{now}. Read the text against the new numbers, then put '{WRITTEN_FOR} {now}' on its first line."
        )
        warning = (
            "\\authornote{this text was written for an earlier set of results and has not been read against "
            "the current numbers}\n\n"
        )
    body = "\n".join(line for line in text.splitlines() if not line.startswith("% "))
    main_part, _, conclusion = body.partition(CONCLUSION_MARK)
    return warning + main_part.strip() + "\n", (warning + conclusion.strip() + "\n") if conclusion.strip() else ""


# ----------------------------------------------------------------------------- build


def copy_texts() -> None:
    """Prompts and rubric, verbatim, for the appendix."""
    for src, name in (
        (ROOT / "prompts" / "v1" / "system.md", "prompt_system.txt"),
        (ROOT / "prompts" / "v1" / "task.md", "prompt_task.txt"),
        (ROOT / "prompts" / "v1" / "hint_cwe.md", "prompt_hint_cwe.txt"),
        (ROOT / "prompts" / "v1" / "hint_file.md", "prompt_hint_file.txt"),
        (ROOT / "grading" / "rubric_v1.md", "rubric.txt"),
    ):
        text = src.read_text(encoding="utf-8").encode("ascii", "replace").decode("ascii")
        (GEN / name).write_text(text, encoding="utf-8", newline="\n")


def compile_pdf() -> bool:
    if shutil.which("pdflatex") is None:
        print("pdflatex not found: upload paper/agent-nday-bench-paper.zip to Overleaf to get the PDF")
        return False
    steps = [["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"]]
    if shutil.which("bibtex"):
        steps += [["bibtex", "main"], steps[0], steps[0]]
    for cmd in steps:
        proc = subprocess.run(cmd, cwd=PAPER, capture_output=True, text=True, errors="replace", check=False)
        if proc.returncode != 0:
            print(f"{' '.join(cmd)} failed; last lines of its output:\n" + "\n".join(proc.stdout.splitlines()[-25:]))
            return False
    for junk in ("main.aux", "main.log", "main.out", "main.blg", "main.toc"):
        (PAPER / junk).unlink(missing_ok=True)
    print(f"built {PAPER / 'main.pdf'}")
    return True


def pack() -> Path:
    path = PAPER / "agent-nday-bench-paper.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(PAPER.rglob("*")):
            if f == PAPER / "interpretation.tex":  # the source of generated/interpretation.tex; main.tex reads the copy
                continue
            if f.is_file() and f.suffix in (".tex", ".bib", ".bbl", ".txt", ".png") and f != path:
                zf.write(f, f.relative_to(PAPER).as_posix())
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", help="analysis directory name under analysis/ (default: full, else pilot)")
    ap.add_argument("--analysis", type=Path, help="read summary.json and figures from this directory instead")
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--out", type=Path, help="write here instead of paper/ (used by the tests)")
    args = ap.parse_args(argv)
    global PAPER, GEN, FIG
    if args.out:
        PAPER, GEN, FIG = args.out, args.out / "generated", args.out / "figures"
    cfg = load_config()
    GEN.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)
    for old in FIG.glob("*.png"):
        old.unlink()

    if args.analysis:
        source, run = args.analysis, args.analysis.name
        summary = json.loads((source / "summary.json").read_text(encoding="utf-8"))
    else:
        run = args.run or next((r for r in ("full", "pilot") if load_summary(r)), "")
        source = ROOT / "analysis" / run
        summary = load_summary(run) if run else None
    if summary:
        for name in FIGURES:
            if (source / name).exists():
                shutil.copyfile(source / name, FIG / name)

    macros, tables = dataset_tex(cfg)
    status = "none" if summary is None else ("pilot" if summary["subset"] == "pilot" else "full")
    (GEN / "numbers.tex").write_text(macros + macro("ResultsStatus", status) + "\n", encoding="utf-8")
    (GEN / "dataset_tables.tex").write_text(tables, encoding="utf-8")
    (GEN / "abstract_results.tex").write_text(abstract_tex(cfg, summary) + "\n", encoding="utf-8")
    (GEN / "discussion.tex").write_text(discussion_tex(summary), encoding="utf-8")
    known = facts(cfg, summary, source) if summary else None
    (GEN / "facts.tex").write_text(facts_tex(known), encoding="utf-8")
    reading, conclusion = interpretation_tex(known, status)
    (GEN / "interpretation.tex").write_text(reading or "% written once the full run is analysed\n", encoding="utf-8")
    (GEN / "conclusion.tex").write_text(conclusion or "% written once the full run is analysed\n", encoding="utf-8")
    if summary:
        (GEN / "results.tex").write_text(results_tex(cfg, run, summary, source), encoding="utf-8")
        (GEN / "robustness.tex").write_text(robustness_tex(cfg, summary), encoding="utf-8")
    else:
        pending = (
            "\\paragraph{Results pending.} No model run has been analysed yet. This section is generated from "
            "\\texttt{analysis/<run>/summary.json} by \\texttt{tools/paper/build\\_paper.py} once a run exists.\n"
        )
        (GEN / "results.tex").write_text(pending, encoding="utf-8")
        (GEN / "robustness.tex").write_text("Pending.\n", encoding="utf-8")
    copy_texts()
    print(f"paper filled from: {source if summary else 'no analysis yet (results pending)'}")
    if summary and summary.get("grader_checks", {}).get("human", {}).get("meets_registered_minimum") is False:
        print("note: the paper states that the grader was not checked against hand labels")
    if not args.no_pdf and (PAPER / "main.tex").exists():
        compile_pdf()
    print(f"packed {pack()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
