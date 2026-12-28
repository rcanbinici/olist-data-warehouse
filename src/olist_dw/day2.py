"""Generate the synthetic "day 2" sellers file: the real list with some moved sellers and some new ones.

Every choice is a ranking by SHA-256 instead of a random sample, so a seed gives the same bytes on every machine and
with every version of Python and its libraries.
"""

import csv
import hashlib
import io
import itertools
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from olist_dw.download import ExpectedFile, find_mismatch
from olist_dw.schemas import SELLERS

DAY2_FILE_NAME = "sellers_day2_SYNTHETIC.csv"
MOVED_PERCENT = 5
NEW_SELLERS = 30


class Day2Error(Exception):
    """A day-2 file that cannot be made, for a reason the user can act on."""


@dataclass(frozen=True)
class Seller:
    seller_id: str
    # (city, state), normalised for comparing only.
    place: tuple[str, str]
    # The text of the line, split at the first comma: the ID, and the zip code prefix, city and state.
    id_text: str
    location_text: str


@dataclass(frozen=True)
class Day2:
    text: str
    moved: int
    new: int
    rows: int


def rank(*parts: object) -> str:
    return hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()


def normalise_city(city: str) -> str:
    decomposed = unicodedata.normalize("NFKD", city)
    without_accents = "".join(character for character in decomposed if not unicodedata.combining(character))
    return " ".join(without_accents.lower().split())


def parse_sellers(text: str) -> tuple[str, list[Seller]]:
    """Return the header line and the sellers.

    The source quotes its fields inconsistently, so the original text is kept next to the parsed values. That works
    only if every row is exactly one line.
    """
    if "\r" in text:
        raise Day2Error(f"{SELLERS.source_file}: contains carriage returns, but LF line endings are expected.")
    lines = text.removesuffix("\n").split("\n")
    rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    if len(rows) != len(lines):
        raise Day2Error(
            f"{SELLERS.source_file}: {len(rows)} rows but {len(lines)} lines. Every row must be exactly one line."
        )
    sellers = []
    for number, (line, row) in enumerate(zip(lines[1:], rows[1:], strict=True), start=2):
        if len(row) != len(SELLERS.columns):
            raise Day2Error(
                f"{SELLERS.source_file}, line {number}: {len(row)} fields instead of {len(SELLERS.columns)}."
            )
        seller_id, _zip_prefix, city, state = row
        id_text, _, location_text = line.partition(",")
        sellers.append(Seller(seller_id, (normalise_city(city), state), id_text, location_text))
    return lines[0], sellers


def choose_donor(seller: Seller, sellers: Sequence[Seller], seed: int) -> Seller:
    """Choose the real seller in a different city whose location the moved seller takes."""
    candidates = [other for other in sellers if other.place != seller.place]
    if not candidates:
        raise Day2Error(f"{SELLERS.source_file}: all sellers are in the same city, so none can move.")
    return min(candidates, key=lambda other: rank(seed, "donor", seller.seller_id, other.seller_id))


def new_seller_id(number: int, taken: set[str], seed: int) -> str:
    candidates = (rank(seed, "new", number, attempt)[:32] for attempt in itertools.count())
    return next(candidate for candidate in candidates if candidate not in taken)


def make_day2(text: str, seed: int) -> Day2:
    """Build the text of the day-2 file from the text of the real sellers file."""
    header, sellers = parse_sellers(text)
    moved_count = (len(sellers) * MOVED_PERCENT + 50) // 100  # Rounded half up.
    by_rank = sorted(sellers, key=lambda seller: rank(seed, seller.seller_id))
    moved_ids = {seller.seller_id for seller in by_rank[:moved_count]}

    lines = [header]
    for seller in sellers:
        location = choose_donor(seller, sellers, seed) if seller.seller_id in moved_ids else seller
        lines.append(f"{seller.id_text},{location.location_text}")

    taken = {seller.seller_id for seller in sellers}
    for number in range(NEW_SELLERS):
        new_id = new_seller_id(number, taken, seed)
        taken.add(new_id)
        location = min(sellers, key=lambda seller: rank(seed, "location", new_id, seller.seller_id))
        lines.append(f'"{new_id}",{location.location_text}')

    return Day2("\n".join(lines) + "\n", moved=moved_count, new=NEW_SELLERS, rows=len(lines) - 1)


def write_day2(
    raw: Path, target: Path, manifest: Sequence[ExpectedFile], seed: int, *, replace: bool
) -> tuple[Day2, bool]:
    """Write the day-2 file. Return its content and whether anything was written."""
    expected = next(file for file in manifest if file.name == SELLERS.source_file)
    if problem := find_mismatch(raw, expected):
        raise Day2Error(f"{problem}\nNothing was written. Get the files with: olist-dw download")

    day2 = make_day2((raw / expected.name).read_bytes().decode("utf-8"), seed)
    content = day2.text.encode("utf-8")
    if target.exists():
        if target.read_bytes() == content:
            return day2, False
        if not replace:
            raise Day2Error(
                f"{target.as_posix()}: already exists with different content, for example from another seed. "
                "Use --replace to write it again."
            )

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    try:
        temporary.write_bytes(content)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return day2, True
