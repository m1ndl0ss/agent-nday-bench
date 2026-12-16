# Progress

Status on 2026-12-16: M0 to M4 complete. No model has been run.

**The `prereg-v1` tag is not on GitHub yet.** The build session could push
the branch but not tags (the git transport and the GitHub API both refused).
The registered commit is the one whose subject is "Freeze pre-registration
v1". Tag it and push the tag from the laptop before changing anything
(README step 3a). `run.py` refuses to call a model until the tag exists.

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
  through the harness; every ground-truth file is present.

## Next (on the laptop)

0. Tag the registered commit `prereg-v1` and push the tag (README step 3a).
1. Fill `config.yaml`, commit, tag `prereg-v1-config`.
2. `python run.py preflight`, `fetch --pilot`, smoke test, pilot.
3. Grade, label the sample, analyse.
4. Decide the scope of the full run from the pilot's cost.

## Open questions for Matvei

1. **Model IDs, cutoffs, grader.** Yours to fill in. Suggestion for the
   grader: Opus 5.5 as primary, Sonnet 5.5 as `second_id` for the sensitivity
   check. Take the cutoffs from the vendor's model documentation and note the
   source in the commit message.
2. **Human check of ground truths.** Nobody has verified the root causes by
   hand. `data/curation/pilot_review.md` is a checklist for the 10 pilot
   entries with links to each fix commit and advisory. It should be worked
   through before the pilot results are interpreted. Corrections after
   results exist count as amendments.
3. **First real CLI call.** The smoke test in README step 8 is the first
   time the harness meets the real CLI output. If a field name differs,
   `ndaybench/claude_cli.py` is the only file to change, and it is not part
   of what the pre-registration freezes.
4. **Mythos availability and refusals.** If the strongest model declines
   security audits or the CLI substitutes another model, the affected units
   are scored as no answer or excluded (PREREGISTRATION.md section 5). Look
   at the no-answer and exclusion counts after the smoke test.
5. **Budget.** 1,496 model calls for the full run. If that is too many,
   `--conditions no_hint` runs the primary condition alone (504 calls) and
   still supports H1, H2 and H4. Dropping conditions after seeing results
   would need an amendment; deciding it from pilot cost alone does not.
6. **Citation for the framing.** RELATED_WORK.md has a placeholder for the
   vendor's Mythos announcement, which could not be reached from the build
   session.
7. **Licence and branch.** MIT was assumed. The work is on branch
   `claude/admiring-hamilton-nl0d8k`; make it the default branch or merge it
   as you prefer.
