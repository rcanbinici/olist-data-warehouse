import io
import json
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from google.api_core.exceptions import BadRequest, NotFound
from load_times import FIRST_LOAD, SECOND_LOAD

from olist_dw import cli
from olist_dw.bigquery_check import bigquery
from olist_dw.bigquery_raw import Action, RemotePartition, decide, parse_checksums
from olist_dw.bronze import Partition
from olist_dw.schemas import SELLERS, TABLES

DAY1 = Partition("sellers", date(2018, 10, 18), "real.csv", "sha-1", 3, Path("day1.parquet"))
DAY2 = Partition("sellers", date(2018, 10, 25), "SYNTHETIC.csv", "sha-2", 4, Path("day2.parquet"))


class FakeBigQuery:
    """The parts of BigQuery that the loads use, in memory, behind a mocked client."""

    def __init__(self) -> None:
        self.rows: dict[str, list[tuple[date, str]]] = {}
        self.descriptions: dict[str, str | None] = {}
        self.schemas: dict[str, list[bigquery.SchemaField]] = {}
        self.ingested_at: dict[str, list[datetime]] = {}
        self.jobs: list[tuple[str, bigquery.LoadJobConfig]] = []
        self.client = Mock(spec=bigquery.Client)
        self.client.project = "my-project"
        self.client.list_tables.side_effect = lambda _dataset: [SimpleNamespace(table_id=name) for name in self.rows]
        self.client.get_table.side_effect = self.get_table
        self.client.update_table.side_effect = self.update_table
        self.client.query_and_wait.side_effect = self.query
        self.client.load_table_from_file.side_effect = self.load

    def get_table(self, table_id: str) -> SimpleNamespace:
        name = table_id.rsplit(".", 1)[1]
        return SimpleNamespace(
            table_id=name,
            description=self.descriptions.get(name),
            num_bytes=1024**2,
            schema=self.schemas.get(name, []),
        )

    def update_table(self, table: SimpleNamespace, fields: list[str]) -> None:
        assert fields == ["description"]
        self.descriptions[table.table_id] = table.description

    def query(self, sql: str) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(table_name=name, _load_date=load_date, _source_file=source_file, row_count=count)
            for name, rows in self.rows.items()
            if f"`my-project.olist_raw.{name}`" in sql
            for (load_date, source_file), count in Counter(rows).items()
        ]

    def load(self, data: io.BufferedReader, table_id: str, job_config: bigquery.LoadJobConfig) -> SimpleNamespace:
        name = table_id.removeprefix("my-project.olist_raw.")
        frame = pl.read_parquet(data.read())
        assert frame.columns == [field.name for field in job_config.schema]
        rows = frame.select("_load_date", "_source_file").rows()
        append = job_config.write_disposition == "WRITE_APPEND"
        self.rows[name] = [*(self.rows.get(name, []) if append else []), *rows]
        self.ingested_at[name] = [*(self.ingested_at.get(name, []) if append else []), *frame["_ingested_at"]]
        self.schemas[name] = list(job_config.schema)
        self.jobs.append((name, job_config))
        return SimpleNamespace(job_id=f"job-{len(self.jobs)}", output_rows=len(rows), result=lambda: None)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeBigQuery:
    fake = FakeBigQuery()
    monkeypatch.setattr(bigquery, "Client", Mock(return_value=fake.client))
    monkeypatch.setenv("BQ_PROJECT", "my-project")
    return fake


def remote(*partitions: Partition, **changes: object) -> dict[tuple[date, str], RemotePartition]:
    return {
        partition.key: RemotePartition(**{"rows": partition.rows, "source_sha256": partition.source_sha256} | changes)
        for partition in partitions
    }


def test_decide_nothing_when_equal() -> None:
    assert decide([DAY1, DAY2], remote(DAY1, DAY2), rebuild=False).action is Action.NOTHING


