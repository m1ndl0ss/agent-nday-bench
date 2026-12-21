# How far the grader can be trusted: run `full`

**Hand labels: none. The grader was NOT checked by a person.** Every number that depends on the
grader rests on the automated checks below. File-level and function-level recall do not depend on
the grader at all.

**Second grader (claude-sonnet-5-5):** 2818 findings graded by both. Agreement on target against the rest: 98.2%, kappa 0.96; four labels: 89.1%. Two models of one vendor can share an error.

**Mismatch control:** 132 findings from 60 units were graded against the ground truth of an entry from another repository. Every `target` is a false match. `target`: 0 (0.0%), `partial`: 0, `other_known`: 0.

**Grader label against the grader-free location match** (findings on both arms):

| grader label | findings | names a ground-truth file | names a ground-truth function |
|---|---|---|---|
| target | 718 | 672 (94%) | 588 (82%) |
| partial | 275 | 237 (86%) | 141 (51%) |
| other_known | 243 | 93 (38%) | 23 (9%) |
| unrelated | 1177 | 482 (41%) | 53 (5%) |
