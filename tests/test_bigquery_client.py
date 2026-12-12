"""Client reuse and cost-cap rejection, without querying BigQuery."""

from collections.abc import Iterator

import pytest
from google.cloud import bigquery

from ga4_bigquery_mcp.bigquery_client import (
    BYTES_CAP,
    CostCapExceeded,
    get_client,
    run_query,
)


class FakeQueryJob:
    def __init__(self, total_bytes_processed: int | None) -> None:
        self.total_bytes_processed = total_bytes_processed

    def result(self) -> list[object]:
        return []


class FakeClient:
    instances: list["FakeClient"] = []
    estimate: int | None = 1

    def __init__(self) -> None:
        FakeClient.instances.append(self)
        self.job_configs: list[bigquery.QueryJobConfig] = []

    def query(self, sql: str, job_config: bigquery.QueryJobConfig) -> FakeQueryJob:
        self.job_configs.append(job_config)
        if job_config.dry_run:
            return FakeQueryJob(FakeClient.estimate)
        return FakeQueryJob(0)


@pytest.fixture(autouse=True)
def clear_client_cache(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    get_client.cache_clear()
    FakeClient.instances.clear()
    FakeClient.estimate = 1
    monkeypatch.setattr("ga4_bigquery_mcp.bigquery_client.bigquery.Client", FakeClient)
    yield
    get_client.cache_clear()


def test_run_query_creates_the_client_once() -> None:
    """Two queries share the client created on the first call."""
    parameter = bigquery.ScalarQueryParameter("start_suffix", "STRING", "20201201")
    run_query("select 1", [parameter])
    run_query("select 1", [parameter])
    assert len(FakeClient.instances) == 1
    assert len(FakeClient.instances[0].job_configs) == 4


def test_estimate_above_cap_raises_and_skips_the_query() -> None:
    """An estimate over the cap is stored on the error and the query is not run."""
    FakeClient.estimate = BYTES_CAP + 1
    with pytest.raises(CostCapExceeded) as exc_info:
        run_query("select 1", [])
    assert exc_info.value.estimated_bytes == BYTES_CAP + 1
    job_configs = FakeClient.instances[0].job_configs
    assert len(job_configs) == 1
    assert job_configs[0].dry_run is True


def test_missing_estimate_raises_and_skips_the_query() -> None:
    """A dry run with no estimate is refused and the query is not run."""
    FakeClient.estimate = None
    with pytest.raises(CostCapExceeded) as exc_info:
        run_query("select 1", [])
    assert exc_info.value.estimated_bytes is None
    job_configs = FakeClient.instances[0].job_configs
    assert len(job_configs) == 1
    assert job_configs[0].dry_run is True
