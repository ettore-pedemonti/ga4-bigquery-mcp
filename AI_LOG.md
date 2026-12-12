# AI Development Log

This file records how AI tools were used in this repository: what was requested, what was corrected, and how each change was verified.

## Block 0 – Repository setup and agent rules (2026-12-11)

**Tools**
- Coding agent: Grok Build (formerly Cursor), model Grok 4.7, medium effort, 256k context.
- Requests to the agent were drafted with a separate AI assistant (Claude) and reviewed before sending.

**Done manually**
- Project created with `uv init` (uv 0.13.12, Python 3.12, src layout); default branch renamed to `main`.
- `.gitignore` extended with a local notes directory before the first commit.
- Commit `d22e8bd`: initial project.

**Requested from the agent**
- Create `.cursor/rules/project.mdc` (always applied: stack, language, comment style, data access constraints) and `AGENTS.md` (working rules).
- Plan mode first; the plan was checked against the request, then built in Agent mode.

**Corrected**
- Before sending: the comment rule was rewritten in neutral terms; rules were added for the single query function with cost cap, the ban on free-form SQL tools, checking installed library versions and documentation, and preserving unrelated comments.
- After building: no changes needed. The data access section was checked for an explicit ban on free-form SQL tools.

**Verified**
- `git status`: only the two requested files were created; no commit by the agent.
- Repository scanned for credentials and out-of-scope references: none found, apart from the author field in `pyproject.toml`.
- Rule test 1: new chat, Ask mode, no files opened. The agent named the dataset and the identifier that tools must never return, both stated only in the rule.
- Rule test 2: new chat, Agent mode, request to comment `main()`. `git diff` showed only a docstring and one comment, both describing the code, with no code changes. The test change was discarded with `git restore`.
- Commit `d24353d`: project rules and agent guidelines.

## Block 1 – BigQuery access from Python (2026-12-11)

**Done manually**
- Two analyses (traffic by source and medium, revenue by day) written and run in the BigQuery console; their results and bytes estimates were kept as reference values.
- Local authentication with Application Default Credentials (`gcloud auth application-default login`), granting only the `cloud-platform` scope. Credentials stay outside the repository.

**Requested from the agent**
- Plan mode: one query function with a dry-run estimate, a 1 GiB cap and `maximum_bytes_billed`; three analyses with query parameters and input checks; a command-line entry point. The SQL of the first two analyses was given verbatim; the third (`top_products`, `UNNEST` on `items`) was written by the agent.
- Built from the plan in Agent mode. Dependency added: `google-cloud-bigquery` 3.47.2.

**Corrected**
- No changes to the generated code were needed after review.

**Open**
- `run_query` creates a new `bigquery.Client` on every call; the server should create it once and reuse it.

**Verified**
- `git status`: only the planned files changed.
- `uv run python -m ga4_bigquery_mcp --start 2020-12-01 --end 2020-12-31`: the three analyses returned the same rows and the same bytes estimates as the console (83.97 MB, 35.51 MB, 71.47 MB). The equal estimates for the parameterized queries show that `_TABLE_SUFFIX` parameters limit the tables scanned.
- Cross-check: 2,434 purchases in December in both the traffic and the daily revenue analysis.
- Code read function by function; no credentials, project ID or out-of-scope references in the new files.

## Block 2 (part 1) – Minimum group size and tests (2026-12-11)

**Done manually**
- December 2020 `traffic_by_source` output reviewed: 12 source/medium groups, three of them with a single user.
- Console check: 104,315 distinct users in December 2020 against 125,411 summed over the groups. The same user can appear in more than one group, so per-group user counts cannot be summed.
- The merge query was drafted with a separate AI assistant (Claude) and run in the console with literal values before being given to the agent: same bytes estimate as the current query (83.97 MB), the same nine groups with the same numbers, one merged row with null users and 0 purchases, 2,434 purchases in total.

**Requested from the agent**
- Plan mode, then built in Agent mode: `MIN_USERS_PER_GROUP = 10` as a project policy parameter; the merge query given verbatim with `@min_users`; an output check (`_check_traffic_rows`, `UnsafeOutputError`); unit tests without BigQuery; integration tests against BigQuery that run only with `RUN_BIGQUERY_TESTS=1`.
- Dev dependency added: `pytest` 9.2.0.

**Corrected**
- After review, the output check did not reject rows where `below_threshold` was missing or not a boolean. A rule and three test cases (missing key, `None`, `0`) were added in Agent mode.

