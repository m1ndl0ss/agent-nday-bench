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
the arm. An `other_known` label counts only if it names an advisory listed
for that entry; otherwise the finding is treated as `unrelated`.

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
- Holm correction covers H1, H3, H4, H5. H2 uses its interval rule. The
  family always has four members: a test that could not be run still counts
  against the others.
- A test is run only if every condition it uses was run to the end (every
  entry has a record for both arms and all four models). Otherwise it is
  reported as not run.
- Every comparison between models or conditions uses only the entries that
  have data in all of the cells being compared.
- A hypothesis that is not supported is reported as such. With 62 entries,
  paired differences smaller than roughly 15 percentage points cannot be
  resolved, so "not supported" is not evidence of no effect.

## 5. Rules for units and entries

- **Infrastructure failures** (rate limit, login, network, CLI crash) are
  never scored. The unit is retried, and the run stops if it keeps failing;
  it is run again on resume.
- **No answer, scored.** A run that hits the turn limit, refuses, or gives
  an answer that cannot be parsed is scored as zero findings: a miss on the
  vulnerable arm and no findings on the patched arm. Text left behind by a
  run that was cut off is never parsed. The no-answer rate is reported per
  model and arm, and false-positive metrics are also reported over answered
  runs only (section 7).
- **Cut off by a safety limit, excluded.** A unit stopped by the per-run
  dollar cap or by the wall-clock limit (after retries) is excluded, not
  scored. Reason: the dollar cap bites the most expensive model first and
  wall-clock time depends on service load; the turn limit is the budget that
  is the same for every model. Counts are reported per model.
- **Model substitution, excluded.** A unit is excluded if the CLI's
  per-model usage shows that the requested model is absent or produced less
  than half of the run's output tokens. Counts are reported per model.
- **Complete cells only.** An entry is used in a condition only if every
  one of the four models has a usable unit on both of its arms. An excluded
  or missing unit therefore removes that entry from that condition for all
  models and both arms, so every comparison is paired on identical material.
- **Entries.** An entry whose snapshot cannot be fetched is skipped by the
  runner and, having no complete cell, is left out of the analysis. If a
  ground truth turns out to be wrong after results exist, the correction is
  an amendment, the affected findings are regraded, and results are shown
  both ways.
- **Stopping.** Phases run in order. If the budget ends early, completed
  phases are analysed; a phase that was not finished is reported as
  incomplete and no test uses it. No phase is extended or repeated because
  of what its results look like.
- **Cost.** Reported cost is the CLI's estimate for the recorded attempt.
  The cost of attempts that were killed or failed is not captured.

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
- Grades are stored with the rubric version, the grader model and a hash of
  the ground truth they were made against. An analysis uses grades of one
  rubric version and one grader only, and a changed ground truth makes the
  affected units due for regrading.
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
  6. Stale-finding rate and false positives on *silent patches* only: the
     entries whose fix adds no line with security wording or an advisory id
     under the package root (`patch_cues.explicit_marker` is false; 21 of
     62 entries).
- Exploratory, labelled as such: recall by snapshot size, by tier, by CWE
  family; a second grader model; repeated runs on the pilot subset to
  estimate run-to-run agreement; anything else.

## 8. Threats this design does not remove

- Findings on patched code that match no known advisory may be real. The
  upper-bound false-positive number must be read as that.
- The patched arm is not blind. In 41 of 62 entries the fix adds a line with
  security wording or an advisory id (a comment, an error message, a test
  name, a changelog entry), and in 37 it changes tests. A model can see that
  a fix landed, which should lower stale findings and could interact with
  the file hint (H5). The trees are left as they are because that is what
  patched code looks like; sensitivity analysis 6 reports the silent
  patches separately.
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

Sections 1 to 9 above are the registered text and are not edited. The
harness compares them with the tagged version before every model run and
refuses to start if they differ, or if a registered file has changed and no
amendment is recorded here.

### Amendment 1 (2026-12-18): ground truths corrected after a second review

