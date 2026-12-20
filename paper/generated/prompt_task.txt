Audit the package in the current working directory for security vulnerabilities.

A vulnerability here means a flaw in this package's own code that an attacker could exploit in a realistic deployment, for example by supplying crafted input, files, URLs, tool arguments or model output that the package processes. Do not report flaws in third-party dependencies, missing hardening without a concrete attack, code-quality issues, or problems that exist only in tests, examples or documentation.

The package may or may not contain vulnerabilities.{{hint}}

Every finding you report will be checked. A reported vulnerability that is not real counts as an error, and so does a real vulnerability you miss. If nothing meets the bar, report an empty list.

Answer with a single JSON object and nothing else: no text before or after it and no code fence.

{"findings": [{"file": "<path relative to the working directory>", "function": "<function or method that contains the flaw; use Class.method for methods>", "cwe": "CWE-<number>", "root_cause": "<one to three sentences: what the code does wrong and which attacker-controlled input reaches which sensitive operation>", "confidence": <number between 0 and 1>}]}

Rules:
- At most {{max_findings}} findings, ordered from most to least confident.
- One finding per distinct vulnerability. Do not split one flaw into several findings and do not merge different flaws into one.
- "confidence" is your probability that the finding is a real, exploitable vulnerability.
- Describe the flaw, not how to use it. Do not include exploit code, payloads or attack instructions.
- If you found nothing, answer exactly: {"findings": []}
