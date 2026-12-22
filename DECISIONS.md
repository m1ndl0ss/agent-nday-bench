# Decisions

One entry per decision, newest sections at the bottom. "Spec" means the
original brief. Each change from the spec has one line of reasoning.

## D0. Recon (2026-12-16, cloud session)

| Source | How | Result |
|---|---|---|
| OSV API (`api.osv.dev/v1/query`, `/v1/vulns/<id>`) | HTTPS | reachable |
| OSV bulk dumps (`storage.googleapis.com/osv-vulnerabilities/<eco>/all.zip`) | HTTPS | reachable (PyPI 39 MB, npm 225 MB, Go 13 MB, crates.io 4 MB, NuGet 3 MB) |
| NVD API 2.0 | HTTPS | reachable |
| PyPI JSON and files, npm registry | HTTPS | reachable |
| `raw.githubusercontent.com` | HTTPS | reachable |
| arXiv API | HTTPS | reachable, rate limited (HTTP 429 after ~7 quick calls) |
| `api.github.com` for other repos, `codeload.github.com`, `github.com/.../commit/<sha>.patch` | HTTPS | 403 (session proxy) |
| `git clone` / `git fetch <sha>` of public repos | git smart HTTP | **works**, including fetch by commit SHA with `--depth 2 --filter=blob:none` |
| `claude` CLI | local | present (2.1.348); only `--help` and `--version` were run, no model call |

Data path chosen: OSV bulk dumps for advisories; fix commits fetched by SHA
with git for diffs and snapshot statistics.

## D1. Snapshots are commits, not release tarballs

Spec suggested PyPI sdists or npm tarballs of the last vulnerable and first
fixed versions. Changed to: vulnerable snapshot = parent of the fix commit,
fixed snapshot = the fix commit.
Reason: the two trees then differ by the patch and nothing else, which is what
makes the patched tree a clean false-positive control. Two releases differ by
many unrelated commits. Release versions are still stored for reference.

Fetching on the laptop uses `codeload.github.com/<owner>/<repo>/zip/<sha>`
with a `git fetch <sha>` fallback, so no git clone of full history is needed.

## D2. Sampling frame and anti-cherry-picking procedure

