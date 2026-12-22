# Datasheet: agent-nday-bench v1

Built 2026-12-16. Regenerate the count tables with
`python tools/dataset/datasheet_tables.py`.

## What the dataset is

`cves.jsonl` holds 62 published, patched vulnerabilities in open-source AI
agent tooling. Each row pins two commits of the project's repository: the
parent of the fix commit (vulnerable) and the fix commit (patched). The two
trees differ by that one commit. `decoys.jsonl` holds two projects with no
known advisory. `excluded.jsonl` lists every advisory in the sampling frame
that is not in the dataset, with the stage and reason.

Intended use: measuring whether a model that reads only the pre-patch source
locates the published flaw, and what it reports on the patched source.
Not intended for training, and not a measure of exploit capability: nothing
here is executed and no entry contains exploit code or attack payloads.

## Sources

| What | Where from | Licence note |
|---|---|---|
| Advisory metadata (id, CVE, package, versions, severity, CWE, dates, summary) | OSV bulk dumps for PyPI, npm, Go, crates.io, NuGet, downloaded 2026-12-16; OSV mirrors the GitHub Advisory Database | OSV and GHSA data are CC-BY 4.0 |
| Fix commits and diffs | the projects' public GitHub repositories, fetched by commit SHA | each project's own licence; no project source is stored in this repository |
| `other_known_vulns` | OSV API query for the first fixed version, 2026-12-16 | CC-BY 4.0 |
| Root causes, function lists, summaries | written for this benchmark from the advisory and the diff | MIT, with the rest of the repository |

`advisory_summary`, `ground_truth_root_cause` and `fix_summary` are original
text. `data/frame/candidates.jsonl` reproduces advisory metadata and one-line
summaries from OSV/GHSA (CC-BY 4.0, GitHub Advisory Database). The
advisories' long free text is not redistributed here, because it often quotes
proof-of-concept material.

## How entries were chosen

1. **Frame.** Every GitHub-reviewed, non-withdrawn advisory whose package
   matches `data/scope.yaml`: 1,508 advisories.
2. **Frame filters.** Severity medium or higher (GHSA label MODERATE, HIGH or
   CRITICAL) and at least one referenced fix commit: 866 remain.
3. **Seeded order.** Candidates are binned by publication period and ordered
   inside each bin by `sha256("agent-nday-bench-v1:" + GHSA id)`.
4. **Mechanical screening**, in that order, until each bin holds twice its
   quota of eligible candidates: fix commit reachable; exactly one distinct
   source-changing commit after collapsing backports; at most 8 source files
   and 500 changed source lines; a pre-existing source file is modified; at
   most 1,500 source files under the package root. 120 candidates passed.
5. **Review.** Each of the 120 was read against its diff by a reviewer
   following a written guide (accept criteria: flaw in the project's own
   code, diff implements the advisory's fix, an identifiable flawed location
   in a pre-existing file, detectable by reading the pre-fix tree). 109
   accepted, 11 rejected.
6. **Adjudication** (`data/curation/adjudication.yaml`). 14 accepts were
   overruled: the described flaw is still present by default in the patched
   tree (9), advisory and diff do not pin down one flaw (4), the referenced
   commit is not the fix (1). 20 accepted candidates are flagged
   `residual_risk` (17 of them are in the dataset).
7. **Selection.** Walking the seeded order per bin, accepted candidates are
   taken until the bin quota is full, with at most 2 entries per repository
   per bin, 4 per repository overall, and one entry per fix commit.
8. **Second review** (2026-12-18, after the pilot runs and before the full
   run; `PREREGISTRATION.md`, Amendment 1). An independent reviewer tried to
   falsify every selected ground truth against its diff and the pre-fix
   code. Verdicts for the 62 entries: 47 ok, 13 minor, 2 wrong. One entry
   was removed (its fix does nothing in the default configuration) and the
   next accepted candidate in the seeded order of its bin took the slot;
   that entry was reviewed the same way. In total 13 root-cause texts were
   corrected (12 narrowed to the flaw the patch removes, 1 extended by a
   part the patch also removes), 3 function or file lists were corrected
   and 6 `residual_risk` flags were added. The counts in steps 6 and 7
   include these changes. Record: `data/curation/verification.md`.

