"""OLIST_MANIFEST, OLIST_DATA_DIR and OLIST_DUCKDB_PATH: which files the commands read and write."""

import json
from dataclasses import asdict
from pathlib import Path

import duckdb
import pytest

from olist_dw import cli
from olist_dw.download import ExpectedFile, load_manifest

DAY2 = ["ingest", "--load-date", "2018-10-25", "--sellers-day2"]


@pytest.fixture
def manifest_file(tmp_path: Path, manifest: list[ExpectedFile], monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps([asdict(expected) for expected in manifest]), encoding="utf-8")
    monkeypatch.setenv("OLIST_MANIFEST", str(path))
    return path


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    # An empty value, as in .env.example, is the same as none.
    for name in ("OLIST_MANIFEST", "OLIST_DATA_DIR", "OLIST_DUCKDB_PATH"):
        monkeypatch.setenv(name, "")

    assert cli.data_folder() == Path("data")
    assert cli.database_file() == Path("data/warehouse.duckdb")
    assert cli.source_manifest() == load_manifest()


def test_the_data_folder_holds_the_database_unless_it_has_its_own_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLIST_DATA_DIR", "other")
    assert cli.database_file() == Path("other/warehouse.duckdb")

    monkeypatch.setenv("OLIST_DUCKDB_PATH", "copy.duckdb")
    assert cli.database_file() == Path("copy.duckdb")


def test_download_uses_the_other_manifest_and_folder(
    manifest_file: Path, source: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLIST_DATA_DIR", "other")

    assert cli.main(["download", "--from-dir", str(source)]) == 0

    assert "other/raw/olist: 2 files verified and saved" in capsys.readouterr().out
    assert Path("other/raw/olist/orders.csv").is_file()
    assert not Path("data").exists()


@pytest.mark.parametrize("folder", [None, "", "data", "./data/", "other/../data", "absolute"])
@pytest.mark.parametrize("command", [["download", "--from-dir", "source"], ["make-day2"], DAY2, ["load-duckdb"]])
def test_another_manifest_never_works_on_the_default_folder(
    folder: str | None,
    command: list[str],
    manifest_file: Path,
    source: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    real_file = Path("data/raw/olist/orders.csv")
    real_file.parent.mkdir(parents=True)
    real_file.write_bytes(b"real")
    if folder is not None:
        monkeypatch.setenv("OLIST_DATA_DIR", str(Path("data").resolve()) if folder == "absolute" else folder)

    assert cli.main(command) == 1

    assert "Set OLIST_DATA_DIR to another folder" in capsys.readouterr().err
    assert [path for path in Path("data").rglob("*") if path.is_file()] == [real_file]
    assert real_file.read_bytes() == b"real"


@pytest.mark.parametrize("place", ["environment", ".env"])
@pytest.mark.parametrize("command", [["download", "--from-dir", "source"], DAY2, ["load-duckdb"], ["check-raw"]])
def test_another_manifest_never_uses_a_database_path_of_its_own(
    place: str,
    command: list[str],
    manifest_file: Path,
    source: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    real_database = Path("data/warehouse.duckdb")
    real_database.parent.mkdir()
    real_database.write_bytes(b"real")
    monkeypatch.setenv("OLIST_DATA_DIR", "other")
    if place == "environment":
        monkeypatch.setenv("OLIST_DUCKDB_PATH", str(real_database))
    else:
        Path(".env").write_text(f"OLIST_DUCKDB_PATH={real_database.as_posix()}\n", encoding="utf-8")

    assert cli.main(command) == 1

    assert "Unset OLIST_DUCKDB_PATH" in capsys.readouterr().err
    assert real_database.read_bytes() == b"real"
    assert not Path("other").exists()


def test_the_database_path_is_checked_without_the_data_folder(
    manifest_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OLIST_DATA_DIR", "other")
    monkeypatch.setenv("OLIST_DUCKDB_PATH", "data/warehouse.duckdb")

    with pytest.raises(cli.SettingsError, match="Unset OLIST_DUCKDB_PATH"):
        cli.database_file()


@pytest.mark.parametrize("content", [None, "not json", '[{"name": "orders.csv"}]'])
def test_unreadable_manifest_is_explained(
    content: str | None, manifest_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLIST_DATA_DIR", "other")
    if content is None:
        manifest_file.unlink()
    else:
        manifest_file.write_text(content, encoding="utf-8")

    assert cli.main(["download"]) == 1
    assert "manifest.json: not a readable manifest" in capsys.readouterr().err


@pytest.fixture
def warehouse() -> Path:
    path = Path("other/warehouse.duckdb")
    path.parent.mkdir()
    with duckdb.connect(path) as connection:
        connection.execute("CREATE SCHEMA marts; CREATE TABLE marts.dq_findings AS SELECT 'a' AS check_name")
        connection.execute("CREATE SCHEMA reporting; CREATE TABLE reporting.rpt_kpis AS SELECT 1 AS orders")
    return path


@pytest.mark.parametrize("name", ["OLIST_MANIFEST", "OLIST_DATA_DIR"])
def test_export_is_refused_for_other_data(
    name: str, warehouse: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(name, "other")
    monkeypatch.setenv("OLIST_DUCKDB_PATH", str(warehouse))  # So that only the refusal can stop the export.
    committed = Path("dashboard/data/rpt_kpis.csv")
    committed.parent.mkdir(parents=True)
    committed.write_bytes(b"committed")

    assert cli.main(["export-reporting"]) == 1

    assert f"{name} is set" in capsys.readouterr().err
    assert committed.read_bytes() == b"committed"


def test_export_works_on_a_copy_of_the_warehouse(warehouse: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLIST_DUCKDB_PATH", str(warehouse))

    assert cli.main(["export-reporting"]) == 0
    assert Path("dashboard/data/rpt_kpis.csv").read_bytes() == b"orders\n1\n"
