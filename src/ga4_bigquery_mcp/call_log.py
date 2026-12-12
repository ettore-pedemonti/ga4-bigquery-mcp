"""Append-only record of analysis calls. Write failures are raised."""

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from ga4_bigquery_mcp.analyses import InvalidInputError, UnsafeOutputError
from ga4_bigquery_mcp.bigquery_client import CostCapExceeded

CALL_LOG_ENV_VAR = "GA4_MCP_CALL_LOG"
DEFAULT_CALL_LOG_PATH = "~/.local/state/ga4-bigquery-mcp/calls.jsonl"


class CallLogUnavailable(Exception):
    """The call log path cannot be created or written."""


TOOLS = frozenset(
    {"list_analyses", "traffic_by_source", "revenue_by_day", "top_products"}
)
OUTCOMES = frozenset(
    {"ok", "invalid_input", "cost_cap_exceeded", "unsafe_output", "error"}
)

_WRITE_LOCK = threading.Lock()


def call_log_path() -> Path:
    """Return the configured log path, or the default under the home directory."""
    configured = os.environ.get(CALL_LOG_ENV_VAR)
    if configured:
        raw = configured
    else:
        raw = DEFAULT_CALL_LOG_PATH
    return Path(raw).expanduser()


def check_call_log() -> Path:
    """Create the log parent directory and confirm the file can be appended to.

    Called once at server start. A failed open is not ignored.
    """
    path = call_log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8"):
            pass
    except OSError as error:
        raise CallLogUnavailable("call log cannot be opened for append") from error
    return path


def outcome_for_exception(exc: BaseException) -> str:
    """Map a raised error to a call-log outcome name."""
    if isinstance(exc, InvalidInputError):
        return "invalid_input"
    if isinstance(exc, CostCapExceeded):
        return "cost_cap_exceeded"
    if isinstance(exc, UnsafeOutputError):
        return "unsafe_output"
    return "error"


def log_call(
    tool: str,
    parameters: dict[str, str | int] | None,
    outcome: str,
    estimated_bytes: int | None = None,
    row_count: int | None = None,
) -> None:
    """Append one JSON line for a finished call.

    ``parameters`` holds validated dates as ISO strings and a validated limit,
    or None when the input was rejected. Unknown tool or outcome names are
    rejected before the file is opened.
    """
    if tool not in TOOLS or outcome not in OUTCOMES:
        raise ValueError("tool and outcome must be known values")
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": tool,
        "parameters": parameters,
        "estimated_bytes": estimated_bytes,
        "row_count": row_count,
        "outcome": outcome,
    }
    try:
        with _WRITE_LOCK:
            with call_log_path().open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
    except OSError as error:
        raise CallLogUnavailable("call log cannot be opened for append") from error