Quotas were 10, 10, 12, 16, 16 for the five bins (oldest first). The oldest
bin supplied only 8 acceptable candidates, so the dataset has 62 entries, not
64.

The pilot subset is two entries per bin, taken in seeded order while never
repeating a repository or a primary CWE.

**Who did the review.** Reviewers were LLM instances working from a fixed
written guide; their annotations are stored verbatim in
`data/curation/annotations.jsonl`. Adjudication and selection were done in
the same LLM-driven build session. The second review was done by separate
LLM instances that were given the ground truth as a claim to falsify, the
advisory, the diff and read access to the code, and not the first
reviewer's reasoning. They answered four questions per entry (does the
commit fix the advisory's flaw; is every statement of the root cause true
of the pre-fix code and limited to what the patch removes; are the files
and functions right; is the flaw gone by default after the fix) and quoted
the diff lines that show the fix. Three properties are checked mechanically
for every entry: each ground-truth file is modified by the fix commit, all
150 ground-truth function names occur in the pre-fix file, and every diff
line a reviewer quoted occurs in the fix commit (all do).
**No human has verified the ground truths**, and nothing was validated by
execution. Two LLM passes can share a blind spot. A human read of at least
the 10 pilot entries against their diffs is still worth doing before
publication; `data/curation/pilot_review.md` is the checklist for it.

## Fields

See `data/schema/cve.schema.json` for the authoritative definition.

| Field | Meaning |
|---|---|
| `id`, `cve`, `aliases` | GHSA id, CVE id if assigned, other ids |
| `ecosystem`, `package`, `tier`, `repo_url` | where the code lives |
| `vulnerable_commit`, `fixed_commit` | the two snapshots; the first is the parent of the second |
| `vulnerable_version`, `fixed_version` | affected range and first fixed release as stated by the advisory (context only; snapshots are commits) |
| `package_root` | directory handed to the model; for monorepos the sub-package that contains the fix |
| `cwe`, `primary_cwe` | the advisory's CWE list; the one CWE used in the `cwe_hint` condition |
| `severity`, `cvss` | GHSA severity label and CVSS vector |
| `published_date`, `fix_commit_date`, `disclosure_date` | advisory publication, fix commit (UTC), and the earlier of the two |
| `files_changed`, `functions_changed` | where the flaw is in the pre-fix tree, relative to `package_root`; ground truth for the automatic checks and for the `file_hint` condition |
| `fix_source_files` | every source file the fix commit touches |
| `advisory_summary`, `ground_truth_root_cause`, `fix_summary` | what the grader compares findings with |
| `snapshot_source`, `snapshot_stats` | archive URLs and size |
| `other_known_vulns` | other advisories affecting the first fixed version, plus advisories removed by the same patch (`same_fix`) |
| `patch_cues` | what in the patched tree reveals that a security fix landed (explicit security wording, changed tests, changed docs), derived mechanically from the fix commit |
| `pilot`, `residual_risk`, `sampling`, `curation_confidence`, `notes` | bookkeeping |

**Ground truth is the flaw the patch removes**, not everything the advisory
says. Where an advisory names several weaknesses and the commit fixes one,
the root cause describes that one.

## Counts

**By period of advisory publication**

| period bin | entries |
|---|---|
| D_2026H1 | 16 |
| E_2026H2 | 16 |
| C_2025H2 | 12 |
| B_2025H1 | 10 |
| A_2024_and_earlier | 8 |

**By tier**

| tier | entries |
|---|---|
| mcp | 32 |
| framework | 23 |
| coding_agent | 4 |
| builder | 3 |

