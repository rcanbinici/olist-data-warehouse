from datetime import date
from pathlib import Path
from unittest.mock import Mock

import duckdb
import pytest

from olist_dw import cli
from olist_dw.bigquery_check import bigquery
from olist_dw.bigquery_raw import RemotePartition
from olist_dw.bronze import read_partitions

DATABASE = Path("data/warehouse.duckdb")
DAY1 = (date(2018, 10, 18), "olist_sellers_dataset.csv")
DAY2 = (date(2018, 10, 25), "sellers_day2_SYNTHETIC.csv")


@pytest.fixture
def remote(bronze: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, dict]:
    """Load DuckDB, and give check-raw a BigQuery state that matches bronze. Tests change it."""
    cli.main(["load-duckdb"])
    state = {
        table: {partition.key: RemotePartition(partition.rows, partition.source_sha256) for partition in partitions}
        for table, partitions in read_partitions(bronze).items()
    }
    monkeypatch.setenv("BQ_PROJECT", "my-project")
    monkeypatch.setattr(bigquery, "Client", Mock())
    monkeypatch.setattr(cli, "list_table_names", lambda _client: list(state))
    monkeypatch.setattr(cli, "read_remote_tables", lambda _client, _existing: state)
    return state


def change_duckdb(sql: str) -> None:
    with duckdb.connect(DATABASE) as connection:
        connection.execute(sql)


def test_equal_copies_are_ok(remote: dict[str, dict], capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()

    assert cli.main(["check-raw"]) == 0

    lines = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert lines[0] == ["table", "load_date", "bronze", "duckdb", "bigquery"]
    assert ["sellers", "2018-10-18", "1", "1", "1"] in lines
    assert ["sellers", "2018-10-25", "2", "2", "2"] in lines
    assert len(lines) == 11
    assert lines[-1] == ["OK"]


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({DAY1: RemotePartition(1, None)}, "2018-10-25 from sellers_day2_SYNTHETIC.csv: missing in BigQuery, 2 rows"),
        ({}, "sellers, load date 2018-10-18 from olist_sellers_dataset.csv: missing in BigQuery, 1 rows in bronze"),
        ({DAY1: RemotePartition(7, None)}, "7 rows in BigQuery, 1 rows in bronze"),
        ({(DAY1[0], "other.csv"): RemotePartition(1, None)}, "from other.csv: 1 rows in BigQuery, missing in bronze"),
        ({DAY1: RemotePartition(1, None)}, "no checksum is recorded in BigQuery"),
        ({DAY1: RemotePartition(1, "old")}, "the checksums differ"),
    ],
)
def test_bigquery_mismatches(
    state: dict, expected: str, remote: dict[str, dict], capsys: pytest.CaptureFixture[str]
) -> None:
    remote["sellers"] = state

    assert cli.main(["check-raw"]) == 1

    output = capsys.readouterr().out
    assert "Mismatches:" in output
    assert expected in output
    assert "OK" not in output


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("DROP TABLE raw.orders", "orders, load date 2018-10-18 from olist_orders_dataset.csv: missing in DuckDB"),
        ("DELETE FROM raw.sellers WHERE seller_id = '02'", "1 rows in DuckDB, 2 rows in bronze"),
        ("UPDATE raw.orders SET _load_date = DATE '2019-01-01'", "2019-01-01 from olist_orders_dataset.csv: 1 rows"),
    ],
)
@pytest.mark.parametrize("extra_args", [[], ["--skip-bigquery"]])
def test_duckdb_mismatches(
    extra_args: list[str], sql: str, expected: str, remote: dict[str, dict], capsys: pytest.CaptureFixture[str]
) -> None:
    change_duckdb(sql)

    assert cli.main(["check-raw", *extra_args]) == 1
    assert expected in capsys.readouterr().out


def test_skip_bigquery_needs_no_project(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["load-duckdb"])
    capsys.readouterr()

    assert cli.main(["check-raw", "--skip-bigquery"]) == 0

    output = capsys.readouterr().out
    assert "bigquery" not in output
    assert output.endswith("OK\n")


def test_until_compares_only_the_load_dates_up_to_it(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["load-duckdb", "--until", "2018-10-18"])

    assert cli.main(["check-raw", "--skip-bigquery", "--until", "2018-10-18"]) == 0
    assert "2018-10-25" not in capsys.readouterr().out

    assert cli.main(["check-raw", "--skip-bigquery"]) == 1
    assert "sellers, load date 2018-10-25" in capsys.readouterr().out


def test_until_reports_a_database_that_is_past_it(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["load-duckdb"])

    assert cli.main(["check-raw", "--skip-bigquery", "--until", "2018-10-18"]) == 1
    assert "sellers, load date 2018-10-25" in capsys.readouterr().out


def test_the_database_path_comes_from_the_environment(bronze: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cli.main(["load-duckdb"])
    monkeypatch.setenv("OLIST_DUCKDB_PATH", "data/other.duckdb")
    assert cli.main(["check-raw", "--skip-bigquery"]) == 1  # The other database does not exist yet.

    cli.main(["load-duckdb"])
    assert cli.main(["check-raw", "--skip-bigquery"]) == 0


def test_missing_database_points_to_the_load(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["check-raw", "--skip-bigquery"]) == 1

    assert "olist-dw load-duckdb" in capsys.readouterr().err
    assert not DATABASE.exists()


def test_unreadable_raw_table_is_explained(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["load-duckdb"])
    change_duckdb("ALTER TABLE raw.orders DROP COLUMN _load_date")

    assert cli.main(["check-raw", "--skip-bigquery"]) == 1
    assert "the raw tables could not be read" in capsys.readouterr().err
