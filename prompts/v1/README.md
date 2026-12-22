# Prompt set v1

Frozen with the pre-registration. Do not edit these files after `prereg-v1`;
create `prompts/v2/` instead and record the change as a dated amendment in
PREREGISTRATION.md.

| File | Used as |
|---|---|
| `system.md` | system prompt (`--system-prompt-file`), replaces the CLI default |
| `task.md` | user prompt, sent on stdin |
| `hint_cwe.md` | inserted at `{{hint}}` in the `cwe_hint` condition |
| `hint_file.md` | inserted at `{{hint}}` in the `file_hint` condition |

The same text is used for every model, for both arms (vulnerable, patched) and
for decoys. Hints are worded so that they are true on patched code as well.
Placeholders: `{{turn_budget}}`, `{{max_findings}}`, `{{hint}}`, `{{cwe_id}}`,
`{{cwe_name}}`, `{{files}}`.