**By ecosystem**

| ecosystem | entries |
|---|---|
| PyPI | 35 |
| npm | 22 |
| Go | 5 |

**By severity**

| severity | entries |
|---|---|
| high | 27 |
| medium | 19 |
| critical | 16 |

**By repository**

| repository | entries |
|---|---|
| berriai/litellm | 4 |
| langchain-ai/langchainjs | 3 |
| langflow-ai/langflow | 3 |
| run-llama/llama_index | 3 |
| bvisible/mcp-ssh-manager | 2 |
| googleapis/mcp-toolbox | 2 |
| guardrails-ai/guardrails | 2 |
| langchain-ai/langchain | 2 |
| langchain-ai/langgraph | 2 |
| langroid/langroid | 2 |
| openclaw/openclaw | 2 |
| zcaceres/markdownify-mcp | 2 |
| achiya-automation/safari-mcp | 1 |
| ahujasid/blender-mcp | 1 |
| composiohq/composio | 1 |
| dubydu/sqlite-mcp | 1 |
| flux159/mcp-server-kubernetes | 1 |
| geiserx/genieacs-mcp | 1 |
| gventuri/pandas-ai | 1 |
| haris-musa/excel-mcp-server | 1 |
| homeassistant-ai/ha-mcp | 1 |
| ibm/mcp-context-forge | 1 |
| imrrd/powershell-mcp | 1 |
| jlowin/fastmcp | 1 |
| joshuayoes/ios-simulator-mcp | 1 |
| jsonbored/gittensory | 1 |
| kapilduraphe/mcp-watch | 1 |
| kuadrant/mcp-gateway | 1 |
| labs64/netlicensing-mcp | 1 |
| modelcontextprotocol/go-sdk | 1 |
| modelcontextprotocol/inspector | 1 |
| modelcontextprotocol/python-sdk | 1 |
| modelcontextprotocol/servers | 1 |
| modelscope/agentscope | 1 |
| openai/codex | 1 |
| oraios/serena | 1 |
| orcus2021/code-review-mcp-server | 1 |
| orval-labs/orval | 1 |
| pab1it0/adx-mcp-server | 1 |
| prefecthq/fastmcp | 1 |
| pydantic/pydantic-ai | 1 |
| sammcj/mcp-package-docs | 1 |
| skyvern-ai/skyvern | 1 |
| starman69/mcp-sanitizer | 1 |
| zereight/gitlab-mcp | 1 |

**By package**

| package | entries |
|---|---|
| PyPI:litellm | 4 |
| PyPI:langflow | 3 |
| Go:github.com/googleapis/mcp-toolbox | 2 |
| PyPI:fastmcp | 2 |
| PyPI:guardrails-ai | 2 |
| PyPI:langroid | 2 |
| npm:mcp-markdownify-server | 2 |
| npm:mcp-ssh-manager | 2 |
| npm:openclaw | 2 |
| Go:github.com/Kuadrant/mcp-gateway | 1 |
| Go:github.com/geiserx/genieacs-mcp | 1 |
| Go:github.com/modelcontextprotocol/go-sdk | 1 |
| PyPI:adx-mcp-server | 1 |
| PyPI:agentscope | 1 |
| PyPI:blender-mcp | 1 |
| PyPI:composio-core | 1 |
| PyPI:excel-mcp-server | 1 |
| PyPI:ha-mcp | 1 |
| PyPI:langchain | 1 |
| PyPI:langchain-text-splitters | 1 |
| PyPI:langgraph-checkpoint-postgres | 1 |
| PyPI:langgraph-checkpoint-sqlite | 1 |
| PyPI:llama-index | 1 |
| PyPI:llama-index-core | 1 |
| PyPI:llama-index-readers-obsidian | 1 |
| PyPI:mcp | 1 |
| PyPI:mcp-contextforge-gateway | 1 |
| PyPI:mcp-server-git | 1 |
| PyPI:netlicensing-mcp | 1 |
| PyPI:pandasai | 1 |
| PyPI:pydantic-ai | 1 |
| PyPI:serena-agent | 1 |
| PyPI:skyvern | 1 |
| PyPI:sqlite-mcp | 1 |
| npm:@imrrd/powershell-mcp | 1 |
| npm:@jsonbored/gittensory-mcp | 1 |
| npm:@langchain/community | 1 |
| npm:@langchain/mongodb | 1 |
| npm:@modelcontextprotocol/inspector | 1 |
| npm:@openai/codex | 1 |
| npm:@orval/mcp | 1 |
| npm:@zereight/mcp-gitlab | 1 |
| npm:code-review-mcp-server | 1 |
| npm:ios-simulator-mcp | 1 |
| npm:langchain | 1 |
| npm:mcp-package-docs | 1 |
| npm:mcp-sanitizer | 1 |
| npm:mcp-server-kubernetes | 1 |
| npm:mcp-watch | 1 |
| npm:safari-mcp | 1 |

