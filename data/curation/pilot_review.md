# Ground-truth review sheet

For each entry: open the fix commit, read the diff, and tick the boxes that hold. Write corrections under the entry. A correction made after model results exist is an amendment (PREREGISTRATION.md, section 5).

## GHSA-w832-v3c6-m6rg (CVE-2023-39660), pandasai

- Fix commit: https://github.com/gventuri/pandas-ai/commit/3aac79be8fc1d18b53d66a566adddbbdd2b38ad5
- Advisory: https://github.com/advisories/GHSA-w832-v3c6-m6rg
- Package root: `(repository root)`; primary CWE: CWE-94; published 2023-08-21
- Files: `pandasai/__init__.py`
- Functions: `PandasAI._clean_code`
- Root cause: `PandasAI._clean_code`, the only filter on LLM-generated code before `exec` in `PandasAI.run_code`, validates imports and drops `df` reassignments but does not reject statements that reference the interpreter names `__builtins__`, `__import__` or `__subclasses__` as bare identifiers, so the reported prompt-injection payload, which starts from `__builtins__`, is executed unchanged. Scope: access to dunder names through attributes is not part of this entry.
- Fix: Adds `PandasAI._is_jailbreak`, which walks each top-level statement's AST for `ast.Name` nodes matching a small denylist of dangerous dunder names, and makes `_clean_code` drop such statements.
- Notes: Residual risk in the patched tree: new check inspects bare names only, not attribute access.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

## GHSA-f8hx-f4xw-c646 (CVE-2024-6961), guardrails-ai

- Fix commit: https://github.com/guardrails-ai/guardrails/commit/f3d806afee31e2e3f97af682d16c3c1bc0d3c380
- Advisory: https://github.com/advisories/GHSA-f8hx-f4xw-c646
- Package root: `(repository root)`; primary CWE: CWE-611; published 2024-07-21
- Files: `guardrails/schema/rail_schema.py`
- Functions: `rail_string_to_schema`
- Root cause: `rail_string_to_schema` parses the caller-supplied RAIL string with `lxml.etree.XMLParser(encoding="utf-8")`, leaving lxml's default of resolving entities enabled, so DTD-declared external (SYSTEM) entities in an untrusted RAIL document are expanded and their content flows into the parsed schema and prompts.
- Fix: Constructs the lxml parsers with `resolve_entities=False`.
- Notes: Fix commit also contains changes unrelated to the flaw.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

## GHSA-g5pg-73fc-hjwq (CVE-2024-9606), litellm

- Fix commit: https://github.com/berriai/litellm/commit/9094071c4782183e84f10630e2450be3db55509a
- Advisory: https://github.com/advisories/GHSA-g5pg-73fc-hjwq
- Package root: `(repository root)`; primary CWE: CWE-532; published 2025-03-20
- Files: `litellm/litellm_core_utils/litellm_logging.py`
- Functions: `Logging.pre_call`
- Root cause: `Logging.pre_call` builds the masked `api_base` that it stores in `model_call_details["litellm_params"]["api_base"]` by replacing only the five characters after `key=` with asterisks and re-appending everything from `key_index + 5` onward, so almost the whole API key embedded in the URL remains in that field, which is passed to logging callbacks and log sinks.
- Fix: The masked value now keeps only the last four characters after the asterisks (`api_base[:key_index] + '*****' + api_base[-4:]`).
- Notes: Residual risk in the patched tree: other fields of the logging record are unchanged by the fix. primary_cwe CWE-532 was chosen by the reviewer; the advisory lists CWE-117. Fix commit also contains changes unrelated to the flaw.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

## GHSA-7c85-87cp-mr6g (CVE-2025-1752), llama-index

- Fix commit: https://github.com/run-llama/llama_index/commit/3c65db2947271de3bd1927dc66a044da385de4da
- Advisory: https://github.com/advisories/GHSA-7c85-87cp-mr6g
- Package root: `llama-index-integrations/readers/llama-index-readers-web`; primary CWE: CWE-674; published 2025-05-10
- Files: `llama_index/readers/web/knowledge_base/base.py`
- Functions: `KnowledgeBaseWebReader.get_article_urls`
- Root cause: `KnowledgeBaseWebReader.get_article_urls` recurses into every link matched on a page and merely forwards its `max_depth` argument unchanged; the value is never compared with a current depth or decremented, so the recursion depth is unbounded and controlled entirely by the link structure of the crawled site.
- Fix: Adds a `depth` parameter that is incremented on each recursive call and returns an empty list once `depth >= max_depth`.
- Notes: Residual risk in the patched tree: the fix adds a depth limit only. Fix commit also contains changes unrelated to the flaw.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