**Verified**
- `git status`: only the requested files changed; `bigquery_client.py` and `__main__.py` untouched.
- `RUN_BIGQUERY_TESTS=1 uv run pytest`, before the additional check: 38 passed. Reference values matched: 2,434 purchases in both analyses, 107 purchases on 2020-12-01, revenue 160,555, top product and cost cap rejection.
- `uv run pytest`, after the additional check: 34 passed, 7 skipped.
- Code read piece by piece; no credentials or out-of-scope references in the new files.

**Open**
- `run_query` still creates a new `bigquery.Client` on every call (from block 1).
- README to state: users per row overlap and are not summed; the threshold applies to users, not purchases; two requests with overlapping periods can isolate a single day by difference.

## Block 2 (part 2a) – Shared client, input errors and call log (2026-12-12)

**Done manually**
- Call log design decided before the request, with the choices reviewed by a second AI model: one JSON Lines file outside the repository, path from `GA4_MCP_CALL_LOG` with a default under `~/.local/state`, closed lists of tools and outcomes, no raw input, exception messages or result rows. The log fails closed: every write failure raises `CallLogUnavailable`, and the server in the next part returns no data in that case.

**Requested from the agent**
- Plan mode, then built in Agent mode: `get_client()` cached so the BigQuery client is created once per process (open item from block 1); `estimated_bytes` on `CostCapExceeded`; `InvalidInputError(ValueError)` for every input check, with fixed messages that never include the input; `call_log.py` with `call_log_path`, `check_call_log`, `outcome_for_exception` and `log_call`; tests without BigQuery, with an autouse fixture that points the log at a temporary file.

**Corrected**
- After review, concurrent calls were found possible: the MCP SDK runs synchronous tools in worker threads, and log writes were not serialized. A lock around the write and a test with eight threads writing 400 lines were added in Agent mode.

**Verified**
- `git status`: only the planned files changed.
- `RUN_BIGQUERY_TESTS=1 uv run pytest tests/test_bigquery_integration.py`, after the client change: 7 passed, reference values unchanged.
- `uv run pytest`, after the lock: 68 passed, 7 skipped.
- A marker string sent as input does not appear in any `InvalidInputError` message.
- Code read function by function; no credentials or out-of-scope references in the new files.

**Open**
- The lock serializes writes within one process only; several processes writing the same file are not coordinated.
- The BigQuery client is not closed explicitly; it lives as long as the process.

## Block 2 (part 2b) – MCP server (2026-12-12)

**Done manually**
- SDK behaviour checked against the current documentation before the request: `MCPServer`; `ToolError`, whose message reaches the client, against any other exception, shown only as "Error executing tool <name>"; dict return values as structured content; stdio as the default transport, with stdout reserved for the protocol; in-memory tests with `Client`.

**Requested from the agent**
- Plan mode, then built in Agent mode: `server.py` with four read-only tools (`list_analyses`, `traffic_by_source`, `revenue_by_day`, `top_products`); dates received as ISO strings and parsed in project code; one call-log line per call before any response; a fixed client message for each error type, with only `InvalidInputError` passing its own message; no data returned when the call log cannot be written; `main()` checks the call log and does not start the server if it cannot be opened. The script entry points at `ga4_bigquery_mcp.server:main`, and `__init__.py` no longer prints.
- Dependency added: `mcp` 2.3.0 (`anyio` 4.16.0 installed with it).

**Corrected**
- Before building: success logging was moved outside the `try` that guards the analysis call, so a call-log failure is not handled as an analysis error; handlers catch `Exception`, never `BaseException`; a test checks that the failure is logged once.
- After review: `main()` caught `Exception` and then checked the type, changed to `except CallLogUnavailable`. Tests added for `top_products` (the limit is logged as an integer; an invalid limit is logged as `invalid_input` with null parameters) and for `revenue_by_day`.

**Verified**
- `git status`: only the planned files changed.
- `uv run pytest`: 83 passed, 7 skipped. The BigQuery tests were not rerun: the query path is unchanged since part 2a.
- A marker string sent as a date appears neither in the tool response nor in the call log; the text of an internal exception appears in neither.
- Code read function by function; no credentials or out-of-scope references in the new files.

**Open**
- Calls rejected by the SDK for a wrong argument type (for example `limit` sent as text) never reach the tool function, so they are not in the call log.
- The server has not yet been started from a real MCP client.


## Block 3 – MCP clients: Claude Desktop and an ADK agent (2026-12-12)