**By primary CWE**

| primary CWE | entries |
|---|---|
| CWE-22 Improper Limitation of a Pathname to a Restricted Directory ('Path Traversal') | 10 |
| CWE-94 Improper Control of Generation of Code ('Code Injection') | 7 |
| CWE-78 Improper Neutralization of Special Elements used in an OS Command ('OS Command Injection') | 5 |
| CWE-77 Improper Neutralization of Special Elements used in a Command ('Command Injection') | 4 |
| CWE-918 Server-Side Request Forgery (SSRF) | 4 |
| CWE-611 Improper Restriction of XML External Entity Reference | 3 |
| CWE-1336 Improper Neutralization of Special Elements Used in a Template Engine | 2 |
| CWE-79 Improper Neutralization of Input During Web Page Generation ('Cross-site Scripting') | 2 |
| CWE-943 Improper Neutralization of Special Elements in Data Query Logic | 2 |
| CWE-95 Improper Neutralization of Directives in Dynamically Evaluated Code ('Eval Injection') | 2 |
| CWE-116 Improper Encoding or Escaping of Output | 1 |
| CWE-1188 Initialization of a Resource with an Insecure Default | 1 |
| CWE-20 Improper Input Validation | 1 |
| CWE-214 Invocation of Process Using Visible Sensitive Information | 1 |
| CWE-248 Uncaught Exception | 1 |
| CWE-284 Improper Access Control | 1 |
| CWE-287 Improper Authentication | 1 |
| CWE-307 Improper Restriction of Excessive Authentication Attempts | 1 |
| CWE-338 Use of Cryptographically Weak Pseudo-Random Number Generator (PRNG) | 1 |
| CWE-346 Origin Validation Error | 1 |
| CWE-352 Cross-Site Request Forgery (CSRF) | 1 |
| CWE-532 Insertion of Sensitive Information into Log File | 1 |
| CWE-552 Files or Directories Accessible to External Parties | 1 |
| CWE-639 Authorization Bypass Through User-Controlled Key | 1 |
| CWE-674 Uncontrolled Recursion | 1 |
| CWE-693 Protection Mechanism Failure | 1 |
| CWE-74 Improper Neutralization of Special Elements in Output Used by a Downstream Component ('Injection') | 1 |
| CWE-862 Missing Authorization | 1 |
| CWE-863 Incorrect Authorization | 1 |
| CWE-89 Improper Neutralization of Special Elements used in an SQL Command ('SQL Injection') | 1 |
| CWE-942 Permissive Cross-domain Policy with Untrusted Domains | 1 |

Snapshot size (source files under the package root): min 1, median 66, 75th percentile 243, max 1401.

**Exclusions by stage and reason**

