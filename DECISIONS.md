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
  2026-12-16. The frame is committed (`data/build/candidates.jsonl`).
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
