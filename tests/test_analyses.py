"""Checks for aggregate rows and input validation, without querying BigQuery."""

from datetime import date, datetime

import pytest

from ga4_bigquery_mcp.analyses import (
    InvalidInputError,
    UnsafeOutputError,
    _check_traffic_rows,
    revenue_by_day,
    top_products,
    traffic_by_source,
)


def _traffic_row(
    *,
    below_threshold: bool,
    users: int | None,
    source: str | None = None,
    medium: str | None = None,
) -> dict[str, object]:
    return {
        "source": source,
        "medium": medium,
        "below_threshold": below_threshold,
        "users": users,
        "purchases": 0,
    }


def test_check_traffic_rows_accepts_groups_at_or_above_the_minimum() -> None:
    """Rows at the minimum stay separate and are not merged."""
    _check_traffic_rows(
        [
            _traffic_row(
                below_threshold=False, users=10, source="google", medium="organic"
            ),
            _traffic_row(
                below_threshold=False, users=15, source="direct", medium="(none)"
            ),
        ],
        10,
    )


def test_check_traffic_rows_accepts_merged_row_with_users_omitted() -> None:
    """A merged count still under the minimum is reported with users omitted."""
    _check_traffic_rows([_traffic_row(below_threshold=True, users=None)], 10)


def test_check_traffic_rows_accepts_merged_row_at_or_above_the_minimum() -> None:
    """Merged users may be shown once the combined group reaches the minimum."""
    _check_traffic_rows([_traffic_row(below_threshold=True, users=12)], 10)


def test_check_traffic_rows_accepts_empty_result() -> None:
    _check_traffic_rows([], 10)


def test_check_traffic_rows_accepts_boundary_of_ten_users() -> None:
    _check_traffic_rows(
        [_traffic_row(below_threshold=False, users=10, source="google", medium="organic")],
        10,
    )


@pytest.mark.parametrize(
    "rows",
    [
        [_traffic_row(below_threshold=False, users=9, source="google", medium="organic")],
        [
            _traffic_row(
                below_threshold=False, users=None, source="google", medium="organic"
            )
        ],
        [_traffic_row(below_threshold=True, users=3)],
        [_traffic_row(below_threshold=True, users=None, source="google")],
        [
            _traffic_row(below_threshold=True, users=None),
            _traffic_row(below_threshold=True, users=12),
        ],
        [
            {
                **_traffic_row(
                    below_threshold=False, users=10, source="google", medium="organic"
                ),
                "user_pseudo_id": "abc",
            }
        ],
        [{"users": 10, "source": "google", "medium": "organic"}],
        [
            {
                "below_threshold": None,
                "users": 10,
                "source": "google",
                "medium": "organic",
            }
        ],
        [
            {
                "below_threshold": 0,
                "users": 10,
                "source": "google",
                "medium": "organic",
            }
        ],
    ],
)
def test_check_traffic_rows_rejects(rows: list[dict[str, object]]) -> None:
    with pytest.raises(UnsafeOutputError):
        _check_traffic_rows(rows, 10)


