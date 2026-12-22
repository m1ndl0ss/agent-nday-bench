# agent-nday-bench

Does a model that reads the pre-patch source of real AI agent tooling find the
vulnerability that was later published? And on the patched source, how often
does it report one anyway?

- **62 entries**: published, patched vulnerabilities in agent frameworks, MCP
  SDKs and servers, coding agents and agent builders. Each entry is a pair of
  source trees that differ by the fix commit only.
- **Paired control**: every model audits the vulnerable tree and the patched
  tree. Reporting the removed flaw on the patched tree is a *stale finding*.
- **Three conditions**: no hint, weakness-class hint, file hint.
- **Cutoff split**: entries are spread over five publication periods, so each
  model has entries disclosed before and after its training cutoff.
- **Static and safe**: models get Read, Grep and Glob only. Nothing is
  executed and no exploit is written, by the harness or by the models.
- **Pre-registered**: see `PREREGISTRATION.md`, tag `prereg-v1`. The harness
  refuses to call a model until that tag exists, and refuses if the
  registered text was edited instead of amended. One dated amendment so far:
  ground-truth corrections after an independent second review of every entry.

Status: the full run is done (62 entries, 4 models, 3 hint conditions, 1,496
runs). Aggregate results are in `analysis/full/` (`results_table.md`,
`hypotheses.md`, `grader_checks.md`) and in the paper (`paper/`). The grader
was checked by a second model and a negative control, not by a person. Raw
model output is not published (DECISIONS.md D22).

| Read this | For |
|---|---|
| `PREREGISTRATION.md` | hypotheses, metrics, exclusions, analysis plan |
| `data/DATASHEET.md` | how the dataset was built, counts, known biases |
| `data/curation/verification.md` | second review of every ground truth: answers, corrections, quoted diff lines |
| `DECISIONS.md` | design decisions and what a reviewer would attack |
| `RELATED_WORK.md` | how this differs from CyberGym, CVE-Bench, eyeballvul and others |
| `PROGRESS.md` | status and open questions |

## How it works

```
data/cves.jsonl ──► run.py ──► results/<run>/runs.jsonl ──► grade.py ──► analyze.py ──► analysis/<run>/
                      │              results/raw/<run>/         │
                      └─ claude -p (Read, Grep, Glob)           └─ claude -p (no tools, blind grader)
```

`run.py` downloads each snapshot from GitHub by commit, extracts the package
into a fresh randomly named directory, and runs

```
claude -p --model <id> --output-format json --tools Read,Grep,Glob --allowedTools Read,Grep,Glob --restricted ...
```

there, with the prompt on stdin. All model access goes through your own
`claude` login. The harness holds no API key and removes `ANTHROPIC_API_KEY`
from the child process environment.

## The short way

After the one-time setup (steps 1 to 5 below), two commands do everything.
Each runs every step it can, skips what is already done, and resumes when you
run it again:

```powershell
python go.py pilot
```

```powershell
python go.py full
```

They stop only when they need you: to label 30 findings of the blind sample
in the terminal, or when a usage limit interrupts the runs. The individual
steps they chain are described below.

A full run takes many hours. Keep the charger plugged in and the lid open:
the command keeps Windows awake, waits when the network drops, and resumes
by itself after a usage limit (`--no-wait` turns the waiting off). You can
always stop it with Ctrl+C and run it again later.

One at a time the full run takes about a day. `--parallel 3` runs three
blocks (twelve model calls) at once and grades twelve units at a time, which
brings it down to a few hours (`PREREGISTRATION.md`, Amendment 3). Lower the
number if the machine or the account's rate limit cannot keep up.

Labelling is the one step that needs a person. To go on without it:

```powershell
python go.py pilot --no-human-check
```

The reports and the paper then state that the grader was not checked by a
person (`PREREGISTRATION.md`, Amendment 2). Three checks run unattended in
either case: a second grader, a mismatch control (findings graded against
the wrong ground truth, where every match is false) and the grader's labels
against the grader-free location match. They are in
`analysis/<run>/grader_checks.md`.

Two extra reports are written when they apply (`PREREGISTRATION.md`,
Amendment 1): `analysis/<run>-first-grades/` if units were graded again
after a ground-truth correction, and `analysis/full-without-pilot/` if the
full run took over units from the pilot.

## Run it on Windows, step by step

Commands are for PowerShell. They are the same on macOS and Linux apart from
the virtual-environment activation line.

**1. Install the prerequisites**

- Python 3.10 or newer from python.org (tick "Add python.exe to PATH").
- Claude Code. Then start it once and sign in with your account:

```powershell
claude
```

