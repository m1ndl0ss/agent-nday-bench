# Sampling frame and screening record

| File | Content |
|---|---|
| `candidates.jsonl` | every GitHub-reviewed OSV advisory whose package is in scope (`data/scope.yaml`), 1,508 rows: ids, package, versions, severity, CWE, dates, one-line summary, references, fix commit references. No advisory free text. |
| `screened.jsonl` | the seeded order and the outcome of mechanical screening for every candidate that passed the frame filters, including the chosen fix commit and its file-level diff |
| `osv_other_known.json` | cached OSV answers used for `other_known_vulns` |

Rebuild with `tools/dataset/mine_osv.py` and `tools/dataset/screen.py`.
OSV changes daily, so a rebuild on another day gives a different frame; this
directory is the frame of 2026-12-16 that the dataset was drawn from.

Source: OSV and the GitHub Advisory Database, CC-BY 4.0.
