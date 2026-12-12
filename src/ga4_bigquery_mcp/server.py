"""Fixed analyses exposed as MCP tools over stdio."""

import logging
import sys
from collections.abc import Callable
from datetime import date
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from ga4_bigquery_mcp import analyses
from ga4_bigquery_mcp.analyses import InvalidInputError, UnsafeOutputError
from ga4_bigquery_mcp.bigquery_client import CostCapExceeded
from ga4_bigquery_mcp.call_log import (
    CallLogUnavailable,
    check_call_log,
    log_call,
    outcome_for_exception,
)

logger = logging.getLogger(__name__)

server = MCPServer("ga4-bigquery-mcp")

_READ_ONLY = ToolAnnotations(read_only_hint=True)

_ISO_DATE_MESSAGE = "dates must be ISO dates in the form YYYY-MM-DD"
_COST_CAP_MESSAGE = (
    "query refused: estimated bytes above the cost cap; use a shorter date range"
)
_UNSAFE_OUTPUT_MESSAGE = (
    "result withheld: it would expose groups below the minimum size"
)
_CALL_LOG_UNAVAILABLE_MESSAGE = "call log unavailable; no data returned"
_INTERNAL_ERROR_MESSAGE = "internal error"

_CATALOG: dict[str, Any] = {
    "date_range": {"start_date": "2020-11-01", "end_date": "2021-01-31"},
    "analyses": [
        {
            "name": "traffic_by_source",
            "parameters": ["start_date", "end_date"],
            "returns": (
                "users and purchases by source and medium; users in a row overlap "
                "and must not be summed across rows; purchases sum exactly; groups "
                "below the minimum size are merged into one row with "
                "below_threshold true"
            ),
        },
        {
            "name": "revenue_by_day",
            "parameters": ["start_date", "end_date"],
            "returns": "purchase count and revenue for each event date",
        },
        {
            "name": "top_products",
            "parameters": ["start_date", "end_date", "limit"],
            "returns": "item name, quantity, and revenue, highest revenue first",
        },
    ],
}


def _iso_date(value: object) -> date:
    """Parse one ISO calendar date. The error text does not include the input."""
    if not isinstance(value, str):
        raise InvalidInputError(_ISO_DATE_MESSAGE)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise InvalidInputError(_ISO_DATE_MESSAGE) from None


def _client_message(exc: Exception) -> str:
    """Map a caught failure to the only text the client is allowed to see."""
    if isinstance(exc, InvalidInputError):
        return str(exc)
    if isinstance(exc, CostCapExceeded):
        return _COST_CAP_MESSAGE
    if isinstance(exc, UnsafeOutputError):
        return _UNSAFE_OUTPUT_MESSAGE
    if isinstance(exc, CallLogUnavailable):
        return _CALL_LOG_UNAVAILABLE_MESSAGE
    return _INTERNAL_ERROR_MESSAGE


def _record(
    tool: str,
    parameters: dict[str, str | int] | None,
    outcome: str,
    exc: Exception | None = None,
    estimated_bytes: int | None = None,
    row_count: int | None = None,
) -> None:
    """Append one call-log line, then raise ToolError when the call failed.

    A log-write failure is reported on its own. It is not folded into the
    analysis outcome, and the original exception text is not logged.
    """
    if outcome not in ("ok", "invalid_input") and exc is not None:
        logger.error(type(exc).__name__)
    logged_bytes = (
        exc.estimated_bytes if isinstance(exc, CostCapExceeded) else estimated_bytes
    )
    try:
        log_call(
            tool,
            None if outcome == "invalid_input" else parameters,
            outcome,
            estimated_bytes=logged_bytes,
            row_count=row_count,
        )
    except Exception as log_exc:
        logger.error(type(log_exc).__name__)
        if isinstance(log_exc, CallLogUnavailable):
            raise ToolError(_CALL_LOG_UNAVAILABLE_MESSAGE) from None
        raise ToolError(_INTERNAL_ERROR_MESSAGE) from None
    if exc is not None:
        raise ToolError(_client_message(exc)) from None


def _run(
    tool: str,
    parameters: dict[str, str | int],
    call: Callable[[], tuple[list[dict[str, object]], int]],
) -> dict[str, Any]:
    """Run one analysis. The success log is outside the try that guards the call."""
    try:
        rows, estimated_bytes = call()
    except Exception as exc:
        outcome = outcome_for_exception(exc)
        _record(
            tool,
            None if outcome == "invalid_input" else parameters,
            outcome,
            exc,
        )
        raise AssertionError("analysis error must be reported to the client")
    # A log failure here is not an analysis error, so it is not caught above.
    _record(
        tool,
        parameters,
        "ok",
        estimated_bytes=estimated_bytes,
        row_count=len(rows),
    )
    return {"analysis": tool, "estimated_bytes": estimated_bytes, "rows": rows}


def _dates(tool: str, start_date: object, end_date: object) -> tuple[date, date]:
    """Parse both bounds. A bad value is logged as invalid input and not queried."""
    try:
        return _iso_date(start_date), _iso_date(end_date)
    except Exception as exc:
        _record(tool, None, outcome_for_exception(exc), exc)
    raise AssertionError("invalid input must be reported to the client")


@server.tool(annotations=_READ_ONLY)
def list_analyses() -> dict[str, Any]:
    """Names, parameters, and return values of the three analyses, and the allowed date range.

    No query is run.
    """
    _record("list_analyses", None, "ok")
    return _CATALOG


@server.tool(annotations=_READ_ONLY)
def traffic_by_source(start_date: str, end_date: str) -> dict[str, Any]:
    """Users and purchases by traffic source and medium.

    Users in a row overlap and must not be summed across rows. Purchases sum
    exactly. Groups below the minimum size are merged into one row with
    below_threshold true.
    """
    start, end = _dates("traffic_by_source", start_date, end_date)
    return _run(
        "traffic_by_source",
        {"start_date": start.isoformat(), "end_date": end.isoformat()},
        lambda: analyses.traffic_by_source(start, end),
    )


@server.tool(annotations=_READ_ONLY)
def revenue_by_day(start_date: str, end_date: str) -> dict[str, Any]:
    """Purchase count and revenue for each event date."""
    start, end = _dates("revenue_by_day", start_date, end_date)
    return _run(
        "revenue_by_day",
        {"start_date": start.isoformat(), "end_date": end.isoformat()},
        lambda: analyses.revenue_by_day(start, end),
    )


@server.tool(annotations=_READ_ONLY)
def top_products(start_date: str, end_date: str, limit: int) -> dict[str, Any]:
    """Item name, quantity, and revenue, highest revenue first."""
    start, end = _dates("top_products", start_date, end_date)
    return _run(
        "top_products",
        {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "limit": limit,
        },
        lambda: analyses.top_products(start, end, limit),
    )


def main() -> None:
    """Open the call log, then serve tools on stdio."""
    try:
        check_call_log()
    except CallLogUnavailable:
        logger.error("CallLogUnavailable")
        sys.exit(1)
    server.run()