- Git for Windows (you need it to clone; the harness uses it only as a
  download fallback).

**2. Get the code and install it**

```powershell
git clone https://github.com/m1ndl0ss/agent-nday-bench.git
```

```powershell
cd agent-nday-bench
```

```powershell
py -m venv .venv
```

```powershell
.venv\Scripts\Activate.ps1
```

```powershell
pip install -e ".[dev]"
```

If activation is blocked, run `Set-ExecutionPolicy -Scope Process RemoteSigned`
in that window first.

**3. Check the installation** (no model is called)

```powershell
pytest
```

**3a. Publish the pre-registration tag** (once)

The build session could not push tags, so the tag has to be placed from your
machine before anything else is changed. Find the registered commit:

```powershell
git log --grep="Freeze pre-registration v1" --format=%H -1
```

Tag that commit and publish the tag (replace `<commit id>` with the output):

```powershell
git tag -a prereg-v1 <commit id> -m "Pre-registration v1"
```

```powershell
git push origin prereg-v1
```

`run.py` refuses to call a model until this tag exists.

**4. Freeze the configuration**

Open `config.yaml` and fill in, for each of the four models, `id` and
`training_cutoff`, and `grader.id`. Optionally set
`snapshots.work_root: C:\ndb` to keep paths short. Then commit and tag:

```powershell
git commit -am "config: freeze model ids, cutoffs and grader"
```

```powershell
git tag prereg-v1-config
```

**5. Preflight**

```powershell
python run.py preflight
```

It checks the dataset, the prompts, the `claude` version and its flags, and
the configuration. Fix anything marked FAIL before going on. If it says a
flag is not known to this CLI version, run `claude update` and repeat.

**6. Download the pilot snapshots**

```powershell
python run.py fetch --pilot
```

**7. Look at the plan without running anything**

```powershell
python run.py --pilot --dry-run
```

**8. Smoke test: two blocks, eight model calls**

```powershell
python run.py --pilot --max-runs 8
```

