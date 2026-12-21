# Progress

Status on 2026-12-20: pilot run, regraded after Amendment 1 and graded by the
second grader (agreement between the graders on the pilot: kappa 0.96 for
target against the rest). Hand labels became optional (Amendment 2). The
paper is written and is filled from the result files. Open:
`python go.py pilot --no-human-check`, then `python go.py full
--no-human-check`, then push `analysis/` and `paper/` so the discussion can
be written.

2026-12-21: the full run was started twice and stopped within minutes each
time because the laptop lost its network (probably standby). Nothing was
scored. The harness now keeps Windows awake, waits out outages and resumes
by itself (DECISIONS.md D28). 248 of 1,496 units are done (the pilot's).

`results/` is not committed (DECISIONS.md D22).

## Done

- **M0** Recon and data path (DECISIONS.md D0, D1). RELATED_WORK.md.
- **M1** Dataset: 62 entries (10 pilot), 2 decoys, 1,446 logged exclusions,
  schema, datasheet. Frame of 1,508 advisories committed.
- **M2** Harness: `run.py` (preflight, fetch, dry run, resumable capped runs,
  raw output, cost and token logging, balanced seeded order).
- **M3** Grading and analysis: automatic file and function checks, blind LLM
  grader, human sample export and agreement, metrics with bootstrap
  intervals, H1 to H5, three charts.
- **M4** PREREGISTRATION.md, README.md. Tag placed locally only; see above.
- 88 tests pass; ruff clean. The end-to-end tests drive the whole pipeline
  against a scripted stand-in for the CLI.
- An independent review before the tag found eleven defects in analysis,
  scoring and run logic. All are fixed and tested (DECISIONS.md D19).
- All 62 entries, both arms, and both decoys were fetched and extracted
  through the harness; every ground-truth file is present (checked again
  after Amendment 1).
- **Pilot** run on the laptop, 2026-12-17: 248 of 248 units, none excluded
  (DECISIONS.md D21).
- **Second review** of every ground truth and **Amendment 1**, 2026-12-18
  (DECISIONS.md D23 to D26, `data/curation/verification.md`).
- `go.py`: one command per stage. 150 tests pass; ruff clean.
- `--parallel N`: units run concurrently (Amendment 3, DECISIONS.md D29).
- **Amendment 2**, 2026-12-20: hand labels optional, mismatch control and
  other automated checks of the grader (DECISIONS.md D27).
- **Paper** in `paper/`, filled by `tools/paper/build_paper.py`; compiles
  with and without results.

## Next (on the laptop)

1. `git pull`, then `python go.py pilot --no-human-check` (or without the
   flag, to label 30 findings first). Writes `analysis/pilot/`,
   `analysis/pilot-first-grades/` and fills the paper with pilot numbers.
2. `python go.py full --no-human-check --parallel 3`. Takes over the pilot units, runs
   the rest, writes `analysis/full/` and `analysis/full-without-pilot/` and
   fills the paper.
3. `git add analysis paper`, commit, push. These hold aggregates only.

## Open questions for Matvei

1. **Reuse of pilot units.** Amendment 1 relaxes the registered rule that
   any amendment means running the pilot units again. The default now takes
   them over when their input is identical and reports every test a second
   time without the pilot entries. `--no-reuse` is the strict reading and
   costs about a sixth more. Your call; the default is the cheaper one.
2. **Narrow patches and disclosure.** The repository is public. 17 entries
   are flagged `residual_risk`: the fix leaves related code unchanged. The
   second reviewers' notes say where; they are not committed
   (DECISIONS.md D24). A static check of all 17 against each project's
   current default branch was done on 2026-12-18; its result is in a private
   file handed over outside git. Report to the maintainers what is still
   there before publishing more detail about those entries.
3. **Hand labels.** Not doing them is the weakest point of the study
   (DECISIONS.md D27). Thirty labels take about fifteen minutes with the
   grouped labeller and would let the paper report agreement with a person.
4. **Paper.** Three places need you, marked `[AUTHOR: ...]`: the citation
   for the vendor material on Mythos-class models, how access to the
   strongest model was obtained, and the reports to maintainers.
5. **Human check of ground truths.** Two LLM passes have now read every
   ground truth against its diff; no human has. `data/curation/pilot_review.md`
   is a checklist for the 10 pilot entries if you want to read them yourself.
6. **Cutoffs and the vendor citation.** All four training cutoffs are set to
   2026-06-30 in `config.yaml`; confirm them against the vendor's model
   documentation and keep the source for the paper.
