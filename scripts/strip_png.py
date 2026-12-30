"""Removes the metadata of PNG files in place, such as texts, camera data and records of the origin.

    uv run python scripts/strip_png.py FILE...

The compressed pixels are copied as they are, so the picture stays the same.
"""

import argparse
import struct
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# The chunks that decide how the picture looks. tRNS is the transparency.
KEEP = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"sRGB", b"gAMA", b"pHYs"}


def chunks(png: bytes) -> Iterator[tuple[bytes, bytes]]:
    """The type of every chunk, and the whole chunk with its length and checksum."""
    if not png.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG file")
    position = len(PNG_SIGNATURE)
    while position < len(png):
        if len(png) - position < 12:
            raise ValueError("the PNG file is cut off")
        length, kind = struct.unpack(">I4s", png[position : position + 8])
        end = position + 12 + length
        if end > len(png):
            raise ValueError("the PNG file is cut off")
        yield kind, png[position:end]
        position = end


def strip(png: bytes) -> bytes:
    return PNG_SIGNATURE + b"".join(chunk for kind, chunk in chunks(png) if kind in KEEP)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Remove the metadata of PNG files.")
    parser.add_argument("files", nargs="+", type=Path)
    for file in parser.parse_args(argv).files:
        png = file.read_bytes()
        try:
            removed = [kind.decode("latin-1") for kind, _ in chunks(png) if kind not in KEEP]
        except ValueError as error:
            print(f"{file.as_posix()}: {error}", file=sys.stderr)
            return 1
        if removed:
            file.write_bytes(strip(png))
        print(f"{file.as_posix()}: removed {', '.join(removed) or 'nothing'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
