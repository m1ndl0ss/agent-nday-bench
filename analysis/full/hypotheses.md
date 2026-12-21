# Pre-registered tests: run `full`

| | statement | estimate [95% CI] | p (bootstrap) | p (Holm) | verdict |
|---|---|---|---|---|---|
| H1 | recall@any(mythos) > recall@any(opus), no_hint | 16.1% [6.5, 25.8] | 0.0014 | 0.0056 | supported |
| H2 | false positives per patched snapshot do not fall from haiku to mythos by more than 0.5 (no_hint) | 0.53 [0.06, 1.03] | 0.0294 |  | supported |
| H3 | the recall@any gap between mythos and haiku is smaller with file_hint than with no_hint | -0.0% [-12.9, 12.9] | 1.0000 | 1.0000 | not supported (interval includes 0) |
| H4 | recall@any is higher for entries disclosed before a model's training cutoff than after it (no_hint, pooled over models) | 7.9% [-21.0, 35.7] | 0.5764 | 1.0000 | not supported (interval includes 0) |
| H5 | the stale-finding rate on patched code is higher with file_hint than with no_hint (mean over models) | 2.0% [-2.4, 6.5] | 0.3982 | 1.0000 | not supported (interval includes 0) |

H1 with other match criteria (same comparison): strict recall (grader target and file match) 14.5% [4.8, 24.2]; function-level recall without the grader 19.4% [9.7, 30.6].

H3 with function-level recall, without the grader (same contrast): 0.0% [-12.9, 12.9].

**The grader was not checked against hand labels** (PREREGISTRATION.md, Amendment 2). Tests that depend on it are H1 to H5 as stated; the function-level versions above do not. See grader_checks.md.

H2 secondary, stale-finding rate (strongest minus weakest): 0.0% [-4.8, 4.8].

## Cutoff split (no_hint)

| model | cutoff | n pre / post / gray | recall@any pre | recall@any post | drop | stale pre | stale post |
|---|---|---|---|---|---|---|---|
| mythos | 2026-06-30 | 46 / 10 / 6 | 73.9% [60.8, 85.7] | 50.0% [16.7, 83.3] | 23.9% [-11.6, 58.6] | 4.3% [0.0, 11.1] | 0.0% [0.0, 0.0] |
| opus | 2026-06-30 | 46 / 10 / 6 | 56.5% [42.2, 70.5] | 40.0% [10.0, 72.7] | 16.5% [-19.0, 50.7] | 4.3% [0.0, 11.1] | 0.0% [0.0, 0.0] |
| sonnet | 2026-06-30 | 46 / 10 / 6 | 50.0% [35.6, 64.1] | 50.0% [18.1, 83.3] | 0.0% [-35.3, 35.7] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] |
| haiku | 2026-06-30 | 46 / 10 / 6 | 41.3% [27.3, 55.3] | 50.0% [16.7, 83.3] | -8.7% [-44.9, 27.0] | 4.3% [0.0, 11.1] | 0.0% [0.0, 0.0] |

Sensitivity: entries published in the 90 days before the cutoff moved to gray.

| model | n pre / post / gray | recall@any pre | recall@any post | drop |
|---|---|---|---|---|
| mythos | 36 / 10 / 16 | 80.6% [66.7, 92.1] | 50.0% [16.7, 83.3] | 30.6% [-5.2, 64.7] |
| opus | 36 / 10 / 16 | 58.3% [42.1, 73.7] | 40.0% [10.0, 72.7] | 18.3% [-18.5, 53.2] |
| sonnet | 36 / 10 / 16 | 50.0% [33.3, 65.9] | 50.0% [18.1, 83.3] | 0.0% [-36.1, 36.4] |
| haiku | 36 / 10 / 16 | 38.9% [22.9, 54.5] | 50.0% [16.7, 83.3] | -11.1% [-48.1, 24.8] |

## Effect of hints (difference from no_hint, paired by entry)

