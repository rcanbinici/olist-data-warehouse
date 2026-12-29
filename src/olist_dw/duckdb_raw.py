"""Load the bronze partitions into the raw tables of the local DuckDB database."""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from olist_dw.bronze import Partition, PartitionKey
from olist_dw.schemas import INGESTED_AT, TABLES, Table

SCHEMA = "raw"


class DuckDBRawError(Exception):
    """A failed load or read, with a message the user can act on."""


@contextmanager
def open_database(database: Path, *, read_only: bool) -> Iterator[duckdb.DuckDBPyConnection]:
    if read_only and not database.exists():
        raise DuckDBRawError(f"{database.as_posix()}: missing. Create it with: olist-dw load-duckdb")
    database.parent.mkdir(parents=True, exist_ok=True)
    try:
        connection = duckdb.connect(database, read_only=read_only)
    except duckdb.IOException as error:
        raise DuckDBRawError(
            f"{database.as_posix()}: could not be opened. If another program uses it, such as a database tool or an "
            f"IDE, close the connection there and try again.\n{error}"
        ) from error
    with connection:
        yield connection


def load_duckdb(partitions: Mapping[str, Sequence[Partition]], database: Path, ingested_at: datetime) -> None:
    """Rebuild all raw tables in one transaction, so that a failure leaves the previous state."""
    with open_database(database, read_only=False) as connection:
        connection.begin()
        try:
            connection.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
            for table in TABLES:
                rebuild_table(connection, table, partitions[table.name], ingested_at)
            connection.commit()
        except duckdb.Error as error:
            connection.rollback()
            raise DuckDBRawError(f"DuckDB could not load the tables. Nothing was changed.\n{error}") from error
        except BaseException:
            connection.rollback()
            raise


def rebuild_table(
    connection: duckdb.DuckDBPyConnection, table: Table, partitions: Sequence[Partition], ingested_at: datetime
) -> None:
    # hive_partitioning would add a load_date column from the folder names, which repeats _load_date.
    connection.execute(
        f"CREATE OR REPLACE TABLE {SCHEMA}.{table.name} AS "
        f"SELECT *, $ingested_at::TIMESTAMP AS {INGESTED_AT} FROM read_parquet($files, hive_partitioning = false)",
        {
            "files": [partition.file.as_posix() for partition in partitions],
            # TIMESTAMP has no time zone. dbt reads such a value as UTC, so it must not be local time.
            "ingested_at": ingested_at.astimezone(UTC).replace(tzinfo=None),
        },
    )
    expected_types = {
        **dict.fromkeys(table.columns, "VARCHAR"),
        "_load_date": "DATE",
        "_source_file": "VARCHAR",
        INGESTED_AT: "TIMESTAMP",
    }
    types = read_types(connection, table)
    if list(types.items()) != list(expected_types.items()):
        raise DuckDBRawError(
            f"{table.name}: the Parquet files do not have the expected columns and types. Nothing was changed.\n"
            f"  expected: {expected_types}\n  found: {types}"
        )
    expected_counts = {partition.key: partition.rows for partition in partitions}
    counts = count_rows(connection, table)
    if counts != expected_counts:
        raise DuckDBRawError(
            f"{table.name}: the Parquet files do not have the rows that their markers describe. Nothing was changed.\n"
            f"  expected: {format_counts(expected_counts)}\n  found: {format_counts(counts)}"
        )


def read_types(connection: duckdb.DuckDBPyConnection, table: Table) -> dict[str, str]:
    """Return the columns of a raw table in their order, or nothing if there is no such table."""
    rows = connection.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = $schema AND table_name = $table ORDER BY ordinal_position",
        {"schema": SCHEMA, "table": table.name},
    ).fetchall()
    return dict(rows)


def count_rows(connection: duckdb.DuckDBPyConnection, table: Table) -> dict[PartitionKey, int]:
    rows = connection.execute(
        f"SELECT _load_date, _source_file, count(*) FROM {SCHEMA}.{table.name} GROUP BY ALL ORDER BY ALL"
    ).fetchall()
    return {(load_date, source_file): count for load_date, source_file, count in rows}


def read_counts(database: Path) -> dict[str, dict[PartitionKey, int]]:
    """Return the rows per partition of every raw table; a missing table has none."""
    with open_database(database, read_only=True) as connection:
        try:
            return {
                table.name: count_rows(connection, table) if read_types(connection, table) else {} for table in TABLES
            }
        except duckdb.Error as error:
            raise DuckDBRawError(f"{database.as_posix()}: the raw tables could not be read.\n{error}") from error


def format_counts(counts: Mapping[PartitionKey, int]) -> str:
    return ", ".join(f"{rows} rows ({load_date}, {source})" for (load_date, source), rows in counts.items()) or "none"
