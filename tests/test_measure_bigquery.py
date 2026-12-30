from pathlib import Path
from unittest.mock import Mock

import measure_bigquery
import pytest
from google.api_core.exceptions import Forbidden
from google.cloud import bigquery

PROJECT = "my-sandbox-4711"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Replace the BigQuery client, so that no test can reach the network."""
    monkeypatch.setenv("BQ_PROJECT", PROJECT)
    client = Mock(spec=bigquery.Client, project=PROJECT)
    client.query.side_effect = [
        Mock(total_bytes_processed=1_234_567, total_bytes_billed=10_485_760),
        Mock(total_bytes_processed=89, total_bytes_billed=20_971_520),
    ]
    monkeypatch.setattr(bigquery, "Client", Mock(return_value=client))
    return client


def compile_queries(table: str) -> None:
    measure_bigquery.COMPILED.mkdir(parents=True)
    for name in ("second", "first"):
        Path(measure_bigquery.COMPILED, f"{name}.sql").write_text(f"select '{name}' from {table}", encoding="utf-8")


def test_prints_processed_and_billed_bytes_per_query(client: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    compile_queries(f"`{PROJECT}`.`olist_marts`.`fact_orders`")

    assert measure_bigquery.main() == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[1].split() == ["first", "1,234,567", "10,485,760"]
    assert lines[2].split() == ["second", "89", "20,971,520"]


def test_queries_run_without_the_cache_and_with_a_limit(client: Mock) -> None:
    compile_queries(f"`{PROJECT}`.`olist_marts`.`fact_orders`")

    measure_bigquery.main()

    for call in client.query.call_args_list:
        assert call.kwargs["job_config"].use_query_cache is False
        assert call.kwargs["job_config"].maximum_bytes_billed == 1024**3


@pytest.mark.parametrize("table", [None, '"warehouse"."marts"."fact_orders"'])
def test_queries_that_are_not_compiled_for_bigquery_are_refused(
    table: str | None, client: Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    if table:
        compile_queries(table)

    assert measure_bigquery.main() == 1

    client.query.assert_not_called()
    assert "dbt compile --target bigquery" in capsys.readouterr().err


def test_the_project_id_is_masked_in_errors(client: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    compile_queries(f"`{PROJECT}`.`olist_marts`.`fact_orders`")
    client.query.side_effect = Forbidden(f"Access Denied: Table {PROJECT.upper()}:olist_marts.fact_orders")

    assert measure_bigquery.main() == 1

    output = "".join(capsys.readouterr())
    assert "Access Denied: Table <BQ_PROJECT>:olist_marts" in output
    assert "sandbox" not in output.lower()


def test_a_missing_project_is_explained(capsys: pytest.CaptureFixture[str]) -> None:
    assert measure_bigquery.main() == 1
    assert "BQ_PROJECT is not set" in capsys.readouterr().err