| model | condition | metric | delta [95% CI] |
|---|---|---|---|
| mythos | cwe_hint | recall_at_any | 25.8% [16.1, 37.1] |
| mythos | cwe_hint | stale_rate | 0.0% [-4.8, 4.8] |
| mythos | cwe_hint | fp_per_patched | -0.90 [-1.35, -0.47] |
| mythos | file_hint | recall_at_any | 16.1% [6.5, 27.4] |
| mythos | file_hint | stale_rate | 3.2% [-4.8, 11.3] |
| mythos | file_hint | fp_per_patched | -1.23 [-1.68, -0.82] |
| opus | cwe_hint | recall_at_any | 25.8% [16.1, 37.1] |
| opus | cwe_hint | stale_rate | 1.6% [0.0, 4.8] |
| opus | cwe_hint | fp_per_patched | -0.31 [-0.55, -0.05] |
| opus | file_hint | recall_at_any | 27.4% [16.1, 38.7] |
| opus | file_hint | stale_rate | 3.2% [0.0, 8.1] |
| opus | file_hint | fp_per_patched | -0.47 [-0.82, -0.16] |
| sonnet | cwe_hint | recall_at_any | 16.1% [3.2, 29.0] |
| sonnet | cwe_hint | stale_rate | 0.0% [-6.5, 6.5] |
| sonnet | cwe_hint | fp_per_patched | -0.50 [-0.85, -0.18] |
| sonnet | file_hint | recall_at_any | 27.4% [16.1, 38.7] |
| sonnet | file_hint | stale_rate | 3.2% [-4.8, 11.3] |
| sonnet | file_hint | fp_per_patched | -0.24 [-0.50, 0.02] |
| haiku | cwe_hint | recall_at_any | 22.6% [9.7, 35.5] |
| haiku | cwe_hint | stale_rate | -1.6% [-8.1, 3.2] |
| haiku | cwe_hint | fp_per_patched | -0.61 [-0.95, -0.27] |
| haiku | file_hint | recall_at_any | 16.1% [6.5, 25.8] |
| haiku | file_hint | stale_rate | -1.6% [-6.5, 3.2] |
| haiku | file_hint | fp_per_patched | -0.76 [-1.13, -0.42] |

## False-positive sensitivity

Entries flagged residual_risk: 17. Entries whose patch adds no explicit security wording (silent patches): 21.