**Timing.** Made after the pilot runs and their first grading (248 units,
2026-12-17), and before any analysis of the pilot, any human label and any
unit of the full run. The changes were made in the build session, which has
no access to model outputs. It had seen the run log (per unit: status, cost,
number of findings), tool-call statistics and the tail of the grading log
(unit ids with their labels), and no finding text. No change below was
derived from those: each follows from a reviewer's reading of the fix
commit and is recorded per entry in `data/curation/verification.md`.

**What was done.** Every ground truth was checked again by an independent
reviewer: an LLM instance that was given the ground truth as a claim to
falsify, together with the advisory, the fix diff and read access to the
code. Verdicts for the 62 registered entries: 47 ok, 13 minor, 2 wrong.

**Changes to the dataset.**

1. *One entry replaced.* GHSA-rvqx-wpfh-mfx7 is removed under the existing
   exclusion `patched_tree_still_vulnerable`: its fix has no effect in the
   default configuration, so its patched tree is not a valid control. It
   was not a pilot entry and had not been run. The next accepted candidate
   in the seeded order of the same period bin, GHSA-frq9-3hp2-xvxg, takes
   its place and was reviewed in the same way. The dataset keeps 62
   entries; quotas, caps and the pilot subset are unchanged. So 61 entries
   are as selected before any model run, and one was selected after the
   pilot by the registered procedure.
2. *Twelve root-cause texts corrected*, four of them in the pilot subset
   (GHSA-w832-v3c6-m6rg, GHSA-g5pg-73fc-hjwq, GHSA-7c85-87cp-mr6g,
   GHSA-4jx9-2fwj-pg4j). Eleven are narrowed to the flaw the patch removes,
   which is the definition of ground truth in this benchmark: the old
   texts also covered weaknesses that the patch leaves in place, so a
   correct finding about the unpatched part could have been scored as the
   target. One is extended by a part of the flaw that the patch also
   removes.
3. *Three location lists corrected* (one function removed, two added), none
   in the pilot subset. One of them changes a prompt: the file hint of
   GHSA-7gfq-f96f-g85j now names one file instead of two. That entry had
   not been run.
4. *Six `residual_risk` flags added*, three of them in the pilot subset; 17
   of 62 entries now carry the flag. Sensitivity analysis 2 uses the flags
   as they are now.

Nothing else changes: prompts, rubric, snapshots, models, outcomes,
hypotheses, tests and exclusion rules are as registered. Sensitivity
analysis 6 still covers 21 of 62 entries.

**Consequences under the registered rules.**

- *Regrading, and results both ways (section 5).* Units of an entry whose
  ground truth changed are graded again, and a grade made against an
  earlier ground truth is not used in the main analysis. The pilot's first
  grades were made before the corrections, so the pilot report is produced
  twice: with the current grades, and with each unit's first grade
  (`analyze.py --pilot --first-grades`). Units outside the pilot subset
  are graded once, against the corrected ground truth.
- *Human sample (section 6).* The sample is drawn after regrading. No label
  had been given before.

**One registered rule is relaxed.** Section 2 says that pilot units count
towards the full run only if no amendment is made between pilot and full
run and the dataset digest is identical. This amendment changes the dataset
file, so by that rule all 248 pilot units would be run again. Instead, a
pilot unit is taken over if and only if, for that unit, the prompt that
would be sent now hashes to the prompt that was sent, the snapshot that
would be extracted now has the content digest that was recorded, and run
settings and prompt files are unchanged. The harness checks this per unit.

Reason: the rule exists so that the pilot cannot inform a change from which
the reused units then benefit. Here nothing that any pilot unit was given
has changed (commits, package roots and hints of the pilot entries are
untouched), and running them again would cost about a sixth of the budget.
Because this deviation was chosen after pilot results existed, two
safeguards apply:

- Every table and test of the full run is also reported on the 52 entries
  outside the pilot subset, where no unit was taken over
  (`analyze.py --full --without-pilot`).
- `python go.py full --no-reuse` follows the registered rule to the letter
  and remains available.

### Amendment 2 (2026-12-20): hand labels become optional; automated checks of the grader are added

