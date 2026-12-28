"""Command line interface: olist-dw."""

import argparse
import os
import sys
from collections.abc import Sequence
from datetime import date
from functools import partial
from pathlib import Path

from dotenv import load_dotenv

from olist_dw.bigquery_check import BigQueryCheckError, check_bigquery
from olist_dw.day2 import DAY2_FILE_NAME, Day2Error, write_day2
from olist_dw.download import DownloadError, copy_from_folder, download, fetch_from_kaggle, load_manifest
from olist_dw.ingest import IngestError, ingest_raw, ingest_sellers_day2

# Relative to the working directory: the commands are run from the root of the repository.
RAW_FOLDER = Path("data/raw/olist")
DAY2_FILE = Path("data/raw/synthetic") / DAY2_FILE_NAME
BRONZE_FOLDER = Path("data/bronze")
ENV_FILE = Path(".env")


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


def run_check_bigquery() -> None:
    access = check_bigquery(os.environ.get("BQ_PROJECT"), os.environ.get("BQ_LOCATION") or "EU")
    print(f"BigQuery access works: project {access.project}, location {access.location}")
    print(f"Datasets in the project: {access.dataset_count}")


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
        else:
            run_check_bigquery()
    except (DownloadError, Day2Error, IngestError, BigQueryCheckError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
