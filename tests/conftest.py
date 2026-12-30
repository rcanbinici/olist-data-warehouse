import hashlib
import os
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from load_times import FIRST_LOAD, SECOND_LOAD

from olist_dw import cli, ingest
from olist_dw.download import ExpectedFile, file_sha256
from olist_dw.schemas import SELLERS, TABLES, Table

FILES = {"orders.csv": b"order_id\n1\n2\n", "sellers.csv": b"seller_id\n7\n"}


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test in an empty folder, without the developer's settings and .env file."""
    monkeypatch.chdir(tmp_path)
    with patch.dict(os.environ):
        for name in (
            "BQ_PROJECT",
            "BQ_LOCATION",
            "KAGGLE_API_TOKEN",
            "KAGGLE_USERNAME",
            "KAGGLE_KEY",
            "OLIST_DUCKDB_PATH",
            "OLIST_DATA_DIR",
            "OLIST_MANIFEST",
        ):
            os.environ.pop(name, None)
        yield


@pytest.fixture
def manifest() -> list[ExpectedFile]:
    return [ExpectedFile(name, len(data), hashlib.sha256(data).hexdigest()) for name, data in FILES.items()]


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """A local folder that holds the complete, correct dataset."""
    folder = tmp_path / "source"
    folder.mkdir()
    for name, data in FILES.items():
        (folder / name).write_bytes(data)
    return folder


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Set the clock of the loads: the first run gets FIRST_LOAD and the second SECOND_LOAD. More calls fail."""
    clock = Mock(side_effect=[FIRST_LOAD, SECOND_LOAD])
    monkeypatch.setattr(cli, "utc_now", clock)
    return clock


type AddPartition = Callable[..., Path]


@pytest.fixture
def add_partition(tmp_path: Path) -> AddPartition:
    """Write a bronze partition with the real ingest code: one row per given value, repeated in every column."""

    def add(table: Table, load_date: str, values: list[str], source_file: str | None = None) -> Path:
        csv_file = tmp_path / "csv" / (source_file or table.source_file)
        csv_file.parent.mkdir(exist_ok=True)
        rows = [",".join([value] * len(table.columns)) for value in values]
        csv_file.write_text("\n".join([",".join(table.columns), *rows]) + "\n", encoding="utf-8")
        source = ingest.Source(table, csv_file, file_sha256(csv_file))
        ingest.load([source], Path("data/bronze"), date.fromisoformat(load_date), replace=True)
        return Path("data/bronze", table.name, f"load_date={load_date}")

    return add


@pytest.fixture
def bronze(add_partition: AddPartition) -> Path:
    """A tiny bronze layer: one row per table, and a second load date with two rows for the sellers."""
    for table in TABLES:
        add_partition(table, "2018-10-18", ["01"])
    add_partition(SELLERS, "2018-10-25", ["01", "02"], "sellers_day2_SYNTHETIC.csv")
    return Path("data/bronze")