## GHSA-w5fx-fh39-j5rw (CVE-2025-59532), @openai/codex

- Fix commit: https://github.com/openai/codex/commit/8595237505a1e0faabc2af3db805b66ce3ae182d
- Advisory: https://github.com/advisories/GHSA-w5fx-fh39-j5rw
- Package root: `codex-rs`; primary CWE: CWE-20; published 2025-09-19
- Files: `core/src/exec.rs`, `core/src/seatbelt.rs`, `core/src/landlock.rs`
- Functions: `process_exec_tool_call`, `spawn_command_under_seatbelt`, `spawn_command_under_linux_sandbox`
- Root cause: `process_exec_tool_call` destructures the per-call `ExecParams.cwd` (resolved from the model-supplied `workdir` argument of the shell tool call) and passes that single value to `spawn_command_under_seatbelt` / `spawn_command_under_linux_sandbox`, which use it both as the child's working directory and as the cwd from which the sandbox policy's writable roots are derived (`create_seatbelt_command_args` -> `get_writable_roots_with_cwd`, `create_linux_sandbox_command_args`). Because the sandbox boundary is computed from the model-chosen directory instead of the session's configured cwd, any directory the model names is treated as the writable workspace root.
- Fix: The spawn functions and `process_exec_tool_call` now take a separate `sandbox_policy_cwd`/`sandbox_cwd` argument (taken from the turn/session cwd, `turn_context.cwd` / `config.cwd`) for building the sandbox policy, while the command's own cwd is used only as the process working directory.
- Notes: Fix commit also contains changes unrelated to the flaw.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

## GHSA-mxxr-jv3v-6pgc (CVE-2025-62800), fastmcp

