"""Agent model selection and MCP server parameters, without model or BigQuery calls."""

import os
import sys
from pathlib import Path

import pytest
from google.adk.models.lite_llm import LiteLlm
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import Client

from ga4_bigquery_mcp.call_log import TOOLS

_PROJECT = "test-project"
_OLLAMA_CHAT = "ollama_chat/llama3.2"
_OLLAMA = "ollama/llama3.2"
_GEMINI = "gemini-3.8-flash"
_INSTRUCTION = """\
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


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def agent(monkeypatch: pytest.MonkeyPatch):
    """Import after a project id is present. root_agent is built at import."""
    if not os.environ.get("GOOGLE_CLOUD_PROJECT"):
        monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", _PROJECT)
    import ga4_analyst.agent as agent_module

    return agent_module


def test_model_defaults_to_gemini_string(
    agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unset GA4_AGENT_MODEL selects the default Gemini name."""
    monkeypatch.delenv("GA4_AGENT_MODEL", raising=False)
    assert agent.build_model() == "gemini-3.8-flash"


def test_gemini_model_stays_a_string(agent, monkeypatch: pytest.MonkeyPatch) -> None:
    """A gemini- value is passed through as a string."""
    monkeypatch.setenv("GA4_AGENT_MODEL", _GEMINI)
    assert agent.build_model() == _GEMINI


def test_ollama_chat_model_is_litellm(agent, monkeypatch: pytest.MonkeyPatch) -> None:
    """An ollama_chat/ value becomes a LiteLLM route."""
    monkeypatch.setenv("GA4_AGENT_MODEL", _OLLAMA_CHAT)
    model = agent.build_model()
    assert isinstance(model, LiteLlm)
    assert model.model == _OLLAMA_CHAT


def test_ollama_prefix_stays_a_string(agent, monkeypatch: pytest.MonkeyPatch) -> None:
    """An ollama/ value is left as a string."""
    monkeypatch.setenv("GA4_AGENT_MODEL", _OLLAMA)
    assert agent.build_model() == _OLLAMA


def test_server_command_is_console_script_beside_interpreter(
    agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server command is the console script next to this interpreter."""
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", _PROJECT)
    params = agent.build_server_params()
    script = Path(sys.executable).parent / "ga4-bigquery-mcp"
    assert params.command == str(script)
    assert script.is_file()
    assert params.args == []


def test_server_env_contains_project_and_call_log(
    agent, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The child environment carries the project id and the call-log path."""
    call_log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", _PROJECT)
    monkeypatch.setenv("GA4_MCP_CALL_LOG", str(call_log))
    params = agent.build_server_params()
    assert params.env == {
        "GOOGLE_CLOUD_PROJECT": _PROJECT,
        "GA4_MCP_CALL_LOG": str(call_log),
    }


def test_server_env_omits_api_keys(agent, monkeypatch: pytest.MonkeyPatch) -> None:
    """API keys in the parent environment are not copied onto the server."""
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", _PROJECT)
    monkeypatch.delenv("GA4_MCP_CALL_LOG", raising=False)
    monkeypatch.setenv("GOOGLE_API_KEY", "parent-google-key")
    monkeypatch.setenv("GEMINI_API_KEY", "parent-gemini-key")
    params = agent.build_server_params()
    assert params.env == {"GOOGLE_CLOUD_PROJECT": _PROJECT}
    assert "GOOGLE_API_KEY" not in params.env
    assert "GEMINI_API_KEY" not in params.env


def test_missing_project_raises(agent, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing project id raises the fixed error."""
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    with pytest.raises(RuntimeError, match="^GOOGLE_CLOUD_PROJECT is not set$"):
        agent.build_server_params()


def test_missing_console_script_raises(
    agent, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A missing console script raises the fixed error."""
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", _PROJECT)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    with pytest.raises(
        RuntimeError,
        match="^ga4-bigquery-mcp console script not found next to the Python executable$",
    ):
        agent.build_server_params()


def test_tool_filter_matches_call_log_tools(
    agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The toolset lists exactly the tools the call log accepts."""
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", _PROJECT)
    assert agent.TOOL_FILTER == [
        "list_analyses",
        "traffic_by_source",
        "revenue_by_day",
        "top_products",
    ]
    assert set(agent.TOOL_FILTER) == TOOLS
    built = agent.build_agent()
    assert len(built.tools) == 1
    toolset = built.tools[0]
    assert isinstance(toolset, McpToolset)
    assert toolset.tool_filter == agent.TOOL_FILTER


def test_tool_call_timeout_is_sixty_seconds(
    agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stdio connection timeout is the tool-call read timeout."""
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", _PROJECT)
    toolset = agent.build_toolset()
    params = toolset.connection_params
    assert isinstance(params, StdioConnectionParams)
    assert params.timeout == agent.TOOL_CALL_TIMEOUT_SECONDS


def test_instruction_text_is_exact(agent) -> None:
    """The instruction is the fixed analyst text."""
    assert agent.INSTRUCTION == _INSTRUCTION


@pytest.mark.anyio
async def test_stdio_lists_tools_without_calling_them(
    agent, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The real server lists the four analyses and is then closed."""
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", _PROJECT)
    monkeypatch.setenv("GA4_MCP_CALL_LOG", str(tmp_path / "calls.jsonl"))
    params = agent.build_server_params()
    async with Client(params) as client:
        listed = await client.list_tools()
    assert {tool.name for tool in listed.tools} == set(agent.TOOL_FILTER)
