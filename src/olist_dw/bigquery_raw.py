"""Load the bronze partitions into the raw tables of BigQuery, with load jobs from local files.

The tables are not partitioned: the sandbox deletes a partition 60 days after its own date, so partitions of 2018 would
be gone as soon as they are loaded.
"""

import json
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path

import polars as pl
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from olist_dw.bronze import Partition, PartitionKey
from olist_dw.schemas import INGESTED_AT, TABLES, Table

DATASET = "olist_raw"


class BigQueryRawError(Exception):
    """A load that was refused or failed, with a message the user can act on."""


@dataclass(frozen=True)
class RemotePartition:
    """The rows of a partition in BigQuery and the checksum recorded for it, if there is one."""

    rows: int
    source_sha256: str | None


type RemoteTable = Mapping[PartitionKey, RemotePartition]


class Action(Enum):
    NOTHING = "up to date"
    APPEND = "append"
    REBUILD = "rebuild"
    REFUSE = "refuse"


@dataclass(frozen=True)
class Decision:
    action: Action
    partitions: tuple[Partition, ...] = ()
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class RawLoad:
    """What happened to a table: one load job, or none if job_id is None."""

    table: str
    partitions: tuple[Partition, ...]
    job_id: str | None


def decide(local: Sequence[Partition], remote: RemoteTable, *, rebuild: bool) -> Decision:
    """Compare the bronze partitions of a table with those in BigQuery and say what to do."""
    if rebuild:
        return Decision(Action.REBUILD, tuple(local))
    if problems := find_problems(local, remote):
        return Decision(Action.REFUSE, problems=tuple(problems))
    missing = tuple(partition for partition in local if partition.key not in remote)
    return Decision(Action.APPEND, missing) if missing else Decision(Action.NOTHING)


def find_problems(local: Sequence[Partition], remote: RemoteTable) -> list[str]:
    """Describe the partitions in BigQuery that are not the ones in bronze. Appending cannot correct them."""
    expected = {partition.key: partition for partition in local}
    problems = []
    for key, found in remote.items():
        load_date, source_file = key
        name = f"load date {load_date} from {source_file}"
        partition = expected.get(key)
        if partition is None:
            problems.append(f"{name}: in BigQuery, but not in bronze")
        elif found.rows != partition.rows:
            problems.append(f"{name}: {found.rows} rows in BigQuery, {partition.rows} in bronze")
        elif found.source_sha256 is None:
            problems.append(f"{name}: no checksum is recorded in BigQuery")
        elif found.source_sha256 != partition.source_sha256:
            problems.append(f"{name}: loaded from a different version of the file (the checksums differ)")
    return problems


def load_bigquery(
    client: bigquery.Client,
    partitions: Mapping[str, Sequence[Partition]],
    temporary_folder: Path,
    ingested_at: datetime,
    *,
    rebuild: bool,
    until: date | None = None,
) -> Iterator[RawLoad]:
    """Load what is missing, or everything with rebuild. All tables are checked before the first load job starts.

    The partitions are already limited to until. It is needed here only to refuse tables that are past it.
    """
    existing = list_table_names(client)  # Before anything else: it fails if the dataset does not exist.
    remote = {} if rebuild else read_remote_tables(client, existing)
    if until is not None and (later := find_later_load_dates(remote, until)):
        raise BigQueryRawError(
            f"BigQuery already has load dates after {until}: {', '.join(map(str, later))}. The sandbox cannot delete "
            "rows, so the tables cannot go back to that date. Nothing was loaded. Use a later --until. To replace all "
            f"raw tables instead: olist-dw load-bigquery --until {until} --rebuild"
        )
    decisions = {table: decide(partitions[table.name], remote.get(table.name, {}), rebuild=rebuild) for table in TABLES}
    problems = [] if rebuild else find_tables_without_ingestion_time(client, existing)
    problems += [f"{table.name}, {problem}" for table, decision in decisions.items() for problem in decision.problems]
    if problems:
        raise BigQueryRawError(
            "\n".join([*problems, "Nothing was loaded. To replace all raw tables: olist-dw load-bigquery --rebuild"])
        )

    for table, decision in decisions.items():
        if decision.action is Action.NOTHING:
            yield RawLoad(table.name, tuple(partitions[table.name]), None)
        elif decision.action is Action.REBUILD:
            yield rebuild_table(client, table, decision.partitions, temporary_folder, ingested_at)
        else:
            for partition in decision.partitions:
                yield append_partition(client, table, partition, temporary_folder, ingested_at)


def find_later_load_dates(remote: Mapping[str, RemoteTable], until: date) -> list[date]:
    return sorted({load_date for table in remote.values() for load_date, _source_file in table if load_date > until})


def find_tables_without_ingestion_time(client: bigquery.Client, existing: Sequence[str]) -> list[str]:
    """Describe the raw tables from before the column existed. Their row counts and checksums still match bronze."""
    return [
        f"{table.name}: has no column {INGESTED_AT}, because an older version of olist-dw loaded it"
        for table in TABLES
        if table.name in existing
        and INGESTED_AT not in {field.name for field in client.get_table(table_id(client, table.name)).schema}
    ]


