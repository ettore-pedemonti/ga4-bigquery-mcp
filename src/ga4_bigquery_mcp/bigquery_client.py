"""Single entry point for parameterized queries, with a bytes cap."""

from functools import cache
from typing import Any

from google.cloud import bigquery

# 1 GiB. The dry-run estimate is compared to this before a query is run.
BYTES_CAP = 1024**3


class CostCapExceeded(Exception):
    """The dry-run estimate is missing or larger than BYTES_CAP.

    ``estimated_bytes`` is the dry-run value when it is above the cap, and
    None when the dry run returned no estimate.
    """

    def __init__(self, message: str, estimated_bytes: int | None) -> None:
        super().__init__(message)
        self.estimated_bytes = estimated_bytes


@cache
def get_client() -> bigquery.Client:
    """Return the process-wide client, creating it on the first call."""
    return bigquery.Client()


def run_query(
    sql: str,
    query_parameters: list[bigquery.ScalarQueryParameter],
) -> tuple[list[dict[str, Any]], int]:
    """Estimate bytes processed, refuse over-cap queries, then return rows.

    The dry run disables the query cache so a cached result is not reported
    as zero bytes. ``maximum_bytes_billed`` is set on the real job so the
    service also rejects a query that would bill more than the cap.

    Returns the result rows as plain dicts and the dry-run byte estimate.
    """
    client = get_client()

    dry_run_config = bigquery.QueryJobConfig()
    dry_run_config.dry_run = True
    dry_run_config.use_query_cache = False
    dry_run_config.query_parameters = query_parameters
    dry_run_job = client.query(sql, job_config=dry_run_config)
    estimated_bytes = dry_run_job.total_bytes_processed
    if estimated_bytes is None:
        raise CostCapExceeded(
            "dry run did not return total_bytes_processed", None
        )
    if estimated_bytes > BYTES_CAP:
        raise CostCapExceeded(
            f"estimated bytes {estimated_bytes} are above the cap of {BYTES_CAP}",
            estimated_bytes,
        )

    run_config = bigquery.QueryJobConfig()
    run_config.maximum_bytes_billed = BYTES_CAP
    run_config.query_parameters = query_parameters
    query_job = client.query(sql, job_config=run_config)
    rows = [dict(row) for row in query_job.result()]
    return rows, estimated_bytes
