"""Fixed aggregate analyses over the sample events tables."""

from datetime import date, datetime

from google.cloud import bigquery

from ga4_bigquery_mcp.bigquery_client import run_query

# Inclusive bounds of the sample table suffixes.
_MIN_DATE = date(2020, 11, 1)
_MAX_DATE = date(2021, 1, 31)

_TRAFFIC_BY_SOURCE_SQL = """
SELECT
  traffic_source.source,
  traffic_source.medium,
  COUNT(DISTINCT user_pseudo_id) AS users,
  COUNTIF(event_name = 'purchase') AS purchases
FROM `bigquery-public-data.ga4_obfuscated_sample_ecommerce.events_*`
WHERE _TABLE_SUFFIX BETWEEN @start_suffix AND @end_suffix
GROUP BY source, medium
ORDER BY purchases DESC
"""

_REVENUE_BY_DAY_SQL = """
SELECT
  event_date,
  COUNT(*) AS purchases,
  SUM(ecommerce.purchase_revenue_in_usd) AS revenue
FROM `bigquery-public-data.ga4_obfuscated_sample_ecommerce.events_*`
WHERE event_name = 'purchase'
  AND _TABLE_SUFFIX BETWEEN @start_suffix AND @end_suffix
GROUP BY event_date
ORDER BY event_date
"""

_TOP_PRODUCTS_SQL = """
SELECT
  item.item_name,
  SUM(item.quantity) AS quantity,
  SUM(item.item_revenue_in_usd) AS revenue
FROM `bigquery-public-data.ga4_obfuscated_sample_ecommerce.events_*`
CROSS JOIN UNNEST(items) AS item
WHERE event_name = 'purchase'
  AND _TABLE_SUFFIX BETWEEN @start_suffix AND @end_suffix
GROUP BY item_name
ORDER BY revenue DESC
LIMIT @limit
"""


def _validate_date_range(start_date: date, end_date: date) -> tuple[str, str]:
    """Return YYYYMMDD suffixes after checking the allowed sample range."""
    for value in (start_date, end_date):
        # datetime is a date subclass, but the callers pass calendar dates.
        if isinstance(value, datetime) or not isinstance(value, date):
            raise ValueError("start_date and end_date must be datetime.date")
        if value < _MIN_DATE or value > _MAX_DATE:
            raise ValueError("dates must be between 2020-11-01 and 2021-01-31")
    if start_date > end_date:
        raise ValueError("start_date must not be after end_date")
    return start_date.strftime("%Y%m%d"), end_date.strftime("%Y%m%d")


def _validate_limit(limit: int) -> None:
    # bool is an int subclass and is not a valid row limit.
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("limit must be an integer between 1 and 50")


def _suffix_parameters(
    start_suffix: str, end_suffix: str
) -> list[bigquery.ScalarQueryParameter]:
    return [
        bigquery.ScalarQueryParameter("start_suffix", "STRING", start_suffix),
        bigquery.ScalarQueryParameter("end_suffix", "STRING", end_suffix),
    ]


def traffic_by_source(
    start_date: date, end_date: date
) -> tuple[list[dict[str, object]], int]:
    """Users and purchases grouped by traffic source and medium."""
    start_suffix, end_suffix = _validate_date_range(start_date, end_date)
    return run_query(
        _TRAFFIC_BY_SOURCE_SQL, _suffix_parameters(start_suffix, end_suffix)
    )


def revenue_by_day(
    start_date: date, end_date: date
) -> tuple[list[dict[str, object]], int]:
    """Purchase count and revenue for each event date."""
    start_suffix, end_suffix = _validate_date_range(start_date, end_date)
    return run_query(
        _REVENUE_BY_DAY_SQL, _suffix_parameters(start_suffix, end_suffix)
    )


def top_products(
    start_date: date, end_date: date, limit: int
) -> tuple[list[dict[str, object]], int]:
    """Purchase line items grouped by name, highest revenue first."""
    start_suffix, end_suffix = _validate_date_range(start_date, end_date)
    _validate_limit(limit)
    parameters = _suffix_parameters(start_suffix, end_suffix)
    parameters.append(bigquery.ScalarQueryParameter("limit", "INT64", limit))
    return run_query(_TOP_PRODUCTS_SQL, parameters)