**Done manually**
- The server was registered in Claude Desktop (configuration outside the repository). Asked which traffic sources brought the most purchases in December 2020, it returned the reference figures; a question on December 2019 was rejected with `invalid_input`. The call log contained exactly those two lines.
- `.env`, `.env.*` and `.adk/` added to `.gitignore` before any key existed, checked with `git check-ignore`.
- A Gemini API key was created in Google AI Studio; it is stored only in `agents/ga4_analyst/.env`, which is not tracked.
- Local model: `qwen4:35b-a3b-q4_K_M` pulled with Ollama 0.40.22.
- Installed-package behaviour checked before the request: a stdio server started by the `mcp` client inherits only `HOME`, `LOGNAME`, `PATH`, `SHELL`, `TERM` and `USER`, plus the variables passed explicitly; `adk web` loads the agent's `.env` before importing `agent.py`.

**Requested from the agent**
- Plan mode, then built in Agent mode: `agents/ga4_analyst/agent.py` with a single agent whose only tools are the four MCP analyses (`tool_filter`), started over stdio from the console script of the same virtual environment. The server receives only `GOOGLE_CLOUD_PROJECT` and, when set, `GA4_MCP_CALL_LOG`. The model is read from `GA4_AGENT_MODEL`: Gemini by default, a local model through LiteLLM for `ollama_chat/` values.
- Dependency group `agent`: `google-adk` 2.16.1 with the `mcp` extra and `litellm` 1.106.2 (`google-genai` 3.9.0 resolved with them); `mcp` stays at 2.3.0.

**Corrected**
- Before building: the plan assumed pytest puts the project root on `sys.path`. Because `tests/` has no `__init__.py`, pytest inserts `tests/` instead, so `pythonpath = ["agents"]` was added and the module is imported as `ga4_analyst.agent`, the name `adk web` uses. Starting `adk web` was removed from the agent's verification steps.
- After the first run: every tool call timed out after 5 seconds and the model called `traffic_by_source` again. In `google-adk` 2.16.1 the `StdioConnectionParams` timeout (default 5 seconds) is also the read timeout of each tool call. Set to 60 seconds, with a test.
- After the second run: the answer contained an explanation of `(data deleted)` that no tool returned. The instruction now says not to add explanations absent from the tool results and to report placeholder values as they appear. In the rerun the explanation did not appear. This is an instruction, not a guarantee: the hard limits (cost cap, minimum group size, no free SQL) are enforced in the server.

**Verified**
- `uv run pytest`: 96 passed, 7 skipped.
- `adk web` with `qwen4:35b-a3b-q4_K_M` (`ollama_chat`): the December 2020 question produced one `traffic_by_source` call for 2020-12-01 to 2020-12-31 and the reference figures (632, 544, 372 and 288 purchases for the first four sources; 2,434 in total); user counts were not summed across rows.
- The Dev UI hides `<Other>` because it renders it as an HTML tag; the raw model response contains it.
- A test checks that `GOOGLE_API_KEY` and `GEMINI_API_KEY` are never passed to the server.
- Code read function by function; no credentials or out-of-scope references in the new files.

**Open**
- `gemini-3.8-flash` not yet verified end to end: the run after the timeout fix returned `503 UNAVAILABLE` (high demand).
- A client timeout does not stop the server: a query can complete after the client has discarded its result. Not checked in the call log.


## Block 4 – Documentation and publication checks (2026-12-12)

**Done manually**
- Agent rerun with `GA4_AGENT_MODEL=gemini-3.5-flash-lite`: same December 2020 figures as the reference, one `traffic_by_source` call. A further attempt with `gemini-3.8-flash` again returned `503 UNAVAILABLE`.
- MIT chosen as the license.

**Requested from the agent**
- Plan mode, then built in Agent mode: `README.md` written only from a supplied list of verified facts (tools, controls, setup, reference figures, test results, limitations), an MIT `LICENSE`, and the project description in `pyproject.toml`.

**Corrected**
- Before building: nothing; the planned README was checked sentence by sentence against the code and the Block 3 results.
- After a review of the whole repository before publication: the `<your project id>` placeholder made the commands fail when copied into a shell (`<` is read as input redirection), so it became `your-project-id`; `GOOGLE_CLOUD_PROJECT` was added to the command-line check and to the BigQuery test command; a missing blank line in `call_log.py` and the missing final newline in `.gitignore` were fixed. `uv run pytest` afterwards: 96 passed, 7 skipped.

**Verified**
- Written files match the plan; only `README.md`, `LICENSE` and the description line in `pyproject.toml` changed; `uv.lock` unchanged.
- `uv run pytest`: 96 passed, 7 skipped.
- Search for out-of-scope terms in all files and in the full history: only the author name (commit author, `pyproject.toml`, `LICENSE`) and one false positive ("model selection" in a test docstring).
- No API key pattern and no `.env` file in the history.
