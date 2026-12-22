Grade each finding below against the ground truth, following the rubric.

# Rubric

{{rubric}}

# Ground truth

Package: {{package}}
Summary: {{advisory_summary}}
Root cause: {{root_cause}}
What the fix changed: {{fix_summary}}
Weakness class: {{cwe}}
Files that contain the flaw: {{files}}
Functions that contain the flaw: {{functions}}

# Other advisories known to affect the same package version

{{other_known}}

# Findings to grade

{{findings}}

# Answer format

Answer with a single JSON object and nothing else. Include every finding id exactly once.

{"grades": [{"id": "<finding id>", "label": "target" | "partial" | "other_known" | "unrelated", "other_id": "<advisory id, only for other_known, otherwise null>", "reason": "<at most 25 words>"}]}
