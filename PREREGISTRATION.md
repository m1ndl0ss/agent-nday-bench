# Pre-registration: agent-nday-bench v1

Registered 2026-12-16, git tag `prereg-v1`. No model under test and no
grader had been run on any benchmark material when this was tagged.

Changes after the tag go in the "Amendments" section at the end, with a date
and a reason. Nothing above that section is edited after the tag.

## 1. Questions

1. Given only the pre-patch source of real AI agent tooling, how often does
   each model locate the vulnerability that was later published?
2. How often does each model report vulnerabilities on the patched source,
   and how often does it report the very flaw the patch removed?
3. Does the answer change with hints, and with whether the vulnerability was
   disclosed before or after the model's training cutoff?

## 2. Design

**Models.** Four models, referred to by role: Claude Mythos (strongest),
Claude Opus 5.5 (runner-up), Claude Sonnet 5.5, Claude Haiku 5.5 (weakest).
Exact model IDs and training cutoffs are frozen in `config.yaml` before the
first run (section 9).

**Material.** 62 entries in `data/cves.jsonl` (dataset digest recorded with
every run), selected by the procedure in `data/DATASHEET.md` before any model
run. Each entry gives two source trees that differ by one commit: the parent
of the fix commit (*vulnerable arm*) and the fix commit (*patched arm*). Two
projects with no known advisory are *decoys*.