@pytest.mark.parametrize(("existing", "missing"), [([], (DAY1, DAY2)), ([DAY1], (DAY2,)), ([DAY2], (DAY1,))])
def test_decide_append_only_what_is_missing(existing: list[Partition], missing: tuple[Partition, ...]) -> None:
    decision = decide([DAY1, DAY2], remote(*existing), rebuild=False)

    assert decision.action is Action.APPEND
    assert decision.partitions == missing


@pytest.mark.parametrize(
    ("local", "existing", "expected"),
    [
        ([DAY1, DAY2], remote(DAY1, rows=5), "5 rows in BigQuery, 3 in bronze"),
        ([DAY1], remote(DAY1, DAY2), "in BigQuery, but not in bronze"),
        ([DAY1, DAY2], remote(DAY1, source_sha256="old"), "the checksums differ"),
        ([DAY1, DAY2], remote(DAY1, source_sha256=None), "no checksum is recorded"),
    ],
)
def test_decide_refuse_and_rebuild(local: list[Partition], existing: dict, expected: str) -> None:
    refused = decide(local, existing, rebuild=False)
    assert refused.action is Action.REFUSE
    assert len(refused.problems) == 1
    assert expected in refused.problems[0]

    rebuilt = decide(local, existing, rebuild=True)
    assert rebuilt.action is Action.REBUILD
    assert rebuilt.partitions == tuple(local)


@pytest.mark.parametrize("description", [None, "", "written by hand", "[1]", '"text"'])
def test_other_descriptions_hold_no_checksums(description: str | None) -> None:
    assert parse_checksums(description) == {}


def test_first_load_runs_one_job_per_partition(
    bronze: Path, fake: FakeBigQuery, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["load-bigquery"]) == 0

    assert [name for name, _ in fake.jobs] == [
        name for table in TABLES for name in [table.name] * (2 if table is SELLERS else 1)
    ]
    output = capsys.readouterr().out
    assert "sellers: 1 rows (2018-10-18), loaded, job job-7" in output
    assert "sellers: 2 rows (2018-10-25), loaded, job job-8" in output
    assert "olist_raw: 8.0 MiB" in output
    fake.client.query_and_wait.assert_not_called()


def test_load_job_settings(bronze: Path, fake: FakeBigQuery) -> None:
    cli.main(["load-bigquery"])

    config = next(config for name, config in fake.jobs if name == "sellers")
    assert config.source_format == "PARQUET"
    assert config.write_disposition == "WRITE_APPEND"
    assert config.create_disposition == "CREATE_IF_NEEDED"
    assert config.autodetect is None
    assert config.time_partitioning is None
    assert config.range_partitioning is None
    assert config.clustering_fields is None
    assert [(field.name, field.field_type) for field in config.schema] == [
        *((column, "STRING") for column in SELLERS.columns),
        ("_load_date", "DATE"),
        ("_source_file", "STRING"),
        ("_ingested_at", "TIMESTAMP"),
    ]


def test_every_row_gets_the_instant_of_its_load_run(bronze: Path, fake: FakeBigQuery, clock: Mock) -> None:
    cli.main(["load-bigquery"])

    assert {instant for table in TABLES for instant in fake.ingested_at[table.name]} == {FIRST_LOAD}
    clock.assert_called_once()


def test_an_appended_partition_gets_its_own_instant(
    bronze: Path, fake: FakeBigQuery, add_partition: Callable, clock: Mock
) -> None:
    cli.main(["load-bigquery"])
    add_partition(SELLERS, "2018-11-01", ["03"])

    assert cli.main(["load-bigquery"]) == 0

    assert fake.ingested_at["sellers"] == [FIRST_LOAD] * 3 + [SECOND_LOAD]
    assert list(Path("data").glob(".upload-*")) == []


