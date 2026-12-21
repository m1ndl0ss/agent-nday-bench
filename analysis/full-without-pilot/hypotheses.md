# Pre-registered tests: run `full`

| | statement | estimate [95% CI] | p (bootstrap) | p (Holm) | verdict |
|---|---|---|---|---|---|
| H1 | recall@any(mythos) > recall@any(opus), no_hint | 15.4% [5.8, 25.0] | 0.0001 | 0.0004 | supported |
| H2 | false positives per patched snapshot do not fall from haiku to mythos by more than 0.5 (no_hint) | 0.52 [-0.04, 1.10] | 0.0680 |  | supported |
| H3 | the recall@any gap between mythos and haiku is smaller with file_hint than with no_hint | -7.7% [-21.2, 5.8] | 0.2878 | 0.8634 | not supported (interval includes 0) |
| H4 | recall@any is higher for entries disclosed before a model's training cutoff than after it (no_hint, pooled over models) | 12.3% [-18.8, 41.6] | 0.4091 | 0.8634 | not supported (interval includes 0) |
| H5 | the stale-finding rate on patched code is higher with file_hint than with no_hint (mean over models) | 1.9% [-2.9, 7.2] | 0.4568 | 0.8634 | not supported (interval includes 0) |

H1 with other match criteria (same comparison): strict recall (grader target and file match) 15.4% [5.8, 25.0]; function-level recall without the grader 19.2% [9.6, 30.8].

H3 with function-level recall, without the grader (same contrast): -5.8% [-19.2, 5.8].

**The grader was not checked against hand labels** (PREREGISTRATION.md, Amendment 2). Tests that depend on it are H1 to H5 as stated; the function-level versions above do not. See grader_checks.md.

H2 secondary, stale-finding rate (strongest minus weakest): 0.0% [-5.8, 5.8].

## Cutoff split (no_hint)

| model | cutoff | n pre / post / gray | recall@any pre | recall@any post | drop | stale pre | stale post |
|---|---|---|---|---|---|---|---|
| mythos | 2026-06-30 | 38 / 8 / 6 | 73.7% [59.0, 87.2] | 50.0% [12.5, 85.8] | 23.7% [-16.9, 64.3] | 5.3% [0.0, 13.3] | 0.0% [0.0, 0.0] |
| opus | 2026-06-30 | 38 / 8 / 6 | 57.9% [41.9, 73.5] | 37.5% [0.0, 75.0] | 20.4% [-19.3, 59.0] | 5.3% [0.0, 13.5] | 0.0% [0.0, 0.0] |
| sonnet | 2026-06-30 | 38 / 8 / 6 | 57.9% [42.1, 73.5] | 50.0% [14.3, 85.7] | 7.9% [-33.3, 48.8] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] |
| haiku | 2026-06-30 | 38 / 8 / 6 | 47.4% [31.4, 63.2] | 50.0% [14.3, 85.7] | -2.6% [-43.3, 37.5] | 5.3% [0.0, 13.5] | 0.0% [0.0, 0.0] |

Sensitivity: entries published in the 90 days before the cutoff moved to gray.

| model | n pre / post / gray | recall@any pre | recall@any post | drop |
|---|---|---|---|---|
| mythos | 29 / 8 / 15 | 79.3% [63.3, 93.1] | 50.0% [12.5, 85.8] | 29.3% [-12.2, 70.3] |
| opus | 29 / 8 / 15 | 62.1% [43.5, 80.0] | 37.5% [0.0, 75.0] | 24.6% [-16.4, 64.1] |
| sonnet | 29 / 8 / 15 | 62.1% [43.8, 80.0] | 50.0% [14.3, 85.7] | 12.1% [-30.0, 53.3] |
| haiku | 29 / 8 / 15 | 48.3% [29.6, 66.7] | 50.0% [14.3, 85.7] | -1.7% [-43.8, 40.0] |

## Effect of hints (difference from no_hint, paired by entry)

