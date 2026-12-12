"""Call log path, outcomes, and append-only writes, without querying BigQuery."""

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from ga4_bigquery_mcp.analyses import InvalidInputError, UnsafeOutputError
from ga4_bigquery_mcp.bigquery_client import CostCapExceeded
from ga4_bigquery_mcp.call_log import (
    CALL_LOG_ENV_VAR,
    CallLogUnavailable,
    call_log_path,
    check_call_log,
    log_call,
    outcome_for_exception,
)


def test_log_call_writes_one_line() -> None:
    """One call appends one object with the six log fields and the given values."""
    log_call(
        "traffic_by_source",
        {"start_date": "2020-12-01", "end_date": "2020-12-31"},
        "ok",
        estimated_bytes=100,
        row_count=9,
    )
    lines = call_log_path().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert list(record) == [
        "timestamp",
        "tool",
        "parameters",
        "estimated_bytes",
        "row_count",
        "outcome",
    ]
    assert record["tool"] == "traffic_by_source"
    assert record["parameters"] == {
        "start_date": "2020-12-01",
        "end_date": "2020-12-31",
    }
    assert record["estimated_bytes"] == 100
    assert record["row_count"] == 9
    assert record["outcome"] == "ok"
    timestamp = datetime.fromisoformat(record["timestamp"])
    assert timestamp.utcoffset() == timedelta(0)
    assert timestamp.microsecond == 0


def test_log_call_appends_two_lines() -> None:
    """A second call is added after the first line."""
    log_call("list_analyses", None, "ok")
    log_call(
        "revenue_by_day",
        {"start_date": "2020-12-01", "end_date": "2020-12-31"},
        "error",
    )
    lines = call_log_path().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["outcome"] == "ok"
    assert json.loads(lines[1])["tool"] == "revenue_by_day"
    assert json.loads(lines[1])["outcome"] == "error"


@pytest.mark.parametrize(
    ("tool", "outcome"),
    [("not_a_tool", "ok"), ("list_analyses", "not_an_outcome")],
)
def test_unknown_tool_or_outcome_writes_nothing(tool: str, outcome: str) -> None:
    """An unknown tool or outcome is rejected before the log file is created."""
    with pytest.raises(ValueError):
        log_call(tool, None, outcome)
    assert not call_log_path().exists()


@pytest.mark.parametrize(
    ("exc", "outcome"),
    [
        (
            InvalidInputError("dates must be between 2020-11-01 and 2021-01-31"),
            "invalid_input",
        ),
        (CostCapExceeded("estimated bytes are above the cap", 1), "cost_cap_exceeded"),
        (UnsafeOutputError("row contains user_pseudo_id"), "unsafe_output"),
        (ValueError("start_date and end_date must be datetime.date"), "error"),
        (RuntimeError("failed"), "error"),
    ],
)
def test_outcome_for_exception(exc: BaseException, outcome: str) -> None:
    assert outcome_for_exception(exc) == outcome


def test_default_path_is_created_under_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With the variable unset, the log is the default path under HOME."""
    monkeypatch.delenv(CALL_LOG_ENV_VAR)
    monkeypatch.setenv("HOME", str(tmp_path))
    expected = tmp_path / ".local" / "state" / "ga4-bigquery-mcp" / "calls.jsonl"
    assert call_log_path() == expected
    assert check_call_log() == expected
    assert expected.is_file()


def test_concurrent_log_calls_write_whole_lines() -> None:
    """Threads appending together each leave a complete JSON line."""

    def write_lines() -> None:
        for _ in range(50):
            log_call("list_analyses", None, "ok")

    threads = [threading.Thread(target=write_lines) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    lines = call_log_path().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 400
    for line in lines:
        record = json.loads(line)
        assert list(record) == [
            "timestamp",
            "tool",
            "parameters",
            "estimated_bytes",
            "row_count",
            "outcome",
        ]


def test_unwritable_path_raises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A directory used as the log file cannot be opened for append."""
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    monkeypatch.setenv(CALL_LOG_ENV_VAR, str(blocked))
    with pytest.raises(CallLogUnavailable):
        check_call_log()
    with pytest.raises(CallLogUnavailable):
        log_call("list_analyses", None, "ok")