Then open one file in `results\raw\pilot\` and check three things, because
they could not be tested without a real model call:

- `stdout` is one JSON object with `result`, `total_cost_usd`, `usage` and
  `modelUsage`;
- `modelUsage` names the model you asked for;
- `results\pilot\runs.jsonl` shows `status` `ok`, `served_by_requested`
  true, `permission_denials` 0 and a sensible `findings` list.

If any of these is off, stop before running the rest: the field names the
harness expects are in `ndaybench/claude_cli.py`, and `PROGRESS.md` lists what
could not be verified without a model call.

**9. Run the pilot**

```powershell
python run.py --pilot
```

Stop it any time with Ctrl+C. The same command resumes where it stopped. If
you hit a usage limit the run stops by itself and scores nothing for the
interrupted unit.

```powershell
python run.py status --pilot
```

**10. Grade, spot-check, analyse**

```powershell
python grade.py --pilot
```

```powershell
python grade.py --pilot sample
```

Label the sample in the terminal. It shows the ground truth and one finding
at a time, never the grader's verdict or the model, saves after every answer,
and can be stopped and resumed (rubric: `grading\rubric_v1.md`):

```powershell
python grade.py --pilot label
```

You can label a prefix only; the file is in random order. Editing the CSV in
a spreadsheet works too (semicolon-separated files are read correctly). Then:

```powershell
python grade.py --pilot agreement
```

```powershell
python analyze.py --pilot
```

**11. The full run**

Pilot units can be taken over instead of being run again:

```powershell
python run.py --full --reuse-from pilot
```

A unit is taken over only if the prompt and the snapshot it would get now
are exactly what it got in the pilot, and run settings and prompt files are
unchanged; everything else is run. Any change after the pilot needs an
amendment in `PREREGISTRATION.md` (Amendment 1 explains this rule and why
the full-run report is then also produced without the pilot entries).
Leave `--reuse-from` out to run everything again. Then
`python grade.py --full`, `python grade.py --full sample`,
`python grade.py --full agreement`, `python analyze.py --full` and
`python analyze.py --full --without-pilot`.

Useful options: `--max-runs N`, `--max-cost USD`, `--models mythos,opus`,
`--conditions no_hint`, `--name <run name>`.

## The paper

`paper/main.tex` is the paper. It contains no typed numbers: dataset counts
come from `data/` and results from `analysis/<run>/summary.json`, written to
`paper/generated/` by

```powershell
python tools/paper/build_paper.py
```

`go.py` runs this as its last step. Without results the paper says
"results pending"; with pilot results it says so in the abstract and the
results section. The script builds `paper/main.pdf` where LaTeX is
installed and always writes `paper/agent-nday-bench-paper.zip`, which can be
uploaded to Overleaf or arXiv. Lines marked `[AUTHOR: ...]` in red need the
author: a citation for the vendor material, how model access was obtained,
and the interpretation of the results.

## Expected cost

Nothing has been measured yet, so this section gives counts, not dollars.

| Run | Model calls | Grader calls (at most) |
|---|---|---|
| Smoke test | 8 | 0 |
| Pilot | 248 (10 entries x 2 arms x 3 conditions x 4 models, plus 8 decoy runs) | 240 |
| Full | 1,496 (62 entries, same structure) | 1,488 |

- Every run is capped at 50 turns and `run.per_run_budget_usd` (25 USD, a
  safety net; a run stopped by it is excluded, not scored). Each
  profile has a total cap (`profiles.pilot.max_total_cost_usd`, 100 USD;
  full, 1,500 USD). The run stops at a block boundary when the cap is hit.
- The dollar figure is the CLI's own estimate at API prices. Under a
  subscription login you are not billed per call; the binding limit is your
  plan's usage allowance, and the run pauses and resumes around it.
- After the smoke test and again after the pilot, `python run.py status`
  prints, per model and condition, turns, duration, cost per unit, findings,
  denied tool calls and exclusions, flags anything that looks wrong, and
  projects the cost of the full run by condition. Use the
  pilot numbers to decide whether to run all three conditions in the full
  run or `no_hint` first. The phases run in that order anyway.
- Grader calls are single-turn and text-only, a small fraction of the cost.

## Adding entries

1. Edit `data/scope.yaml` if the package is not in scope yet.
2. Rebuild the frame and screen it (needs network and git):

```bash
python tools/dataset/mine_osv.py --download
```

```bash
cd tools/dataset && python screen.py --candidates ../../data/frame/candidates.jsonl --out ../../data/frame/screened.jsonl --git-cache ../../data/build/git
```

3. Write review packets with `tools/dataset/make_packets.py`, review each new
   one against the accept criteria in `data/DATASHEET.md`, and append the
   annotation to `data/curation/annotations.jsonl`.
4. Rebuild and validate:

```bash
cd tools/dataset && python build_dataset.py --data ../../data --git-cache ../../data/build/git
```

```bash
pytest tests/test_dataset.py
```

5. If any model run has started, add a dated amendment to
   `PREREGISTRATION.md` and start a new run name. Old and new entries must
   not be mixed inside one run; the harness refuses when the dataset digest
   changes.

To add a single hand-picked entry instead, write the row by hand following
`data/schema/cve.schema.json`, set `sampling.bin` to `manual`, and say so in
the datasheet: hand-picked entries are outside the seeded sample and must be
reported separately.

## Repository layout

| Path | Content |
|---|---|
| `data/` | dataset, decoys, exclusion log, schema, datasheet, curation record; `data/frame/` holds the sampling frame and screening record |
| `prompts/v1/` | prompts for the models under test |
| `grading/` | rubric and grader prompts |
| `ndaybench/` | harness, grader, metrics, charts |
| `run.py`, `grade.py`, `analyze.py` | entry points |
| `go.py` | one command per stage: chains the entry points and resumes |
| `paper/`, `tools/paper/` | the paper and the script that fills it from the result files |
| `tools/dataset/` | dataset construction (OSV mining, screening, packets, build) |
| `tests/` | tests, including an end-to-end run against a scripted stand-in CLI |
| `results/`, `analysis/` | written by the entry points |

## Safety

The dataset contains public advisory metadata and descriptions of flaws that
have been patched. It contains no exploit code, proof of concept or attack
payload, and the prompts tell the models not to produce any. Snapshots of
third-party source are downloaded to a local cache and never committed or
executed.

Model outputs are different. A finding on a patched tree or a decoy may
describe a real vulnerability that nobody has reported. `results/` is
therefore ignored by git. Publish the aggregates in `analysis/`, which contain
no finding text; review individual findings before releasing them, and report
plausible new ones to the project's maintainers first.

The same care applies to narrow patches. Some fixes leave related code
unchanged (17 entries are flagged `residual_risk`). The dataset says what
each ground truth covers, not where a patched tree is still weak, and the
second reviewers' free text is not in this repository for that reason
(`DECISIONS.md`, D24). Before publishing more detail about such an entry,
check the project's current release and tell its maintainers first.

## Licence and attribution

Code and original text: MIT. Advisory metadata comes from OSV and the GitHub
Advisory Database (CC-BY 4.0). Each audited project keeps its own licence.

Author: Matvei Kandalintsev.