def test_table_without_the_ingestion_time_is_refused_until_rebuild(
    bronze: Path, fake: FakeBigQuery, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["load-bigquery"])
    fake.schemas["orders"] = [field for field in fake.schemas["orders"] if field.name != "_ingested_at"]
    fake.jobs.clear()

    assert cli.main(["load-bigquery"]) == 1
    message = capsys.readouterr().err
    assert "orders: has no column _ingested_at" in message
    assert "load-bigquery --rebuild" in message
    assert fake.jobs == []

    assert cli.main(["load-bigquery", "--rebuild"]) == 0
    assert cli.main(["load-bigquery"]) == 0


def test_checksums_are_recorded_as_deterministic_json(bronze: Path, fake: FakeBigQuery) -> None:
    cli.main(["load-bigquery"])

    checksums = {}
    for load_date in ("2018-10-18", "2018-10-25"):
        marker = json.loads((bronze / f"sellers/load_date={load_date}/_SUCCESS.json").read_text(encoding="utf-8"))
        checksums[load_date] = marker["source_sha256"]
    assert fake.descriptions["sellers"] == json.dumps(checksums, sort_keys=True)


def test_second_load_runs_no_job(bronze: Path, fake: FakeBigQuery, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["load-bigquery"])
    fake.jobs.clear()
    fake.client.update_table.reset_mock()
    capsys.readouterr()

    assert cli.main(["load-bigquery"]) == 0

    assert fake.jobs == []
    fake.client.update_table.assert_not_called()
    fake.client.query_and_wait.assert_called_once()
    output = capsys.readouterr().out
    assert output.count("up to date") == len(TABLES)
    assert "sellers: 1 rows (2018-10-18), 2 rows (2018-10-25), up to date" in output


def test_only_the_missing_partition_is_appended(bronze: Path, fake: FakeBigQuery) -> None:
    cli.main(["load-bigquery"])
    first_checksum = json.loads(fake.descriptions["sellers"])["2018-10-18"]
    fake.rows["sellers"] = fake.rows["sellers"][:1]
    fake.descriptions["sellers"] = json.dumps({"2018-10-18": first_checksum})
    del fake.rows["orders"], fake.descriptions["orders"]  # As if the table had expired.
    fake.jobs.clear()

    assert cli.main(["load-bigquery"]) == 0

    assert [name for name, _ in fake.jobs] == ["orders", "sellers"]
    assert len(fake.rows["sellers"]) == 3
    assert json.loads(fake.descriptions["sellers"]).keys() == {"2018-10-18", "2018-10-25"}


def test_until_loads_the_later_partition_only_when_its_date_comes(bronze: Path, fake: FakeBigQuery) -> None:
    assert cli.main(["load-bigquery", "--until", "2018-10-18"]) == 0
    assert len(fake.jobs) == len(TABLES)
    assert len(fake.rows["sellers"]) == 1
    fake.jobs.clear()

    assert cli.main(["load-bigquery", "--until", "2018-10-25"]) == 0
    assert [name for name, _ in fake.jobs] == ["sellers"]
    assert len(fake.rows["sellers"]) == 3


def test_until_before_a_loaded_date_is_refused(
    bronze: Path, fake: FakeBigQuery, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["load-bigquery"])
    del fake.rows["orders"]  # Missing, but not loaded either: a refusal stops the whole run.
    fake.jobs.clear()

    assert cli.main(["load-bigquery", "--until", "2018-10-18"]) == 1

    message = capsys.readouterr().err
    assert "already has load dates after 2018-10-18: 2018-10-25" in message
    assert "Nothing was loaded" in message
    assert fake.jobs == []


def lose_checksum(fake: FakeBigQuery, _add_partition: Callable) -> None:
    fake.descriptions["sellers"] = None


def duplicate_rows(fake: FakeBigQuery, _add_partition: Callable) -> None:
    fake.rows["sellers"] *= 2


def change_the_source_but_not_its_row_count(_fake: FakeBigQuery, add_partition: Callable) -> None:
    add_partition(SELLERS, "2018-10-25", ["01", "03"], "sellers_day2_SYNTHETIC.csv")


