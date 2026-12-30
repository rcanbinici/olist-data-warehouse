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
from olist_dw.download import (
    DownloadError,
    ExpectedFile,
    copy_from_folder,
    download,
    fetch_from_kaggle,
    load_manifest,
)
from olist_dw.duckdb_raw import DuckDBRawError, load_duckdb, read_counts
from olist_dw.ingest import IngestError, ingest_raw, ingest_sellers_day2
from olist_dw.raw_check import compare, format_table
from olist_dw.reporting_export import ReportingExportError, export_reporting
from olist_dw.sample import SampleError, make_sample, write_sample

# Relative to the working directory: the commands are run from the root of the repository.
DEFAULT_DATA_FOLDER = Path("data")
# Inside the data folder.
RAW = Path("raw/olist")
DAY2 = Path("raw/synthetic") / DAY2_FILE_NAME
BRONZE = Path("bronze")
DATABASE = Path("warehouse.duckdb")
DEFAULT_DATABASE_FILE = DEFAULT_DATA_FOLDER / DATABASE
DASHBOARD_DATA_FOLDER = Path("dashboard/data")
SAMPLE_FOLDER = Path("tests/fixtures/olist_sample")
ENV_FILE = Path(".env")


class SettingsError(Exception):
    """Environment variables that do not fit together."""


def data_folder() -> Path:
    """Return the data folder: the same variable and the same default as in dbt/profiles.yml."""
    folder = Path(os.environ.get("OLIST_DATA_DIR") or DEFAULT_DATA_FOLDER)
    # That path is for copies of the real warehouse, and other source files would replace what is in it.
    if os.environ.get("OLIST_MANIFEST") and os.environ.get("OLIST_DUCKDB_PATH"):
        raise SettingsError(
            "OLIST_MANIFEST and OLIST_DUCKDB_PATH are both set, in the environment or in .env. With other source "
            "files, the database is always warehouse.duckdb in OLIST_DATA_DIR. Unset OLIST_DUCKDB_PATH. "
            "Nothing was changed."
        )
    # Compared as resolved paths, because data, ./data and the absolute path are the same folder.
    if os.environ.get("OLIST_MANIFEST") and folder.resolve() == DEFAULT_DATA_FOLDER.resolve():
        raise SettingsError(
            f"OLIST_MANIFEST selects other source files, but the data folder is {folder.as_posix()}, which holds the "
            "full dataset. Set OLIST_DATA_DIR to another folder. Nothing was changed."
        )
    return folder


def source_manifest() -> list[ExpectedFile]:
    path = os.environ.get("OLIST_MANIFEST")
    return load_manifest(Path(path)) if path else load_manifest()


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

    download_parser = commands.add_parser(
        "download", help=f"get the verified Olist CSV files into {(DEFAULT_DATA_FOLDER / RAW).as_posix()}"
    )
    download_parser.add_argument(
        "--from-dir", type=Path, metavar="PATH", help="copy the files from a local folder instead of Kaggle"
    )

    day2_parser = commands.add_parser("make-day2", help="generate the synthetic day-2 sellers file from the real one")
    day2_parser.add_argument("--seed", type=int, default=42, help="decides who moves and who is new (default: 42)")
    day2_parser.add_argument("--replace", action="store_true", help="write the file again if its content differs")

    ingest_parser = commands.add_parser(
        "ingest", help=f"load the CSV files into Parquet files in {(DEFAULT_DATA_FOLDER / BRONZE).as_posix()}"
    )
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

    sample_parser = commands.add_parser(
        "make-sample", help="write the small sample of the real rows that CI uses, from the full dataset"
    )
    sample_parser.add_argument("--seed", type=int, default=42, help="decides which orders are chosen (default: 42)")
    sample_parser.add_argument(
        "--output-dir",
        type=Path,
        default=SAMPLE_FOLDER,
        metavar="PATH",
        help=f"write to another folder (default: {SAMPLE_FOLDER.as_posix()})",
    )
    return parser


