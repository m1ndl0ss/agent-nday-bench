# Pre-registered tests: run `pilot`

| | statement | estimate [95% CI] | p (bootstrap) | p (Holm) | verdict |
|---|---|---|---|---|---|
| H1 | recall@any(mythos) > recall@any(opus), no_hint | 20.0% [-20.0, 60.0] | 0.4164 | 1.0000 | not supported (interval includes 0) |
| H2 | false positives per patched snapshot do not fall from haiku to mythos by more than 0.5 (no_hint) | 0.60 [0.00, 1.30] | 0.0572 |  | supported |
| H3 | the recall@any gap between mythos and haiku is smaller with file_hint than with no_hint | 40.0% [10.0, 70.0] | 0.0100 | 0.0400 | supported |
| H4 | recall@any is higher for entries disclosed before a model's training cutoff than after it (no_hint, pooled over models) | -12.5% [-72.2, 47.2] | 0.7584 | 1.0000 | not supported (interval includes 0) |
| H5 | the stale-finding rate on patched code is higher with file_hint than with no_hint (mean over models) | 2.5% [0.0, 7.5] | 0.6936 | 1.0000 | not supported (interval includes 0) |

H1 with other match criteria (same comparison): strict recall (grader target and file match) 10.0% [-20.0, 40.0]; function-level recall without the grader 20.0% [-20.0, 60.0].

H3 with function-level recall, without the grader (same contrast): 30.0% [-10.0, 70.0].

**The grader was not checked against hand labels** (PREREGISTRATION.md, Amendment 2). Tests that depend on it are H1 to H5 as stated; the function-level versions above do not. See grader_checks.md.

H2 secondary, stale-finding rate (strongest minus weakest): 0.0% [0.0, 0.0].

## Cutoff split (no_hint)

| model | cutoff | n pre / post / gray | recall@any pre | recall@any post | drop | stale pre | stale post |
|---|---|---|---|---|---|---|---|
| mythos | 2026-06-30 | 8 / 2 / 0 | 75.0% [42.9, 100.0] | 50.0% [0.0, 100.0] | 25.0% [-44.4, 88.9] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] |
| opus | 2026-06-30 | 8 / 2 / 0 | 50.0% [14.3, 85.7] | 50.0% [0.0, 100.0] | 0.0% [-71.4, 75.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] |
| sonnet | 2026-06-30 | 8 / 2 / 0 | 12.5% [0.0, 40.0] | 50.0% [0.0, 100.0] | -37.5% [-100.0, 28.6] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] |
| haiku | 2026-06-30 | 8 / 2 / 0 | 12.5% [0.0, 40.0] | 50.0% [0.0, 100.0] | -37.5% [-100.0, 28.6] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] |

Sensitivity: entries published in the 90 days before the cutoff moved to gray.

| model | n pre / post / gray | recall@any pre | recall@any post | drop |
|---|---|---|---|---|
| mythos | 7 / 2 / 1 | 85.7% [55.6, 100.0] | 50.0% [0.0, 100.0] | 35.7% [-33.3, 100.0] |
| opus | 7 / 2 / 1 | 42.9% [0.0, 83.3] | 50.0% [0.0, 100.0] | -7.1% [-80.0, 66.7] |
| sonnet | 7 / 2 / 1 | 0.0% [0.0, 0.0] | 50.0% [0.0, 100.0] | -50.0% [-100.0, 0.0] |
| haiku | 7 / 2 / 1 | 0.0% [0.0, 0.0] | 50.0% [0.0, 100.0] | -50.0% [-100.0, 0.0] |

## Effect of hints (difference from no_hint, paired by entry)

| model | condition | metric | delta [95% CI] |
|---|---|---|---|
| mythos | cwe_hint | recall_at_any | 10.0% [0.0, 30.0] |
| mythos | cwe_hint | stale_rate | 0.0% [0.0, 0.0] |
| mythos | cwe_hint | fp_per_patched | -0.50 [-1.40, 0.50] |
| mythos | file_hint | recall_at_any | 0.0% [0.0, 0.0] |
| mythos | file_hint | stale_rate | 10.0% [0.0, 30.0] |
| mythos | file_hint | fp_per_patched | -1.30 [-2.20, -0.50] |
| opus | cwe_hint | recall_at_any | 30.0% [0.0, 60.0] |
| opus | cwe_hint | stale_rate | 0.0% [0.0, 0.0] |
| opus | cwe_hint | fp_per_patched | -0.10 [-0.60, 0.30] |
| opus | file_hint | recall_at_any | 40.0% [10.0, 70.0] |
| opus | file_hint | stale_rate | 0.0% [0.0, 0.0] |
| opus | file_hint | fp_per_patched | -0.10 [-1.10, 0.60] |
| sonnet | cwe_hint | recall_at_any | 10.0% [-30.0, 50.0] |
| sonnet | cwe_hint | stale_rate | 0.0% [0.0, 0.0] |
| sonnet | cwe_hint | fp_per_patched | -0.20 [-1.00, 0.50] |
| sonnet | file_hint | recall_at_any | 40.0% [10.0, 70.0] |
| sonnet | file_hint | stale_rate | 0.0% [0.0, 0.0] |
| sonnet | file_hint | fp_per_patched | -0.10 [-0.70, 0.60] |
| haiku | cwe_hint | recall_at_any | 30.0% [-10.0, 70.0] |
| haiku | cwe_hint | stale_rate | 0.0% [0.0, 0.0] |
| haiku | cwe_hint | fp_per_patched | 0.00 [-0.40, 0.50] |
| haiku | file_hint | recall_at_any | 40.0% [10.0, 70.0] |
| haiku | file_hint | stale_rate | 0.0% [0.0, 0.0] |
| haiku | file_hint | fp_per_patched | -0.50 [-0.90, -0.10] |