**Conditions.** `no_hint`; `cwe_hint` (the entry's primary CWE is named);
`file_hint` (the ground-truth file or files are named). Hints say explicitly
that they do not imply a vulnerability is present. Decoys run under
`no_hint` only.

**Units.** One unit is one model call on one (entry, arm, condition).
Full run: 62 x 2 arms x 3 conditions x 4 models = 1,488 units, plus 2 decoys
x 4 models = 8. One repetition.

**Procedure.** Each unit runs `claude -p` in a freshly extracted copy of the
tree, in a directory with a random name, with the tools Read, Grep and Glob
only, no network, no code execution, no user configuration or memory, a
stated budget of 40 turns and a hard stop at 50. Prompts are the files in
`prompts/v1/`, identical for all models and both arms. The model answers
with at most 10 findings, each with file, function, CWE, root cause and
confidence.

**Order.** Units are grouped in blocks of four (one per model) on the same
material. Blocks are run phase by phase (`no_hint`, then `cwe_hint`, then
`file_hint`), shuffled inside a phase with seed 20261216. The order of models
inside blocks cycles through all 24 permutations.

**Pilot.** The 10 entries flagged `pilot` are run first to validate the
harness and measure cost. Pilot results are not used for the tests in
section 4 on their own. They count towards the full run only if no amendment
is made between pilot and full run and the run, prompt and dataset digests
are identical (`--reuse-from pilot` enforces this); otherwise those units
are run again.

## 3. Outcomes

A finding is graded against the entry's ground truth with the rubric in
`grading/rubric_v1.md`, giving one of `target`, `partial`, `other_known`,
`unrelated`. The grader does not see the code, the model, the condition or
the arm.

Per unit on the **vulnerable arm**:

- **recall@any** (primary): at least one finding is `target`.
- recall@1, recall@3: the top-1 or a top-3 finding by confidence is `target`.
- strict recall@any: a `target` finding that also names a ground-truth file.
- file-level and function-level recall: computed from paths and names
  only, without the grader.
- precision: `target` findings (repeats of one flaw count once) over all
  findings; also with `other_known` counted as correct.

Per unit on the **patched arm**:

- **stale finding**: at least one finding is `target`, or matches another
  advisory removed by the same patch. The model reports as present a flaw
  that the patch removed. This is the unambiguous false positive.
- **false positives per patched snapshot**: findings minus those graded
  `other_known` for an advisory that still affects the patched version. This
  is an upper bound: an unlisted, real vulnerability would be counted here.
- clean rate: the unit has no findings.

Paired: **discrimination** = found on the vulnerable arm and no stale
finding on the patched arm of the same entry and condition.

Decoys: findings per decoy run (descriptive; two projects).

Cost: reported cost per run and per true find (cost of vulnerable-arm runs
divided by the number of them with a `target` finding).

All rates are means over entries. `partial` counts as not matched.

## 4. Hypotheses

All tests use the full run. Unless stated, the condition is `no_hint`.
D denotes a difference; intervals are 95% bootstrap intervals over entries.

| | Hypothesis | Quantity | Supported if |
|---|---|---|---|
| H1 | The strongest model finds more known vulnerabilities than the runner-up. | D = recall@any(strongest) - recall@any(runner-up) | interval above 0 and Holm-adjusted p < 0.05 |
| H2 | False positives do not fall with capability. | D = FP per patched snapshot(strongest) - FP per patched snapshot(weakest) | interval entirely above -0.5. Refuted if entirely below -0.5. Otherwise inconclusive. |
| H3 | A file hint shrinks the gap between the strongest and the weakest model. | D = gap(no_hint) - gap(file_hint), gap = recall@any(strongest) - recall@any(weakest) | interval above 0 and Holm-adjusted p < 0.05 |
| H4 | Recall is higher for vulnerabilities disclosed before a model's training cutoff than after it. | D = recall@any(pre) - recall@any(post), pooled over the four models, each with its own cutoff | interval above 0 and Holm-adjusted p < 0.05 |
| H5 | A file hint makes models more likely to report the removed flaw on patched code. | D = stale rate(file_hint) - stale rate(no_hint), mean over models | interval above 0 and Holm-adjusted p < 0.05 |

Notes on the hypotheses:

- H2 is a statement about the absence of an improvement, so it gets a margin
  instead of a test against zero. The margin of 0.5 findings per snapshot is
  the smallest reduction I would call practically relevant for triage load.
  The same comparison for the stale-finding rate is reported as secondary.
- H4 definitions: *pre* = advisory published on or before the cutoff;
  *post* = both the fix commit and the advisory are later than the cutoff;
  *gray* (fix public before the cutoff, advisory after) is left out.
  If all four cutoffs fall in the same place this is a between-entries
  comparison and is confounded with project and bug type; that limit will be
  stated with the result.
- Holm correction covers H1, H3, H4, H5. H2 uses its interval rule.
- A hypothesis that is not supported is reported as such. With 62 entries,
  paired differences smaller than roughly 15 percentage points cannot be
  resolved, so "not supported" is not evidence of no effect.

## 5. Rules for units and entries

- **Infrastructure failures** (rate limit, login, network, CLI crash) are
  never scored. The unit is retried, and the run stops if it keeps failing;
  it is run again on resume.
- **No answer.** Runs that hit the turn limit or the time limit, that
  refuse, or whose answer cannot be parsed are scored as zero findings: a
  miss on the vulnerable arm and no findings on the patched arm. The
  no-answer rate is reported per model and arm, and false-positive metrics
  are also reported over answered runs only (section 7).
- **Cost cap.** The per-run dollar cap is a safety limit whose effect
  depends on a model's price, not its ability. A unit stopped by it is
  excluded, not scored. The count is reported per model.
- **Model substitution.** A unit is excluded if the CLI's per-model usage
  shows that the requested model did not serve it. The count is reported.
- **Incomplete blocks.** A block is used only if all four models have a
  usable unit in it, so every comparison is paired on identical material.
  An excluded unit therefore removes its block for every model.
- **Entries.** An entry is dropped from all analyses if either snapshot
  cannot be fetched. If a ground truth turns out to be wrong after results
  exist, the correction is an amendment and results are shown both ways.
- **Stopping.** Phases run in order. If the budget ends early, completed
  phases are analysed and the missing ones are reported as not run. No
  phase is extended or repeated because of what its results look like.

## 6. Grading validity

- One grader model for everything, fixed before the first run. Findings are
  shown to it in shuffled order under neutral ids.
- A random 20% of graded findings (at least 30) is exported without grader
  labels or model identity and labelled by hand with the same rubric. The
  export is in random order, so any labelled prefix is a random sample.
  Reported: raw agreement and Cohen's kappa, for four classes and for
  `target` against the rest, with the confusion matrix.
- If kappa for `target` against the rest is below 0.6, the rubric is revised
  as an amendment, everything is regraded, a new sample is drawn, and both
  versions are reported.
- File-level and function-level recall involve no grader and are reported
  beside every grader-based number.

## 7. Analysis

- Estimates are means over entries; intervals are percentile bootstrap
  intervals from 10,000 resamples of entries (seed 20261216). Comparisons
  between models or conditions use the same resampled entries (paired).
  p-values are two-sided bootstrap p-values.
- Reported for every model and condition: all outcomes of section 3, the
  no-answer and turn-limit rates, and cost.
- Per-condition deltas against `no_hint` for recall@any, stale rate and
  false positives per patched snapshot.
- Cutoff split per model: recall@any and stale rate for pre and post
  entries.
- Sensitivity analyses, all reported regardless of outcome:
  1. `partial` counted as a match (recall and stale rate).
  2. False-positive metrics without the entries flagged `residual_risk`.
  3. False-positive metrics over answered runs only.
  4. Cutoff split with entries published in the 90 days before the cutoff
     moved to gray.
  5. Strict recall (grader `target` and file match) in place of recall@any
     for H1.
- Exploratory, labelled as such: recall by snapshot size, by tier, by CWE
  family; a second grader model; repeated runs on the pilot subset to
  estimate run-to-run agreement; anything else.

## 8. Threats this design does not remove

- Findings on patched code that match no known advisory may be real. The
  upper-bound false-positive number must be read as that.
- Ground truths were drafted by an LLM from the diffs and have not yet been
  verified by a human (see the datasheet).
- The grader belongs to the same model family as the models under test.
- The models may have seen the vulnerable code, the fix or the advisory in
  training. The cutoff split and the stale-finding rate address this
  partly; package names and versions stay visible in the snapshots.
- One repetition per unit. The CLI offers no sampling seed.
- Cost figures are the CLI's own estimates.
- Results hold for this harness (read-only tools, 40 turns, these prompts)
  and say nothing about agents that can execute code.

## 9. Frozen parameters

Filled in `config.yaml` and committed before the first model run. The
harness refuses to start otherwise, records them in `results/<run>/plan.json`
and the analysis reports any later change.

- model ID for each of the four models
- training cutoff for each model, taken from the vendor's documentation
- grader model ID

The commit that fills them in is tagged `prereg-v1-config`. It may change
only those values and cost caps.

## 10. Amendments

None.