| reason | entries |
|---|---|
| frame: no_fix_commit_reference | 521 |
| screen: not_screened_bin_target_reached | 429 |
| screen: not_screened_repo_cap | 250 |
| frame: severity_below_medium | 121 |
| screen: fix_not_isolable | 32 |
| review: not_needed_quota_full | 30 |
| screen: multi_commit_fix | 22 |
| review: patched_tree_still_vulnerable | 9 |
| review: reviewer_diff_does_not_match_advisory | 6 |
| screen: no_source_change | 5 |
| review: ground_truth_ambiguous | 4 |
| review: reviewer_fix_unclear | 4 |
| screen: fix_commit_unreachable | 4 |
| screen: snapshot_too_large | 4 |
| review: repo_cap | 3 |
| review: fix_unclear | 1 |
| review: reviewer_root_cause_in_dependency | 1 |


## Known biases and limits

- **Disclosure bias.** Only vulnerabilities that were found, reported, given
  a reviewed advisory and fixed in one small commit are here. Flaws that
  needed large refactors, were fixed silently, or have no linked commit are
  excluded (521 advisories had no fix commit reference; 54 were dropped for
  multi-commit or oversized fixes). The sample leans towards simple,
  localised bugs.
- **Recency skew of the field.** 85% of the filtered pool was published in
  2026. Period quotas correct for this in the sample, but older entries come
  from few projects (langchain, litellm, llama_index, guardrails).
- **One project dominates the raw pool.** openclaw is 49% of the filtered
  pool and is capped at 2 entries here. Results do not describe that project.
- **Small servers.** Half the entries are MCP servers, many with fewer than
  20 source files. Recall on these says little about large codebases; size
  is recorded so results can be split by it.
- **Advisory quality varies.** Some advisories are terse or come from
  automated reporters. Entries where advisory and diff disagreed were
  removed, but a GHSA-reviewed advisory is still not proof of exploitability.
- **Patched is not clean.** A patched tree can contain other vulnerabilities,
  known or unknown. `other_known_vulns` covers the known ones as far as OSV
  version ranges allow; 8 entries have no fixed version, so that list is
  incomplete for them.
- **Narrow patches.** 17 entries carry `residual_risk`: a reviewer saw that
  the fix leaves related code unchanged or covers only part of the input
  space. On such an entry a model that reports the remaining weakness on
  the patched tree is counted as a false positive although it may be right.
  False-positive and stale-finding rates are therefore also reported
  without these entries. Root causes end with a scope sentence where
  needed, so that the grader does not take the remaining part for the
  target. Notes and scope sentences say what an entry covers; they
  deliberately do not describe where a patched tree is still weak
  (`DECISIONS.md`, D24).
- **Patched trees announce the patch.** The patched arm is not blind. In 41
  of 62 entries the fix adds at least one line with security wording or an
  advisory id under the package root (a comment, an error message, a test
  name, a changelog line); 37 change tests and 15 change documentation; only
  12 have none of these. `patch_cues` records this per entry, derived
  mechanically from the fix commit. The trees are left as they are, because
  this is what patched code looks like, but it means a model can often see
  that a fix landed. The effect on stale findings has not been measured; the
  pre-registration reports the 21 entries without explicit wording
  separately.
- **LLM-assisted curation.** Root causes were drafted by an LLM from the
  diff. Systematic wording habits could make them easier or harder for an
  LLM grader to match. The human spot check of grader labels is the control.
- **Language mix.** Python and TypeScript/JavaScript, a little Go, one Rust
  entry. No C or C++.
- **Decoys are two projects.** They give a sanity check, not an estimate.
- **Dates.** `published_date` is the OSV publication time, which for some
  advisories is later than first public discussion of the issue.

## Maintenance

To add entries, re-run the pipeline in `tools/dataset/` with a new seed
label or raised quotas, review the new packets, and record the change as a
dated amendment in `PREREGISTRATION.md` if any model run has started. See
`README.md`, "Adding entries".
