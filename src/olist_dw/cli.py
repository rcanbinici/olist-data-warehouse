"""Command line interface: olist-dw."""

import argparse
import os
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path

from dotenv import load_dotenv

from olist_dw.bigquery_check import BigQueryCheckError, bigquery_client, check_bigquery
from olist_dw.bigquery_raw import (
    DATASET,
    BigQueryRawError,
    dataset_bytes,
    list_table_names,
    load_bigquery,
    read_remote_tables,
)
from olist_dw.bronze import BronzeError, describe, read_partitions
from olist_dw.day2 import DAY2_FILE_NAME, Day2Error, write_day2
from olist_dw.download import DownloadError, copy_from_folder, download, fetch_from_kaggle, load_manifest
from olist_dw.duckdb_raw import DuckDBRawError, load_duckdb, read_counts
from olist_dw.ingest import IngestError, ingest_raw, ingest_sellers_day2
from olist_dw.raw_check import compare, format_table
from olist_dw.reporting_export import ReportingExportError, export_reporting

# Relative to the working directory: the commands are run from the root of the repository.
RAW_FOLDER = Path("data/raw/olist")
DAY2_FILE = Path("data/raw/synthetic") / DAY2_FILE_NAME
DATA_FOLDER = Path("data")
BRONZE_FOLDER = DATA_FOLDER / "bronze"
DEFAULT_DATABASE_FILE = DATA_FOLDER / "warehouse.duckdb"
DASHBOARD_DATA_FOLDER = Path("dashboard/data")
ENV_FILE = Path(".env")


