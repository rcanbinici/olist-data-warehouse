import json
import shutil
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import duckdb
import polars as pl
import pytest
from load_times import FIRST_LOAD, SECOND_LOAD

from olist_dw import cli
from olist_dw.schemas import SELLERS, TABLES

DATABASE = Path("data/warehouse.duckdb")
SELLERS_DAY1 = Path("data/bronze/sellers/load_date=2018-10-18")


def query(sql: str) -> list[tuple]:
    with duckdb.connect(DATABASE, read_only=True) as connection:
        return connection.execute(sql).fetchall()


def edit_marker(partition: Path, **changes: object) -> None:
    file = partition / "_SUCCESS.json"
    file.write_text(json.dumps(json.loads(file.read_text(encoding="utf-8")) | changes), encoding="utf-8")


def test_loads_every_table_with_all_load_dates(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["load-duckdb"]) == 0

    output = capsys.readouterr().out.splitlines()
    assert len(output) == len(TABLES)
    assert "orders: 1 rows (2018-10-18)" in output
    assert "sellers: 1 rows (2018-10-18), 2 rows (2018-10-25)" in output
    assert query("SELECT seller_id, _load_date, _source_file FROM raw.sellers ORDER BY ALL") == [
        ("01", date(2018, 10, 18), SELLERS.source_file),
        ("01", date(2018, 10, 25), "sellers_day2_SYNTHETIC.csv"),
        ("02", date(2018, 10, 25), "sellers_day2_SYNTHETIC.csv"),
    ]


def test_columns_are_strings_without_a_second_date_from_the_folder(bronze: Path) -> None:
    cli.main(["load-duckdb"])

    columns = query(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'raw' AND table_name = 'sellers' ORDER BY ordinal_position"
    )

    assert columns == [
        *((column, "VARCHAR") for column in SELLERS.columns),
        ("_load_date", "DATE"),
        ("_source_file", "VARCHAR"),
        ("_ingested_at", "TIMESTAMP"),
    ]


def read_ingestion_times() -> set[datetime]:
    """The values are UTC without a time zone; give them one, to compare them with the clock."""
    return {
        instant.replace(tzinfo=UTC)
        for table in TABLES
        for (instant,) in query(f"SELECT _ingested_at FROM raw.{table.name}")
    }


def test_every_row_gets_the_instant_of_the_load(bronze: Path, clock: Mock) -> None:
    cli.main(["load-duckdb"])

    assert read_ingestion_times() == {FIRST_LOAD}
    clock.assert_called_once()


def test_ingestion_time_is_stored_in_utc(bronze: Path, clock: Mock) -> None:
    clock.side_effect = [FIRST_LOAD.astimezone(timezone(timedelta(hours=3)))]

    cli.main(["load-duckdb"])

    assert read_ingestion_times() == {FIRST_LOAD}


def test_the_clock_gives_utc() -> None:
    assert cli.utc_now().tzinfo is UTC


