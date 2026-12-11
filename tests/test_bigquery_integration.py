"""Live checks against the sample dataset.

The module stays skipped unless RUN_BIGQUERY_TESTS is "1", so the default
pytest run does not call BigQuery.
"""

import os
from datetime import date

import pytest

from ga4_bigquery_mcp.analyses import revenue_by_day, top_products, traffic_by_source
from ga4_bigquery_mcp.bigquery_client import CostCapExceeded

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_BIGQUERY_TESTS") != "1",
    reason="set RUN_BIGQUERY_TESTS=1 to query BigQuery",
)

_DECEMBER_START = date(2020, 12, 1)
_DECEMBER_END = date(2020, 12, 31)
_SINGLE_DAY = date(2020, 12, 1)


@pytest.fixture(scope="module")
def december_traffic() -> tuple[list[dict[str, object]], int]:
    return traffic_by_source(_DECEMBER_START, _DECEMBER_END)


@pytest.fixture(scope="module")
def december_revenue() -> tuple[list[dict[str, object]], int]:
    return revenue_by_day(_DECEMBER_START, _DECEMBER_END)


@pytest.fixture(scope="module")
def december_products() -> tuple[list[dict[str, object]], int]:
    return top_products(_DECEMBER_START, _DECEMBER_END, 10)


@pytest.fixture(scope="module")
def day_traffic() -> tuple[list[dict[str, object]], int]:
    return traffic_by_source(_SINGLE_DAY, _SINGLE_DAY)


@pytest.fixture(scope="module")
def day_revenue() -> tuple[list[dict[str, object]], int]:
    return revenue_by_day(_SINGLE_DAY, _SINGLE_DAY)


def test_december_traffic_purchases_match_revenue(
    december_traffic: tuple[list[dict[str, object]], int],
    december_revenue: tuple[list[dict[str, object]], int],
) -> None:
    traffic_rows, _estimated_bytes = december_traffic
    revenue_rows, _estimated_bytes = december_revenue
    traffic_purchases = sum(row["purchases"] for row in traffic_rows)
    revenue_purchases = sum(row["purchases"] for row in revenue_rows)
    assert traffic_purchases == 2434
    assert traffic_purchases == revenue_purchases


def test_december_traffic_groups(
    december_traffic: tuple[list[dict[str, object]], int],
) -> None:
    rows, _estimated_bytes = december_traffic
    above = [row for row in rows if row["below_threshold"] is False]
    below = [row for row in rows if row["below_threshold"] is True]
    assert len(above) == 9
    organic = next(
        row for row in rows if row["source"] == "google" and row["medium"] == "organic"
    )
    assert organic["users"] == 39172
    assert organic["purchases"] == 632
    assert len(below) == 1
    assert below[0]["users"] is None
    assert below[0]["purchases"] == 0
    assert all(row["users"] is None or not 1 <= row["users"] <= 9 for row in rows)


def test_december_revenue(
    december_revenue: tuple[list[dict[str, object]], int],
) -> None:
    rows, _estimated_bytes = december_revenue
    assert len(rows) == 31
    opening = next(row for row in rows if row["event_date"] == "20201201")
    assert opening["purchases"] == 107
    assert sum(row["revenue"] for row in rows) == pytest.approx(160555, abs=0.5)


def test_single_day_purchases_match(
    day_traffic: tuple[list[dict[str, object]], int],
    day_revenue: tuple[list[dict[str, object]], int],
) -> None:
    traffic_rows, _estimated_bytes = day_traffic
    revenue_rows, _estimated_bytes = day_revenue
    assert sum(row["purchases"] for row in traffic_rows) == sum(
        row["purchases"] for row in revenue_rows
    )


def test_top_products(
    december_products: tuple[list[dict[str, object]], int],
) -> None:
    rows, _estimated_bytes = december_products
    assert len(rows) == 10
    first = rows[0]
    assert first["item_name"] == "Google Crewneck Sweatshirt Navy"
    assert first["quantity"] == 124
    assert first["revenue"] == pytest.approx(5665, abs=0.5)


def test_results_omit_user_pseudo_id(
    december_traffic: tuple[list[dict[str, object]], int],
    december_revenue: tuple[list[dict[str, object]], int],
    december_products: tuple[list[dict[str, object]], int],
) -> None:
    for rows, _estimated_bytes in (december_traffic, december_revenue, december_products):
        assert all("user_pseudo_id" not in row for row in rows)


def test_cost_cap_rejects_traffic_by_source(monkeypatch: pytest.MonkeyPatch) -> None:
    """BYTES_CAP is read when the query runs, so the patch applies to that call."""
    monkeypatch.setattr("ga4_bigquery_mcp.bigquery_client.BYTES_CAP", 1)
    with pytest.raises(CostCapExceeded):
        traffic_by_source(_DECEMBER_START, _DECEMBER_END)
