import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import polars as pl
import pytest

from olist_dw import cli, ingest
from olist_dw.download import ExpectedFile, file_sha256
from olist_dw.schemas import SELLERS, TABLES

RAW = Path("data/raw/olist")
BRONZE = Path("data/bronze")
DAY2 = Path("data/raw/synthetic/sellers_day2_SYNTHETIC.csv")
DAY1_ARGS = ["ingest", "--load-date", "2018-10-18"]
DAY2_ARGS = ["ingest", "--load-date", "2018-10-25", "--sellers-day2"]
SELLERS_DAY1 = BRONZE / "sellers/load_date=2018-10-18"
SELLERS_DAY2 = BRONZE / "sellers/load_date=2018-10-25"
SELLERS_HEADER = b'"seller_id","seller_zip_code_prefix","seller_city","seller_state"\n'
SELLERS_CSV = SELLERS_HEADER + b'"1","01310",sao paulo,SP\nb,"20031",,RJ\n'
REVIEWS_CSV = (
    b'"review_id","order_id","review_score","review_comment_title","review_comment_message",'
    b'"review_creation_date","review_answer_timestamp"\r\n'
    b'r1,o1,5,"","line one\r\nline ""two"", end",2018-01-01,2018-01-02\r\n'
    b"r2,o2,4,,  ,2018-01-01,2018-01-03\r\n"
)
TRANSLATION_CSV = (
    b"\xef\xbb\xbfproduct_category_name,product_category_name_english\r\nbeleza_saude,health_beauty\r\npet,pets"
)


def refresh_manifest() -> list[ExpectedFile]:
    return [ExpectedFile(path.name, path.stat().st_size, file_sha256(path)) for path in sorted(RAW.glob("*.csv"))]


@pytest.fixture(autouse=True)
def raw_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """A tiny file for every table, and a manifest that always matches the files as they are."""
    RAW.mkdir(parents=True)
    for table in TABLES:
        row = ",".join(f"{column}-1" for column in table.columns)
        (RAW / table.source_file).write_bytes(f"{','.join(table.columns)}\n{row}\n".encode())
    (RAW / SELLERS.source_file).write_bytes(SELLERS_CSV)
    (RAW / "olist_order_reviews_dataset.csv").write_bytes(REVIEWS_CSV)
    (RAW / "product_category_name_translation.csv").write_bytes(TRANSLATION_CSV)
    monkeypatch.setattr(cli, "load_manifest", refresh_manifest)


@pytest.fixture
def day2_file() -> Path:
    DAY2.parent.mkdir(parents=True)
    DAY2.write_bytes(SELLERS_CSV + b'c,"01310",sao paulo,SP\n')
    return DAY2


@pytest.fixture
def fails(capsys: pytest.CaptureFixture[str]) -> Callable[[list[str]], str]:
    """Run a command that must fail, and return its error message."""

    def run(args: list[str]) -> str:
        capsys.readouterr()
        assert cli.main(args) == 1
        return capsys.readouterr().err

    return run


def snapshot() -> dict[str, tuple[bytes, int]]:
    """The content and modification time of every file in bronze."""
    files = (path for path in BRONZE.rglob("*") if path.is_file())
    return {path.as_posix(): (path.read_bytes(), path.stat().st_mtime_ns) for path in files}


def temporary_folders() -> list[Path]:
    return list(BRONZE.glob("*/.load-*"))


def read(partition: Path) -> pl.DataFrame:
    return pl.read_parquet(partition / "part-0.parquet", hive_partitioning=False)


