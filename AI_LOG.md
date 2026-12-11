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