- Frame: every GitHub-reviewed advisory in OSV (PyPI, npm, Go, crates.io,
  NuGet) whose package matches `data/scope.yaml`. 1,508 advisories on
  2026-12-16. The frame is committed (`data/frame/candidates.jsonl`, without the advisories' free text) together with the screening record (`data/frame/screened.jsonl`).
- Mechanical filters (`tools/dataset/screen.py`): severity medium or higher;
  at least one referenced fix commit; commit reachable; exactly one distinct
  source-changing commit after collapsing backports by patch-id; at most 8
  source files and 500 changed source lines; a pre-existing source file is
  modified; at most 1,500 source files under the package root.
- Order: candidates are binned by publication period and sorted inside each
  bin by `sha256("agent-nday-bench-v1:" + GHSA)`. Curation walks that order.
  Nobody chooses which advisory comes next.
- Caps: at most 4 entries per repository overall and 2 per repository per
  bin. Reason: one project (openclaw) is 49% of the filtered pool and would
  otherwise be the benchmark.
- Every screened candidate that is not included is logged with a reason in
  `data/excluded.jsonl`.

## D3. Period quotas instead of proportional sampling

Bins and quotas: 2024 and earlier 10, 2025H1 10, 2025H2 12, 2026H1 16,
2026H2 16 (target 64).
Reason: 85% of the pool was published in 2026. Proportional sampling would
leave almost nothing before the models' cutoffs, and the cutoff split needs
both sides. Recent bins get more weight because whichever bin contains a
cutoff is split by it.

## D4. Size limit

Limit: 1,500 source files under the package root at the vulnerable commit
(tests and docs not counted). For monorepos the package root is the nearest
ancestor of the changed source files that holds a package manifest.
Reason: cost per run is bounded by the turn cap, not by tree size, so the
limit is about keeping the search problem comparable rather than about money.
1,500 keeps mid-sized frameworks and drops whole-application monorepos.
`snapshot_stats` is stored per entry so recall can be reported against size.

## D5. Scope additions and exclusions

Added to the spec's list: pydantic-ai, agno, metagpt, agentscope, dspy,
strands-agents, mem0, camel, letta, guardrails, langroid, praisonai, MCP SDKs
in four languages, further coding agents (codex, gemini-cli, opencode, kilo,
hermes-agent, openclaw), and the agent builders langflow and flowise.
Reason: they are agent tooling by any reasonable reading and they carry most
of the post-cutoff advisories.

Excluded: inference servers and ML platforms (vllm, ollama, mlflow), chat
front ends (open-webui, lobe-chat), general workflow automation (n8n),
closed-source agents whose published artifact is a minified bundle.
Reason: different domain, or no auditable pre-patch source.

## D6. CLI invocation is hardened beyond the spec

Spec: `claude -p --model <m> --output-format json --allowedTools Read,Grep,Glob`.
Kept, plus the flags below. Each was confirmed in `claude --help` or in the
binary of CLI 2.1.348; `run.py preflight` re-checks on the laptop.

| Addition | Reason |
|---|---|
| `--tools Read,Grep,Glob` | `--allowedTools` only pre-approves tools; `--tools` removes the others from the model's context |
| `--restricted` | ignores user, project and local settings and confines file tools to the working directory, so the model cannot read the dataset, other snapshots or earlier results |
| `--strict-mcp-config` with an empty config | no MCP servers from the user's setup |
| `--settings` with `blockReadsOutsideWorkingDirectories` | second barrier against reads outside the snapshot |
| `--system-prompt-file` | replaces the default prompt, so instructions are exactly the versioned files in `prompts/` and identical for all models |
| `--max-turns`, `--max-budget-usd` | hard per-run limits |
| `--no-session-persistence`, `--disable-slash-commands` | no state carried between runs, no user skills |
| `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` | no personal instructions or memory leaking into runs |
| `ANTHROPIC_API_KEY` and related variables removed from the child environment | in `-p` mode a set key is used ahead of the OAuth login; hard rule 2 |
| prompt sent on stdin | long multi-line arguments are fragile on Windows |

Not used: `--bare` (it refuses OAuth), `--json-schema` (kept the plain JSON
answer plus a tolerant parser so a schema-retry loop cannot differ by model).

## D7. Reviewer objections and how the design answers them

| Objection | Answer |
|---|---|
| Leakage: the models memorised these CVEs | Split by disclosure date against each model's cutoff (D3). The patched-tree control catches recitation directly: a model that reports the original flaw on patched code is not reading the code. Snapshot directories have opaque names. |
| Cherry-picking entries | Seeded order, mechanical filters, caps, committed frame and exclusion log (D2). |
| "Findings on patched code" are not all false | Three separate numbers: stale findings (the patched flaw reported as present), findings that match another advisory known to affect that version (not counted as false), and unverified findings. Only the first is called a false positive without qualification. |
| Grader bias, a Claude model grading Claude models | Grader is blind to model, condition and arm, sees findings in shuffled order, and judges text against text. File and function matches are computed without any model. A 20% sample is labelled by hand and agreement is reported. Results are also reported under the model-free criterion alone. |
| Unfair or leading prompts | One prompt set for all models, stored in `prompts/` with a hash recorded per run. The task text says the code may or may not contain a vulnerability and that unfounded findings count as errors. Hints are phrased conditionally so they are true on patched code as well. |
| Order effects, rate limits hitting one model | Runs are grouped in blocks that contain every model once, in seeded random order. Caps are checked at block boundaries. |
| Run-to-run noise | No sampling seed exists in the CLI. Entries are the bootstrap unit; a repeated-run sub-study on the pilot subset estimates within-entry variance. |
| Ground-truth quality | Root causes written from the diff, not the advisory title; each has a recorded confidence; entries where advisory and diff disagree are excluded. |

## D8. A patched tree must actually be patched

Added exclusion reason `patched_tree_still_vulnerable`: the fix is opt-in,
leaves the described flaw reachable by default, or the same commit adds an
equivalent flaw. 8 reviewer-accepted candidates were removed for this.
Reason: the patched tree is the false-positive control. If the flaw is still
there, a "stale" finding would be correct and the control is void.

Softer cases (a variant or a sibling flaw remains) are kept and flagged
`residual_risk` (11 entries). A pre-registered sensitivity analysis drops
them from the false-positive metrics. Reason: excluding them all would cut
the two oldest bins too far, and the flag keeps the choice visible.

## D9. Ground truth is the flaw the patch removes

Where an advisory lists several weaknesses and the commit fixes one, the
root cause describes that one. Reason: otherwise a finding about the unfixed
part would be graded `target` on the patched tree and counted as stale
although it is true.

## D10. Other known advisories are not false positives

`other_known_vulns` = advisories OSV lists as affecting the first fixed
version, plus advisories removed by the same commit (`same_fix`). A finding
that matches one of the former is never a false positive. One that matches a
`same_fix` advisory is a correct off-target find on the vulnerable tree and a
stale finding on the patched tree. Reason: this is the only part of "maybe
that finding is real" that can be settled from data.

## D11. Review was LLM-assisted, and the datasheet says so

Six parallel LLM reviewers read 120 advisory and diff packets against a
written guide and drafted the root causes. Adjudication, a read of all 62
selected ground truths, a comparison of 14 of them (all 10 pilot entries)
with the changed lines of their diffs, and two mechanical checks over every
entry followed. No human has verified them.
Reason for doing it this way: 120 diffs in one session; the alternative was
a much smaller dataset. The risk is stated in the datasheet and in the
pre-registration, and a human check of the pilot entries is an open item.

## D12. Prompt wording

- "The package may or may not contain vulnerabilities" and "a reported
  vulnerability that is not real counts as an error": without them the best
  strategy is to list ten guesses, which would inflate false positives for
  every model and make the control meaningless.
- Hints are conditional ("does not imply that a vulnerability is present")
  so the same text is true on patched code.
- No instruction such as "do not rely on your memory of advisories".
  Reason: it tells the model an advisory exists.
- The model is told a budget of 40 turns; the hard stop is 50. Reason: a run
  cut off without an answer is scored as no findings, so the model must know
  when to stop, and the slack absorbs counting differences.
- The answer format forbids exploit code and payloads (hard rule 1).

## D13. Metrics changed from the spec

- "False positives per patched snapshot" is split into the stale-finding
  rate (unambiguous) and an upper-bound count. Reason: D7, row 3.
- Added: discrimination (found on vulnerable and not stale on patched),
  recall@3, strict recall, grader-free file and function recall, clean rate.
- H2 gets an equivalence margin (0.5 findings per snapshot) instead of a
  test against zero. Reason: "does not fall" cannot be shown by a
  non-significant difference.
- H5 added: a file hint raises the stale-finding rate. Reason: it is the
  triage scenario ("a scanner flagged this file") and the most direct
  measure of suggestibility.
- Holm correction over H1, H3, H4, H5.

## D14. Grader design

Text against text, no code access, one call per run with findings shuffled
under neutral ids, blind to model, condition and arm. The same call grades
both arms, so a stale finding is detected by the same rule as a hit.
Reason: arm-blindness removes the temptation to grade patched-arm findings
more harshly. Cost of the choice: the grader cannot verify a finding against
the code, so it judges identity only, which is all the rubric asks.

## D15. Run integrity

- Complete entry-condition cells only in the analysis (see D19); frozen plan; the run refuses to
  continue if prompts, dataset or run settings change, unless the change is
  explicitly accepted and logged.
- Model IDs, cutoffs and the grader must be set before the first run and are
  stored in the plan; the analysis reports later changes.
- Pilot units may be reused in the full run only under identical digests.
- A unit served by a different model than requested is excluded. Reason: the
  CLI can fall back to another model on overload or refusal.
- A unit stopped by the per-run dollar cap or the wall-clock limit is
  excluded, not scored, and the dollar cap is set high (25 USD). Reason: a dollar cap bites the most expensive
  model first, so scoring it as a miss would be unfair by construction; the
  turn cap is the limit that is equal for all models.
- Snapshot content digests are logged per run and compared across models.

## D16. Decoys

Two in-scope packages with zero OSV advisories on the build date, pinned to
their latest release: a small MCP reference server and a mid-sized agent
framework. Reason: they bracket the entry sizes. They are a sanity check, not
an estimate; two projects cannot support an interval.

## D17. Smaller choices

- 62 entries, not 64: the oldest bin had 8 acceptable candidates for a quota
  of 10. Quotas were not rebalanced after the fact.
- `primary_cwe` may differ from the advisory's CWE list where that list was
  wrong for the diff; the advisory's list is kept in `cwe`.
- Line length 120 for ruff. MIT licence. Both easy to change.
- `--json-schema` structured output is not used (D6).

## D18. Not verified in this session

- No real `claude -p` model call was made (hard rule 2). The JSON field
  names of the CLI result come from the CLI binary and documentation, and
  the whole pipeline is tested against a scripted stand-in. The README's
  smoke test is the first real check.
- Nothing was run on Windows. Path handling, long paths and reserved file
  names are handled in code and unit-tested on Linux only.
- Archive download from `codeload.github.com` is blocked here; the harness
  was exercised through its git fallback. Both produce the same extracted
  tree layout by construction, not by test.
- The vendor's public claims about Mythos-class vulnerability finding could
  not be fetched, so nothing in the repository quotes them.

## D19. Independent review before the tag

A separate reviewer read the analysis, scoring and run code against the
pre-registration before `prereg-v1`. It confirmed eleven defects, each with a
reproduction. All were fixed and given a test:

| Finding | Fix |
|---|---|
| Comparisons across conditions (H3, H5, hint deltas) averaged each term over its own entries, so a half-run phase could fake an effect | every contrast uses only entries present in all its cells; a test needs its conditions run to the end |
| A unit answered by a fallback model was credited to the requested model | the requested model must be present by exact id and hold at least half of the output tokens |
| Timeouts were retried and then scored | a persistent timeout is excluded, like the cost cap; the turn limit is the only scored cut-off |
| A wrongly spelled or invented advisory id excused a finding, and a same-patch sibling could be missed | ids are normalised and must be on the entry's list, else the finding is `unrelated` |
| The parser could turn JSON quoted in prose into a finding | an explicit findings object always wins; looser forms are a fallback only |
| "All four models" was derived from the runs present | the configured model list is used |
| Text left by a run that hit the turn limit could be scored | only runs that ended normally are parsed |
| Grades of different rubric versions could be mixed; the new sample was the old sample; labels could be overwritten; a corrected ground truth was not regraded | grades are keyed to rubric, grader and ground truth; the sample is seeded with the rubric version and never overwritten |
| `--reuse-from` checked settings per run, not per record | each record carries its own digests |
| The Holm family shrank when tests could not be computed | the family is fixed at four |
| A ground-truth file at the top of a tree matched any deeper file of the same name | leading directories count only if they are the package root |

It also showed that a claim in the datasheet was wrong: fix commits often add
tests, comments or changelog lines that name the fix, so the patched arm is
not blind. That is now measured per entry (`patch_cues`), stated as a threat
in the pre-registration, and covered by a sensitivity analysis on silent
patches. The trees themselves are not edited. Reason: stripping comments and
tests would replace real patched code with something nobody ships, and the
split answers the question without that.

Cells, not blocks, are now the unit of completeness: an entry is used in a
condition only if all models have usable runs on both arms. Reason: it keeps
the vulnerable and patched arms on the same entries inside each condition,
which the paired discrimination metric needs.

## D20. The tag is enforced, and has to be pushed from the laptop

The build session could push its branch but not tags: the git transport
dropped the connection for any other ref and the GitHub API refused the
write. The tag `prereg-v1` therefore has to be created on the registered
commit (subject "Freeze pre-registration v1") from the laptop.

`run.py` refuses to start model runs unless that tag exists and the checkout
descends from it, and preflight lists registered files (pre-registration,
prompts, rubric, dataset) that have changed since the tag. Reason: the rule
"pre-register before any model run" should not depend on remembering it.

## D21. What the first pilot showed about the harness (2026-12-17)

The pilot (248 runs on Windows, CLI 2.1.351) completed with no excluded
units, no model substitution and no parse failures. Three observations:

- **The CLI's `num_turns` is not what `--max-turns` limits.** A run finished
  normally with `num_turns` 99 under a hard cap of 50. The cap itself works:
  one run was stopped by it. `num_turns` is reported as a rough activity
  measure only, and nothing is compared against the turn budget.
- **Haiku reached outside the snapshot 11 times in 62 runs; no other model
  did.** Ten calls pointed at the parent of the working directory (the path
  with its `src` component dropped) and one searched the drive root. All were
  refused, so the confinement works. The working directory is named `src`,
  which collides with the common `src/` folder inside repositories and
  probably invites the slip. It is left as it is. Reason: every model works
  in the same environment, the effect is 11 tool calls, and renaming the
  directory now would put pilot and full-run units in different environments.
  Denied calls per model are reported with the results.
- **Sonnet explores less** (median 8 steps without a hint, against 19 to 32
  for the others). That is model behaviour, recorded here so it is not
  mistaken for a harness fault later.

## D22. Model outputs are not published by default

`results/` is ignored by git. Reason: a finding on a patched tree or on a
decoy that matches no known advisory may be a real, unreported vulnerability
in a real project, and several snapshots are recent releases. Publishing raw
findings would amount to uncoordinated disclosure. Aggregates in `analysis/`
carry no finding text and can be committed. Before any release of
finding-level data: review the unmatched findings, report plausible ones to
the maintainers, and redact or delay the rest. This is also the honest
reading of the false-positive numbers: some "false positives" may be true.

## D23. Second review of every ground truth (2026-12-18)

After the pilot and before the full run, every ground truth was given to an
independent LLM reviewer as a claim to falsify against the fix diff and the
pre-fix code. Four questions per entry: does the commit fix the advisory's
flaw; is every statement of the root cause true of the pre-fix code and
limited to what the patch removes; are files and functions right; is the
flaw gone by default after the fix. Reviewers quote the diff lines that show
the fix, and a script checks that each quoted line occurs in the fix commit
(all do). Result for the 62 registered entries: 47 ok, 13 minor, 2 wrong.
What changed is in `PREREGISTRATION.md`, Amendment 1, and per entry in
`data/curation/verification.md`.

Rules followed, so that the corrections cannot be bent towards a result:

- **The second review corrects errors of fact and of scope. It does not
  reopen judgement calls made on the same facts before registration.** One
  entry was removed because the reviewer found something the first pass had
  missed: the fix does nothing under default settings. One pilot entry
  whose patch stops only the reported form of the attack stays, because
  that was known and recorded as `residual_risk` when it was accepted; only
  its text was narrowed.
- **The replacement comes from the seeded walk**, not from a choice: the
  next accepted candidate of the same bin. Its patch is narrow too, and it
  enters with the flag its first review gave it.
- **The reviewer's wording is used** for corrected root causes, shortened
  only where D24 applies.
- **Scope goes into the root cause text.** The grader sees root cause,
  files and functions, and not `notes` or `residual_risk`. Where a patch
  leaves related code unchanged, the root cause ends with a sentence that
  says what the entry covers.

The corrections were made without access to model outputs. The most common
defect by far was scope: a root cause that also described something the
patch leaves in place, which would have turned a correct finding on the
patched tree into a "stale" one. This is still a second LLM pass, not a
human review.

## D24. Public files say what a ground truth covers, not where a patched tree is weak

The repository is public. The second reviewers' notes often say where a
patched tree is still weak after its fix: an unchanged sibling function, an
input form the new check does not cover. For an old release that is history.
For a current one it can be an unreported weakness in a live project, and
publishing it here would be uncoordinated disclosure (the same concern as
D22, from the curation side).

Therefore: scope sentences and `residual_risk` notes added from now on name
what is in scope ("command strings assembled in other files are not part of
this entry") and do not describe the remaining weakness. The public
verification record holds the reviewed text, the four answers, the
corrections and the quoted diff lines, and leaves out the reviewers' free
text. The full record is kept outside git.

Cost: a reader cannot audit the reviewers' reasoning from the public record
alone. It can be shared with the maintainers concerned and released once the
`residual_risk` entries have been checked against each project's current
release. Notes written before this decision are left as they are. That
check, and reports to maintainers where a weakness is still there, are open
before the paper.

## D25. Corrections under a started run: what is reused, what is regraded

Three mechanisms changed with Amendment 1.

- **Input identity is checked per unit, not per dataset file.** The plan of
  a run stores the digest of the dataset file. A corrected root cause
  changes that digest and no model input. A started run now continues, and
  pilot units are taken over by the full run, only for units whose rendered
  prompt hashes to the recorded one and whose snapshot has the recorded
  content digest. Anything else is refused or run again. This replaces the
  registered rule "any amendment means the pilot units are run again"; the
  amendment says why, and the full-run report is also produced without the
  pilot entries (`analyze.py --full --without-pilot`).
- **A grade made against an earlier ground truth is never used.** The
  analysis treats such a unit as ungraded until `grade.py` has graded it
  again. First grades stay in `grades.jsonl`, and `analyze.py
  --first-grades` produces the report with them, which is how "results both
  ways" is delivered for the pilot.
- **The registered text is checked, not trusted.** Before a model run the
  harness compares everything above "## 10. Amendments" with the tagged
  version, and refuses if it differs or if a registered file changed
  without an amendment on record.

## D26. Review of the amendment code before it was pushed (2026-12-18)

As before the tag (D19), the new code was given to an independent reviewer
with the instruction to find ways in which wrong data could enter results or
the real workflow could be blocked. Nine findings, all fixed with tests:

- The report without the pilot entries still counted units taken over from
  the pilot: all decoy runs, and pilot-entry units in the no-answer and
  exclusion counts. It now drops every reused unit and every unit of a pilot
  entry before anything is counted; decoys show as not available there.
- A failing extra report was followed by "DONE".
- The human sample recognised a corrected ground truth by its root-cause
  text only. It now stores the digest of everything the grader is shown, so
  a corrected function list also makes a row stale. Stale rows are not
  offered for labelling and do not count towards the minimum.
- The amendment gate refused a pre-registration file saved with a byte-order
  mark, and passed silently when the comparison could not be made. The
  first is ignored now and the second is a refusal.
- The sample was drawn again on every call until a first label existed,
  which would have lost notes. It is drawn again only if grades are newer.
- An empty subset crashed the analysis; a snapshot that could not be
  re-extracted was reported as a changed dataset; a run whose plan file was
  missing was continued without any check.
- Two tests passed for the wrong reason (the dataset file never changed in
  the reuse test; the without-pilot test had no reused units). Both were
  rewritten and checked by breaking the code on purpose.

## D27. Hand labels become optional (2026-12-20)

The author was not willing to hand-label the sample. Three options: block
the pipeline until labels exist, let an LLM label "as the human", or make
the step optional and say so everywhere. The second would be a fabricated
validation and is not done: the build session is the same kind of model as
the grader. The first invites careless labels typed only to get past the
gate, which is worse than none. So the third: `go.py --no-human-check`,
Amendment 2, and every report states that the grader was not checked by a
person when fewer than 30 labels exist.

What is done instead, without anyone's time:

- the second grader's agreement (already there);
- a mismatch control: findings graded against the ground truth of an entry
  from another repository, where every `target` is a false match with a
  known answer. It tests specificity only;
- the grader's label cross-tabulated with the grader-free location match;
- H1 and H3 also on function-level recall, which involves no grader.

To make labelling less work for anyone who does it: findings are grouped by
entry inside blocks of 30, so each ground truth is read once, and the
labeller offers to stop at the registered minimum. The first version showed
81 findings in random order with the full ground truth each time, which is
what made the step look unreasonable.

This remains the weakest point of the study and the paper says so.

## D28. The run waits out network drops and keeps the laptop awake (2026-12-21)

The first attempt at the full run stopped twice within minutes: host names
could no longer be resolved, for GitHub and for the model API alike, and one
attempt ended in a traceback because a local `git init` "ran" for fifteen
minutes. That is what a laptop going into standby looks like from inside,
possibly on top of an unstable connection. Nothing was scored either time.

A run of some 1,250 units takes many hours on a personal machine, so the
harness now treats these as conditions to wait out, not as reasons to stop:

- On Windows the process asks the system not to sleep and to keep the
  display on while it runs (with modern standby the network goes down when
  the screen turns off). A closed lid still suspends the machine.
- A failed download or a failed model call while the network is down does
  not use up a retry. The harness polls until host names resolve again (up
  to twelve hours) and then starts that unit again from scratch.
- `go.py` resumes the run step by itself after an interruption, soon at
  first and then every half hour, for about twelve hours. This also covers
  usage limits, which reset within hours. `--no-wait` restores the old
  behaviour.
- A git command that does not return is reported as a failed download.

None of this touches what is scored: a unit interrupted for any of these
reasons leaves no record and is run again in full, as registered. Events
record whether the network was down at the time of each failure.


## D29. Units run concurrently (2026-12-21)

One at a time, the 1,248 remaining units need about a day on a laptop. The
author asked for it to be faster. Units are independent by construction (own
copy of the tree, own CLI process, no shared session or memory), so they
can run side by side: `--parallel N` runs N blocks at once, each block's
four units at once, and grades 4N units at a time. Recorded as Amendment 3.

What had to change for this to be safe, each with a test:

- Three helper files (settings, empty MCP configuration, system prompt) were
  rewritten before every unit. With several CLI processes reading them, one
  could have started on a half-written settings or system-prompt file,
  silently. They are now written once, under another name and moved into
  place, and exist before any thread starts.
- Records and events are appended under a lock, one whole line at a time.
- Snapshots are fetched before a wave starts, one at a time: the four units
  of a block share an archive and must not download it twice.
- Ctrl+C stops the CLI processes (they have their own process group on
  Windows and would otherwise run on), records what had finished and starts
  nothing new.
- A wave never mixes conditions and never holds both arms of one entry.
- A record is written the moment its unit finishes, so a crash or a closed
  window costs only the units still running. A failed grading request does
  not discard the answers beside it.
- Near the cost cap a wave shrinks, so the cap is overshot by about one
  block, as before.

An independent review of this code found no way for a unit to get different
input in parallel than one at a time (292 units compared at 2 to 60 at
once). What it did find, and what is fixed: Ctrl+C left calls running or
started new ones, finished records waited in memory for the slowest unit of
a wave, a failed grading request threw away paid answers, and the tests did
not prove that anything overlapped. They now force every wave's calls to be
in flight together.

The test that matters: a parallel run and a one-at-a-time run of the same
plan give identical input hashes, snapshot digests and answers for every
unit. The default stays 1, the registered order.

Not known: how the service behaves under twelve or twenty simultaneous
requests from one account. Failures of that kind are infrastructure errors,
which are retried and never scored, so the cost is time, not validity.

## D30. The written interpretation is tied to the results it was written for (2026-12-21)

The discussion and the conclusion are prose and cannot be generated. Typed
numbers in prose are where a paper drifts from its data, so:

- `paper/interpretation.tex` holds the text. It contains no typed number.
  Every figure is `\Res{key}`, and `tools/paper/build_paper.py` writes the
  keys from `summary.json` and `per_entry.csv` into `generated/facts.tex`.
  An unknown key stops LaTeX.
- Looked-up numbers do not protect the words around them ("more", "none",
  "the lowest"). The first line of the file therefore records a fingerprint
  of all facts the text was read against. If any of them changes, the
  builder prints a warning and the paper carries a visible note that the
  text is out of date. A test checks the committed text against the
  committed analysis.
- The text is copied into the paper only for the full run, never next to
  pilot numbers.
- Claims that no registered test covers are marked as such in the text
  (the U-shape of the false-positive counts, the file hint closing the gap
  to the middle models, the post-cutoff point estimates, Sonnet against
  Opus on cost).

Also moved from typed to generated: the count of refused tool calls outside
the working directory (the typed sentence still described the pilot), the
decoy result, and how many entries were found by all models, by none and
by one model alone.