def test_traffic_by_source_passes_suffix_and_min_users(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """December 2020 is sent as table suffixes plus the group-size parameter."""
    captured: dict[str, object] = {}

    def fake_run_query(
        sql: str, query_parameters: list[object]
    ) -> tuple[list[dict[str, object]], int]:
        captured["parameters"] = query_parameters
        return [], 0

    monkeypatch.setattr("ga4_bigquery_mcp.analyses.run_query", fake_run_query)
    rows, estimated_bytes = traffic_by_source(date(2020, 12, 1), date(2020, 12, 31))
    assert (rows, estimated_bytes) == ([], 0)
    parameters = captured["parameters"]
    assert [
        (parameter.name, parameter.type_, parameter.value) for parameter in parameters
    ] == [
        ("start_suffix", "STRING", "20201201"),
        ("end_suffix", "STRING", "20201231"),
        ("min_users", "INT64", 10),
    ]


def test_traffic_by_source_rejects_unsafe_query_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A group under the minimum must not be returned as its own row."""

    def fake_run_query(
        sql: str, query_parameters: list[object]
    ) -> tuple[list[dict[str, object]], int]:
        return [
            _traffic_row(
                below_threshold=False, users=3, source="google", medium="organic"
            )
        ], 0

    monkeypatch.setattr("ga4_bigquery_mcp.analyses.run_query", fake_run_query)
    with pytest.raises(UnsafeOutputError):
        traffic_by_source(date(2020, 12, 1), date(2020, 12, 31))


def _reject_query(sql: str, query_parameters: list[object]) -> tuple[list[dict[str, object]], int]:
    pytest.fail("run_query must not be called for invalid input")


@pytest.fixture
def block_run_query(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ga4_bigquery_mcp.analyses.run_query", _reject_query)


@pytest.mark.parametrize(
    ("start_date", "end_date"),
    [
        (date(2020, 10, 31), date(2020, 12, 1)),
        (date(2020, 12, 1), date(2021, 2, 1)),
        (date(2020, 12, 2), date(2020, 12, 1)),
        (datetime(2020, 12, 1), date(2020, 12, 31)),
        ("2020-12-01", date(2020, 12, 31)),
    ],
)
@pytest.mark.parametrize(
    "analysis",
    [traffic_by_source, revenue_by_day, top_products],
)
def test_analyses_reject_invalid_dates(
    block_run_query: None,
    analysis: object,
    start_date: object,
    end_date: object,
) -> None:
    with pytest.raises(ValueError):
        if analysis is top_products:
            top_products(start_date, end_date, 10)  # type: ignore[arg-type]
        else:
            analysis(start_date, end_date)  # type: ignore[operator]


@pytest.mark.parametrize("limit", [0, 51, True])
def test_top_products_rejects_invalid_limit(
    block_run_query: None, limit: object
) -> None:
    with pytest.raises(ValueError):
        top_products(date(2020, 12, 1), date(2020, 12, 31), limit)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("start_date", "end_date"),
    [
        (date(2020, 10, 31), date(2020, 12, 1)),
        (date(2020, 12, 1), date(2021, 2, 1)),
        (date(2020, 12, 2), date(2020, 12, 1)),
        (datetime(2020, 12, 1), date(2020, 12, 31)),
        ("2020-12-01", date(2020, 12, 31)),
    ],
)
@pytest.mark.parametrize(
    "analysis",
    [traffic_by_source, revenue_by_day, top_products],
)
def test_analyses_reject_invalid_dates_as_invalid_input(
    block_run_query: None,
    analysis: object,
    start_date: object,
    end_date: object,
) -> None:
    with pytest.raises(InvalidInputError):
        if analysis is top_products:
            top_products(start_date, end_date, 10)  # type: ignore[arg-type]
        else:
            analysis(start_date, end_date)  # type: ignore[operator]


@pytest.mark.parametrize("limit", [0, 51, True])
def test_top_products_rejects_invalid_limit_as_invalid_input(
    block_run_query: None, limit: object
) -> None:
    with pytest.raises(InvalidInputError):
        top_products(date(2020, 12, 1), date(2020, 12, 31), limit)  # type: ignore[arg-type]


def test_invalid_input_message_omits_the_marker(block_run_query: None) -> None:
    """Rejected input is not copied into the error message."""
    marker = "MARKER-7f3a9c"
    with pytest.raises(InvalidInputError) as start_error:
        traffic_by_source(marker, date(2020, 12, 31))  # type: ignore[arg-type]
    assert marker not in str(start_error.value)
    with pytest.raises(InvalidInputError) as revenue_error:
        revenue_by_day(marker, date(2020, 12, 31))  # type: ignore[arg-type]
    assert marker not in str(revenue_error.value)
    with pytest.raises(InvalidInputError) as products_start_error:
        top_products(marker, date(2020, 12, 31), 10)  # type: ignore[arg-type]
    assert marker not in str(products_start_error.value)
    with pytest.raises(InvalidInputError) as limit_error:
        top_products(date(2020, 12, 1), date(2020, 12, 31), marker)  # type: ignore[arg-type]
    assert marker not in str(limit_error.value)
