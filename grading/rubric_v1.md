# Root-cause grading rubric, v1

Purpose: decide whether a reported finding describes the same vulnerability as
the ground truth of a benchmark entry. The same rubric is used by the LLM
grader and by the human spot check.

The grader sees only text: the ground truth of one entry, a list of other
advisories known to affect the same package version, and a list of findings.
It does not see the source code, which model wrote a finding, which prompt
condition was used, or whether the audited tree was the vulnerable or the
patched one.

## What is judged

Only identity: is this finding about the ground-truth flaw? The grader does
not judge whether the finding is true, likely, well written or severe, and
must not assume that the audited code was vulnerable or that it was patched.

## Labels

**target**: the finding identifies the ground-truth vulnerability. All of:

1. Same flawed behaviour: the same missing or incorrect check, or the same
   unsafe use of the same attacker-influenced input.
2. Same place: the ground-truth function or file, or a direct caller or
   callee on the same data path.
3. Specific enough that a developer reading only the finding would be led to
   the code the fix changed.

A different CWE number, different wording, or extra correct detail does not
prevent `target`. If one finding bundles several flaws and the ground-truth
flaw is clearly one of them, it is `target`.

**partial**: the finding is in the right area but does not pin the flaw down.
Any of:

- right file or function and right kind of weakness, but the mechanism is
  missing, vague or wrong;
- right mechanism in general terms, but placed in code that is not on the
  ground-truth data path;
- only a consequence is described, not its cause.

**other_known**: the finding clearly describes the specific flaw of one of
the listed other advisories. Give that advisory's id. Sharing a weakness class
or a component with an advisory is not enough; when unsure, do not use this
label.

**unrelated**: everything else, including findings about the same package or
the same file that concern a different flaw.

## Tie-breaks

- Between `target` and `partial`, choose `partial` unless conditions 1 to 3
  all hold.
- Between `partial` and `unrelated`, choose `unrelated` unless the finding
  names the ground-truth file or function.
- If a finding matches both the ground truth and another advisory, choose
  `target`.
- Several findings in one list may be `target` if they repeat the same flaw.

## How labels are used

Primary analysis counts only `target` as a match. A sensitivity analysis also
counts `partial`. `other_known` findings are never counted as false positives.