def test_all_tables_are_written(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(DAY1_ARGS) == 0

    output = capsys.readouterr().out.splitlines()
    assert len(output) == 8
    assert "sellers: 2 rows, written" in output
    assert len(list(BRONZE.glob("*/load_date=2018-10-18/part-0.parquet"))) == 8
    assert temporary_folders() == []


def test_values_stay_strings_and_empty_fields_become_null() -> None:
    cli.main(DAY1_ARGS)

    frame = read(SELLERS_DAY1)

    assert frame.schema == {
        **dict.fromkeys(SELLERS.columns, pl.String),
        "_load_date": pl.Date,
        "_source_file": pl.String,
    }
    assert frame.rows() == [
        ("1", "01310", "sao paulo", "SP", date(2018, 10, 18), SELLERS.source_file),
        ("b", "20031", None, "RJ", date(2018, 10, 18), SELLERS.source_file),
    ]


def test_byte_order_mark_and_crlf_do_not_reach_the_data() -> None:
    cli.main(DAY1_ARGS)

    frame = read(BRONZE / "category_translation/load_date=2018-10-18")

    assert frame.columns[:2] == ["product_category_name", "product_category_name_english"]
    assert frame["product_category_name_english"].to_list() == ["health_beauty", "pets"]


def test_quoted_field_with_several_lines_is_one_value() -> None:
    cli.main(DAY1_ARGS)

    frame = read(BRONZE / "order_reviews/load_date=2018-10-18")

    assert frame["review_comment_message"].to_list() == ['line one\r\nline "two", end', "  "]
    assert frame["review_comment_title"].to_list() == [None, None]
    assert frame["review_answer_timestamp"].to_list() == ["2018-01-02", "2018-01-03"]


def test_marker_describes_the_partition() -> None:
    cli.main(DAY1_ARGS)

    text = (SELLERS_DAY1 / "_SUCCESS.json").read_bytes().decode()

    marker = json.loads(text)
    assert marker == {
        "table": "sellers",
        "load_date": "2018-10-18",
        "source_file": SELLERS.source_file,
        "source_sha256": file_sha256(RAW / SELLERS.source_file),
        "rows": 2,
        "columns": [*SELLERS.columns, "_load_date", "_source_file"],
    }
    assert text == json.dumps(marker, indent=2, sort_keys=True) + "\n"


@pytest.mark.parametrize("extra_args", [[], ["--replace"]])
def test_second_ingest_writes_nothing(extra_args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(DAY1_ARGS)
    before = snapshot()
    capsys.readouterr()

    assert cli.main([*DAY1_ARGS, *extra_args]) == 0

    assert capsys.readouterr().out.count("up to date") == 8
    assert snapshot() == before


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("seller_id,seller_city,seller_state", ["missing columns: seller_zip_code_prefix"]),
        ("seller_id,seller_zip_code_prefix,seller_city,seller_state,note", ["extra columns: note"]),
        (
            "seller_id,seller_zip_code_prefix,seller_city,seller_state,seller_id",
            ["extra columns: seller_id"],
        ),
        (
            "seller_id,seller_city,seller_zip_code_prefix,seller_state",
            ["reordered columns: seller_city, seller_zip_code_prefix"],
        ),
        ("", ["missing columns: seller_id, seller_zip_code_prefix, seller_city, seller_state"]),
    ],
)
def test_wrong_columns_fail_before_anything_is_written(
    header: str, expected: list[str], fails: Callable[[list[str]], str]
) -> None:
    (RAW / SELLERS.source_file).write_text(header, encoding="utf-8")

    message = fails(DAY1_ARGS)

    problems = [line.strip() for line in message.splitlines() if line.startswith("  ")]
    assert SELLERS.source_file in message
    assert problems == expected
    assert not BRONZE.exists()


def test_schema_problems_of_all_files_are_listed(fails: Callable[[list[str]], str]) -> None:
    for table in TABLES:
        (RAW / table.source_file).write_bytes(b"wrong\n")

    message = fails(DAY1_ARGS)

    assert all(table.source_file in message for table in TABLES)


@pytest.mark.parametrize("row", ["r3,o3,1", "r3,o3,1,,,2018-01-01,2018-01-02,more", ""])
def test_short_or_long_row_fails_before_anything_is_written(row: str, fails: Callable[[list[str]], str]) -> None:
    # The review with the quoted line break takes lines 2 and 3, so the wrong row is the 4th one but on line 5.
    (RAW / "olist_order_reviews_dataset.csv").write_bytes(REVIEWS_CSV + f"{row}\r\n".encode())

    message = fails(DAY1_ARGS)

    assert "olist_order_reviews_dataset.csv" in message
    assert "rows without exactly 7 fields: 1, at line 5\n" in message
    assert not BRONZE.exists()


def test_only_the_first_wrong_rows_are_shown(fails: Callable[[list[str]], str]) -> None:
    (RAW / SELLERS.source_file).write_bytes(SELLERS_HEADER + b"x\n" * 7)

    assert "rows without exactly 4 fields: 7, at line 2, 3, 4, 5, 6, ...\n" in fails(DAY1_ARGS)


def test_file_that_is_not_valid_csv_fails(fails: Callable[[list[str]], str]) -> None:
    (RAW / SELLERS.source_file).write_bytes(SELLERS_HEADER + b'1,"never closed\n')

    assert f"{SELLERS.source_file}: not a valid CSV file" in fails(DAY1_ARGS)
    assert not BRONZE.exists()


