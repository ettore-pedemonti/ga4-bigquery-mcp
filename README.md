# ga4-bigquery-mcp

This repository provides an MCP server that exposes fixed, cost-capped analyses of the public dataset `bigquery-public-data.ga4_obfuscated_sample_ecommerce` on BigQuery, and an ADK agent client. The dataset is an obfuscated sample of Google Analytics 4 data from the Google Merchandise Store, from 2020-11-01 to 2021-01-31; some fields contain placeholder values set by Google, such as `<Other>`.

## Architecture

The server uses the Python MCP SDK 2.x and speaks stdio. Every tool is annotated read-only. Two clients start that server: Claude Desktop, and the ADK agent.

```mermaid
flowchart LR
  claudeDesktop[Claude Desktop] -->|stdio| mcpServer[MCP server]
  adkAgent[ADK agent] -->|stdio| mcpServer
  mcpServer -->|query| bigQuery[BigQuery]
```

## Tools

| Tool | Returns |
| --- | --- |
| `list_analyses()` | Fixed catalogue of the three analyses, their parameters, and the allowed period. Does not query BigQuery. |
| `traffic_by_source(start_date, end_date)` | Users and purchases by traffic source and medium. |
| `revenue_by_day(start_date, end_date)` | Revenue and purchase count per day. |
| `top_products(start_date, end_date, limit)` | Products with the highest revenue. `limit` is an integer from 1 to 50. |

`start_date` and `end_date` are ISO strings (`YYYY-MM-DD`) inside 2020-11-01 to 2021-01-31.

In `traffic_by_source`, groups with fewer than 10 users are merged into one row with `below_threshold` true, null source and medium, and null users when the merged row also has fewer than 10 users.

## Controls

- No tool runs free-form SQL. Every query is fixed in the code and receives values only as BigQuery query parameters.
- Inputs are validated before any query: dates, the allowed period, start not after end, and the limit range.
- Each query is estimated with a dry run first. It is refused if the estimate exceeds 1 GiB, and it runs with `maximum_bytes_billed` set to the same cap.
- Only aggregated rows are returned. `user_pseudo_id` never leaves the server.
- Every call writes one JSON Lines record (timestamp, tool, validated parameters, estimated bytes, row count, outcome) to the path in `GA4_MCP_CALL_LOG`, or to `~/.local/state/ga4-bigquery-mcp/calls.jsonl` by default. The server does not start if the log cannot be opened, and it returns no data if a record cannot be written.
- Errors reach the client as fixed messages. Internal error text is not exposed.

## Requirements

- Python 3.12 and uv.
- A Google Cloud project with BigQuery. The BigQuery sandbox is enough for the public dataset.
- Google Cloud CLI.
- Authentication:

```bash
gcloud auth application-default login
```

## Setup and usage

Commands below are run from the repository root. Replace `your-project-id` with the ID of your Google Cloud project.

Install:

```bash
uv sync
```

### Command-line check

```bash
GOOGLE_CLOUD_PROJECT=your-project-id uv run python -m ga4_bigquery_mcp --start 2020-12-01 --end 2020-12-31
```

### MCP server

```bash
GOOGLE_CLOUD_PROJECT=your-project-id uv run ga4-bigquery-mcp
```

### Claude Desktop

Entry under `mcpServers` in `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "ga4-bigquery": {
      "command": "uv",
      "args": ["--directory", "/path/to/ga4-bigquery-mcp", "run", "ga4-bigquery-mcp"],
      "env": {"GOOGLE_CLOUD_PROJECT": "your-project-id"}
    }
  }
}
```

Use the full path to `uv` if it is not on the PATH seen by Claude Desktop.

### ADK agent

The agent in `agents/ga4_analyst` is built with Google ADK. Its only tools are the four MCP tools (`tool_filter`). It starts the server over stdio from the console script in the same virtual environment.

The server process receives only `GOOGLE_CLOUD_PROJECT` and, if set, `GA4_MCP_CALL_LOG`. API keys are not passed to it.

The model comes from `GA4_AGENT_MODEL`. The default is `gemini-3.8-flash`. Values starting with `ollama_chat/` use a local Ollama model through LiteLLM. Set `OLLAMA_API_BASE`, for example `http://localhost:11434`. The local model must support tool calling. The tool-call timeout is 60 seconds.

Configuration is in `agents/ga4_analyst/.env` (not tracked): `GOOGLE_API_KEY`, `GOOGLE_CLOUD_PROJECT`, and optional `GA4_AGENT_MODEL` and `OLLAMA_API_BASE`.

```bash
uv run adk web agents
```

Open http://127.0.0.1:8000 and select `ga4_analyst`.

Tested with `qwen4:35b-a3b-q4_K_M` through Ollama and with `gemini-3.5-flash-lite`: the same figures as the December 2020 reference below, from one `traffic_by_source` call. `gemini-3.8-flash` returned 503 UNAVAILABLE (high demand) at the time of testing.

### Tests

```bash
uv run pytest
```

Tests that query BigQuery run only with `RUN_BIGQUERY_TESTS=1`.

```bash
GOOGLE_CLOUD_PROJECT=your-project-id RUN_BIGQUERY_TESTS=1 uv run pytest
```

## Example check

December 2020 (2020-12-01 to 2020-12-31):

- 2,434 purchases in total, the same in `traffic_by_source` and `revenue_by_day`.
- First source by purchases: google / organic, 632 purchases, 39,172 users.
- `traffic_by_source` returns 9 named groups and one merged below-threshold row.

## Limitations

- Demonstration project built in a few days with AI assistance; not production experience.
- Public, obfuscated data from one site over three months: the figures illustrate the method, not marketing conclusions.
- Three fixed analyses; questions outside them are not answered.
- No multi-client setup and no per-user permissions.
- The cost cap applies per query; there is no daily total limit.
- In `traffic_by_source` the same user can appear in several rows, so user counts must not be added across rows; purchases can.
- The minimum group size (10 users) is a project choice, not a standard, and applies to users, not purchases.
- Two requests with nearly identical periods can isolate one day's figures by difference.
- The call log is a local file; the lock coordinates writes within one process only.
- Calls rejected by the MCP SDK for a wrong argument type never reach the tool, so they are not logged.
- The call log records the tool, not the person using the client.
- If a client abandons a call after its timeout, the server still completes the query.
- The agent's instruction reduces, but does not prevent, statements the model adds beyond the tool results; the figures themselves come only from the tools.
- The free tier of the Gemini API may use content to improve Google products: suitable only for public data.

## AI assistance

This repository was built with AI assistance. The record of that assistance is in [AI_LOG.md](AI_LOG.md).

## License

MIT. See [LICENSE](LICENSE).