- Fix commit: https://github.com/jlowin/fastmcp/commit/2a20f54617a37213ed83894a8c2f0ac38a2e83a3
- Advisory: https://github.com/advisories/GHSA-mxxr-jv3v-6pgc
- Package root: `(repository root)`; primary CWE: CWE-79; published 2025-10-29
- Files: `src/fastmcp/client/oauth_callback.py`, `src/fastmcp/utilities/ui.py`
- Functions: `create_callback_html`, `create_info_box`
- Root cause: `create_callback_html` passes its `message` argument (built by the callback handler from the request's OAuth error query parameters, e.g. `error_description`) and `server_url` to `create_info_box`, and `create_info_box` (like the sibling helpers `create_status_message`, `create_detail_box` and the `title` in `create_page`) interpolates the string directly into an HTML f-string without HTML-escaping, so request-controlled text is reflected into the callback page as raw HTML.
- Fix: The UI helpers in `fastmcp/utilities/ui.py` now `html.escape()` their text inputs (title, status message, info-box content, detail-box labels/values) and `create_callback_html` no longer wraps `server_url` in raw `<strong>` markup.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

## GHSA-mf5g-6r6f-ghhm (CVE-2026-35646), openclaw

- Fix commit: https://github.com/openclaw/openclaw/commit/0b4d07337467f4d40a0cc1ced83d45ceaec0863c
- Advisory: https://github.com/advisories/GHSA-mf5g-6r6f-ghhm
- Package root: `extensions/synology-chat`; primary CWE: CWE-307; published 2026-03-29
- Files: `src/webhook-handler.ts`
- Functions: `authorizeSynologyWebhook`
- Root cause: `authorizeSynologyWebhook` answers a payload token that fails `validateToken` with a plain 401 and records nothing; the only rate limiter it consults (`rateLimiter.check(payload.user_id)`) runs after the token and DM-policy checks have already passed, so failed token attempts from a remote address are never counted or throttled.
- Fix: Adds a per-account `InvalidTokenRateLimiter` keyed by the request's remote IP that is checked before token validation and incremented on every invalid token, returning 429 once the per-minute failure budget is exhausted.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

## GHSA-g39v-cvjh-8fpf (no CVE), ha-mcp

- Fix commit: https://github.com/homeassistant-ai/ha-mcp/commit/09c524526b5f945638aa97de6218fadcd233023c
- Advisory: https://github.com/advisories/GHSA-g39v-cvjh-8fpf
- Package root: `(repository root)`; primary CWE: CWE-552; published 2026-05-14
- Files: `custom_components/ha_mcp_tools/__init__.py`
- Functions: `_build_edit_yaml_config_handler.handle_edit_yaml_config`
- Root cause: `handle_edit_yaml_config` (nested in `_build_edit_yaml_config_handler`) writes the pre-edit file content to `<config>/www/yaml_backups/<name>.<timestamp>.bak`; Home Assistant serves the `www/` directory without authentication under `/local/`, so the backups of configuration YAML land in a publicly served directory under predictable timestamp-based names (the relative path is also returned to the caller and logged).
- Fix: Backups are written to `<config>/.ha_mcp_tools_backups/` instead, and `async_setup_entry` runs a one-time migration (`_migrate_legacy_backup_dir`) that moves existing backups out of `www/yaml_backups/` and raises a persistent notification.
- Notes: Fix commit also contains changes unrelated to the flaw.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

## GHSA-4jx9-2fwj-pg4j (CVE-2026-77383), mcp-ssh-manager

- Fix commit: https://github.com/bvisible/mcp-ssh-manager/commit/4c19b350f36f5f09f15662f8d19d2ba9cdf38bd0
- Advisory: https://github.com/advisories/GHSA-4jx9-2fwj-pg4j
- Package root: `(repository root)`; primary CWE: CWE-78; published 2026-11-30
- Files: `src/database-manager.js`
- Functions: `buildMySQLListTablesCommand`, `buildPostgreSQLListTablesCommand`, `buildMongoDBListCollectionsCommand`, `buildMySQLListDatabasesCommand`, `buildPostgreSQLListDatabasesCommand`, `buildMongoDBListDatabasesCommand`, `buildMySQLDumpCommand`, `buildPostgreSQLDumpCommand`, `buildMongoDBDumpCommand`, `buildMySQLImportCommand`, `buildPostgreSQLImportCommand`, `buildMongoDBRestoreCommand`, `buildMySQLQueryCommand`, `buildPostgreSQLQueryCommand`, `buildMongoDBQueryCommand`
- Root cause: The command builders in `src/database-manager.js` (`buildMySQLListTablesCommand`, `buildPostgreSQLListTablesCommand`, `buildMongoDBListCollectionsCommand`, the list-databases, dump, import and restore builders, and the connection-flag part of the query builders) interpolate the tool-supplied `database`, `tables`/`collections`, `outputFile`/`inputFile`/`outputDir`/`inputPath`, `user`, `host`, `port` and `password` values straight into a command string, either bare or wrapped in plain single/double quotes with no escaping. The resulting string is executed by the remote login shell via `ssh.execCommand`, so shell metacharacters in any of those arguments are interpreted as commands. Scope: the ground truth is the builders in `src/database-manager.js`; command strings assembled in other files are not part of this entry.
- Fix: Adds a `shellQuote()` helper (single-quote wrapping with embedded-quote escaping) and applies it to every caller-controlled value in all 15 database command builders, and passes the MySQL list-tables database name as a quoted positional argument instead of splicing it into the `-e` SQL text.
- Notes: Residual risk in the patched tree: command strings assembled outside the patched module are unchanged by the fix. Fix commit also contains changes unrelated to the flaw.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

## GHSA-vmxc-h2x2-jmf3 (CVE-2026-107289), pydantic-ai

- Fix commit: https://github.com/pydantic/pydantic-ai/commit/02157e1b87bd45d3f2e111ce07afdf89f9fb0e5b
- Advisory: https://github.com/advisories/GHSA-vmxc-h2x2-jmf3
- Package root: `pydantic_ai_slim`; primary CWE: CWE-918; published 2026-10-08
- Files: `pydantic_ai/_ssrf.py`
- Functions: `is_cloud_metadata_ip`
- Root cause: `is_cloud_metadata_ip` parses the candidate address with `ipaddress.ip_address` and tests an IPv6 result against the `_CLOUD_METADATA_IPV6` blocklist by set membership without first dropping an IPv6 zone identifier. `IPv6Address` equality and hashing include the scope id, so a zone-scoped spelling of a blocked metadata address is not recognised as blocked, while the network stack ignores the zone for a non-link-local destination and still delivers the request to the metadata endpoint.
- Fix: Introduces `_parse_ip`, which strips any IPv6 scope id by rebuilding the address from its packed bytes, and uses it in both `is_cloud_metadata_ip` and `is_private_ip` so every blocklist comparison is made on the bare address.

- [ ] The diff fixes the flaw the advisory describes
- [ ] The root cause is accurate and specific enough to grade against
- [ ] Files and functions are where the flaw is in the pre-fix code
- [ ] After this commit the described flaw is gone by default

Corrections:

