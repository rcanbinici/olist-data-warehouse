"""Compare the rows of every partition in bronze, DuckDB and BigQuery."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from olist_dw.bigquery_raw import RemoteTable, find_problems
from olist_dw.bronze import Partition, PartitionKey
from olist_dw.schemas import TABLES

HEADER = ("table", "load_date", "bronze", "duckdb", "bigquery")


@dataclass(frozen=True)
class CheckResult:
    """The lines of the comparison, without the BigQuery column if it was skipped, and what does not match."""

    lines: list[tuple[str, ...]]
    problems: list[str]


def compare(
    bronze: Mapping[str, Sequence[Partition]],
    duckdb: Mapping[str, Mapping[PartitionKey, int]],
    bigquery: Mapping[str, RemoteTable] | None,
) -> CheckResult:
    """Compare the three copies; bigquery is None if it is skipped. Bronze is the reference."""
    lines = [HEADER if bigquery is not None else HEADER[:-1]]
    problems = []
    for table in TABLES:
        name = table.name
        expected = {partition.key: partition.rows for partition in bronze[name]}
        copies = {"DuckDB": duckdb.get(name, {})}
        if bigquery is not None:
            copies["BigQuery"] = {key: partition.rows for key, partition in bigquery.get(name, {}).items()}

        for key in sorted(expected.keys() | {key for copy in copies.values() for key in copy}):
            load_date, source_file = key
            counts = [expected.get(key), *(copy.get(key) for copy in copies.values())]
            lines.append((name, str(load_date), *("-" if count is None else str(count) for count in counts)))
            problems += [
                f"{name}, load date {load_date} from {source_file}: "
                f"{describe_count(copy.get(key))} in {database}, {describe_count(expected.get(key))} in bronze"
                for database, copy in copies.items()
                if copy.get(key) != expected.get(key)
            ]
        if bigquery is not None:
            problems += find_checksum_problems(name, bronze[name], bigquery.get(name, {}))
    return CheckResult(lines, problems)


def find_checksum_problems(name: str, partitions: Sequence[Partition], remote: RemoteTable) -> list[str]:
    """Describe the partitions that have the right number of rows in BigQuery but not the right checksum."""
    same_rows = {
        partition.key: remote[partition.key]
        for partition in partitions
        if partition.key in remote and remote[partition.key].rows == partition.rows
    }
    return [f"{name}, {problem}" for problem in find_problems(partitions, same_rows)]


def describe_count(count: int | None) -> str:
    return "missing" if count is None else f"{count} rows"


def format_table(lines: Sequence[tuple[str, ...]]) -> str:
    """Align the columns: names to the left, numbers to the right."""
    widths = [max(map(len, column)) for column in zip(*lines, strict=True)]
    return "\n".join(
        "  ".join(
            cell.ljust(width) if position < 2 else cell.rjust(width)
            for position, (cell, width) in enumerate(zip(line, widths, strict=True))
        )
        for line in lines
    )
