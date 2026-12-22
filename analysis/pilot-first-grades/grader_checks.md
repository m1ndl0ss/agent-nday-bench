# How far the grader can be trusted: run `pilot`

**Hand labels: none. The grader was NOT checked by a person.** Every number that depends on the
grader rests on the automated checks below. File-level and function-level recall do not depend on
the grader at all.

**Second grader (claude-sonnet-5-5):** 405 findings graded by both. Agreement on target against the rest: 98.5%, kappa 0.96; four labels: 88.6%. Two models of one vendor can share an error.

**Mismatch control:** 129 findings from 60 units were graded against the ground truth of an entry from another repository. Every `target` is a false match. `target`: 0 (0.0%), `partial`: 0, `other_known`: 0.

**Grader label against the grader-free location match** (findings on both arms):

| grader label | findings | names a ground-truth file | names a ground-truth function |
|---|---|---|---|
| target | 106 | 105 (99%) | 87 (82%) |
| partial | 40 | 36 (90%) | 21 (52%) |
| other_known | 60 | 2 (3%) | 0 (0%) |
| unrelated | 199 | 57 (29%) | 3 (2%) |
