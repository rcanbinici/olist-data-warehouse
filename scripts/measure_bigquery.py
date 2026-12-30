"""Runs the compiled queries of dbt/analyses on BigQuery and prints how many bytes each processed and was billed for.

    uv run dbt compile --target bigquery --no-populate-cache --no-introspect --select path:analyses
    uv run python scripts/measure_bigquery.py

The queries only read. A dry run would not do: it shows an estimate, not what BigQuery skips during the run. The value
of BQ_PROJECT is never printed.
"""

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values
from google.cloud import bigquery

from olist_dw.bigquery_check import BigQueryCheckError, bigquery_client

COMPILED = Path("dbt/target/compiled/olist_dw/analyses")
MASK = "<BQ_PROJECT>"
# The same limit as in dbt/profiles.yml.
MAXIMUM_BYTES_BILLED = 1024**3


@dataclass(frozen=True)
class Measurement:
    query: str
    processed: int
    billed: int


def read_queries(folder: Path, project: str) -> dict[str, str]:
    """The compiled queries by name. They have to be compiled for BigQuery, and so contain the project."""
    queries = {file.stem: file.read_text(encoding="utf-8") for file in sorted(folder.glob("*.sql"))}
    if not queries or not all(project in sql for sql in queries.values()):
        raise BigQueryCheckError(
            f"{folder.as_posix()} has no queries for BigQuery. Compile them first:\n"
            "  uv run dbt compile --target bigquery --no-populate-cache --no-introspect --select path:analyses"
        )
    return queries


def measure(client: bigquery.Client, queries: Mapping[str, str]) -> list[Measurement]:
    """Start all queries and then wait for them. Without the cache, because a cached result processes 0 bytes."""
    config = bigquery.QueryJobConfig(use_query_cache=False, maximum_bytes_billed=MAXIMUM_BYTES_BILLED)
    jobs = {name: client.query(sql, job_config=config) for name, sql in queries.items()}
    for job in jobs.values():
        job.result()
    return [Measurement(name, job.total_bytes_processed, job.total_bytes_billed) for name, job in jobs.items()]


def mask(text: str, project: str | None) -> str:
    return re.sub(re.escape(project), MASK, text, flags=re.IGNORECASE) if project else text


def main() -> int:
    settings = {**dotenv_values(".env"), **os.environ}
    project = settings.get("BQ_PROJECT")
    try:
        with bigquery_client(project, settings.get("BQ_LOCATION") or "EU") as client:
            measurements = measure(client, read_queries(COMPILED, client.project))
    except BigQueryCheckError as error:
        print(mask(str(error), project), file=sys.stderr)
        return 1
    print(f"{'query':<28}{'bytes processed':>18}{'bytes billed':>18}")
    for result in measurements:
        print(f"{result.query:<28}{result.processed:>18,}{result.billed:>18,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
