"""Command line interface: olist-dw."""

import argparse
import os
import sys
from collections.abc import Sequence
from functools import partial
from pathlib import Path

from dotenv import load_dotenv

from olist_dw.bigquery_check import BigQueryCheckError, check_bigquery
from olist_dw.download import DownloadError, copy_from_folder, download, fetch_from_kaggle, load_manifest

# Relative to the working directory: the commands are run from the root of the repository.
RAW_FOLDER = Path("data/raw/olist")
ENV_FILE = Path(".env")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="olist-dw", description="Commands of the Olist data warehouse.")
    commands = parser.add_subparsers(dest="command", required=True)

    download_parser = commands.add_parser("download", help=f"get the verified Olist CSV files into {RAW_FOLDER}")
    download_parser.add_argument(
        "--from-dir", type=Path, metavar="PATH", help="copy the files from a local folder instead of Kaggle"
    )
    commands.add_parser("check-bigquery", help="check the access to the BigQuery project; creates nothing")
    return parser


def run_download(from_dir: Path | None) -> None:
    manifest = load_manifest()
    fetch = partial(copy_from_folder, from_dir) if from_dir else fetch_from_kaggle
    changed = download(RAW_FOLDER, manifest, fetch)
    status = "verified and saved" if changed else "up to date"
    print(f"{RAW_FOLDER.as_posix()}: {len(manifest)} files {status}")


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
        else:
            run_check_bigquery()
    except (DownloadError, BigQueryCheckError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
