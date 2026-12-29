"""List the partitions of the bronze layer from their markers, for the loads into DuckDB and BigQuery."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from olist_dw.ingest import DATA_FILE, MARKER_FILE, METADATA_COLUMNS, read_marker
from olist_dw.schemas import TABLES, Table

# A partition in a raw table: the values of _load_date and _source_file.
type PartitionKey = tuple[date, str]


class BronzeError(Exception):
    """A bronze layer that cannot be loaded, with a message that says why."""


@dataclass(frozen=True)
class Partition:
    """A complete partition: what its marker says, and the Parquet file it describes."""

    table: str
    load_date: date
    source_file: str
    source_sha256: str
    rows: int
    file: Path

    @property
    def key(self) -> PartitionKey:
        return self.load_date, self.source_file


def read_partitions(bronze: Path, until: date | None = None) -> dict[str, list[Partition]]:
    """Return the partitions of every table by load date. One incomplete partition or missing table fails them all.

    With until, later load dates are left out, as if they had not arrived yet.
    """
    partitions: dict[str, list[Partition]] = {}
    problems = []
    for table in TABLES:
        # The pattern leaves out the .load-* folders of interrupted loads.
        folders = sorted((bronze / table.name).glob("load_date=*"))
        if not folders:
            problems.append(f"{(bronze / table.name).as_posix()}: has no partitions. Load it with: olist-dw ingest")
        partitions[table.name] = []
        for folder in folders:
            try:
                partitions[table.name].append(read_partition(table, folder))
            except BronzeError as error:
                problems.append(str(error))
    if until is not None and not problems:
        partitions = {
            name: [partition for partition in found if partition.load_date <= until]
            for name, found in partitions.items()
        }
        problems = [
            f"{(bronze / name).as_posix()}: has no load date up to {until}."
            for name, kept in partitions.items()
            if not kept
        ]
    if problems:
        raise BronzeError("\n".join(problems))
    return partitions


def read_partition(table: Table, folder: Path) -> Partition:
    name = folder.as_posix()
    file = folder / DATA_FILE
    try:
        marker = read_marker(folder)
        if marker is None:
            raise BronzeError(f"{name}: incomplete, it has no {MARKER_FILE}.")
        partition = Partition(
            marker["table"],
            date.fromisoformat(marker["load_date"]),
            marker["source_file"],
            marker["source_sha256"],
            marker["rows"],
            file,
        )
        columns = marker["columns"]
    except (ValueError, KeyError, TypeError) as error:
        raise BronzeError(f"{name}: {MARKER_FILE} is not a valid marker ({error!r}).") from error
    if not file.is_file():
        raise BronzeError(f"{name}: incomplete, it has no {DATA_FILE}.")
    if (partition.table, f"load_date={partition.load_date}") != (table.name, folder.name):
        raise BronzeError(f"{name}: {MARKER_FILE} describes {partition.table}, load date {partition.load_date}.")
    if columns != [*table.columns, *METADATA_COLUMNS]:
        raise BronzeError(f"{name}: {MARKER_FILE} does not list the expected columns.")
    return partition


def describe(partitions: Sequence[Partition]) -> str:
    return ", ".join(f"{partition.rows} rows ({partition.load_date})" for partition in partitions)