def append_partition(
    client: bigquery.Client, table: Table, partition: Partition, temporary_folder: Path, ingested_at: datetime
) -> RawLoad:
    disposition = bigquery.WriteDisposition.WRITE_APPEND
    job_id = upload(client, table, [partition], temporary_folder, ingested_at, disposition)
    record_checksums(client, table, [partition], keep_recorded=True)
    return RawLoad(table.name, (partition,), job_id)


def rebuild_table(
    client: bigquery.Client,
    table: Table,
    partitions: tuple[Partition, ...],
    temporary_folder: Path,
    ingested_at: datetime,
) -> RawLoad:
    """Replace the table with all its partitions in one load job, so that it is never empty or half loaded."""
    disposition = bigquery.WriteDisposition.WRITE_TRUNCATE
    job_id = upload(client, table, partitions, temporary_folder, ingested_at, disposition)
    record_checksums(client, table, partitions, keep_recorded=False)
    return RawLoad(table.name, partitions, job_id)


def upload(
    client: bigquery.Client,
    table: Table,
    partitions: Sequence[Partition],
    temporary_folder: Path,
    ingested_at: datetime,
    write_disposition: str,
) -> str:
    """Load the partitions with one job and return its ID.

    The sandbox has no DML to fill in the ingestion time afterwards, so it goes into a temporary copy of the files.
    """
    file = temporary_folder / f".upload-{table.name}.parquet"
    rows = sum(partition.rows for partition in partitions)
    try:
        frames = [pl.read_parquet(partition.file, hive_partitioning=False) for partition in partitions]
        pl.concat(frames).with_columns(pl.lit(ingested_at).alias(INGESTED_AT)).write_parquet(file, compression="zstd")
        return run_load_job(client, table, file, rows, write_disposition)
    finally:
        file.unlink(missing_ok=True)


def run_load_job(client: bigquery.Client, table: Table, file: Path, rows: int, write_disposition: str) -> str:
    """Load a Parquet file, wait for the job and return its ID."""
    config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.PARQUET,
        schema=[
            *(bigquery.SchemaField(column, "STRING") for column in table.columns),
            bigquery.SchemaField("_load_date", "DATE"),
            bigquery.SchemaField("_source_file", "STRING"),
            bigquery.SchemaField(INGESTED_AT, "TIMESTAMP"),
        ],
        create_disposition=bigquery.CreateDisposition.CREATE_IF_NEEDED,
        write_disposition=write_disposition,
    )
    with file.open("rb") as data:
        job = client.load_table_from_file(data, table_id(client, table.name), job_config=config)
    job.result()
    if job.output_rows != rows:
        raise BigQueryRawError(
            f"{table.name}: job {job.job_id} loaded {job.output_rows} rows, but bronze has {rows}. "
            "Compare the tables with: olist-dw check-raw"
        )
    return job.job_id


def record_checksums(
    client: bigquery.Client, table: Table, partitions: Iterable[Partition], *, keep_recorded: bool
) -> None:
    """Write the checksum of each loaded source file into the table description, as JSON: load date -> SHA-256.

    Row counts alone cannot show that a source file has changed. If this step fails, the rows have no checksum, and
    the next load refuses the table instead of trusting it.
    """
    remote = client.get_table(table_id(client, table.name))
    checksums = parse_checksums(remote.description) if keep_recorded else {}
    checksums |= {partition.load_date.isoformat(): partition.source_sha256 for partition in partitions}
    remote.description = json.dumps(checksums, sort_keys=True)
    client.update_table(remote, ["description"])


def parse_checksums(description: str | None) -> dict[str, str]:
    """Read a table description. A text that somebody else wrote counts as no checksums."""
    try:
        checksums = json.loads(description or "{}")
    except ValueError:
        return {}
    return checksums if isinstance(checksums, dict) else {}


def list_table_names(client: bigquery.Client) -> list[str]:
    try:
        return [item.table_id for item in client.list_tables(f"{client.project}.{DATASET}")]
    except NotFound:
        raise BigQueryRawError(
            f"The dataset {DATASET} does not exist. Create the datasets with: terraform -chdir=infra apply"
        ) from None


def read_remote_tables(client: bigquery.Client, existing: Sequence[str]) -> dict[str, RemoteTable]:
    """Return the partitions of the raw tables that exist, with one query for all of them."""
    names = [table.name for table in TABLES if table.name in existing]
    if not names:
        return {}
    checksums = {name: parse_checksums(client.get_table(table_id(client, name)).description) for name in names}
    query = "\nUNION ALL\n".join(
        f"SELECT '{name}' AS table_name, _load_date, _source_file, COUNT(*) AS row_count "
        f"FROM `{table_id(client, name)}` GROUP BY _load_date, _source_file"
        for name in names
    )
    remote: dict[str, dict[PartitionKey, RemotePartition]] = {name: {} for name in names}
    for row in client.query_and_wait(query):
        sha256 = checksums[row.table_name].get(row._load_date.isoformat())
        remote[row.table_name][row._load_date, row._source_file] = RemotePartition(row.row_count, sha256)
    return remote


def dataset_bytes(client: bigquery.Client) -> int:
    """Return the logical size of the raw tables, from their metadata."""
    return sum(client.get_table(table_id(client, name)).num_bytes or 0 for name in list_table_names(client))


def table_id(client: bigquery.Client, name: str) -> str:
    return f"{client.project}.{DATASET}.{name}"
