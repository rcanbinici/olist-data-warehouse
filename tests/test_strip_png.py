"""The metadata of a PNG file is removed, and nothing else."""

import struct
import zlib
from pathlib import Path

import pytest
from strip_png import PNG_SIGNATURE, main, strip


def chunk(kind: bytes, data: bytes = b"") -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


HEADER = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
LOOK = [chunk(b"sRGB", b"\0"), chunk(b"gAMA", bytes(4)), chunk(b"pHYs", bytes(9))]
PIXELS = [chunk(b"IDAT", zlib.compress(b"\0\x7f")), chunk(b"IEND")]
CLEAN = b"".join([PNG_SIGNATURE, HEADER, *LOOK, *PIXELS])


@pytest.mark.parametrize("kind", [b"caBX", b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"tIME"])
def test_metadata_is_removed_and_the_rest_keeps_its_bytes(kind: bytes) -> None:
    png = b"".join([PNG_SIGNATURE, HEADER, chunk(kind, b"IDAT and other text"), *LOOK, *PIXELS])

    assert strip(png) == CLEAN


def test_a_clean_file_stays_as_it_is(capsys: pytest.CaptureFixture[str]) -> None:
    Path("a.png").write_bytes(CLEAN)

    assert main(["a.png"]) == 0
    assert Path("a.png").read_bytes() == CLEAN
    assert "removed nothing" in capsys.readouterr().out


@pytest.mark.parametrize("content", [b"GIF89a", CLEAN[:-5], CLEAN[:40]], ids=["other", "end missing", "cut off"])
def test_a_broken_file_is_refused_and_not_changed(content: bytes) -> None:
    Path("a.png").write_bytes(content)

    assert main(["a.png"]) == 1
    assert Path("a.png").read_bytes() == content