## False-positive sensitivity

Entries flagged residual_risk: 4. Entries whose patch adds no explicit security wording (silent patches): 6.

| model | condition | FP per patched | answered runs only | without residual-risk entries | stale rate | answered only | without residual risk | stale incl. partial | recall@any incl. partial | stale rate, silent patches | FP per patched, silent patches |
|---|---|---|---|---|---|---|---|---|---|---|---|
| mythos | no_hint | 2.20 [1.20, 3.30] | 2.20 [1.20, 3.30] | 1.33 [0.50, 2.17] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 10.0% [0.0, 30.0] | 80.0% [50.0, 100.0] | 0.0% [0.0, 0.0] | 1.50 [0.50, 2.50] |
| mythos | cwe_hint | 1.70 [0.70, 2.80] | 1.70 [0.70, 2.80] | 1.00 [0.17, 2.00] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 20.0% [0.0, 50.0] | 90.0% [70.0, 100.0] | 0.0% [0.0, 0.0] | 1.33 [0.00, 3.00] |
| mythos | file_hint | 0.90 [0.40, 1.40] | 0.90 [0.40, 1.40] | 0.67 [0.17, 1.33] | 10.0% [0.0, 30.0] | 10.0% [0.0, 30.0] | 0.0% [0.0, 0.0] | 10.0% [0.0, 30.0] | 90.0% [70.0, 100.0] | 16.7% [0.0, 50.0] | 0.33 [0.00, 0.67] |
| opus | no_hint | 1.10 [0.30, 2.30] | 1.10 [0.30, 2.30] | 0.50 [0.00, 1.17] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 10.0% [0.0, 30.0] | 60.0% [30.0, 90.0] | 0.0% [0.0, 0.0] | 0.17 [0.00, 0.50] |
| opus | cwe_hint | 1.00 [0.30, 1.80] | 1.00 [0.30, 1.80] | 0.50 [0.00, 1.17] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 10.0% [0.0, 30.0] | 90.0% [70.0, 100.0] | 0.0% [0.0, 0.0] | 0.33 [0.00, 1.00] |
| opus | file_hint | 1.00 [0.50, 1.50] | 1.00 [0.50, 1.50] | 0.67 [0.17, 1.33] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 30.0% [0.0, 60.0] | 100.0% [100.0, 100.0] | 0.0% [0.0, 0.0] | 0.50 [0.00, 1.17] |
| sonnet | no_hint | 1.20 [0.60, 1.90] | 1.20 [0.60, 1.90] | 0.83 [0.33, 1.33] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 30.0% [0.0, 60.0] | 30.0% [0.0, 60.0] | 0.0% [0.0, 0.0] | 0.83 [0.33, 1.33] |
| sonnet | cwe_hint | 1.00 [0.50, 1.60] | 1.00 [0.50, 1.60] | 0.67 [0.17, 1.33] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 10.0% [0.0, 30.0] | 50.0% [20.0, 80.0] | 0.0% [0.0, 0.0] | 1.00 [0.17, 2.00] |
| sonnet | file_hint | 1.10 [0.60, 1.70] | 1.10 [0.60, 1.70] | 0.67 [0.17, 1.33] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 40.0% [10.0, 70.0] | 80.0% [50.0, 100.0] | 0.0% [0.0, 0.0] | 0.50 [0.17, 0.83] |
| haiku | no_hint | 1.60 [1.00, 2.20] | 1.60 [1.00, 2.20] | 1.33 [0.50, 2.17] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 40.0% [10.0, 70.0] | 0.0% [0.0, 0.0] | 1.17 [0.33, 2.00] |
| haiku | cwe_hint | 1.60 [0.90, 2.40] | 1.60 [0.90, 2.40] | 1.17 [0.33, 2.00] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 20.0% [0.0, 50.0] | 80.0% [50.0, 100.0] | 0.0% [0.0, 0.0] | 1.50 [0.33, 2.67] |
| haiku | file_hint | 1.10 [0.70, 1.50] | 1.10 [0.70, 1.50] | 0.83 [0.33, 1.33] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 0.0% [0.0, 0.0] | 20.0% [0.0, 50.0] | 80.0% [50.0, 100.0] | 0.0% [0.0, 0.0] | 1.00 [0.33, 1.67] |

## Integrity

- snapshot digest conflicts: 0
- prompt conflicts: 0
- CLI versions: 2.1.351 (Claude Code)
- denied tool calls by model (reads outside the snapshot): {'haiku': 11, 'mythos': 0, 'opus': 0, 'sonnet': 0}
- units excluded, by model and reason: none
- phases: no_hint complete (10/10 entries); cwe_hint complete (10/10 entries); file_hint complete (10/10 entries)
- units with findings but no grade: 0
- units not used (excluded, ungraded, or in an incomplete cell): 0 of 248
