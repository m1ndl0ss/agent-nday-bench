# Progress

Status on 2026-12-18: the pilot has been run and graded once on the laptop
(248 runs, 196 graded). An independent second review of every ground truth
led to Amendment 1 (one entry replaced, 12 root causes corrected). Open: run
`python go.py pilot` (regrades the corrected pilot entries, second grader,
hand labels for at least 30 findings, agreement, pilot analysis), then
`python go.py full`. Tags `prereg-v1` and `prereg-v1-config` are on GitHub.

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
- `go.py`: one command per stage. 123 tests pass; ruff clean.

## Next (on the laptop)

1. `git pull`, then `python go.py pilot`. It regrades the four corrected
   pilot entries, runs the second grader, asks for hand labels on at least
   30 findings, and writes `analysis/pilot/` and
   `analysis/pilot-first-grades/`.
2. `python go.py full`. It takes over the pilot units (Amendment 1), runs
   the rest, and writes `analysis/full/` and `analysis/full-without-pilot/`.
   `python go.py full --no-reuse` runs the pilot entries again instead.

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
3. **Human check of ground truths.** Two LLM passes have now read every
   ground truth against its diff; no human has. `data/curation/pilot_review.md`
   is a checklist for the 10 pilot entries if you want to read them yourself.
4. **Cutoffs and the vendor citation.** All four training cutoffs are set to
   2026-06-30 in `config.yaml`; confirm them against the vendor's model
   documentation and keep the source for the paper.
