"""The parts of the screenshot script that need neither a browser nor Playwright."""

import struct

import pytest
from take_screenshots import MAX_BYTES, PNG_SIGNATURE, SHOTS, Size, lineage_address, png_problems, png_size


def png(width: int, height: int, length: int = 100) -> bytes:
    """The start of a PNG file, filled up to the given length."""
    header = PNG_SIGNATURE + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height)
    return header.ljust(length, b"\0")


def test_the_size_is_read_from_the_header() -> None:
    assert png_size(png(1280, 812)) == Size(1280, 812)


@pytest.mark.parametrize("content", [b"", b"GIF89a" + bytes(30), PNG_SIGNATURE], ids=["empty", "other", "cut off"])
def test_other_content_is_refused(content: bytes) -> None:
    with pytest.raises(ValueError, match="not a PNG file"):
        png_size(content)


def test_a_picture_of_the_right_size_has_no_problems() -> None:
    assert png_problems(png(1280, 812, MAX_BYTES - 1), Size(1280, 812)) == []


def test_other_dimensions_and_too_many_bytes_are_problems() -> None:
    assert png_problems(png(1280, 900, MAX_BYTES), Size(1280, 812)) == [
        "1280 x 900 pixels instead of 1280 x 812",
        "300,000 bytes, but the limit is 300,000",
    ]


def test_the_lineage_address_selects_both_sides_of_the_model() -> None:
    address = lineage_address("fact_orders")

    # A plus sign in an address can be read as a space, so it has to be encoded.
    assert address == "/dbt-docs/index.html#!/model/model.olist_dw.fact_orders?g_v=1&g_i=%2Bfact_orders%2B"


def test_every_picture_has_its_own_file() -> None:
    assert len({shot.file for shot in SHOTS}) == len(SHOTS)