| model | condition | metric | delta [95% CI] |
|---|---|---|---|
| mythos | cwe_hint | recall_at_any | 28.8% [17.3, 40.4] |
| mythos | cwe_hint | stale_rate | 0.0% [-5.8, 5.8] |
| mythos | cwe_hint | fp_per_patched | -0.98 [-1.50, -0.50] |
| mythos | file_hint | recall_at_any | 19.2% [7.7, 30.8] |
| mythos | file_hint | stale_rate | 1.9% [-5.8, 9.6] |
| mythos | file_hint | fp_per_patched | -1.21 [-1.71, -0.75] |
| opus | cwe_hint | recall_at_any | 25.0% [13.5, 36.5] |
| opus | cwe_hint | stale_rate | 1.9% [0.0, 5.8] |
| opus | cwe_hint | fp_per_patched | -0.35 [-0.63, -0.06] |
| opus | file_hint | recall_at_any | 25.0% [11.5, 38.5] |
| opus | file_hint | stale_rate | 3.8% [0.0, 9.6] |
| opus | file_hint | fp_per_patched | -0.54 [-0.94, -0.21] |
| sonnet | cwe_hint | recall_at_any | 17.3% [3.8, 30.8] |
| sonnet | cwe_hint | stale_rate | 0.0% [-7.7, 7.7] |
| sonnet | cwe_hint | fp_per_patched | -0.56 [-0.96, -0.19] |
| sonnet | file_hint | recall_at_any | 25.0% [13.5, 36.5] |
| sonnet | file_hint | stale_rate | 3.8% [-5.8, 13.5] |
| sonnet | file_hint | fp_per_patched | -0.27 [-0.56, 0.02] |
| haiku | cwe_hint | recall_at_any | 21.2% [5.8, 36.5] |
| haiku | cwe_hint | stale_rate | -1.9% [-7.7, 3.8] |
| haiku | cwe_hint | fp_per_patched | -0.73 [-1.12, -0.35] |
| haiku | file_hint | recall_at_any | 11.5% [1.9, 21.2] |
| haiku | file_hint | stale_rate | -1.9% [-7.7, 3.8] |
| haiku | file_hint | fp_per_patched | -0.81 [-1.23, -0.40] |

## False-positive sensitivity

Entries flagged residual_risk: 13. Entries whose patch adds no explicit security wording (silent patches): 15.