def run_download(from_dir: Path | None) -> None:
    raw = data_folder() / RAW
    manifest = source_manifest()
    fetch = partial(copy_from_folder, from_dir) if from_dir else fetch_from_kaggle
    changed = download(raw, manifest, fetch)
    status = "verified and saved" if changed else "up to date"
    print(f"{raw.as_posix()}: {len(manifest)} files {status}")


def run_make_day2(seed: int, *, replace: bool) -> None:
    data = data_folder()
    day2, written = write_day2(data / RAW, data / DAY2, source_manifest(), seed, replace=replace)
    status = "written" if written else "up to date"
    print(f"{(data / DAY2).as_posix()}: {day2.rows} rows, {day2.moved} moved, {day2.new} new, {status}")


def run_ingest(load_date: date, *, sellers_day2: bool, replace: bool) -> None:
    data = data_folder()
    if sellers_day2:
        results = ingest_sellers_day2(data / DAY2, data / BRONZE, load_date, replace=replace)
    else:
        results = ingest_raw(data / RAW, data / BRONZE, source_manifest(), load_date, replace=replace)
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
    """Return the DuckDB file: the same variables and the same default as in dbt/profiles.yml."""
    data = data_folder()  # Always first: it refuses settings that do not fit together.
    return Path(os.environ.get("OLIST_DUCKDB_PATH") or data / DATABASE)


def run_load_duckdb(*, until: date | None) -> None:
    partitions = read_partitions(data_folder() / BRONZE, until)
    load_duckdb(partitions, database_file(), utc_now())
    for table, loaded in partitions.items():
        print(f"{table}: {describe(loaded)}")


def run_load_bigquery(*, rebuild: bool, until: date | None) -> None:
    data = data_folder()
    partitions = read_partitions(data / BRONZE, until)
    with bigquery_client(*bigquery_settings()) as client:
        # Printed one by one: if a later job fails, the output shows what is already loaded.
        for load in load_bigquery(client, partitions, data, utc_now(), rebuild=rebuild, until=until):
            status = f"loaded, job {load.job_id}" if load.job_id else "up to date"
            print(f"{load.table}: {describe(load.partitions)}, {status}")
        size = dataset_bytes(client) / 1024**2
    print(
        f"{DATASET}: {size:.1f} MiB of logical data now. The sandbox quota is 10 GiB over its lifetime and also counts "
        "deleted and replaced data."
    )


def run_check_raw(*, skip_bigquery: bool, until: date | None) -> bool:
    """Print the comparison and return whether everything matches."""
    partitions = read_partitions(data_folder() / BRONZE, until)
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
    # OLIST_DUCKDB_PATH is allowed: it is for copies of the real warehouse.
    for name in ("OLIST_MANIFEST", "OLIST_DATA_DIR"):
        if os.environ.get(name):
            raise SettingsError(
                f"{name} is set, so the warehouse may not hold the full dataset. The committed files in "
                f"{DASHBOARD_DATA_FOLDER.as_posix()} are for the full dataset only. Nothing was changed."
            )
    for table in export_reporting(database_file(), DASHBOARD_DATA_FOLDER):
        print(f"{table.file.as_posix()}: {table.rows} rows")


def run_make_sample(seed: int, folder: Path) -> None:
    # Always the manifest of the full dataset: a sample of a sample would not follow the rules.
    files = make_sample(data_folder() / RAW, load_manifest(), seed)
    write_sample(files, folder, seed)
    for file in files:
        print(f"{(folder / file.name).as_posix()}: {file.rows} rows, {len(file.content)} bytes")
    print(f"Total: {sum(len(file.content) for file in files)} bytes")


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
        elif args.command == "make-sample":
            run_make_sample(args.seed, args.output_dir)
        elif not run_check_raw(skip_bigquery=args.skip_bigquery, until=args.until):
            return 1
    except (
        SettingsError,
        DownloadError,
        Day2Error,
        IngestError,
        BronzeError,
        DuckDBRawError,
        BigQueryCheckError,
        BigQueryRawError,
        ReportingExportError,
        SampleError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
