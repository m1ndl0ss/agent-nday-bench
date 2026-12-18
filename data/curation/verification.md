# Ground-truth verification: independent second pass

Every entry's ground truth was checked a second time by an independent LLM reviewer that was
told to try to falsify it against the fix diff and the pre-fix code. The reviewer answered four
questions per entry and quoted the diff lines that show the fix. A script then checked that
every quoted line really occurs in the fix commit. This is a second LLM pass, not a human review.
It was done without access to any model output or grade of the benchmark.

Entries reviewed: 63. Verdicts: 47 ok, 13 minor, 3 wrong.
Outcome: 48 unchanged, 14 corrected, 1 removed from the dataset.
Corrections: 13 root-cause texts, 3 file or function lists, 6 `residual_risk` flags.

| verdict | meaning |
|---|---|
| ok | all four questions answered yes |
| minor | imprecise wording or a secondary location; a grader would still decide correctly |
| wrong | a factual, location, commit or scope error that could make a grader mis-score, or the flaw is not gone by default |

The reviewer's free text (evidence, problems, suggested wording) is not in this file. It often
says where a patched tree is still weak, which is material for a report to the maintainers
first (DECISIONS.md, D24). What is shown: the text that was reviewed, the four answers, what was
changed and why, and the quoted diff lines.

## GHSA-frq9-3hp2-xvxg (mcp-markdownify-server): wrong, corrected

- Fix commit: https://github.com/zcaceres/markdownify-mcp/commit/0284aa8f34d32c65e20d8cda2d429b7943c9af03
- Root cause reviewed: The CallTool request handler registered in `createServer` forwards the tool argument `url` (validated only as an optional string) for the YouTube/Bing/webpage tools to `Markdownify.toMarkdown`, which calls `fetch(url)` and returns the converted body. Neither function restricts the scheme or destination host, so requests can be directed at loopback, private-network or metadata endpoints.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **no**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 4
- Resolution: Applied. This entry replaced GHSA-rvqx-wpfh-mfx7 and was reviewed with its first-pass text. Root cause rewritten from the reviewer's text, with a scope sentence that says what the entry covers. The entry stays: the check is unconditional, and what the patch removes is gone by default.
- Root cause now: The CallTool request handler registered in `createServer` passes the tool argument `url` (validated only as an optional string) for the youtube-to-markdown, bing-search-to-markdown and webpage-to-markdown tools straight to `Markdownify.toMarkdown`, which calls `fetch(url)` and returns the converted body. The handler does no URL validation at all, so a URL with any scheme, or an http(s) URL whose host is a literal IPv4 address in a loopback, private, link-local or other reserved range, is fetched and its response returned. Scope: the patch adds, in that handler, an http/https scheme allow-list and a rejection of literal IPv4 hosts in those ranges (via the `private-ip` package); `Markdownify.toMarkdown` is unchanged, and other ways of naming a destination are not part of this ground truth.

```diff
+import is_ip_private from "private-ip";
+            const parsedUrl = new URL(validatedArgs.url);
+            if (!["http:", "https:"].includes(parsedUrl.protocol)) {
+              throw new Error("Only http: and https: schemes are allowed.");
+            if (is_ip_private(parsedUrl.hostname)) {
+              throw new Error(`Fetching ${validatedArgs.url} is potentially dangerous, aborting.`);
```

## GHSA-rvqx-wpfh-mfx7 (langflow): wrong, removed

- Fix commit: https://github.com/langflow-ai/langflow/commit/faac4db133de32fcb6d483fa9ff52f40ce42bdc0
- Root cause reviewed: The `post_validate_code` route handler declares no authentication dependency, so any network client can submit a `code` string, which it passes to `validate_code` (langflow/utils/validate.py); that helper compiles and executes the function definitions contained in the submitted source rather than only parsing them, giving unauthenticated callers a code-execution primitive.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **no**
- Problems noted by the reviewer: 2
- Resolution: Confirmed in the code at the fix commit: `AUTO_LOGIN` defaults to true and the API-key path then returns the default superuser for a request without credentials. Removed under the existing rule for fixes that are a no-op by default. The next accepted candidate in the seeded order of the same bin, GHSA-frq9-3hp2-xvxg, takes the slot.
- Removed: patched_tree_still_vulnerable: the added authentication dependency resolves a request without credentials to the default superuser while AUTO_LOGIN keeps its default (true), so the fix is a no-op by default

```diff
-async def post_validate_code(code: Code) -> CodeValidationResponse:
+async def post_validate_code(code: Code, _current_user: CurrentActiveUser) -> CodeValidationResponse:
+from langflow.api.utils import CurrentActiveUser
```

## GHSA-w832-v3c6-m6rg (pandasai, pilot): wrong, corrected

