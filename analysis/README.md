# analysis/

`python analyze.py --pilot` or `--full` writes one directory per run here:

| File | Content |
|---|---|
| `results_table.md`, `results_table.csv` | every metric per model and condition with 95% bootstrap intervals |
| `hypotheses.md` | the pre-registered tests H1 to H5, the cutoff split, hint deltas, false-positive sensitivity analyses, integrity checks |
| `per_entry.csv` | entry-level outcomes per model and condition, for exploratory work |
| `summary.json` | everything above in machine-readable form |
| `fig1_recall_vs_false_positives.(png|svg)` | recall against false positives per patched snapshot, one dot per model |
| `fig2_recall_by_condition.(png|svg)` | recall per model under the three hint conditions |
| `fig3_cutoff_split.(png|svg)` | recall before and after each model's training cutoff |

The code is in `ndaybench/metrics.py`, `stats.py`, `report.py` and
`charts.py`. Nothing in this directory is produced until a run has been
executed and graded; no results exist in the repository at `prereg-v1`.