@pytest.mark.parametrize(
    ("damage", "expected"),
    [
        (lose_checksum, "no checksum is recorded"),
        (duplicate_rows, "2 rows in BigQuery, 1 in bronze"),
        (change_the_source_but_not_its_row_count, "the checksums differ"),
    ],
)
def test_mismatch_is_refused_until_rebuild(
    damage: Callable,
    expected: str,
    bronze: Path,
    fake: FakeBigQuery,
    add_partition: Callable,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cli.main(["load-bigquery"])
    damage(fake, add_partition)
    del fake.rows["orders"]  # Missing, but not loaded either: a refusal stops the whole run.
    fake.jobs.clear()

    assert cli.main(["load-bigquery"]) == 1
    message = capsys.readouterr().err
    assert expected in message
    assert "load-bigquery --rebuild" in message
    assert fake.jobs == []

    assert cli.main(["load-bigquery", "--rebuild"]) == 0
    assert [name for name, _ in fake.jobs] == [table.name for table in TABLES]
    assert {config.write_disposition for _, config in fake.jobs} == {"WRITE_TRUNCATE"}
    assert len(fake.rows["sellers"]) == 3
    assert list(Path("data").glob(".upload-*")) == []

    fake.jobs.clear()
    assert cli.main(["load-bigquery"]) == 0
    assert fake.jobs == []


def test_interruption_before_the_checksum_is_recorded_needs_rebuild(
    bronze: Path, fake: FakeBigQuery, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.client.update_table.side_effect = BadRequest("interrupted")
    assert cli.main(["load-bigquery"]) == 1
    assert "interrupted" in capsys.readouterr().err
    assert list(fake.rows) == ["customers"]
    fake.client.update_table.side_effect = fake.update_table

    assert cli.main(["load-bigquery"]) == 1
    assert "customers, load date 2018-10-18" in capsys.readouterr().err
    assert cli.main(["load-bigquery", "--rebuild"]) == 0


def test_interruption_between_partitions_resumes(bronze: Path, fake: FakeBigQuery) -> None:
    def fail_on_orders(data: io.BufferedReader, table_id: str, job_config: bigquery.LoadJobConfig) -> SimpleNamespace:
        if table_id.endswith(".orders"):
            raise BadRequest("interrupted")
        return fake.load(data, table_id, job_config)

    fake.client.load_table_from_file.side_effect = fail_on_orders
    assert cli.main(["load-bigquery"]) == 1
    fake.client.load_table_from_file.side_effect = fake.load

    assert cli.main(["load-bigquery"]) == 0
    assert Counter(name for name, _ in fake.jobs)["customers"] == 1
    assert len(fake.jobs) == 9


@pytest.mark.parametrize("extra_args", [[], ["--rebuild"]])
def test_missing_dataset_points_to_terraform(
    extra_args: list[str], bronze: Path, fake: FakeBigQuery, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.client.list_tables.side_effect = NotFound("olist_raw")

    assert cli.main(["load-bigquery", *extra_args]) == 1

    assert "terraform -chdir=infra apply" in capsys.readouterr().err
    assert fake.jobs == []


@pytest.mark.parametrize("extra_args", [[], ["--rebuild"]])
def test_job_that_loads_another_number_of_rows_fails(
    extra_args: list[str], bronze: Path, fake: FakeBigQuery, capsys: pytest.CaptureFixture[str]
) -> None:
    job = SimpleNamespace(job_id="job-1", output_rows=0, result=lambda: None)
    fake.client.load_table_from_file.side_effect = lambda *_args, **_options: job

    assert cli.main(["load-bigquery", *extra_args]) == 1

    assert "job job-1 loaded 0 rows, but bronze has 1" in capsys.readouterr().err
    fake.client.update_table.assert_not_called()
    assert list(Path("data").glob(".upload-*")) == []
