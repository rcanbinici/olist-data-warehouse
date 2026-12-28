import csv
import hashlib
from pathlib import Path

import pytest

from olist_dw import cli
from olist_dw.day2 import NEW_SELLERS, Day2Error, make_day2, normalise_city, rank
from olist_dw.download import ExpectedFile, file_sha256
from olist_dw.schemas import SELLERS

RAW = Path("data/raw/olist")
TARGET = Path("data/raw/synthetic/sellers_day2_SYNTHETIC.csv")
HEADER = '"seller_id","seller_zip_code_prefix","seller_city","seller_state"'
LOCATIONS = [
    '"01310",sao paulo,SP',
    '"01311",São  Paulo,SP',
    '"20031",rio de janeiro,RJ',
    '"93310","novo hamburgo, rio grande do sul, brasil",RS',
]


def seller_id(number: int) -> str:
    return hashlib.sha256(str(number).encode()).hexdigest()[:32]


def sellers_text(count: int = 110) -> str:
    # The IDs are quoted in some rows only, as in the real file.
    ids = (f'"{seller_id(number)}"' if number % 2 else seller_id(number) for number in range(count))
    rows = [f"{text},{LOCATIONS[number % len(LOCATIONS)]}" for number, text in enumerate(ids)]
    return "\n".join([HEADER, *rows]) + "\n"


def parse(text: str) -> list[list[str]]:
    return list(csv.reader(text.splitlines()))[1:]


@pytest.fixture
def raw_file(monkeypatch: pytest.MonkeyPatch) -> Path:
    RAW.mkdir(parents=True)
    path = RAW / SELLERS.source_file
    path.write_bytes(sellers_text().encode())
    manifest = [ExpectedFile(path.name, path.stat().st_size, file_sha256(path))]
    monkeypatch.setattr(cli, "load_manifest", lambda: manifest)
    return path


def test_same_seed_gives_the_same_text_and_another_seed_does_not() -> None:
    assert make_day2(sellers_text(), 42) == make_day2(sellers_text(), 42)
    assert make_day2(sellers_text(), 42).text != make_day2(sellers_text(), 43).text


def test_result_is_pinned() -> None:
    """A change of this checksum means that everyone's day-2 file changes."""
    digest = hashlib.sha256(make_day2(sellers_text(), 42).text.encode()).digest()

    assert digest[:4].hex() == "2008f72b"


@pytest.mark.parametrize(("count", "moved"), [(110, 6), (109, 5), (100, 5)])
def test_counts(count: int, moved: int) -> None:
    text = sellers_text(count)
    day2 = make_day2(text, 42)

    before, after = text.splitlines(), day2.text.splitlines()

    assert (day2.moved, day2.new, day2.rows) == (moved, NEW_SELLERS, count + NEW_SELLERS)
    assert len(after) - 1 == day2.rows
    assert sum(old != new for old, new in zip(before, after, strict=False)) == moved


def test_existing_sellers_keep_their_order_and_movers_change_city() -> None:
    text = sellers_text()
    before, after = parse(text), parse(make_day2(text, 42).text)
    real_locations = {tuple(row[1:]) for row in before}

    assert [row[0] for row in after[: len(before)]] == [row[0] for row in before]
    assert {tuple(row[1:]) for row in after} <= real_locations
    for old, new in zip(before, after, strict=False):
        if old != new:
            assert (normalise_city(old[2]), old[3]) != (normalise_city(new[2]), new[3])


def test_new_ids_look_real_and_never_collide() -> None:
    first_choice = rank(42, "new", 0, 0)[:32]
    text = sellers_text() + f'{first_choice},"01310",sao paulo,SP\n'

    ids = [row[0] for row in parse(make_day2(text, 42).text)]

    assert ids.count(first_choice) == 1
    assert len(set(ids)) == len(ids)
    assert all(len(new_id) == 32 and set(new_id) <= set("0123456789abcdef") for new_id in ids[-NEW_SELLERS:])


def test_city_names_are_compared_without_case_accents_and_extra_spaces() -> None:
    assert normalise_city("  São   PAULO ") == "sao paulo"


def test_sellers_in_one_city_cannot_move() -> None:
    rows = [f"{seller_id(number)},{LOCATIONS[number % 2]}" for number in range(20)]

    with pytest.raises(Day2Error, match="same city"):
        make_day2("\n".join([HEADER, *rows]) + "\n", 42)


def test_row_on_several_lines_is_refused() -> None:
    with pytest.raises(Day2Error, match="4 rows but 5 lines"):
        make_day2(sellers_text(2) + 'x,"01310","sao\npaulo",SP\n', 42)


def test_carriage_returns_are_refused() -> None:
    with pytest.raises(Day2Error, match="LF line endings"):
        make_day2(sellers_text().replace("\n", "\r\n"), 42)


@pytest.mark.parametrize(("row", "fields"), [('x,"01310",sao paulo', 3), ('x,"01310",sao paulo,SP,more', 5)])
def test_row_with_a_wrong_number_of_fields_is_refused(row: str, fields: int) -> None:
    with pytest.raises(Day2Error, match=f"line 4: {fields} fields instead of 4"):
        make_day2(sellers_text(2) + f"{row}\n", 42)


def test_command_is_idempotent(raw_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["make-day2"]) == 0
    assert capsys.readouterr().out == f"{TARGET.as_posix()}: 140 rows, 6 moved, 30 new, written\n"
    content, modified = TARGET.read_bytes(), TARGET.stat().st_mtime_ns

    assert cli.main(["make-day2", "--seed", "42"]) == 0
    assert "up to date" in capsys.readouterr().out
    assert (TARGET.read_bytes(), TARGET.stat().st_mtime_ns) == (content, modified)
    assert b"\r" not in content
    assert content.startswith(HEADER.encode())
    assert list(TARGET.parent.iterdir()) == [TARGET]


def test_different_content_needs_replace(raw_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["make-day2"])
    content = TARGET.read_bytes()

    assert cli.main(["make-day2", "--seed", "7"]) == 1
    assert "--replace" in capsys.readouterr().err
    assert TARGET.read_bytes() == content

    assert cli.main(["make-day2", "--seed", "7", "--replace"]) == 0
    assert TARGET.read_bytes() != content


def test_raw_file_must_match_the_manifest(raw_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    raw_file.write_bytes(b"changed")

    assert cli.main(["make-day2"]) == 1
    assert "olist-dw download" in capsys.readouterr().err
    assert not TARGET.parent.exists()