def test_second_load_changes_only_the_ingestion_time(
    bronze: Path, clock: Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    source_rows = "SELECT * EXCLUDE (_ingested_at) FROM raw.sellers ORDER BY ALL"
    cli.main(["load-duckdb"])
    first = capsys.readouterr().out, query(source_rows)
    assert read_ingestion_times() == {FIRST_LOAD}

    assert cli.main(["load-duckdb"]) == 0

    assert (capsys.readouterr().out, query(source_rows)) == first
    assert read_ingestion_times() == {SECOND_LOAD}


def test_until_leaves_out_later_load_dates(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["load-duckdb", "--until", "2018-10-24"]) == 0

    assert "sellers: 1 rows (2018-10-18)" in capsys.readouterr().out.splitlines()
    assert query("SELECT DISTINCT _load_date FROM raw.sellers") == [(date(2018, 10, 18),)]


def test_until_includes_its_own_date(bronze: Path) -> None:
    cli.main(["load-duckdb", "--until", "2018-10-18"])
    assert query("SELECT count(*) FROM raw.sellers") == [(1,)]

    cli.main(["load-duckdb", "--until", "2018-10-25"])
    assert query("SELECT count(*) FROM raw.sellers") == [(3,)]


def test_until_before_the_first_load_date_fails(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["load-duckdb", "--until", "2018-10-17"]) == 1

    assert "data/bronze/orders: has no load date up to 2018-10-17" in capsys.readouterr().err
    assert not DATABASE.exists()


def test_the_database_path_comes_from_the_environment(bronze: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLIST_DUCKDB_PATH", "data/other/copy.duckdb")

    assert cli.main(["load-duckdb"]) == 0

    assert Path("data/other/copy.duckdb").exists()
    assert not DATABASE.exists()


def test_leftover_folder_of_an_interrupted_load_is_ignored(bronze: Path) -> None:
    shutil.copytree(SELLERS_DAY1, bronze / "sellers/.load-2018-10-18/new")

    assert cli.main(["load-duckdb"]) == 0

    assert query("SELECT count(*) FROM raw.sellers") == [(3,)]


@pytest.mark.parametrize(
    ("missing", "expected"),
    [("_SUCCESS.json", "it has no _SUCCESS.json"), ("part-0.parquet", "it has no part-0.parquet")],
)
def test_incomplete_partition_fails(
    missing: str, expected: str, bronze: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (SELLERS_DAY1 / missing).unlink()

    assert cli.main(["load-duckdb"]) == 1

    message = capsys.readouterr().err
    assert SELLERS_DAY1.as_posix() in message
    assert expected in message
    assert not DATABASE.exists()


def test_table_without_partitions_fails(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shutil.rmtree(bronze / "orders")

    assert cli.main(["load-duckdb"]) == 1
    assert "data/bronze/orders: has no partitions" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"load_date": "2018-10-19"}, "describes sellers, load date 2018-10-19"),
        ({"load_date": "yesterday"}, "not a valid marker"),
        ({"columns": ["seller_id"]}, "does not list the expected columns"),
    ],
)
def test_marker_must_fit_its_partition(
    changes: dict[str, object], expected: str, bronze: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    edit_marker(SELLERS_DAY1, **changes)

    assert cli.main(["load-duckdb"]) == 1
    assert expected in capsys.readouterr().err


@pytest.mark.parametrize(
    ("damage", "expected"),
    [
        (lambda frame: frame.with_columns(pl.col("_load_date").cast(pl.String)), "expected columns and types"),
        (lambda frame: frame.drop("seller_city"), "expected columns and types"),
        (lambda frame: pl.concat([frame, frame]), "rows that their markers describe"),
    ],
)
def test_failure_leaves_the_previous_state_of_all_tables(
    damage: object, expected: str, bronze: Path, capsys: pytest.CaptureFixture[str], add_partition: object
) -> None:
    cli.main(["load-duckdb"])
    # Customers is rebuilt before sellers: its new row must be rolled back when sellers fails.
    add_partition(TABLES[0], "2018-10-25", ["09"])
    for partition in (bronze / "sellers").glob("load_date=*"):
        file = partition / "part-0.parquet"
        damage(pl.read_parquet(file, hive_partitioning=False)).write_parquet(file)

    assert cli.main(["load-duckdb"]) == 1

    message = capsys.readouterr().err
    assert expected in message
    assert "Nothing was changed" in message
    assert query("SELECT count(*) FROM raw.customers") == [(1,)]
    assert query("SELECT count(*) FROM raw.sellers") == [(3,)]


def test_unreadable_parquet_file_leaves_the_previous_state(bronze: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["load-duckdb"])
    (SELLERS_DAY1 / "part-0.parquet").write_bytes(b"not a Parquet file")

    assert cli.main(["load-duckdb"]) == 1

    assert "DuckDB could not load the tables" in capsys.readouterr().err
    assert query("SELECT count(*) FROM raw.sellers") == [(3,)]


def test_locked_database_is_explained(
    bronze: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def locked(*_args: object, **_options: object) -> None:
        raise duckdb.IOException("the file is being used by another process")

    monkeypatch.setattr(duckdb, "connect", locked)

    assert cli.main(["load-duckdb"]) == 1

    message = capsys.readouterr().err
    assert "data/warehouse.duckdb: could not be opened" in message
    assert "close the connection" in message
    assert "used by another process" in message
