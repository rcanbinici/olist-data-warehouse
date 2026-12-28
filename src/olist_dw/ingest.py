"""Copy the raw CSV files into the bronze layer: Parquet files, partitioned by load date."""

import csv
import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from olist_dw.download import ExpectedFile, file_sha256, find_mismatch
from olist_dw.schemas import SELLERS, TABLES, Table

DATA_FILE = "part-0.parquet"
MARKER_FILE = "_SUCCESS.json"
METADATA_COLUMNS = ("_load_date", "_source_file")
TEMPORARY_PREFIX = ".load-"
SHOWN_ROWS = 5


class IngestError(Exception):
    """A load that failed for a reason the user can act on."""


@dataclass(frozen=True)
class Source:
    """A CSV file and the table it is loaded into."""

    table: Table
    path: Path
    sha256: str


@dataclass(frozen=True)
class LoadResult:
    table: str
    rows: int
    written: bool


def ingest_raw(
    raw: Path, bronze: Path, manifest: Sequence[ExpectedFile], load_date: date, *, replace: bool
) -> list[LoadResult]:
    """Load all tables from the verified Olist files."""
    expected_files = {expected.name: expected for expected in manifest}
    expected = [expected_files[table.source_file] for table in TABLES]
    problems = [problem for file in expected if (problem := find_mismatch(raw, file))]
    if problems:
        raise IngestError("\n".join([*problems, "Nothing was loaded. Get the files with: olist-dw download"]))
    sources = [Source(table, raw / file.name, file.sha256) for table, file in zip(TABLES, expected, strict=True)]
    return load(sources, bronze, load_date, replace=replace)


def ingest_sellers_day2(day2_file: Path, bronze: Path, load_date: date, *, replace: bool) -> list[LoadResult]:
    """Load the synthetic sellers file as a later load date of the sellers table."""
    if not day2_file.is_file():
        raise IngestError(f"{day2_file.as_posix()}: missing. Create it with: olist-dw make-day2")
    real_date = latest_real_sellers_date(bronze)
    if real_date is None:
        raise IngestError("There is no load of the real sellers yet. Run first: olist-dw ingest --load-date YYYY-MM-DD")
    if load_date <= real_date:
        raise IngestError(
            f"The day-2 sellers need a load date after {real_date}, the latest load of the real sellers "
            f"({SELLERS.source_file}); got {load_date}."
        )
    return load([Source(SELLERS, day2_file, file_sha256(day2_file))], bronze, load_date, replace=replace)


def latest_real_sellers_date(bronze: Path) -> date | None:
    markers = [read_marker(partition) for partition in (bronze / SELLERS.name).glob("load_date=*")]
    dates = [marker["load_date"] for marker in markers if marker and marker["source_file"] == SELLERS.source_file]
    return max(map(date.fromisoformat, dates), default=None)


def load(sources: Sequence[Source], bronze: Path, load_date: date, *, replace: bool) -> list[LoadResult]:
    """Load the sources into one partition each. Every check runs for all of them before anything is written."""
    problems = find_leftovers(bronze)
    problems = problems or [problem for source in sources if (problem := find_schema_problem(source))]
    problems = problems or [
        problem
        for source in sources
        if (problem := find_conflict(source, partition_folder(bronze, source, load_date), replace=replace))
    ]
    if problems:
        raise IngestError("\n".join([*problems, "Nothing was loaded."]))
    return [load_partition(source, partition_folder(bronze, source, load_date), load_date) for source in sources]


def partition_folder(bronze: Path, source: Source, load_date: date) -> Path:
    return bronze / source.table.name / f"load_date={load_date.isoformat()}"


def find_leftovers(bronze: Path) -> list[str]:
    """Describe the temporary folders of interrupted loads. They are never deleted here: one can hold the only copy."""
    problems = []
    for folder in sorted(bronze.glob(f"*/{TEMPORARY_PREFIX}*")):
        partition = folder.with_name(f"load_date={folder.name.removeprefix(TEMPORARY_PREFIX)}")
        old = folder / "old"
        remove = f'rm -r "{folder.as_posix()}"'
        if old.exists() and not partition.exists():
            advice = (
                "  It holds the only copy of the old partition. Restore that first, then remove the folder:\n"
                f'  mv "{old.as_posix()}" "{partition.as_posix()}" && {remove}'
            )
        else:
            advice = f"  Nothing in it is needed. Remove it with: {remove}"
        problems.append(f"{folder.as_posix()}: left over from an interrupted load.\n{advice}")
    return problems


def find_schema_problem(source: Source) -> str | None:
    """Describe wrong columns and rows whose number of fields differs from the header."""
    try:
        header, wrong_rows = read_structure(source.path)
    except (csv.Error, UnicodeDecodeError) as error:
        return f"{source.path.name}: not a valid CSV file ({error})"

    lines = describe_column_differences(header, source.table.columns)
    if wrong_rows:
        shown = ", ".join(map(str, wrong_rows[:SHOWN_ROWS])) + (", ..." if len(wrong_rows) > SHOWN_ROWS else "")
        lines.append(f"  rows without exactly {len(header)} fields: {len(wrong_rows)}, at line {shown}")
    return "\n".join([f"{source.path.name}: does not have the expected structure", *lines]) if lines else None


