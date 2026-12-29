"""Write the reporting tables of the local DuckDB database to the CSV files that the dashboard reads."""

from dataclasses import dataclass
from pathlib import Path

import duckdb

from olist_dw.duckdb_raw import open_database

REPORTING_SCHEMA = "reporting"
FINDINGS = ("marts", "dq_findings")
FLOATING_POINT = ("DOUBLE", "FLOAT")


class ReportingExportError(Exception):
    """A failed export, with a message the user can act on."""


@dataclass(frozen=True)
class ExportedTable:
    file: Path
    rows: int


def export_reporting(database: Path, folder: Path) -> list[ExportedTable]:
    """Write one CSV file per table. The same data always gives the same bytes, so that Git shows only real changes."""
    with open_database(database, read_only=True) as connection:
        tables = find_tables(connection)
        folder.mkdir(parents=True, exist_ok=True)
        try:
            return [write_table(connection, schema, table, folder) for schema, table in tables]
        except duckdb.Error as error:
            raise ReportingExportError(f"{folder.as_posix()}: the CSV files could not be written.\n{error}") from error


def find_tables(connection: duckdb.DuckDBPyConnection) -> list[tuple[str, str]]:
    found = connection.execute(
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_schema = $schema OR (table_schema, table_name) = ($findings_schema, $findings_table) "
        "ORDER BY table_name",
        {"schema": REPORTING_SCHEMA, "findings_schema": FINDINGS[0], "findings_table": FINDINGS[1]},
    ).fetchall()
    missing = []
    if all(schema != REPORTING_SCHEMA for schema, _ in found):
        missing.append(f"the schema {REPORTING_SCHEMA}")
    if FINDINGS not in found:
        missing.append(f"the table {'.'.join(FINDINGS)}")
    if missing:
        raise ReportingExportError(f"The database does not have {' or '.join(missing)}. Create it with: dbt build")
    return found


def write_table(connection: duckdb.DuckDBPyConnection, schema: str, table: str, folder: Path) -> ExportedTable:
    columns = connection.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = $schema AND table_name = $table ORDER BY ordinal_position",
        {"schema": schema, "table": table},
    ).fetchall()
    # A fixed number of decimals: the last digits of a floating-point number can differ between two builds.
    selected = ", ".join(
        f'CAST("{name}" AS DECIMAL(18, 6)) AS "{name}"' if data_type in FLOATING_POINT else f'"{name}"'
        for name, data_type in columns
    )
    file = folder / f"{table}.csv"
    target = file.as_posix().replace("'", "''")
    # Every table has its key in the first column, so sorting by all columns sorts by the key.
    rows = connection.execute(
        f"COPY (SELECT {selected} FROM {schema}.{table} ORDER BY ALL) TO '{target}' (FORMAT csv, HEADER)"
    ).fetchall()
    return ExportedTable(file, rows[0][0])
