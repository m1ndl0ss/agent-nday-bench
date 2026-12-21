"""The paper is filled from files: check that the generator states what the files say."""

import importlib.util
import json
import re
import subprocess
import sys

import pytest

from ndaybench.config import REPO_ROOT, load_config
from ndaybench.grading.pipeline import grade_run
from ndaybench.report import analyse
from ndaybench.runner import Runner, RunOptions
from ndaybench.store import RunStore

SCRIPT = REPO_ROOT / "tools" / "paper" / "build_paper.py"


def build(*args: str) -> str:
    proc = subprocess.run([sys.executable, str(SCRIPT), "--no-pdf", *args], capture_output=True, text=True, check=True)
    return proc.stdout


def test_without_results_the_paper_says_pending(tmp_path):
    build("--run", "no-such-run", "--out", str(tmp_path / "p"))
    gen = tmp_path / "p" / "generated"
    assert "pending" in (gen / "results.tex").read_text(encoding="utf-8").lower()
    assert "no number in it comes from a model run" in (gen / "abstract_results.tex").read_text(encoding="utf-8")
    numbers = (gen / "numbers.tex").read_text(encoding="utf-8")
    rows = [json.loads(line) for line in (REPO_ROOT / "data" / "cves.jsonl").open(encoding="utf-8")]
    assert f"\\newcommand{{\\NEntries}}{{{len(rows)}}}" in numbers
    assert f"\\newcommand{{\\NResidual}}{{{sum(r['residual_risk'] for r in rows)}}}" in numbers
    assert "\\newcommand{\\ResultsStatus}{none}" in numbers
    # every entry is listed in the appendix, and the prompts are the registered ones
    table = (gen / "entries_table.tex").read_text(encoding="utf-8")
    assert all(r["id"] in table for r in rows)
    assert (gen / "prompt_system.txt").read_text(encoding="utf-8").strip() == (
        REPO_ROOT / "prompts" / "v1" / "system.md"
    ).read_text(encoding="utf-8").strip()
    assert (tmp_path / "p" / "agent-nday-bench-paper.zip").exists()
    # no results: the text written about the full run stays out, and its numbers print as missing
    assert "\\section" not in (gen / "interpretation.tex").read_text(encoding="utf-8")
    assert "\\section" not in (gen / "conclusion.tex").read_text(encoding="utf-8")
    assert "\\newcommand{\\Res}[1]{n/a}" in (gen / "facts.tex").read_text(encoding="utf-8")


def test_results_in_the_paper_are_the_numbers_of_the_analysis(synth, tmp_path):
    cfg = synth["cfg"]
    opts = RunOptions(profile="pilot", conditions=["no_hint"])
    Runner(cfg, opts, synth["entries"], synth["decoys"], synth["results"]).run()
    store = RunStore("pilot", synth["results"])
    assert grade_run(cfg, store, targets={t.id: t for t in synth["entries"]}) == 0
    analysis = tmp_path / "analysis"
    result = analyse(cfg, store, analysis, "pilot", synth["entries"])
    build("--analysis", str(analysis), "--out", str(tmp_path / "p"))
    gen = tmp_path / "p" / "generated"
    text = (gen / "results.tex").read_text(encoding="utf-8")
    abstract = (gen / "abstract_results.tex").read_text(encoding="utf-8")
    # pilot numbers are announced as pilot numbers, everywhere they appear
    assert "come from the \\emph{pilot}" in text and "Pilot results only" in abstract
    # the recall of every model appears as computed
    for row in result["summary"]["table"]:
        if row["condition"] == "no_hint":
            assert f"{row['recall_at_any']['value'] * 100:.1f}" in text
    # nobody labelled anything: the paper has to say so in the results and in the abstract
    assert "was not checked against hand labels" in text and "not by a person" in abstract
    # conditions that were not run are named, and their tests are reported as not run
    assert "not run to the end" in text and "not run:" in text
    assert "\\newcommand{\\ResultsStatus}{pilot}" in (gen / "numbers.tex").read_text(encoding="utf-8")
    # the reading of the full run is not printed next to pilot numbers
    assert "\\paragraph" not in (gen / "interpretation.tex").read_text(encoding="utf-8")
    facts = (gen / "facts.tex").read_text(encoding="utf-8")
    row = next(r for r in result["summary"]["table"] if r["condition"] == "no_hint")
    assert f"\\@namedef{{ndb@{row['model']}.nohint.recall}}{{{row['recall_at_any']['value'] * 100:.1f}}}" in facts


def builder():
    spec = importlib.util.spec_from_file_location("build_paper", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_written_interpretation_belongs_to_the_results_it_is_printed_with(tmp_path):
    source = REPO_ROOT / "analysis" / "full"
    if not (source / "summary.json").exists():
        pytest.skip("no full run in this checkout")
    b = builder()
    summary = json.loads((source / "summary.json").read_text(encoding="utf-8"))
    facts = b.facts(load_config(), summary, source)
    text = (REPO_ROOT / "paper" / "interpretation.tex").read_text(encoding="utf-8")
    # every number in the text is looked up, and every key it looks up exists
    used = set(re.findall(r"\\Res\{([^}]*)\}", "\n".join(ln for ln in text.splitlines() if not ln.startswith("% "))))
    assert used and not used - set(facts)
    prose = re.sub(
        r"\\(Res|ref|code)\{[^}]*\}", "", "\n".join(ln for ln in text.splitlines() if not ln.startswith("%"))
    )
    assert not re.findall(
        r"\d",
        prose.replace("5.5", "")
        .replace("H1", "")
        .replace("H2", "")
        .replace("H3", "")
        .replace("H4", "")
        .replace("H5", ""),
    ), "a number typed by hand"
    # the text was read against exactly these results
    assert text.splitlines()[0] == f"{b.WRITTEN_FOR} {b.fingerprint(facts)}"
    reading, conclusion = b.interpretation_tex(facts, "full")
    assert "authornote" not in reading + conclusion and "\\section{Conclusion}" in conclusion
    # one changed number, and the paper says the text is out of date; pilot numbers never get the text
    changed = dict(facts, **{"mythos.nohint.recall": "0.0"})
    assert "written for an earlier set of results" in b.interpretation_tex(changed, "full")[0]
    assert b.interpretation_tex(facts, "pilot") == ("", "")
    # an unknown key stops LaTeX, it does not print an empty space
    assert "unknown result key" in b.facts_tex(facts)