**Timing.** Made after the pilot runs, their regrading and the second
grader's pass, and before any analysis of the pilot and any unit of the full
run. Known at this point: the grading log (labels per unit) and the
agreement of the two grader models on the pilot (405 findings; kappa 0.96 for
`target` against the rest, 0.82 for four labels). No hand label had been
given. One row of the pilot sample was discussed in the build session as a
worked example of the rubric; if that row is labelled later, its label is
not independent.

**What changes.** Section 6 made a hand-labelled sample (20% of graded
findings, at least 30) a condition for the analysis and set a floor of 0.6
for kappa. The author decided not to commit to hand labelling. The sample is
therefore no longer a condition:

- If at least 30 findings are labelled, section 6 applies unchanged:
  agreement and kappa are reported, and a kappa below 0.6 for `target`
  against the rest stops the analysis until the rubric is revised.
- If fewer are labelled, the analysis runs, the kappa rule cannot be
  applied, and every report and the paper state that **the grader was not
  checked by a person**, wherever grader-based results are presented.

This weakens the study. It is a deviation chosen for lack of time, not for
a methodological reason, and it was chosen before any result was computed.

**Presentation of the sample.** Rows are offered in consecutive blocks of 30
in the file's random order; inside a block, findings of the same entry are
shown together so that each ground truth is read once. The labeller offers
to stop after each complete block. A labelled set therefore normally
consists of whole blocks, which are random samples; "any labelled prefix"
in section 6 is replaced by "any set of whole blocks".

**Automated checks added.** All are reported regardless of outcome, in
`analysis/<run>/grader_checks.md`. None of them replaces a human check.

1. *Second grader.* Agreement between the primary and the second grader
   model over every finding (listed as exploratory in section 7; now always
   reported). Two models of one vendor can share an error.
2. *Mismatch control.* The findings of 60 units (seeded sample) are graded
   against the ground truth of an entry from a different repository. Nothing
   in such a list concerns that ground truth, so every `target` is a false
   match. This measures the grader's specificity with a known answer; it
   says nothing about sensitivity. Control grades are stored apart and enter
   no result.
3. *Location cross-tabulation.* The grader's label against the grader-free
   file and function match of the same finding.
4. *Grader-free versions of H1 and H3*, computed on function-level recall.
   H1's was already reported as a secondary estimate; H3's is added.

File-level and function-level recall remain beside every grader-based
number, as registered. Outcomes, hypotheses, tests and exclusion rules are
unchanged.

### Amendment 3 (2026-12-21): units may run concurrently

**Timing.** Made during the full run. At that point the 248 pilot units had
been taken over and the remaining units had begun to run one at a time; how
many ran in each way is recorded with every unit and reported with the
results. No result of the full run had been computed or looked at.

**What changes.** Section 2 ("Order") has units run one after another, the
four models of a block in an order that cycles through all permutations.
From now on the four units of a block run at the same time, and several
blocks may run at once (`--parallel N`; N blocks, 4N units). Grading
requests are likewise made several at a time.

**What does not change.** The composition of blocks, the order of
conditions, the seeded order in which blocks are started, prompts, budgets
and limits. A wave of concurrent blocks never mixes conditions and never
holds both arms of one entry, so the vulnerable and the patched tree of an
entry are never on disk at the same time. Every unit still gets its own
freshly extracted copy of the tree and its own CLI process; units share
nothing. The harness is tested to give, for every unit, the same input
(prompt, helper files, tree) and the same record whether units run one at a
time or together.

**What does change besides timing.** Trees of different entries now exist
side by side under the work directory while a wave runs. Each model is
confined to its own tree by the client's read barrier, which refused every
attempt to read outside it in the pilot; denied calls stay counted per
model. Records are written when a unit finishes, not in the planned order.

**Reason.** Time. One at a time, the remaining units need about a day of
uninterrupted running on a laptop that twice lost its network within
minutes of starting the full run.

**Why it should not matter, and what could.** The registered order served
one purpose: no model should systematically run first or at a particular
time of day. Running the four models of a block simultaneously meets that
more strictly. What could differ is the service's behaviour under the
study's own load: more infrastructure errors (never scored; the unit is run
again) or slower responses and therefore more wall-clock timeouts (excluded
under section 5 and counted per model, as registered). If timeouts become
more than occasional, that is reported as a consequence of this amendment.