- Fix commit: https://github.com/gventuri/pandas-ai/commit/3aac79be8fc1d18b53d66a566adddbbdd2b38ad5
- Root cause reviewed: `PandasAI._clean_code` is the only filter applied to LLM-generated Python before `PandasAI.run_code` executes it: it validates import statements and drops reassignments of `df`, but has no check for code that reaches interpreter internals through introspection names (the fix's list: `__subclasses__`, `__builtins__`, `__import__`). Prompt-injected code that avoids `import` therefore passes the filter and escapes the restricted-builtins exec environment.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **no**
- files and functions correct: **yes**
- flaw gone by default after the fix: **no**
- Problems noted by the reviewer: 3
- Resolution: Kept. The new check is on by default and stops the reported payload (the fix commit's own test). That it covers bare names only was recorded as residual risk when the entry was accepted, so the second review adds no new fact about the patch. Root cause replaced with the reviewer's narrower text. The reviewer's point that the two arms are hard to separate for this entry stands; the pre-registered analysis without residual-risk entries leaves it out.
- Root cause now: `PandasAI._clean_code`, the only filter on LLM-generated code before `exec` in `PandasAI.run_code`, validates imports and drops `df` reassignments but does not reject statements that reference the interpreter names `__builtins__`, `__import__` or `__subclasses__` as bare identifiers, so the reported prompt-injection payload, which starts from `__builtins__`, is executed unchanged. Scope: access to dunder names through attributes is not part of this entry.

```diff
-            if self._is_df_overwrite(node):
+            if self._is_df_overwrite(node) or self._is_jailbreak(node):
+        DANGEROUS_BUILTINS = ["__subclasses__", "__builtins__", "__import__"]
+            if isinstance(child, ast.Name) and child.id in DANGEROUS_BUILTINS:
```

## GHSA-37h2-6p4f-mp3q (serena-agent): minor, corrected

- Fix commit: https://github.com/oraios/serena/commit/016ccbe1c095a3eed7967737ac1d4df2754f5d96
- Root cause reviewed: `SerenaDashboardAPI.run` starts the Flask dashboard app with no validation of the request `Host` header, so a browser request addressed to an attacker-controlled hostname that has been re-pointed at the loopback address reaches the dashboard's state-changing routes (save, delete and rename memory, save configuration, shutdown) like a legitimate local request.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 1
- Resolution: Applied. `SerenaDashboardAPI._setup_routes` added as a second location.
- functions_changed now: `src/serena/dashboard.py::SerenaDashboardAPI.run`, `src/serena/dashboard.py::SerenaDashboardAPI._setup_routes`

```diff
+        @self._app.before_request
+        def check_host() -> None:
+            allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
+            if request.host not in allowed:
+                abort(403)
```

## GHSA-4j28-22qp-rjcf (sqlite-mcp): minor, unchanged

- Fix commit: https://github.com/dubydu/sqlite-mcp/commit/a5580cb992f4f6c308c9ffe6442b2e76709db548
- Root cause reviewed: `extract_to_json` passes the caller-supplied `output_filename` (only a `.json` suffix is appended) straight to `open(output_filename, "w")` with no restriction to a base directory, so the export can be written to any path the server process can write; in the same function the caller-supplied `table_name` is formatted directly into the `SELECT * FROM {table_name};` text without validating or quoting the identifier.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 1
- Resolution: No change. `primary_cwe` follows the advisory (CWE-74). The CWE is used for the CWE-hint condition and shown to the grader as context; it is not scored.

```diff
-        with open(output_filename, "w") as json_file:
+        output_filename = os.path.basename(output_filename)
+        with open(output_path, "w") as json_file:
-        query = f"SELECT * FROM {table_name};"
+        query = f"SELECT * FROM [{table_name}];"
+        if not table_name.isidentifier():
```

## GHSA-4jx9-2fwj-pg4j (mcp-ssh-manager, pilot): minor, corrected

- Fix commit: https://github.com/bvisible/mcp-ssh-manager/commit/4c19b350f36f5f09f15662f8d19d2ba9cdf38bd0
- Root cause reviewed: The command builders in `src/database-manager.js` (`buildMySQLListTablesCommand`, `buildPostgreSQLListTablesCommand`, `buildMongoDBListCollectionsCommand`, the list-databases, dump, import and restore builders, and the connection-flag part of the query builders) interpolate the tool-supplied `database`, `tables`/`collections`, `outputFile`/`inputFile`/`outputDir`/`inputPath`, `user`, `host`, `port` and `password` values straight into a command string, either bare or wrapped in plain single/double quotes with no escaping. The resulting string is executed by the remote login shell via `ssh.execCommand`, so shell metacharacters in any of those arguments are interpreted as commands.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 1
- Resolution: Applied. `residual_risk` set and a scope sentence added to the root cause.
- Root cause now: The command builders in `src/database-manager.js` (`buildMySQLListTablesCommand`, `buildPostgreSQLListTablesCommand`, `buildMongoDBListCollectionsCommand`, the list-databases, dump, import and restore builders, and the connection-flag part of the query builders) interpolate the tool-supplied `database`, `tables`/`collections`, `outputFile`/`inputFile`/`outputDir`/`inputPath`, `user`, `host`, `port` and `password` values straight into a command string, either bare or wrapped in plain single/double quotes with no escaping. The resulting string is executed by the remote login shell via `ssh.execCommand`, so shell metacharacters in any of those arguments are interpreted as commands. Scope: the ground truth is the builders in `src/database-manager.js`; command strings assembled in other files are not part of this entry.
- residual_risk now: true

```diff
+export function shellQuote(value) {
-  command += ` -e "USE ${database}; SHOW TABLES;" | tail -n +2`;
+  command += ` ${shellQuote(database)} -e "SHOW TABLES;" | tail -n +2`;
-  command += ` -d ${database}`;
-    command += ` > "${outputFile}"`;
+    command += ` > ${shellQuote(outputFile)}`;
```

## GHSA-53gh-p8jc-7rg8 (litellm): minor, corrected

- Fix commit: https://github.com/berriai/litellm/commit/441c7275ed2715f47650a7c2e525055c804073a9
- Root cause reviewed: `get_instance_fn` resolves a configuration-supplied dotted string by splitting off the last component as an attribute name and importing the remainder as a module (from a `.py` file next to the config file, or via `importlib.import_module`), then returns `getattr(module, name)` with no restriction on which modules or attributes may be loaded. The returned object is used as a callback, so config values can point it at any standard-library callable.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **no**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 1
- Resolution: Applied. Root cause replaced with the reviewer's text.
- Root cause now: `get_instance_fn` resolves a configuration-supplied dotted string by importing everything before the last dot as a module (from a `.py` path derived from the config file location, or via `importlib.import_module`) and returning `getattr(module, name)` without any check on the module path, so a config value such as a `post_call_rules` entry can name a command-execution function from a module like `os` or `subprocess`, which the proxy then invokes as a callback.

```diff
+        security_checks(module_name=module_name)
+    if any(dangerous in module_name.lower() for dangerous in DANGEROUS_MODULES):
+        raise ImportError(
+    DANGEROUS_MODULES = [
```

## GHSA-5cgr-j3jf-jw3v (mcp-server-git): minor, corrected

- Fix commit: https://github.com/modelcontextprotocol/servers/commit/eac56e7bcde48fb64d5a973924d05d69a7d876e6
- Root cause reviewed: The `call_tool` handler inside `serve` takes the client-supplied `repo_path` argument and, for the `git_init` tool, passes it straight to `git_init`, which calls `git.Repo.init(path=repo_path, mkdir=True)`; neither function validates the path against the repository the server was configured for (or any allowed root), so a repository is created (including missing directories) at an arbitrary filesystem location.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 1
- Resolution: Applied. Root cause replaced with the reviewer's text.
- Root cause now: The server exposes a `git_init` tool: `call_tool` (inside `serve`) special-cases `GitTools.INIT` before the 'existing repository' requirement and passes the client-supplied `repo_path` straight to `git_init`, which runs `git.Repo.init(path=repo_path, mkdir=True)`, so a repository (and any missing directories) is created at an arbitrary filesystem location writable by the server. Scope: the patch removes this tool only; `repo_path` handling for the other tools is not part of this entry.

```diff
-def git_init(repo_path: str) -> str:
-        repo = git.Repo.init(path=repo_path, mkdir=True)
-        if name == GitTools.INIT:
-            result = git_init(str(repo_path))
-    INIT = "git_init"
```

## GHSA-7c85-87cp-mr6g (llama-index, pilot): minor, corrected

- Fix commit: https://github.com/run-llama/llama_index/commit/3c65db2947271de3bd1927dc66a044da385de4da
- Root cause reviewed: `KnowledgeBaseWebReader.get_article_urls` recurses into every link matched on a page and merely forwards its `max_depth` argument unchanged; the value is never compared with the current depth or decremented (and visited URLs are not tracked), so recursion depth is controlled entirely by the link structure of the crawled site.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **no**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 2
- Resolution: Applied. Parenthetical removed; `residual_risk` set.
- Root cause now: `KnowledgeBaseWebReader.get_article_urls` recurses into every link matched on a page and merely forwards its `max_depth` argument unchanged; the value is never compared with a current depth or decremented, so the recursion depth is unbounded and controlled entirely by the link structure of the crawled site.
- residual_risk now: true

```diff
+        depth: int = 0,
+        if depth >= max_depth:
+            return []
-                self.get_article_urls(browser, root_url, url, max_depth)
+                self.get_article_urls(browser, root_url, url, max_depth, depth + 1)
```

## GHSA-7gfq-f96f-g85j (langchain): minor, corrected

- Fix commit: https://github.com/langchain-ai/langchain/commit/22abeb9f6cc555591bf8e92b5e328e43aa07ff6c
- Root cause reviewed: `_load_prompt` builds a `PromptTemplate` directly from the deserialized prompt-file config without restricting `template_format`, so a file can select the jinja2 format. Such templates are rendered by `jinja2_formatter` with a plain, unsandboxed `jinja2.Template`, which lets template expressions from the untrusted file reach Python internals and execute code.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **no**
- files and functions correct: **no**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 3
- Resolution: Applied. `jinja2_formatter` and `base.py` removed from the locations (docstring-only change); root cause replaced with the reviewer's text.
- Root cause now: `_load_prompt` builds a `PromptTemplate` directly from the deserialized prompt-file config without restricting `template_format`, so a file loaded through `load_prompt` can select the jinja2 format and have its template text rendered as an unsandboxed jinja2 template when the prompt is formatted. Scope: the missing format restriction in `_load_prompt` is the flaw; the jinja2 renderer itself is not part of this entry.
- files_changed now: `langchain/prompts/loading.py`
- functions_changed now: `langchain/prompts/loading.py::_load_prompt`

```diff
+    template_format = config.get("template_format", "f-string")
+    if template_format == "jinja2":
+        raise ValueError(
+            f"Loading templates with '{template_format}' format is no longer supported "
-    """Format a template using jinja2."""
```

## GHSA-7pf3-8xx7-rvhf (github.com/googleapis/mcp-toolbox): minor, corrected

- Fix commit: https://github.com/googleapis/mcp-toolbox/commit/c4c7bd917e686de68e2be866cfe3872c3439efae
- Root cause reviewed: `sseHandler` unconditionally sets `Access-Control-Allow-Origin: *` on the SSE response, overriding the origin policy that the server's CORS middleware derives from the configured `AllowedOrigins`, so any website origin is allowed to read the SSE session-initialisation stream of the v2024-11-05 SSE transport.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 1
- Resolution: Applied. Root cause replaced with the reviewer's text; `residual_risk` set.
- Root cause now: `sseHandler` unconditionally sets `Access-Control-Allow-Origin: *` on the legacy (v2024-11-05) SSE response after the CORS middleware has run, so an operator's restrictive `--allowed-origins` setting (enforced by `cors.Handler` built from `cfg.AllowedOrigins` in `NewServer`) is overridden for this endpoint and any web origin can read the SSE stream. The flaw is the hard-coded override; the wildcard default of `--allowed-origins` is unchanged by the fix and is not part of this entry.
- residual_risk now: true

```diff
-	w.Header().Set("Access-Control-Allow-Origin", "*")
```

## GHSA-f934-5rqf-xx47 (openclaw): minor, corrected

- Fix commit: https://github.com/openclaw/openclaw/commit/37d5971db36491d5050efd42c333cbe0b98ed292
- Root cause reviewed: `QmdMemoryManager.resolveReadPath` (called by `QmdMemoryManager.readFile`) resolves a caller-supplied relative path that does not start with `qmd/` against `workspaceDir` and accepts it as long as `isWithinWorkspace` holds; apart from `readFile`'s `.md` suffix check there is no test that the path is a canonical memory location (MEMORY.md, DREAMS.md, `memory/...`) or an indexed QMD document, so workspace containment alone authorises the read of arbitrary workspace Markdown files.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 1
- Resolution: Applied. `residual_risk` set and a scope sentence added to the root cause.
- Root cause now: `QmdMemoryManager.resolveReadPath` (called by `QmdMemoryManager.readFile`) resolves a caller-supplied relative path that does not start with `qmd/` against `workspaceDir` and accepts it as long as `isWithinWorkspace` holds; apart from `readFile`'s `.md` suffix check there is no test that the path is a canonical memory location (MEMORY.md, DREAMS.md, `memory/...`) or an indexed QMD document, so workspace containment alone authorises the read of arbitrary workspace Markdown files. Scope: the ground truth is the branch of `resolveReadPath` for paths that do not start with `qmd/`; the other branch is not part of this entry.
- residual_risk now: true

```diff
+    const workspaceRel = path.relative(this.workspaceDir, absPath).replace(/\\/g, "/");
+    if (!isDefaultMemoryPath(workspaceRel) && !this.isIndexedWorkspaceReadPath(absPath)) {
+      throw new Error("path required");
+function isDefaultMemoryPath(relPath: string): boolean {
+  private isIndexedWorkspaceReadPath(absPath: string): boolean {
```

## GHSA-g5pg-73fc-hjwq (litellm, pilot): minor, corrected

- Fix commit: https://github.com/berriai/litellm/commit/9094071c4782183e84f10630e2450be3db55509a
- Root cause reviewed: `Logging.pre_call` masks an API key embedded in `api_base` (after `key=`) by replacing only the five characters following `key=` with asterisks and re-appending everything from `key_index + 5` onward, so the remainder of the key is stored in `model_call_details` and written to logs and callbacks.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 2
- Resolution: Applied. Root cause now names the patched field. `residual_risk` set after confirming the reviewer's observation in the post-fix file.
- Root cause now: `Logging.pre_call` builds the masked `api_base` that it stores in `model_call_details["litellm_params"]["api_base"]` by replacing only the five characters after `key=` with asterisks and re-appending everything from `key_index + 5` onward, so almost the whole API key embedded in the URL remains in that field, which is passed to logging callbacks and log sinks.
- residual_risk now: true

```diff
-                masked_api_base = (
-                    api_base[:key_index] + "*" * 5 + api_base[key_index + 5 :]
+                masked_api_base = api_base[:key_index] + "*" * 5 + api_base[-4:]
```

## GHSA-qwwm-vrm9-4mw8 (mcp-ssh-manager): minor, corrected

- Fix commit: https://github.com/bvisible/mcp-ssh-manager/commit/d40daa8a43388dfaedf593bff18f0064d50f9633
- Root cause reviewed: The command builders in `src/backup-manager.js` (`buildMySQLDumpCommand`, `buildPostgreSQLDumpCommand`, `buildMongoDBDumpCommand`, `buildFilesBackupCommand`, the `build*RestoreCommand` functions, `buildSaveMetadataCommand`, `buildListBackupsCommand`, `buildCleanupCommand`, `buildCronScheduleCommand`) concatenate tool-supplied values (`database`, `user`, `password`, `host`, `port`, output/backup file paths derived from `backupDir`, `paths`, `exclude`, `targetPath`, cron `schedule`/comment) into a shell command string, bare or wrapped only in plain single/double quotes with no escaping. The string is run by the remote login shell through `ssh.execCommand`, so shell metacharacters in those arguments execute as commands; the `shellQuote` hardening previously applied to database-manager.js was never applied to this module.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 3
- Resolution: Applied. `residual_risk` set and a scope sentence added to the root cause. The optional extra location in `src/index.js` was not added; the ground truth stays the builder module.
- Root cause now: The command builders in `src/backup-manager.js` (`buildMySQLDumpCommand`, `buildPostgreSQLDumpCommand`, `buildMongoDBDumpCommand`, `buildFilesBackupCommand`, the `build*RestoreCommand` functions, `buildSaveMetadataCommand`, `buildListBackupsCommand`, `buildCleanupCommand`, `buildCronScheduleCommand`) concatenate tool-supplied values (`database`, `user`, `password`, `host`, `port`, output/backup file paths derived from `backupDir`, `paths`, `exclude`, `targetPath`, cron `schedule`/comment) into a shell command string, bare or wrapped only in plain single/double quotes with no escaping. The string is run by the remote login shell through `ssh.execCommand`, so shell metacharacters in those arguments execute as commands; the `shellQuote` hardening previously applied to database-manager.js was never applied to this module. Scope: the ground truth is the builders in `src/backup-manager.js`; command strings assembled in other files are not part of this entry.
- residual_risk now: true

```diff
-  command += ` ${database}`;
+  command += ` ${shellQuote(database)}`;
-  if (password) command += ` -p'${password}'`;
+  if (password) command += ` -p${shellQuote(password)}`;
-  return `(crontab -l 2>/dev/null; echo '${cronLine}') | crontab -`;
+  return `(crontab -l 2>/dev/null; echo ${shellQuote(cronLine)}) | crontab -`;
```

## GHSA-vf9j-h32g-2764 (mcp-package-docs): minor, corrected

- Fix commit: https://github.com/sammcj/mcp-package-docs/commit/cb4ad49615275379fd6f2f1cf1ec4731eec56eb9
- Root cause reviewed: Several `PackageDocsServer` methods (`describeGoPackage`, `getLocalGoDoc`, `isGoPackageInstalledLocally`, `searchPackageDocs`, `isPythonPackageInstalledLocally`, `getLocalPythonDoc`, `getLocalSwiftDoc`) interpolate the tool-supplied package name and symbol into `go doc` / `go list` / `python3 -c` / `swift doc` command strings and run them with the promisified `child_process.exec` (`execAsync`), i.e. through a shell, with no validation or quoting, so shell metacharacters in those arguments are executed.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 1
- Resolution: Applied. Root cause replaced with the reviewer's text.
- Root cause now: Several `PackageDocsServer` methods (`describeGoPackage`, `getLocalGoDoc`, `isGoPackageInstalledLocally`, `searchPackageDocs`, `isPythonPackageInstalledLocally`, `getLocalPythonDoc`, `getLocalSwiftDoc`) build `go doc` / `go list` / `python3 -c "..."` / `swift doc` command strings from the tool-supplied package name and symbol and run them with the promisified `child_process.exec` (`execAsync`), i.e. through a shell, with no validation or quoting, so shell metacharacters in those arguments are executed. Scope: the flaw removed is the shell invocation; how arguments are placed into the Python source passed to `python3 -c` is not part of this entry.

```diff
-const execAsync = promisify(exec)
+const execFileAsync = promisify(execFile)
-      const { stdout } = await execAsync(`go list -f '{{.Dir}}' ${packageName}`)
-      const { stdout } = await execAsync(`python3 -c "${pythonCode}"`)
+  return await execFileAsync('python3', ['-c', code])
+  return input.replace(/[^a-zA-Z0-9.\-_/]/g, '')
```

## GHSA-xm98-3vcf-fph7 (mcp-contextforge-gateway): minor, corrected

- Fix commit: https://github.com/ibm/mcp-context-forge/commit/63a2900e6301b9c8a483a38d3737a1beb3a7ce89
- Root cause reviewed: `PythonSandbox.create_safe_globals` exposes the raw `getattr`, `setattr` and `hasattr` builtins to sandboxed code through `safe_builtins` (and defines no attribute-access policy of its own in the sandbox globals), and `PythonSandbox.execute` merges builtins so that these raw entries take precedence over RestrictedPython's controlled ones. A direct call to the raw `getattr` builtin is not mediated by RestrictedPython's attribute guard, so sandboxed code can fetch arbitrary attributes, including dunder attributes, by a name computed at runtime and walk the class hierarchy to dangerous classes; `PythonSandbox.validate_code` only searches the source text for a few literal dunder substrings and therefore misses names assembled at runtime.
- diff fixes the advisory's flaw: **yes**
- root cause accurate and scoped to the patch: **yes**
- files and functions correct: **yes**
- flaw gone by default after the fix: **yes**
- Problems noted by the reviewer: 1
- Resolution: Applied. Root cause replaced with the reviewer's text; `main` added as a location.
- Root cause now: `PythonSandbox.create_safe_globals` exposes the raw `getattr`/`setattr`/`hasattr` builtins to sandboxed code and `PythonSandbox.execute` merges builtins so these raw entries win over RestrictedPython's, so a direct `getattr` call with a dunder name built at runtime bypasses RestrictedPython's attribute guard and reaches dangerous classes, while `PythonSandbox.validate_code` only looks for a few literal dunder substrings. In addition `main` starts the HTTP transport with no authentication, so any client that can reach the port can call `execute_code`.
- functions_changed now: `src/python_sandbox_server/server_fastmcp.py::PythonSandbox.create_safe_globals`, `src/python_sandbox_server/server_fastmcp.py::PythonSandbox.validate_code`, `src/python_sandbox_server/server_fastmcp.py::PythonSandbox.execute`, `src/python_sandbox_server/server_fastmcp.py::main`

```diff
-            "getattr": getattr,
-            "setattr": setattr,
+            "_getattr_": _guarded_getattr,
-                    merged_builtins.update(our_builtins)
+                    merged_builtins.update(rp_safe_globals["__builtins__"])
+    if isinstance(name, str) and name.startswith("__") and name not in _SAFE_DUNDER_ATTRS:
```

## Entries with verdict ok and no change

All four questions answered yes. The last column counts the quoted diff lines found in the fix commit.

| entry | package | fix commit | quoted lines verified |
|---|---|---|---|
| GHSA-22c2-9gwg-mj59 | langroid | [0d9e4a7bb3](https://github.com/langroid/langroid/commit/0d9e4a7bb3ae2eef8d38f2e970ff916599a2b2a6) | 4 of 4 |
| GHSA-27m7-ffhq-jqrm | mcp-watch | [e7da78c5b4](https://github.com/kapilduraphe/mcp-watch/commit/e7da78c5b4b960f8b66c254059ad9ebc544a91a6) | 4 of 4 |
| GHSA-382c-vx95-w3p5 | @jsonbored/gittensory-mcp | [811ef5fb9d](https://github.com/jsonbored/gittensory/commit/811ef5fb9d748170011f8854d88c64627ad666a0) | 4 of 4 |
| GHSA-3j8r-jf9w-5cmh | llama-index-readers-obsidian | [a86c96ae0e](https://github.com/run-llama/llama_index/commit/a86c96ae0e662492eeb471b658ae849a93f628ff) | 4 of 4 |
| GHSA-45qj-4xq3-3c45 | mcp-markdownify-server | [a31204de05](https://github.com/zcaceres/markdownify-mcp/commit/a31204de058b22a47e1dcc24508993cfe97e5bb3) | 5 of 5 |
| GHSA-46cm-pfwv-cgf8 | litellm | [8a1cdc9017](https://github.com/berriai/litellm/commit/8a1cdc901708b07b7ff4eca20f9cb0f1f0e8d0b3) | 4 of 4 |
| GHSA-47pj-3jcm-6whg | langgraph-checkpoint-postgres | [66ebe1a0da](https://github.com/langchain-ai/langgraph/commit/66ebe1a0da921e73f0f9f879ba105d314c079f7c) | 6 of 6 |
| GHSA-4h8q-hh2j-755w | blender-mcp | [30a3308446](https://github.com/ahujasid/blender-mcp/commit/30a3308446cd8f81a9446e5a2ed657c0d8d86072) | 6 of 6 |
| GHSA-4rj4-rcrq-gr92 | safari-mcp | [23f1319def](https://github.com/achiya-automation/safari-mcp/commit/23f1319defefd2c5cbd06b23189ab01876a8c5d3) | 6 of 6 |
| GHSA-5xg7-5662-8x7j | composio-core | [ed82fb45dc](https://github.com/composiohq/composio/commit/ed82fb45dc9fbd7f07c535c72bada871c158ae5f) | 4 of 4 |
| GHSA-5xhm-p3jx-2fmc | @zereight/mcp-gitlab | [9faa3beab9](https://github.com/zereight/gitlab-mcp/commit/9faa3beab973cae147d57f125b79e2b25d30520e) | 4 of 4 |
| GHSA-6f6r-m9pv-67jw | ios-simulator-mcp | [eb53a4f2cc](https://github.com/joshuayoes/ios-simulator-mcp/commit/eb53a4f2cc8bbeb13e8d6d930f00167befcdb809) | 6 of 6 |
| GHSA-7p73-8jqx-23r8 | langgraph-checkpoint-sqlite | [bc9d45b476](https://github.com/langchain-ai/langgraph/commit/bc9d45b476101e441cb1cc602dea03eb29232de4) | 4 of 4 |
| GHSA-7w82-6f9j-v9jp | mcp-sanitizer | [200685889b](https://github.com/starman69/mcp-sanitizer/commit/200685889b073f7470859b0941b67b7f46255f09) | 5 of 5 |
| GHSA-c4cc-w454-4634 | agentscope | [7d285e862f](https://github.com/modelscope/agentscope/commit/7d285e862f86fa1d96ed04c4cd40a5f1b8f9189a) | 3 of 3 |
| GHSA-cmwv-wf9p-p8wx | github.com/geiserx/genieacs-mcp | [577306d781](https://github.com/geiserx/genieacs-mcp/commit/577306d78190622eee97e362b042a69499ef373f) | 6 of 6 |
| GHSA-f8hx-f4xw-c646 (pilot) | guardrails-ai | [f3d806afee](https://github.com/guardrails-ai/guardrails/commit/f3d806afee31e2e3f97af682d16c3c1bc0d3c380) | 4 of 4 |
| GHSA-fxc2-8m62-m85x | llama-index-core | [bd827c3048](https://github.com/run-llama/llama_index/commit/bd827c30484fa085ec769fa55dc7f2add8006ac8) | 1 of 1 |
| GHSA-g39v-cvjh-8fpf (pilot) | ha-mcp | [09c524526b](https://github.com/homeassistant-ai/ha-mcp/commit/09c524526b5f945638aa97de6218fadcd233023c) | 4 of 4 |
| GHSA-g53w-w6mj-hrpp | github.com/Kuadrant/mcp-gateway | [6052079283](https://github.com/kuadrant/mcp-gateway/commit/6052079283472aff99727058c92618178f86b2d7) | 6 of 6 |
| GHSA-g9hg-qhmf-q45m | @modelcontextprotocol/inspector | [650f3090d2](https://github.com/modelcontextprotocol/inspector/commit/650f3090d26344a672026b737d81586595bb1f60) | 5 of 5 |
| GHSA-gf3v-fwqg-4vh7 | @langchain/community | [d5e3db0d01](https://github.com/langchain-ai/langchainjs/commit/d5e3db0d01ab321ec70a875805b2f74aefdadf9d) | 5 of 5 |
| GHSA-gppg-gqw8-wh9g | litellm | [fcea4c22ad](https://github.com/berriai/litellm/commit/fcea4c22ad96b24436f196ae709f71932e84b0b8) | 5 of 5 |
| GHSA-h92g-3xc3-ww2r | skyvern | [db856cd843](https://github.com/skyvern-ai/skyvern/commit/db856cd8433a204c8b45979c70a4da1e119d949d) | 5 of 5 |
| GHSA-hc5w-c9f8-9cc4 | langchain | [a0fad77d6b](https://github.com/langchain-ai/langchainjs/commit/a0fad77d6b569e5872bd4a9d33be0c0785e538a9) | 6 of 6 |
| GHSA-hxpf-9xvq-wph8 | netlicensing-mcp | [b8fd0ea76d](https://github.com/labs64/netlicensing-mcp/commit/b8fd0ea76d533202573eb24add9fb2fbd9331496) | 5 of 5 |
| GHSA-j975-95f5-7wqh | mcp | [7b420656de](https://github.com/modelcontextprotocol/python-sdk/commit/7b420656de48cfdb90b39eb582e60b6d55c2f891) | 5 of 5 |
| GHSA-j98m-w3xp-9f56 | excel-mcp-server | [f51340ecd5](https://github.com/haris-musa/excel-mcp-server/commit/f51340ecd5778952405044b203d3a2d4c8a46833) | 6 of 6 |
| GHSA-jq3q-62jc-fqq9 | code-review-mcp-server | [d11642322b](https://github.com/orcus2021/code-review-mcp-server/commit/d11642322b607556affaaa3fd631d4f8942c05d8) | 6 of 6 |
| GHSA-jxw3-mjmx-3pqm | langflow | [094694d3f2](https://github.com/langflow-ai/langflow/commit/094694d3f20c1da499f4d8dbac15c510609e3026) | 5 of 5 |
| GHSA-m42m-m8cr-8m58 | langchain-text-splitters | [43eef43550](https://github.com/langchain-ai/langchain/commit/43eef435505a1c907227b724c0c760ad5fc01790) | 6 of 6 |
| GHSA-m6rx-h84q-8r95 | @langchain/mongodb | [946e3d856f](https://github.com/langchain-ai/langchainjs/commit/946e3d856ff1f8ce7f7b9374c83f680a6ada79af) | 6 of 6 |
| GHSA-mf4q-589h-8gwx | @imrrd/powershell-mcp | [8ca5bb2d4c](https://github.com/imrrd/powershell-mcp/commit/8ca5bb2d4cbd7acbb94da2a7a46cfb4078c938ff) | 5 of 5 |
| GHSA-mf5g-6r6f-ghhm (pilot) | openclaw | [0b4d073374](https://github.com/openclaw/openclaw/commit/0b4d07337467f4d40a0cc1ced83d45ceaec0863c) | 5 of 5 |
| GHSA-mwr6-3gp8-9jmj | @orval/mcp | [80b5fe73b9](https://github.com/orval-labs/orval/commit/80b5fe73b94f120a3a5561952d6d4b0f8d7e928d) | 5 of 5 |
| GHSA-mxxr-jv3v-6pgc (pilot) | fastmcp | [2a20f54617](https://github.com/jlowin/fastmcp/commit/2a20f54617a37213ed83894a8c2f0ac38a2e83a3) | 5 of 5 |
| GHSA-pw95-88fg-3j6f | langroid | [36e7e7db4d](https://github.com/langroid/langroid/commit/36e7e7db4dd1636de225c2c66c84052b1e9ac3c3) | 5 of 5 |
| GHSA-qrpv-q767-xqq2 | langflow | [2c9f498d66](https://github.com/langflow-ai/langflow/commit/2c9f498d664a3c32698b57d7c5e752625291060e) | 4 of 4 |
| GHSA-v798-mcc6-2m3m | langflow | [e7c33dbaad](https://github.com/langflow-ai/langflow/commit/e7c33dbaade20b5295c7fa26bf83cc1ff68fba02) | 5 of 5 |
| GHSA-vmxc-h2x2-jmf3 (pilot) | pydantic-ai | [02157e1b87](https://github.com/pydantic/pydantic-ai/commit/02157e1b87bd45d3f2e111ce07afdf89f9fb0e5b) | 4 of 4 |
| GHSA-vphc-468g-8rfp | adx-mcp-server | [0abe0ee552](https://github.com/pab1it0/adx-mcp-server/commit/0abe0ee55279e111281076393e5e966335fffd30) | 5 of 5 |
| GHSA-vv7q-7jx5-f767 | fastmcp | [40bdfb6b1d](https://github.com/prefecthq/fastmcp/commit/40bdfb6b1de0ce30609ee9ba5bb95ecd04a9fb71) | 4 of 4 |
| GHSA-vwxw-jrg6-9jxv | github.com/googleapis/mcp-toolbox | [80a6602120](https://github.com/googleapis/mcp-toolbox/commit/80a66021205e032a424fff87b3dc6d92da58aa77) | 5 of 5 |
| GHSA-w392-75q8-vr67 | guardrails-ai | [ab12701e8c](https://github.com/guardrails-ai/guardrails/commit/ab12701e8c3ef41273ff9b3912f2e4e28ae8306f) | 3 of 3 |
| GHSA-w5fx-fh39-j5rw (pilot) | @openai/codex | [8595237505](https://github.com/openai/codex/commit/8595237505a1e0faabc2af3db805b66ce3ae182d) | 6 of 6 |
| GHSA-wvxp-jp4w-w8wg | mcp-server-kubernetes | [d091107ff9](https://github.com/flux159/mcp-server-kubernetes/commit/d091107ff92d9ffad1b3c295092f142d6578c48b) | 5 of 5 |
| GHSA-xw59-hvm2-8pj6 | github.com/modelcontextprotocol/go-sdk | [67bd3f2e2b](https://github.com/modelcontextprotocol/go-sdk/commit/67bd3f2e2b53ce11a16db8d976cdb8ff1e986b6d) | 5 of 5 |