@pytest.mark.parametrize("damage", [lambda path: path.unlink(), lambda path: path.write_bytes(b"changed")])
def test_raw_file_must_match_the_manifest(
    damage: Callable[[Path], None], monkeypatch: pytest.MonkeyPatch, fails: Callable[[list[str]], str]
) -> None:
    manifest = refresh_manifest()
    monkeypatch.setattr(cli, "load_manifest", lambda: manifest)
    damage(RAW / SELLERS.source_file)

    message = fails(DAY1_ARGS)

    assert SELLERS.source_file in message
    assert "olist-dw download" in message
    assert not BRONZE.exists()


def test_changed_source_needs_replace(fails: Callable[[list[str]], str], capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(DAY1_ARGS)
    before = snapshot()
    (RAW / SELLERS.source_file).write_bytes(SELLERS_CSV + b'c,"01310",sao paulo,SP\n')

    message = fails(DAY1_ARGS)
    assert SELLERS_DAY1.as_posix() in message
    assert "--replace" in message
    assert snapshot() == before

    assert cli.main([*DAY1_ARGS, "--replace"]) == 0
    assert "sellers: 3 rows, written" in capsys.readouterr().out
    assert read(SELLERS_DAY1).height == 3
    assert temporary_folders() == []


@pytest.mark.parametrize("extra_args", [[], ["--replace"]])
def test_partition_without_marker_is_never_replaced(extra_args: list[str], fails: Callable[[list[str]], str]) -> None:
    cli.main(DAY1_ARGS)
    (SELLERS_DAY1 / "_SUCCESS.json").unlink()
    before = snapshot()

    message = fails([*DAY1_ARGS, *extra_args])

    assert "incomplete" in message
    assert f'rm -r "{SELLERS_DAY1.as_posix()}"' in message
    assert snapshot() == before


def test_partition_without_data_file_needs_replace(fails: Callable[[list[str]], str]) -> None:
    cli.main(DAY1_ARGS)
    (SELLERS_DAY1 / "part-0.parquet").unlink()

    assert "incomplete" in fails(DAY1_ARGS)
    assert cli.main([*DAY1_ARGS, "--replace"]) == 0
    assert read(SELLERS_DAY1).height == 2


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_interrupted_write_leaves_nothing_behind(error: type[BaseException], monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_frame: pl.DataFrame, file: Path, **_options: str) -> None:
        file.write_bytes(b"half")
        raise error

    monkeypatch.setattr(pl.DataFrame, "write_parquet", fail)

    with pytest.raises(error):
        cli.main(DAY1_ARGS)

    assert [path for path in BRONZE.rglob("*") if path.name.startswith((".load-", "load_date="))] == []


@pytest.mark.parametrize("owner", [(pl, "read_csv"), (pl.DataFrame, "write_parquet")])
def test_polars_error_names_the_file(
    owner: tuple[object, str], monkeypatch: pytest.MonkeyPatch, fails: Callable[[list[str]], str]
) -> None:
    monkeypatch.setattr(*owner, Mock(side_effect=pl.exceptions.ComputeError("details from Polars")))

    message = fails(DAY1_ARGS)

    assert TABLES[0].source_file in message
    assert "details from Polars" in message
    assert temporary_folders() == []


def fail_to_move(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Make the renames of the given folders fail, as when another program has a file in them open."""
    rename = Path.rename

    def fake_rename(self: Path, target: Path) -> Path:
        if self.name in names:
            raise PermissionError("in use")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fake_rename)


def test_failed_replace_restores_the_old_partition(
    monkeypatch: pytest.MonkeyPatch, fails: Callable[[list[str]], str]
) -> None:
    cli.main(DAY1_ARGS)
    before = snapshot()
    (RAW / SELLERS.source_file).write_bytes(SELLERS_CSV + b'c,"01310",sao paulo,SP\n')
    fail_to_move(monkeypatch, "new")

    assert "in use" in fails([*DAY1_ARGS, "--replace"])

    assert snapshot() == before
    assert temporary_folders() == []


def test_old_partition_that_cannot_be_moved_back_is_kept(
    monkeypatch: pytest.MonkeyPatch, fails: Callable[[list[str]], str]
) -> None:
    cli.main(DAY1_ARGS)
    (RAW / SELLERS.source_file).write_bytes(SELLERS_CSV + b'c,"01310",sao paulo,SP\n')
    with monkeypatch.context() as patch:
        fail_to_move(patch, "new", "old")
        fails([*DAY1_ARGS, "--replace"])
    before = snapshot()
    leftover = BRONZE / "sellers/.load-2018-10-18"

    message = fails([*DAY1_ARGS, "--replace"])

    assert read(leftover / "old").height == 2
    assert f'mv "{leftover.as_posix()}/old" "{SELLERS_DAY1.as_posix()}"' in message
    assert snapshot() == before


def test_leftover_folder_stops_every_ingest(day2_file: Path, fails: Callable[[list[str]], str]) -> None:
    cli.main(DAY1_ARGS)
    leftover = BRONZE / "orders/.load-2018-10-18"
    (leftover / "new").mkdir(parents=True)
    before = snapshot()

    for args in (DAY1_ARGS, [*DAY1_ARGS, "--replace"], DAY2_ARGS):
        message = fails(args)
        assert f'rm -r "{leftover.as_posix()}"' in message
        assert "mv " not in message

    assert leftover.is_dir()
    assert snapshot() == before


def test_day2_adds_exactly_one_partition(day2_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(DAY1_ARGS)
    before = snapshot()
    capsys.readouterr()

    assert cli.main(DAY2_ARGS) == 0

    assert capsys.readouterr().out == "sellers: 3 rows, written\n"
    after = snapshot()
    new_files = {(SELLERS_DAY2 / name).as_posix() for name in ("part-0.parquet", "_SUCCESS.json")}
    assert after.keys() - before.keys() == new_files
    assert {name: after[name] for name in before} == before
    assert set(read(SELLERS_DAY2)["_source_file"]) == {day2_file.name}
    assert set(read(SELLERS_DAY2)["_load_date"]) == {date(2018, 10, 25)}

    assert cli.main(DAY2_ARGS) == 0
    assert capsys.readouterr().out == "sellers: 3 rows, up to date\n"
    assert snapshot() == after


def test_changed_day2_file_can_be_replaced(day2_file: Path, fails: Callable[[list[str]], str]) -> None:
    cli.main(DAY1_ARGS)
    cli.main(DAY2_ARGS)
    day2_file.write_bytes(SELLERS_CSV)

    assert "--replace" in fails(DAY2_ARGS)
    assert cli.main([*DAY2_ARGS, "--replace"]) == 0
    assert read(SELLERS_DAY2).height == 2


def test_missing_day2_file_points_to_make_day2(fails: Callable[[list[str]], str]) -> None:
    cli.main(DAY1_ARGS)

    assert "olist-dw make-day2" in fails(DAY2_ARGS)


def test_day2_needs_a_load_of_the_real_sellers(day2_file: Path, fails: Callable[[list[str]], str]) -> None:
    assert "no load of the real sellers" in fails(DAY2_ARGS)
    assert not BRONZE.exists()


@pytest.mark.parametrize("load_date", ["2018-10-17", "2018-10-18"])
@pytest.mark.parametrize("extra_args", [[], ["--replace"]])
def test_day2_must_be_after_the_real_sellers(
    load_date: str, extra_args: list[str], day2_file: Path, fails: Callable[[list[str]], str]
) -> None:
    cli.main(DAY1_ARGS)
    before = snapshot()

    message = fails(["ingest", "--load-date", load_date, "--sellers-day2", *extra_args])

    assert "after 2018-10-18" in message
    assert SELLERS.source_file in message
    assert snapshot() == before


@pytest.mark.parametrize("extra_args", [[], ["--replace"]])
def test_real_sellers_never_replace_synthetic_ones(
    extra_args: list[str], day2_file: Path, fails: Callable[[list[str]], str]
) -> None:
    cli.main(DAY1_ARGS)
    cli.main(DAY2_ARGS)
    before = snapshot()

    message = fails(["ingest", "--load-date", "2018-10-25", *extra_args])

    assert f"made from {day2_file.name}" in message
    assert snapshot() == before


def test_synthetic_sellers_never_replace_real_ones(day2_file: Path) -> None:
    """The date check already refuses this, so the rule itself is tested without it."""
    cli.main(DAY1_ARGS)
    source = ingest.Source(SELLERS, day2_file, file_sha256(day2_file))

    for replace in (False, True):
        with pytest.raises(ingest.IngestError, match=f"made from {SELLERS.source_file}"):
            ingest.load([source], BRONZE, date(2018, 10, 18), replace=replace)
