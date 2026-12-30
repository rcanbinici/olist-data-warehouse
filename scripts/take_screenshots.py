"""Takes the screenshots of the README from the built site: the dashboard and the dbt lineage graph of fact_orders.

    uv run --group site-check python scripts/take_screenshots.py [SITE] [--output docs/images]

The site is served as in check_page.py, and every request to another origin is blocked. The same site gives the same
pictures on the same computer; the site uses the fonts of the system, so another computer can give other ones.
"""

import argparse
import struct
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import quote

from check_page import CHARTS, DBT_DOCS_KNOWN, SETTLED, SITE, TIMEOUT, Log, fresh_page, log_problems, serve

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page

OUTPUT = Path("docs/images")
MAX_BYTES = 300_000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MODEL = "fact_orders"


class Size(NamedTuple):
    width: int
    height: int


@dataclass(frozen=True)
class Shot:
    file: str
    address: str
    viewport: Size
    element: str  # the part of the page in the picture
    size: Size  # of the picture
    wait: Callable[["Page", int], None]
    known_missing: Sequence[str] = ()


def lineage_address(model: str) -> str:
    """The page of a model with its lineage graph open: everything before and after the model."""
    return f"/dbt-docs/index.html#!/model/model.olist_dw.{model}?g_v=1&g_i={quote(f'+{model}+')}"


def png_size(png: bytes) -> Size:
    """The width and the height are the first two numbers of the first chunk."""
    if not png.startswith(PNG_SIGNATURE) or len(png) < 24:
        raise ValueError("not a PNG file")
    return Size(*struct.unpack(">II", png[16:24]))


def png_problems(png: bytes, expected: Size) -> list[str]:
    problems = []
    if (size := png_size(png)) != expected:
        problems.append(f"{size.width} x {size.height} pixels instead of {expected.width} x {expected.height}")
    if len(png) >= MAX_BYTES:
        problems.append(f"{len(png):,} bytes, but the limit is {MAX_BYTES:,}")
    return problems


# Everything below needs the browser.


def wait_for_dashboard(page: "Page", timeout: int) -> None:
    page.wait_for_function(SETTLED, arg=CHARTS, timeout=timeout)


# True once something is drawn on one of the layers of the graph.
GRAPH_DRAWN = """
() => [...document.querySelectorAll('#graph-viz-wrapper canvas')].some((canvas) => canvas.width > 0 && canvas.height > 0
  && canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.some((value) => value > 0))
"""


def wait_for_lineage(page: "Page", timeout: int) -> None:
    page.wait_for_function(GRAPH_DRAWN, timeout=timeout)


def stable_picture(page: "Page", element: str, attempts: int = 40) -> bytes:
    """The picture once four in a row are the same. The lineage graph is a canvas and does not say when it is ready."""
    last, same = b"", 1
    for _ in range(attempts):
        current = page.locator(element).screenshot(animations="disabled")
        same = same + 1 if current == last else 1
        if same == 4:
            return current
        last = current
        page.wait_for_timeout(250)
    raise TimeoutError("the page does not stop changing")


SHOTS = (
    # The height ends the picture after the first two charts.
    Shot("dashboard.png", "/index.html", Size(1280, 812), "html", Size(1280, 812), wait_for_dashboard),
    Shot(
        "lineage-fact-orders.png",
        lineage_address(MODEL),
        Size(1280, 720),
        ".launcher-window",
        Size(1240, 680),
        wait_for_lineage,
        DBT_DOCS_KNOWN,
    ),
)


def take(browser: "Browser", origin: str, shot: Shot, output: Path, timeout: int) -> list[str]:
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    log = Log()
    with fresh_page(browser, origin, log) as page:
        page.set_viewport_size({"width": shot.viewport.width, "height": shot.viewport.height})
        page.goto(origin + shot.address)
        try:
            shot.wait(page, timeout)
            png = stable_picture(page, shot.element)
        except (PlaywrightTimeout, TimeoutError) as error:
            return [f"not ready: {error}", *log_problems(log, [origin + path for path in shot.known_missing])]
    problems = log_problems(log, [origin + path for path in shot.known_missing]) + png_problems(png, shot.size)
    # A picture with a problem is not written, so the last good one stays.
    if not problems:
        output.mkdir(parents=True, exist_ok=True)
        (output / shot.file).write_bytes(png)
        print(f"{(output / shot.file).as_posix()}: {len(png):,} bytes")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Take the screenshots of the README from the built site.")
    parser.add_argument("site", nargs="?", type=Path, default=SITE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--timeout", type=int, default=TIMEOUT, help="milliseconds per page (default: 30000)")
    args = parser.parse_args(argv)

    # Not at the top, because the tests import this file and Playwright is in its own dependency group.
    from playwright.sync_api import sync_playwright

    failed = False
    with serve(args.site) as origin, sync_playwright() as playwright, playwright.chromium.launch() as browser:
        for shot in SHOTS:
            for problem in take(browser, origin, shot, args.output, args.timeout):
                failed = True
                print(f"{shot.file}: {problem}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
