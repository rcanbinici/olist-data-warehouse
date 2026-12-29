from pathlib import Path

import duckdb
import pytest

from olist_dw import cli

CSV_FOLDER = Path("dashboard/data")

FINDINGS = """
    CREATE SCHEMA marts;
    CREATE TABLE marts.dq_findings (check_name VARCHAR, finding_count BIGINT);
    INSERT INTO marts.dq_findings VALUES ('zero_values', 6), ('missing_items', 8);
"""
# The rows are not in the order of the key, and one text needs quotes.
REPORTING = """
    CREATE SCHEMA reporting;
    CREATE TABLE reporting.rpt_sellers (
        seller_rank BIGINT, city VARCHAR, is_synthetic BOOLEAN, revenue DECIMAL(38, 2), on_time_rate DOUBLE
    );
    INSERT INTO reporting.rpt_sellers VALUES
        (10, 'são paulo, sp', false, 7, NULL), (2, 'santos', true, 1234567.5, 2 / 3), (1, 'ibitinga', false, 0.1, 1);
    CREATE TABLE reporting.rpt_months (purchase_month DATE, median_days DECIMAL(9, 1));
    INSERT INTO reporting.rpt_months VALUES (DATE '2017-02-01', 10), (DATE '2017-01-01', 9.5);
"""
# Not part of the export.
OTHER = "CREATE TABLE marts.fact_orders AS SELECT 'o1' AS order_id;"


def create_database(path: Path, sql: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(path) as connection:
        connection.execute(sql)


def read_files() -> dict[str, bytes]:
    return {file.name: file.read_bytes() for file in CSV_FOLDER.iterdir()}


def test_export_writes_sorted_and_formatted_files(capsys: pytest.CaptureFixture[str]) -> None:
    create_database(cli.DEFAULT_DATABASE_FILE, FINDINGS + REPORTING + OTHER)

    assert cli.main(["export-reporting"]) == 0

    # Bytes, not text: the line endings are LF on Windows as well.
    assert read_files() == {
        "dq_findings.csv": b"check_name,finding_count\nmissing_items,8\nzero_values,6\n",
        "rpt_months.csv": b"purchase_month,median_days\n2017-01-01,9.5\n2017-02-01,10.0\n",
        "rpt_sellers.csv": (
            "seller_rank,city,is_synthetic,revenue,on_time_rate\n"
            "1,ibitinga,false,0.10,1.000000\n"
            "2,santos,true,1234567.50,0.666667\n"
            '10,"são paulo, sp",false,7.00,\n'
        ).encode(),
    }
    assert "dashboard/data/rpt_sellers.csv: 3 rows" in capsys.readouterr().out


def test_second_export_gives_the_same_bytes() -> None:
    create_database(cli.DEFAULT_DATABASE_FILE, FINDINGS + REPORTING)
    assert cli.main(["export-reporting"]) == 0
    first = read_files()

    # The same rows in another order, as a new build can store them.
    with duckdb.connect(cli.DEFAULT_DATABASE_FILE) as connection:
        connection.execute("CREATE OR REPLACE TABLE reporting.rpt_sellers AS FROM reporting.rpt_sellers ORDER BY city")
    assert cli.main(["export-reporting"]) == 0

    assert read_files() == first


def test_export_uses_the_database_of_the_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = tmp_path / "other" / "copy.duckdb"
    create_database(database, FINDINGS + REPORTING)
    monkeypatch.setenv("OLIST_DUCKDB_PATH", str(database))

    assert cli.main(["export-reporting"]) == 0

    assert "rpt_months.csv" in read_files()
    assert not cli.DEFAULT_DATABASE_FILE.exists()


@pytest.mark.parametrize(
    ("sql", "missing"), [(FINDINGS, "the schema reporting"), (REPORTING, "the table marts.dq_findings")]
)
def test_export_needs_a_finished_dbt_build(sql: str, missing: str, capsys: pytest.CaptureFixture[str]) -> None:
    create_database(cli.DEFAULT_DATABASE_FILE, sql)

    assert cli.main(["export-reporting"]) == 1

    error = capsys.readouterr().err
    assert missing in error
    assert "dbt build" in error
    assert not CSV_FOLDER.exists()
