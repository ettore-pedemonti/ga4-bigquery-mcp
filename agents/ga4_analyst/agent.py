"""ADK agent that answers from the GA4 MCP analyses."""

import os
import sys
from pathlib import Path

from google.adk.agents import Agent
from google.adk.models.lite_llm import LiteLlm
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

DEFAULT_MODEL = "gemini-3.8-flash"
MODEL_ENV_VAR = "GA4_AGENT_MODEL"
OLLAMA_CHAT_PREFIX = "ollama_chat/"
PROJECT_ENV_VAR = "GOOGLE_CLOUD_PROJECT"
CALL_LOG_ENV_VAR = "GA4_MCP_CALL_LOG"
CONSOLE_SCRIPT = "ga4-bigquery-mcp"

TOOL_FILTER = [
    "list_analyses",
    "traffic_by_source",
    "revenue_by_day",
    "top_products",
]
# For stdio this value is also the read timeout of every tool call.
TOOL_CALL_TIMEOUT_SECONDS = 60.0

MISSING_PROJECT_MESSAGE = "GOOGLE_CLOUD_PROJECT is not set"
MISSING_SCRIPT_MESSAGE = (
    "ga4-bigquery-mcp console script not found next to the Python executable"
)

INSTRUCTION = """\
You answer questions about the GA4 sample ecommerce dataset only by calling the MCP tools.

When you are not sure which analysis fits the question, call list_analyses.

Pass dates as ISO dates in the form YYYY-MM-DD, and only dates from 2020-11-01 through 2021-01-31.

Use only figures returned by the tools. Never invent or estimate a number.

Do not add explanations that the tool results do not contain. Report placeholder values of the dataset, such as <Other> and (data deleted), exactly as they appear, and do not explain what they mean.

Always name the analysis that produced the figures and the period those figures cover.

When no analysis fits the question, say so and list the available analyses.

Never write SQL.

For traffic_by_source, never add up user counts from different rows, because the same user can appear in several rows. Purchases can be added up.

A row with below_threshold true groups small sources. A null users value on that row means between 1 and 9 users, not zero.

When a tool returns an error, report that message. Do not retry the call with invented values.

Answer in the language of the question.
"""


def build_model() -> str | LiteLlm:
    """Read GA4_AGENT_MODEL. An ollama_chat/ value is a LiteLLM route."""
    value = os.environ.get(MODEL_ENV_VAR, DEFAULT_MODEL)
    if value.startswith(OLLAMA_CHAT_PREFIX):
        return LiteLlm(model=value)
    return value


def build_server_params() -> StdioServerParameters:
    """Start the console script in this environment over stdio.

    The child environment is the project id plus the call-log path when that
    path is configured. The script lives next to the running interpreter.
    """
    script = Path(sys.executable).parent / CONSOLE_SCRIPT
    if not script.is_file():
        raise RuntimeError(MISSING_SCRIPT_MESSAGE)
    project = os.environ.get(PROJECT_ENV_VAR)
    if not project:
        raise RuntimeError(MISSING_PROJECT_MESSAGE)
    env = {PROJECT_ENV_VAR: project}
    call_log = os.environ.get(CALL_LOG_ENV_VAR)
    if call_log:
        env[CALL_LOG_ENV_VAR] = call_log
    return StdioServerParameters(command=str(script), args=[], env=env)


def build_toolset() -> McpToolset:
    """Expose the four approved analyses."""
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=build_server_params(),
            timeout=TOOL_CALL_TIMEOUT_SECONDS,
        ),
        tool_filter=TOOL_FILTER,
    )


def build_agent() -> Agent:
    """Build the analyst with the MCP toolset as its only tool source."""
    return Agent(
        name="ga4_analyst",
        model=build_model(),
        instruction=INSTRUCTION,
        tools=[build_toolset()],
    )


root_agent = build_agent()