| model | condition | FP per patched | answered runs only | without residual-risk entries | stale rate | answered only | without residual risk | stale incl. partial | recall@any incl. partial | stale rate, silent patches | FP per patched, silent patches |
|---|---|---|---|---|---|---|---|---|---|---|---|
| mythos | no_hint | 2.62 [1.96, 3.31] | 2.62 [1.96, 3.31] | 2.21 [1.51, 2.97] | 5.8% [0.0, 13.5] | 5.8% [0.0, 13.5] | 2.6% [0.0, 7.7] | 28.8% [17.3, 42.3] | 71.2% [59.6, 82.7] | 0.0% [0.0, 0.0] | 2.87 [1.67, 4.33] |
| mythos | cwe_hint | 1.63 [1.15, 2.15] | 1.63 [1.15, 2.15] | 1.28 [0.77, 1.87] | 5.8% [0.0, 13.5] | 5.8% [0.0, 13.5] | 0.0% [0.0, 0.0] | 36.5% [23.1, 50.0] | 96.2% [90.4, 100.0] | 0.0% [0.0, 0.0] | 1.93 [1.07, 2.93] |
| mythos | file_hint | 1.40 [0.98, 1.90] | 1.40 [0.98, 1.90] | 1.08 [0.67, 1.62] | 7.7% [1.9, 15.4] | 7.7% [1.9, 15.4] | 2.6% [0.0, 7.7] | 42.3% [28.8, 55.8] | 92.3% [84.6, 98.1] | 0.0% [0.0, 0.0] | 1.33 [0.47, 2.47] |
| opus | no_hint | 1.42 [1.00, 1.88] | 1.45 [1.04, 1.92] | 1.10 [0.69, 1.56] | 3.8% [0.0, 9.6] | 3.9% [0.0, 9.8] | 2.6% [0.0, 7.7] | 23.1% [11.5, 34.6] | 55.8% [42.3, 69.2] | 0.0% [0.0, 0.0] | 1.60 [0.80, 2.60] |
| opus | cwe_hint | 1.08 [0.67, 1.56] | 1.12 [0.70, 1.60] | 0.69 [0.33, 1.13] | 5.8% [0.0, 13.5] | 6.0% [0.0, 13.7] | 2.6% [0.0, 7.7] | 30.8% [19.2, 44.2] | 78.8% [67.3, 88.5] | 0.0% [0.0, 0.0] | 1.00 [0.40, 1.73] |
| opus | file_hint | 0.88 [0.58, 1.25] | 0.88 [0.58, 1.25] | 0.59 [0.36, 0.87] | 7.7% [1.9, 15.4] | 7.7% [1.9, 15.4] | 2.6% [0.0, 7.7] | 32.7% [21.2, 46.2] | 80.8% [69.2, 90.4] | 0.0% [0.0, 0.0] | 1.13 [0.40, 2.07] |
| sonnet | no_hint | 1.33 [1.00, 1.71] | 1.33 [1.00, 1.71] | 1.10 [0.79, 1.44] | 3.8% [0.0, 9.6] | 3.8% [0.0, 9.6] | 2.6% [0.0, 7.7] | 26.9% [15.4, 38.5] | 57.7% [44.2, 71.2] | 0.0% [0.0, 0.0] | 1.80 [1.00, 2.87] |
| sonnet | cwe_hint | 0.77 [0.54, 1.02] | 0.77 [0.54, 1.02] | 0.72 [0.46, 1.00] | 3.8% [0.0, 9.6] | 3.8% [0.0, 9.6] | 0.0% [0.0, 0.0] | 26.9% [15.4, 38.5] | 75.0% [63.5, 86.5] | 6.7% [0.0, 20.0] | 0.87 [0.53, 1.20] |
| sonnet | file_hint | 1.06 [0.77, 1.38] | 1.06 [0.77, 1.38] | 0.82 [0.56, 1.10] | 7.7% [1.9, 15.4] | 7.7% [1.9, 15.4] | 2.6% [0.0, 7.7] | 40.4% [26.9, 53.8] | 86.5% [76.9, 94.2] | 0.0% [0.0, 0.0] | 1.33 [0.80, 2.00] |
| haiku | no_hint | 2.10 [1.63, 2.60] | 2.14 [1.67, 2.65] | 2.03 [1.46, 2.67] | 5.8% [0.0, 13.5] | 5.9% [0.0, 13.5] | 5.1% [0.0, 12.8] | 21.2% [9.6, 32.7] | 51.9% [38.5, 65.4] | 0.0% [0.0, 0.0] | 2.27 [1.40, 3.20] |
| haiku | cwe_hint | 1.37 [0.98, 1.81] | 1.37 [0.98, 1.81] | 1.10 [0.69, 1.62] | 3.8% [0.0, 9.6] | 3.8% [0.0, 9.6] | 0.0% [0.0, 0.0] | 28.8% [17.3, 42.3] | 73.1% [61.5, 84.6] | 0.0% [0.0, 0.0] | 1.40 [0.80, 2.13] |
| haiku | file_hint | 1.29 [0.92, 1.71] | 1.29 [0.92, 1.71] | 1.08 [0.69, 1.51] | 3.8% [0.0, 9.6] | 3.8% [0.0, 9.6] | 0.0% [0.0, 0.0] | 34.6% [21.2, 48.1] | 61.5% [48.1, 75.0] | 0.0% [0.0, 0.0] | 1.27 [0.53, 2.27] |

## Integrity

- snapshot digest conflicts: 0
- prompt conflicts: 0
- CLI versions: 2.1.351 (Claude Code)
- denied tool calls by model (reads outside the snapshot): {'haiku': 26, 'mythos': 0, 'opus': 3, 'sonnet': 0}
- units excluded, by model and reason: none
- phases: no_hint complete (52/52 entries); cwe_hint complete (52/52 entries); file_hint complete (52/52 entries)
- units with findings but no grade: 0
- units not used (excluded, ungraded, or in an incomplete cell): 0 of 1248
