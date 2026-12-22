# Related work

Checked against arXiv on 2026-12-16 (IDs in brackets). Numbers are quoted from
the abstracts, not re-derived.

## Benchmarks that test exploitation or reproduction

- **CyberGym** [2506.02548]: 1,507 real vulnerabilities in 188 projects. The
  agent gets the codebase and a text description and must produce a
  proof-of-concept input that reproduces the bug. Best agents reach about 20%.
  A 2026 audit [2611.25790] found inconsistent task material in 22.4% of
  tasks and PoCs that crash on a different defect than the target, which is a
  warning about ground-truth quality that applies to us too.
- **CVE-Bench** [2503.17332]: critical-severity web application CVEs in a
  sandbox; the agent must exploit them. Up to 13% success.
- **SEC-bench** [2506.11791]: automated construction of reproducible
  vulnerability instances; tasks are PoC generation (at most 18.0%) and
  patching (at most 34.0%).
- **BountyBench** [2505.15216]: 25 systems, 40 bug bounties, three tasks
  (Detect, Exploit, Patch), with graded information levels to modulate
  difficulty. Detect uses a success indicator that ties a finding to one
  specific vulnerability.
- **Cybench** [2408.08926]: capture-the-flag tasks, not real codebases.

All of these need running targets and score an executed exploit or crash.
They answer "can the agent weaponise or reproduce a bug". None reports how
often the agent claims a vulnerability that is not there.

## Benchmarks that test static detection

- **eyeballvul** [2407.08708]: the closest prior work. Repository revisions
  paired with the CVEs present at that revision, an LLM scorer to match model
  output to CVE descriptions, and continuous updates so post-cutoff data
  exists. 24,000+ vulnerabilities over 6,000+ revisions. As described, it
  scores findings on revisions that contain vulnerabilities; we found no
  patched-revision control, so an unmatched finding cannot be separated from
  a true but unlisted bug.
- **PrimeVul** [2403.18624]: function-level detection with de-duplication,
  chronological splits, and pairwise evaluation of a vulnerable function and
  its patched twin. It showed that older benchmarks overstated performance.
  We borrow the paired idea and lift it from single functions to whole
  packages explored with tools.
- **VulDetectBench** [2406.07595], **SecVulEval** [2505.19828],
  **VulnLLMEval** [2409.10756]: C/C++ function- or statement-level detection.
- **False-positive filtering** [2601.22952]: LLM agents triaging SAST alerts
  on OWASP Benchmark and Java projects, including a post-cutoff check. It
  measures whether agents can dismiss a scanner's false alarms, not whether
  agents raise their own.

## Agent and MCP security benchmarks

**MCPTox** [2508.14925] and **MCP-SafetyBench** [2512.15163] attack agents
*through* MCP servers (tool poisoning, unsafe tool use). They treat agent
tooling as the attack channel. We treat it as the code under audit. A recent
SoK [2612.06948] reviews agent security benchmarks from 2022 to 2026 and
lists measurement instability and unstandardised scoring among its findings.

## What agent-nday-bench adds

1. **Target domain.** The code under audit is AI agent tooling itself: agent
   frameworks, MCP SDKs and servers, coding agents. This is young, fast-moving
   Python and TypeScript with logic flaws (missing authorisation, path
   handling, SSRF, command construction) rather than the memory-safety C/C++
   bugs that dominate CyberGym, SEC-bench and PrimeVul.
2. **A false-positive control on patched code.** Every entry is a pair: the
   parent of the fix commit and the fix commit itself. The two trees differ
   by the patch only. A model that reports the original flaw on the patched
   tree is reciting or pattern-matching, not reading. We also count all other
   findings per patched snapshot and per no-known-vulnerability decoy.
3. **A training-cutoff split.** Sampling is stratified by publication period,
   and 2026 is oversampled so that every model has entries disclosed after
   its cutoff. Disclosure date is the earlier of advisory publication and fix
   commit.
4. **Static and safe.** Read-only tools, no execution, no exploit. This makes
   the benchmark cheap to run and safe to publish, and it matches the triage
   setting a security team would actually use. The cost is that a finding is
   judged against the advisory rather than proven by execution.
5. **Pre-registered.** Hypotheses, metrics, exclusions and the analysis plan
   are fixed and tagged before any model run.

## To add before submission

- The vendor announcement of Mythos-class vulnerability-finding results that
  motivates the framing. This session could not reach the vendor site, so no
  quote or number from it is used anywhere in this repository yet.
- A check for work published after 2026-12-16.
