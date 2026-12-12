"""MCP tool calls and call-log lines, without querying BigQuery."""

import json
from datetime import date
from pathlib import Path

import pytest
from mcp import Client

from ga4_bigquery_mcp import analyses
from ga4_bigquery_mcp.analyses import UnsafeOutputError
from ga4_bigquery_mcp.bigquery_client import CostCapExceeded
from ga4_bigquery_mcp.call_log import CALL_LOG_ENV_VAR, TOOLS, call_log_path
from ga4_bigquery_mcp.server import logger as server_logger
from ga4_bigquery_mcp.server import main, server

_START = "2020-12-01"
_END = "2020-12-31"
_ROWS = [
    {
        "source": "google",
        "medium": "organic",
        "users": 12,
        "purchases": 3,
        "below_threshold": False,
    }
]
_ESTIMATED_BYTES = 88080384
_MARKER = "MARKER-7f3a9c"
_SECRET = "SECRET-DETAIL"
_SENTINEL = "SENTINEL-ROW"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _content_text(result: object) -> str:
    return "".join(block.text for block in result.content)


def _log_records() -> list[dict[str, object]]:
    path = call_log_path()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _log_text() -> str:
    path = call_log_path()
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def _block_log(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    monkeypatch.setenv(CALL_LOG_ENV_VAR, str(blocked))


def _fake_rows(
    rows: list[dict[str, object]], estimated_bytes: int
):
    def fake(start_date: date, end_date: date) -> tuple[list[dict[str, object]], int]:
        return rows, estimated_bytes

    return fake


@pytest.mark.anyio
async def test_list_tools_matches_call_log_tools() -> None:
    """The server exposes exactly the tools the call log accepts."""
    async with Client(server) as client:
        listed = await client.list_tools()
    assert {tool.name for tool in listed.tools} == TOOLS
    assert _log_records() == []


@pytest.mark.anyio
async def test_list_analyses_describes_catalog_and_logs_ok() -> None:
    """The catalog names the three analyses and the sample date range."""
    async with Client(server) as client:
        result = await client.call_tool("list_analyses", {})
    text = json.dumps(result.structured_content)
    assert "traffic_by_source" in text
    assert "revenue_by_day" in text
    assert "top_products" in text
    assert "2020-11-01" in text
    assert "2021-01-31" in text
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "ok"
    assert records[0]["parameters"] is None


@pytest.mark.anyio
async def test_traffic_by_source_returns_fake_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A successful call returns the fake rows and logs the parsed dates."""
    monkeypatch.setattr(
        analyses, "traffic_by_source", _fake_rows(_ROWS, _ESTIMATED_BYTES)
    )
    async with Client(server) as client:
        result = await client.call_tool(
            "traffic_by_source",
            {"start_date": _START, "end_date": _END},
        )
    assert result.structured_content == {
        "analysis": "traffic_by_source",
        "estimated_bytes": _ESTIMATED_BYTES,
        "rows": _ROWS,
    }
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "ok"
    assert records[0]["parameters"] == {"start_date": _START, "end_date": _END}
    assert records[0]["estimated_bytes"] == _ESTIMATED_BYTES
    assert records[0]["row_count"] == len(_ROWS)


@pytest.mark.anyio
async def test_date_outside_dataset_is_invalid_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A date outside the sample range is rejected before a query runs."""

    def fail_query(*args: object, **kwargs: object) -> None:
        pytest.fail("run_query was called")

    monkeypatch.setattr(analyses, "run_query", fail_query)
    async with Client(server) as client:
        result = await client.call_tool(
            "traffic_by_source",
            {"start_date": "2019-12-01", "end_date": _END},
        )
    assert result.is_error is True
    assert "dates must be between 2020-11-01 and 2021-01-31" in _content_text(result)
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "invalid_input"
    assert records[0]["parameters"] is None


@pytest.mark.anyio
async def test_unparsed_date_omits_the_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A value that is not an ISO date is rejected without echoing it."""

    def fail_if_called(*args: object, **kwargs: object) -> None:
        pytest.fail("analysis was called")

    monkeypatch.setattr(analyses, "traffic_by_source", fail_if_called)
    async with Client(server) as client:
        result = await client.call_tool(
            "traffic_by_source",
            {"start_date": _MARKER, "end_date": _END},
        )
    assert result.is_error is True
    assert _MARKER not in _content_text(result)
    assert _MARKER not in _log_text()


@pytest.mark.anyio
async def test_cost_cap_exceeded_message_and_log(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cost-cap refusal keeps the estimate and hides the exception text."""

    def fake(start_date: date, end_date: date) -> tuple[list[dict[str, object]], int]:
        raise CostCapExceeded("estimated bytes are above the cap", 2147483648)

    monkeypatch.setattr(analyses, "traffic_by_source", fake)
    async with Client(server) as client:
        result = await client.call_tool(
            "traffic_by_source",
            {"start_date": _START, "end_date": _END},
        )
    assert result.is_error is True
    assert (
        "query refused: estimated bytes above the cost cap; use a shorter date range"
        in _content_text(result)
    )
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "cost_cap_exceeded"
    assert records[0]["estimated_bytes"] == 2147483648
    assert records[0]["parameters"] == {"start_date": _START, "end_date": _END}


@pytest.mark.anyio
async def test_unsafe_output_withholds_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unsafe result is replaced by the withheld message and is not returned."""

    def fake(start_date: date, end_date: date) -> tuple[list[dict[str, object]], int]:
        raise UnsafeOutputError("row contains user_pseudo_id")

    monkeypatch.setattr(analyses, "traffic_by_source", fake)
    async with Client(server) as client:
        result = await client.call_tool(
            "traffic_by_source",
            {"start_date": _START, "end_date": _END},
        )
    assert result.is_error is True
    text = _content_text(result)
    assert "result withheld: it would expose groups below the minimum size" in text
    assert result.structured_content is None
    assert "user_pseudo_id" not in text
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "unsafe_output"


@pytest.mark.anyio
async def test_runtime_error_is_internal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unexpected runtime failure is reported as an internal error."""

    def fake(start_date: date, end_date: date) -> tuple[list[dict[str, object]], int]:
        raise RuntimeError(_SECRET)

    monkeypatch.setattr(analyses, "traffic_by_source", fake)
    async with Client(server) as client:
        result = await client.call_tool(
            "traffic_by_source",
            {"start_date": _START, "end_date": _END},
        )
    assert result.is_error is True
    assert "internal error" in _content_text(result)
    assert _SECRET not in _content_text(result)
    assert _SECRET not in _log_text()
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "error"


@pytest.mark.anyio
async def test_value_error_is_internal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A plain ValueError is reported as an internal error, without its text."""

    def fake(start_date: date, end_date: date) -> tuple[list[dict[str, object]], int]:
        raise ValueError(_SECRET)

    monkeypatch.setattr(analyses, "traffic_by_source", fake)
    async with Client(server) as client:
        result = await client.call_tool(
            "traffic_by_source",
            {"start_date": _START, "end_date": _END},
        )
    assert result.is_error is True
    assert "internal error" in _content_text(result)
    assert _SECRET not in _content_text(result)
    assert _SECRET not in _log_text()
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "error"


@pytest.mark.anyio
async def test_call_log_unavailable_returns_no_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """When the log cannot be written, the successful rows are not returned."""
    _block_log(monkeypatch, tmp_path)
    monkeypatch.setattr(
        analyses,
        "traffic_by_source",
        _fake_rows([{"source": _SENTINEL}], _ESTIMATED_BYTES),
    )
    async with Client(server) as client:
        result = await client.call_tool(
            "traffic_by_source",
            {"start_date": _START, "end_date": _END},
        )
    assert result.is_error is True
    text = _content_text(result)
    assert "call log unavailable; no data returned" in text
    assert _SENTINEL not in text
    assert result.structured_content is None or _SENTINEL not in json.dumps(
        result.structured_content
    )


@pytest.mark.anyio
async def test_call_log_unavailable_logs_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A failed success log records CallLogUnavailable once, not as an analysis error."""
    _block_log(monkeypatch, tmp_path)
    monkeypatch.setattr(
        analyses, "traffic_by_source", _fake_rows(_ROWS, _ESTIMATED_BYTES)
    )
    calls: list[object] = []

    def error(message: object, *args: object) -> None:
        calls.append(message)

    monkeypatch.setattr(server_logger, "error", error)
    async with Client(server) as client:
        await client.call_tool(
            "traffic_by_source",
            {"start_date": _START, "end_date": _END},
        )
    assert calls == ["CallLogUnavailable"]


def test_main_exits_when_call_log_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The server does not start when the call log cannot be opened."""
    _block_log(monkeypatch, tmp_path)

    def fail_if_called(*args: object, **kwargs: object) -> None:
        pytest.fail("server.run was called")

    monkeypatch.setattr(server, "run", fail_if_called)
    with pytest.raises(SystemExit) as caught:
        main()
    assert caught.value.code == 1


@pytest.mark.anyio
async def test_top_products_logs_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A successful call logs the limit as an integer beside the ISO dates."""

    def fake(
        start_date: date, end_date: date, limit: int
    ) -> tuple[list[dict[str, object]], int]:
        return _ROWS, _ESTIMATED_BYTES

    monkeypatch.setattr(analyses, "top_products", fake)
    async with Client(server) as client:
        result = await client.call_tool(
            "top_products",
            {"start_date": _START, "end_date": _END, "limit": 10},
        )
    assert result.structured_content == {
        "analysis": "top_products",
        "estimated_bytes": _ESTIMATED_BYTES,
        "rows": _ROWS,
    }
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "ok"
    parameters = records[0]["parameters"]
    assert parameters == {"start_date": _START, "end_date": _END, "limit": 10}
    assert isinstance(parameters["limit"], int)


@pytest.mark.anyio
async def test_top_products_invalid_limit_is_invalid_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A limit outside 1 to 50 is rejected before a query runs."""

    def fail_query(*args: object, **kwargs: object) -> None:
        pytest.fail("run_query was called")

    monkeypatch.setattr(analyses, "run_query", fail_query)
    async with Client(server) as client:
        result = await client.call_tool(
            "top_products",
            {"start_date": _START, "end_date": _END, "limit": 51},
        )
    assert result.is_error is True
    assert "limit must be an integer between 1 and 50" in _content_text(result)
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "invalid_input"
    assert records[0]["parameters"] is None


@pytest.mark.anyio
async def test_revenue_by_day_returns_fake_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A successful call returns the fake rows and logs the parsed dates."""
    monkeypatch.setattr(
        analyses, "revenue_by_day", _fake_rows(_ROWS, _ESTIMATED_BYTES)
    )
    async with Client(server) as client:
        result = await client.call_tool(
            "revenue_by_day",
            {"start_date": _START, "end_date": _END},
        )
    assert result.structured_content == {
        "analysis": "revenue_by_day",
        "estimated_bytes": _ESTIMATED_BYTES,
        "rows": _ROWS,
    }
    records = _log_records()
    assert len(records) == 1
    assert records[0]["outcome"] == "ok"
    assert records[0]["parameters"] == {"start_date": _START, "end_date": _END}