def read_structure(path: Path) -> tuple[list[str], list[int]]:
    """Return the header and the line on which each row with a different number of fields starts."""
    wrong_rows = []
    # csv instead of Polars, which renames duplicate columns and silently fills short rows with nulls.
    # utf-8-sig drops the byte order mark, if there is one.
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file, strict=True)
        header = next(reader, [])
        start = reader.line_num + 1
        for row in reader:
            if len(row) != len(header):
                wrong_rows.append(start)
            start = reader.line_num + 1  # A quoted field can span lines, so a row is not always one line.
    return header, wrong_rows


def describe_column_differences(actual: Sequence[str], expected: Sequence[str]) -> list[str]:
    missing = [name for name in expected if name not in actual]
    extra = [name for position, name in enumerate(actual) if name not in expected or name in actual[:position]]
    # The columns that both sides have, in the order of each side.
    shared = [name for name in dict.fromkeys(actual) if name in expected]
    reordered = [
        name for name, other in zip(shared, [name for name in expected if name in actual], strict=True) if name != other
    ]
    details = {"missing": missing, "extra": extra, "reordered": reordered}
    return [f"  {kind} columns: {', '.join(names)}" for kind, names in details.items() if names]


def read_marker(partition: Path) -> dict[str, Any] | None:
    try:
        return json.loads((partition / MARKER_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def is_up_to_date(source: Source, partition: Path) -> bool:
    marker = read_marker(partition)
    return (
        marker is not None
        and (partition / DATA_FILE).is_file()
        and marker["source_file"] == source.path.name
        and marker["source_sha256"] == source.sha256
        and marker["columns"] == [*source.table.columns, *METADATA_COLUMNS]
    )


def find_conflict(source: Source, partition: Path, *, replace: bool) -> str | None:
    """Say why the partition cannot be loaded, or return None if it can be written or is up to date."""
    if not partition.exists() or is_up_to_date(source, partition):
        return None
    name = partition.as_posix()
    marker = read_marker(partition)
    if marker is None:
        return (
            f"{name}: incomplete, it has no {MARKER_FILE}. --replace does not touch it, because nothing says which "
            f'file it was made from. Remove it with: rm -r "{name}"'
        )
    # Real and synthetic data must never overwrite each other, not even with --replace.
    if marker["source_file"] != source.path.name:
        return (
            f"{name}: made from {marker['source_file']}, so {source.path.name} cannot be loaded there, "
            "with or without --replace."
        )
    if replace:
        return None
    if not (partition / DATA_FILE).is_file():
        return f"{name}: incomplete, it has no {DATA_FILE}. Use --replace to load it again."
    return f"{name}: already loaded from a different version of {source.path.name}. Use --replace to load it again."


def load_partition(source: Source, partition: Path, load_date: date) -> LoadResult:
    if is_up_to_date(source, partition):
        marker = read_marker(partition) or {}
        return LoadResult(source.table.name, marker["rows"], written=False)

    try:
        rows = write_atomically(source, partition, load_date)
    except OSError as error:
        raise IngestError(f"{partition.as_posix()}: could not be written.\n{error}") from error
    return LoadResult(source.table.name, rows, written=True)


def write_atomically(source: Source, partition: Path, load_date: date) -> int:
    """Write the partition in a temporary folder and move it into place. Return the number of rows."""
    # Next to the partition, so that the moves are renames on the same disk.
    temporary = partition.with_name(f"{TEMPORARY_PREFIX}{load_date.isoformat()}")
    new, old = temporary / "new", temporary / "old"
    partition.parent.mkdir(parents=True, exist_ok=True)
    temporary.mkdir()
    try:
        new.mkdir()
        rows = write_partition(source, new, load_date)
        # Windows cannot rename a folder over an existing one, so the old partition is moved aside first.
        if partition.exists():
            partition.rename(old)
        new.rename(partition)
    finally:
        if old.exists() and not partition.exists():
            old.rename(partition)
        # Not reached if the old partition could not be moved back: the folder then holds its only copy.
        shutil.rmtree(temporary, ignore_errors=True)
    return rows


def write_partition(source: Source, folder: Path, load_date: date) -> int:
    """Write the Parquet file and then its marker. Return the number of rows."""
    # No type inference: bronze keeps the text of the source, such as the leading zeros of zip codes.
    # Without null_values, a quoted empty field would become an empty string instead of null.
    try:
        frame = pl.read_csv(source.path, infer_schema=False, null_values="").with_columns(
            pl.lit(load_date).alias("_load_date"),
            pl.lit(source.path.name).alias("_source_file"),
        )
        frame.write_parquet(folder / DATA_FILE, compression="zstd")
    except pl.exceptions.PolarsError as error:
        raise IngestError(f"{source.path.name}: could not be converted to Parquet.\n{error}") from error
    marker = {
        "table": source.table.name,
        "load_date": load_date.isoformat(),
        "source_file": source.path.name,
        "source_sha256": source.sha256,
        "rows": frame.height,
        "columns": frame.columns,
    }
    text = json.dumps(marker, indent=2, sort_keys=True) + "\n"
    (folder / MARKER_FILE).write_text(text, encoding="utf-8", newline="\n")
    return frame.height