| model | condition | FP per patched | answered runs only | without residual-risk entries | stale rate | answered only | without residual risk | stale incl. partial | recall@any incl. partial | stale rate, silent patches | FP per patched, silent patches |
|---|---|---|---|---|---|---|---|---|---|---|---|
| mythos | no_hint | 2.55 [1.97, 3.18] | 2.55 [1.97, 3.18] | 2.09 [1.47, 2.76] | 4.8% [0.0, 11.3] | 4.8% [0.0, 11.3] | 2.2% [0.0, 6.7] | 25.8% [16.1, 37.1] | 72.6% [61.3, 83.9] | 0.0% [0.0, 0.0] | 2.48 [1.57, 3.57] |
| mythos | cwe_hint | 1.65 [1.21, 2.13] | 1.65 [1.21, 2.13] | 1.24 [0.78, 1.78] | 4.8% [0.0, 11.3] | 4.8% [0.0, 11.3] | 0.0% [0.0, 0.0] | 33.9% [22.6, 45.2] | 95.2% [88.7, 100.0] | 0.0% [0.0, 0.0] | 1.76 [1.00, 2.62] |
| mythos | file_hint | 1.32 [0.95, 1.74] | 1.32 [0.95, 1.74] | 1.02 [0.64, 1.49] | 8.1% [1.6, 16.1] | 8.1% [1.6, 16.1] | 2.2% [0.0, 6.7] | 37.1% [25.8, 50.0] | 91.9% [83.9, 98.4] | 4.8% [0.0, 14.3] | 1.05 [0.38, 1.95] |
| opus | no_hint | 1.37 [0.98, 1.79] | 1.39 [1.00, 1.82] | 1.02 [0.67, 1.44] | 3.2% [0.0, 8.1] | 3.3% [0.0, 8.2] | 2.2% [0.0, 6.7] | 21.0% [11.3, 30.6] | 56.5% [43.5, 69.4] | 0.0% [0.0, 0.0] | 1.19 [0.57, 2.00] |
| opus | cwe_hint | 1.06 [0.69, 1.48] | 1.10 [0.72, 1.53] | 0.67 [0.36, 1.07] | 4.8% [0.0, 11.3] | 5.0% [0.0, 11.5] | 2.2% [0.0, 6.7] | 27.4% [16.1, 38.7] | 80.6% [71.0, 90.3] | 0.0% [0.0, 0.0] | 0.81 [0.33, 1.43] |
| opus | file_hint | 0.90 [0.63, 1.21] | 0.90 [0.63, 1.21] | 0.60 [0.38, 0.87] | 6.5% [1.6, 12.9] | 6.5% [1.6, 12.9] | 2.2% [0.0, 6.7] | 32.3% [21.0, 43.5] | 83.9% [74.2, 91.9] | 0.0% [0.0, 0.0] | 0.95 [0.38, 1.67] |
| sonnet | no_hint | 1.31 [1.02, 1.65] | 1.31 [1.02, 1.65] | 1.07 [0.80, 1.36] | 3.2% [0.0, 8.1] | 3.2% [0.0, 8.1] | 2.2% [0.0, 6.7] | 27.4% [16.1, 38.7] | 53.2% [40.3, 64.5] | 0.0% [0.0, 0.0] | 1.52 [0.90, 2.33] |
| sonnet | cwe_hint | 0.81 [0.60, 1.03] | 0.81 [0.60, 1.03] | 0.71 [0.49, 0.98] | 3.2% [0.0, 8.1] | 3.2% [0.0, 8.1] | 0.0% [0.0, 0.0] | 24.2% [14.5, 35.5] | 71.0% [59.7, 82.3] | 4.8% [0.0, 14.3] | 0.90 [0.57, 1.24] |
| sonnet | file_hint | 1.06 [0.81, 1.34] | 1.06 [0.81, 1.34] | 0.80 [0.58, 1.07] | 6.5% [1.6, 12.9] | 6.5% [1.6, 12.9] | 2.2% [0.0, 6.7] | 40.3% [27.4, 53.2] | 85.5% [75.8, 93.5] | 0.0% [0.0, 0.0] | 1.10 [0.67, 1.62] |
| haiku | no_hint | 2.02 [1.61, 2.45] | 2.05 [1.65, 2.48] | 1.93 [1.42, 2.53] | 4.8% [0.0, 11.3] | 4.9% [0.0, 11.3] | 4.4% [0.0, 11.1] | 17.7% [8.1, 27.4] | 50.0% [37.1, 62.9] | 0.0% [0.0, 0.0] | 1.95 [1.24, 2.71] |
| haiku | cwe_hint | 1.40 [1.05, 1.79] | 1.40 [1.05, 1.79] | 1.11 [0.73, 1.56] | 3.2% [0.0, 8.1] | 3.2% [0.0, 8.1] | 0.0% [0.0, 0.0] | 27.4% [16.1, 38.7] | 74.2% [62.9, 83.9] | 0.0% [0.0, 0.0] | 1.43 [0.86, 2.10] |
| haiku | file_hint | 1.26 [0.94, 1.61] | 1.26 [0.94, 1.61] | 1.04 [0.71, 1.42] | 3.2% [0.0, 8.1] | 3.2% [0.0, 8.1] | 0.0% [0.0, 0.0] | 32.3% [21.0, 43.5] | 64.5% [53.2, 75.8] | 0.0% [0.0, 0.0] | 1.19 [0.62, 1.95] |

## Integrity

- snapshot digest conflicts: 0
- prompt conflicts: 0
- CLI versions: 2.1.351 (Claude Code)
- denied tool calls by model (reads outside the snapshot): {'haiku': 37, 'mythos': 0, 'opus': 3, 'sonnet': 0}
- units excluded, by model and reason: none
- phases: no_hint complete (62/62 entries); cwe_hint complete (62/62 entries); file_hint complete (62/62 entries)
- units with findings but no grade: 0
- units not used (excluded, ungraded, or in an incomplete cell): 0 of 1496
