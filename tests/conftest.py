"""Fixtures shared by every test module."""

from pathlib import Path

import pytest

from ga4_bigquery_mcp.call_log import CALL_LOG_ENV_VAR


@pytest.fixture(autouse=True)
def call_log_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point the call log at a temporary file so tests do not write the real path."""
    monkeypatch.setenv(CALL_LOG_ENV_VAR, str(tmp_path / "calls.jsonl"))