def add_until_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--until",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="leave out the load dates after this one (default: use all load dates)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="olist-dw", description="Commands of the Olist data warehouse.")
    commands = parser.add_subparsers(dest="command", required=True)

    download_parser = commands.add_parser("download", help=f"get the verified Olist CSV files into {RAW_FOLDER}")
    download_parser.add_argument(
        "--from-dir", type=Path, metavar="PATH", help="copy the files from a local folder instead of Kaggle"
    )

    day2_parser = commands.add_parser("make-day2", help="generate the synthetic day-2 sellers file from the real one")
    day2_parser.add_argument("--seed", type=int, default=42, help="decides who moves and who is new (default: 42)")
    day2_parser.add_argument("--replace", action="store_true", help="write the file again if its content differs")

    ingest_parser = commands.add_parser("ingest", help=f"load the CSV files into Parquet files in {BRONZE_FOLDER}")
    ingest_parser.add_argument("--load-date", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD")
    ingest_parser.add_argument(
        "--sellers-day2", action="store_true", help="load only the synthetic day-2 sellers file, as a later load date"
    )
    ingest_parser.add_argument(
        "--replace", action="store_true", help="load a partition again if an older version of the same file made it"
    )

    commands.add_parser("check-bigquery", help="check the access to the BigQuery project; creates nothing")
    duckdb_parser = commands.add_parser(
        "load-duckdb",
        help=f"rebuild the raw tables in {DEFAULT_DATABASE_FILE}, or in OLIST_DUCKDB_PATH, from the bronze layer",
    )
    add_until_option(duckdb_parser)

    bigquery_parser = commands.add_parser(
        "load-bigquery", help=f"load the bronze partitions that are missing in the BigQuery dataset {DATASET}"
    )
    bigquery_parser.add_argument(
        "--rebuild", action="store_true", help="replace all raw tables; this uses up more of the lifetime storage quota"
    )
    add_until_option(bigquery_parser)

    check_parser = commands.add_parser("check-raw", help="compare the row counts of bronze, DuckDB and BigQuery")
    check_parser.add_argument("--skip-bigquery", action="store_true", help="compare only bronze and DuckDB")
    add_until_option(check_parser)

    commands.add_parser(
        "export-reporting", help=f"write the reporting tables of DuckDB to CSV files in {DASHBOARD_DATA_FOLDER}"
    )
    return parser


def run_download(from_dir: Path | None) -> None:
    manifest = load_manifest()
    fetch = partial(copy_from_folder, from_dir) if from_dir else fetch_from_kaggle
    changed = download(RAW_FOLDER, manifest, fetch)
    status = "verified and saved" if changed else "up to date"
    print(f"{RAW_FOLDER.as_posix()}: {len(manifest)} files {status}")


def run_make_day2(seed: int, *, replace: bool) -> None:
    day2, written = write_day2(RAW_FOLDER, DAY2_FILE, load_manifest(), seed, replace=replace)
    status = "written" if written else "up to date"
    print(f"{DAY2_FILE.as_posix()}: {day2.rows} rows, {day2.moved} moved, {day2.new} new, {status}")


def run_ingest(load_date: date, *, sellers_day2: bool, replace: bool) -> None:
    if sellers_day2:
        results = ingest_sellers_day2(DAY2_FILE, BRONZE_FOLDER, load_date, replace=replace)
    else:
        results = ingest_raw(RAW_FOLDER, BRONZE_FOLDER, load_manifest(), load_date, replace=replace)
    for result in results:
        print(f"{result.table}: {result.rows} rows, {'written' if result.written else 'up to date'}")


def bigquery_settings() -> tuple[str | None, str]:
    return os.environ.get("BQ_PROJECT"), os.environ.get("BQ_LOCATION") or "EU"


def run_check_bigquery() -> None:
    access = check_bigquery(*bigquery_settings())
    print(f"BigQuery access works: project {access.project}, location {access.location}")
    print(f"Datasets in the project: {access.dataset_count}")


def utc_now() -> datetime:
    """Return the ingestion time of a load run. A function of its own, so that tests can set the clock."""
    return datetime.now(UTC)


def database_file() -> Path:
    """Return the DuckDB file: the same variable and the same default as in dbt/profiles.yml."""
    return Path(os.environ.get("OLIST_DUCKDB_PATH") or DEFAULT_DATABASE_FILE)


def run_load_duckdb(*, until: date | None) -> None:
    partitions = read_partitions(BRONZE_FOLDER, until)
    load_duckdb(partitions, database_file(), utc_now())
    for table, loaded in partitions.items():
        print(f"{table}: {describe(loaded)}")


def run_load_bigquery(*, rebuild: bool, until: date | None) -> None:
    partitions = read_partitions(BRONZE_FOLDER, until)
    with bigquery_client(*bigquery_settings()) as client:
        # Printed one by one: if a later job fails, the output shows what is already loaded.
        for load in load_bigquery(client, partitions, DATA_FOLDER, utc_now(), rebuild=rebuild, until=until):
            status = f"loaded, job {load.job_id}" if load.job_id else "up to date"
            print(f"{load.table}: {describe(load.partitions)}, {status}")
        size = dataset_bytes(client) / 1024**2
    print(
        f"{DATASET}: {size:.1f} MiB of logical data now. The sandbox quota is 10 GiB over its lifetime and also counts "
        "deleted and replaced data."
    )


def run_check_raw(*, skip_bigquery: bool, until: date | None) -> bool:
    """Print the comparison and return whether everything matches."""
    partitions = read_partitions(BRONZE_FOLDER, until)
    duckdb_counts = read_counts(database_file())
    remote = None
    if not skip_bigquery:
        with bigquery_client(*bigquery_settings()) as client:
            remote = read_remote_tables(client, list_table_names(client))
    result = compare(partitions, duckdb_counts, remote)
    print(format_table(result.lines))
    print("\n".join(["Mismatches:", *result.problems]) if result.problems else "OK")
    return not result.problems


def run_export_reporting() -> None:
    for table in export_reporting(database_file(), DASHBOARD_DATA_FOLDER):
        print(f"{table.file.as_posix()}: {table.rows} rows")


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    load_dotenv(ENV_FILE)  # Variables that are already set win over the file.
    try:
        if args.command == "download":
            run_download(args.from_dir)
        elif args.command == "make-day2":
            run_make_day2(args.seed, replace=args.replace)
        elif args.command == "ingest":
            run_ingest(args.load_date, sellers_day2=args.sellers_day2, replace=args.replace)
        elif args.command == "check-bigquery":
            run_check_bigquery()
        elif args.command == "load-duckdb":
            run_load_duckdb(until=args.until)
        elif args.command == "load-bigquery":
            run_load_bigquery(rebuild=args.rebuild, until=args.until)
        elif args.command == "export-reporting":
            run_export_reporting()
        elif not run_check_raw(skip_bigquery=args.skip_bigquery, until=args.until):
            return 1
    except (
        DownloadError,
        Day2Error,
        IngestError,
        BronzeError,
        DuckDBRawError,
        BigQueryCheckError,
        BigQueryRawError,
        ReportingExportError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
