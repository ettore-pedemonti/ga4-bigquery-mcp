"""Fixed aggregate analyses over the sample events tables."""

from datetime import date, datetime

from google.cloud import bigquery

from ga4_bigquery_mcp.bigquery_client import run_query

# Inclusive bounds of the sample table suffixes.
_MIN_DATE = date(2020, 11, 1)
_MAX_DATE = date(2021, 1, 31)

# Policy parameter chosen for this project, not an external standard.
# Groups with fewer distinct users are merged into a single row.
MIN_USERS_PER_GROUP = 10

_TRAFFIC_BY_SOURCE_SQL = """
WITH user_groups AS (
  SELECT
    traffic_source.source AS source,
    traffic_source.medium AS medium,
    user_pseudo_id,
    COUNTIF(event_name = 'purchase') AS purchases
  FROM `bigquery-public-data.ga4_obfuscated_sample_ecommerce.events_*`
  WHERE _TABLE_SUFFIX BETWEEN @start_suffix AND @end_suffix
  GROUP BY traffic_source.source, traffic_source.medium, user_pseudo_id
),
sized AS (
  SELECT
    source, medium, user_pseudo_id, purchases,
    COUNT(user_pseudo_id) OVER (PARTITION BY source, medium) AS group_users
  FROM user_groups
),
labeled AS (
  SELECT
    IF(group_users >= @min_users, source, NULL) AS source,
    IF(group_users >= @min_users, medium, NULL) AS medium,
    group_users < @min_users AS below_threshold,
    user_pseudo_id,
    purchases
  FROM sized
)
SELECT
  source,
  medium,
  below_threshold,
  IF(COUNT(DISTINCT user_pseudo_id) >= @min_users,
     COUNT(DISTINCT user_pseudo_id), NULL) AS users,
  SUM(purchases) AS purchases
FROM labeled
GROUP BY source, medium, below_threshold
ORDER BY below_threshold, purchases DESC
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


class InvalidInputError(ValueError):
    """A date or limit failed a fixed check and is not sent to BigQuery."""


def _validate_date_range(start_date: date, end_date: date) -> tuple[str, str]:
    """Return YYYYMMDD suffixes after checking the allowed sample range."""
    for value in (start_date, end_date):
        # datetime is a date subclass, but the callers pass calendar dates.
        if isinstance(value, datetime) or not isinstance(value, date):
            raise InvalidInputError("start_date and end_date must be datetime.date")
        if value < _MIN_DATE or value > _MAX_DATE:
            raise InvalidInputError("dates must be between 2020-11-01 and 2021-01-31")
    if start_date > end_date:
        raise InvalidInputError("start_date must not be after end_date")
    return start_date.strftime("%Y%m%d"), end_date.strftime("%Y%m%d")


def _validate_limit(limit: int) -> None:
    # bool is an int subclass and is not a valid row limit.
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise InvalidInputError("limit must be an integer between 1 and 50")


def _suffix_parameters(
    start_suffix: str, end_suffix: str
) -> list[bigquery.ScalarQueryParameter]:
    return [
        bigquery.ScalarQueryParameter("start_suffix", "STRING", start_suffix),
        bigquery.ScalarQueryParameter("end_suffix", "STRING", end_suffix),
    ]


class UnsafeOutputError(Exception):
    """A traffic_by_source row would expose a small group or a user identifier."""


def _check_traffic_rows(rows: list[dict[str, object]], min_users: int) -> None:
    """Block small groups and user identifiers from leaving the function.

    Groups under the minimum are allowed only as one merged row. That row
    may omit the user count when the merged group is still under the minimum.
    """
    merged_rows = 0
    for row in rows:
        below_threshold = row.get("below_threshold")
        if below_threshold is not True and below_threshold is not False:
            raise UnsafeOutputError("below_threshold is not exactly true or false")
        if "user_pseudo_id" in row:
            raise UnsafeOutputError("row contains user_pseudo_id")
        users = row.get("users")
        if below_threshold is False and (users is None or users < min_users):
            raise UnsafeOutputError(
                "group at or above the minimum has users missing or below the minimum"
            )
        if below_threshold is True:
            merged_rows += 1
            if users is not None and users < min_users:
                raise UnsafeOutputError(
                    "merged group has a user count below the minimum"
                )
            if row.get("source") is not None or row.get("medium") is not None:
                raise UnsafeOutputError("merged group has source or medium set")
    if merged_rows > 1:
        raise UnsafeOutputError("more than one merged group")


def traffic_by_source(
    start_date: date, end_date: date
) -> tuple[list[dict[str, object]], int]:
    """Distinct users and purchase events by traffic source and medium.

    Users in a row are distinct users with at least one event carrying that
    source and medium. The same user can appear in more than one row, so
    users are not summed across rows. Purchases are events and sum exactly.
    Groups below MIN_USERS_PER_GROUP are merged into one row with
    below_threshold true, null source and medium, and null users when the
    merged count is also below the minimum.
    """
    start_suffix, end_suffix = _validate_date_range(start_date, end_date)
    parameters = _suffix_parameters(start_suffix, end_suffix)
    parameters.append(
        bigquery.ScalarQueryParameter("min_users", "INT64", MIN_USERS_PER_GROUP)
    )
    rows, estimated_bytes = run_query(_TRAFFIC_BY_SOURCE_SQL, parameters)
    _check_traffic_rows(rows, MIN_USERS_PER_GROUP)
    return rows, estimated_bytes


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
