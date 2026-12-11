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
