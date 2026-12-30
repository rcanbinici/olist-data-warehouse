"""Loads the rendered site in headless Chromium and checks that every chart and label is drawn.

    uv run --group site-check python scripts/check_page.py [SITE] [--loads 10]

The site is served from 127.0.0.1, and every request to another origin is blocked. The rules at the top need no browser
and have tests; the browser only measures.
"""

import argparse
import re
import sys
import threading
import time
from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from itertools import combinations
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, TypedDict

if TYPE_CHECKING:
    from playwright.sync_api import Browser, ConsoleMessage, Page, Route

SITE = Path("dashboard/_site")
CHARTS, CATEGORIES, LEGEND_ENTRIES = 4, 12, 3
CATEGORY = re.compile(r".+ · \d+\.\d%")
TOLERANCE = 1.0  # pixels, for rounding
TIMEOUT = 30_000  # milliseconds

# The dbt docs ask for two icons by the unfilled name of a template variable, which no server has. The fault is in dbt's
# own page. Only these two addresses are accepted, and only there.
DBT_DOCS_KNOWN = (
    "/dbt-docs/%7B%7B%20getIcon(item.type,%20'on')%20%7D%7D",
    "/dbt-docs/%7B%7B%20getIcon(item.type,%20'off')%20%7D%7D",
)


class Box(NamedTuple):
    left: float
    top: float
    right: float
    bottom: float


class Text(TypedDict):
    text: str
    box: Sequence[float]


class Chart(TypedDict):
    title: str
    drawn: bool
    box: Sequence[float]
    axis: list[Text]
    y_ticks: list[str]
    legend: list[Text]


class ConsoleError(NamedTuple):
    text: str
    url: str


@dataclass
class Log:
    """What the browser reported during one load."""

    javascript: list[str] = field(default_factory=list)
    console: list[ConsoleError] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)


def log_problems(log: Log, known_missing: Collection[str] = ()) -> list[str]:
    """Every error is a problem, except a file from known_missing that could not be loaded."""
    return [
        *(f"JavaScript error: {message}" for message in log.javascript),
        *(
            f"console error: {error.text} ({error.url})"
            for error in log.console
            if not (error.url in known_missing and error.text.startswith("Failed to load resource"))
        ),
        *(f"request to another origin: {url}" for url in log.blocked),
    ]


def axis_problems(chart: Chart) -> list[str]:
    outer = Box(*chart["box"])
    if not chart["axis"]:
        return [f"{chart['title']}: no axis text"]
    problems = []
    for text in chart["axis"]:
        box = Box(*text["box"])
        if box.right - box.left <= 0:
            problems.append(f"{chart['title']}: axis text {text['text']!r} has no width")
        elif (
            box.left < outer.left - TOLERANCE
            or box.top < outer.top - TOLERANCE
            or box.right > outer.right + TOLERANCE
            or box.bottom > outer.bottom + TOLERANCE
        ):
            problems.append(f"{chart['title']}: axis text {text['text']!r} is outside the chart")
    return problems


def overlap(first: Box, second: Box) -> bool:
    """True if two legend entries are on the same row and share more than the tolerance of its width."""
    shared_height = min(first.bottom, second.bottom) - max(first.top, second.top)
    lower_height = min(first.bottom - first.top, second.bottom - second.top)
    shared_width = min(first.right, second.right) - max(first.left, second.left)
    return shared_height > lower_height / 2 and shared_width > TOLERANCE


def legend_problems(charts: Sequence[Chart]) -> list[str]:
    """Only the delivery chart has a legend. A missing one is a problem too, or this rule would check nothing."""
    legend = max((chart["legend"] for chart in charts), key=len, default=[])
    problems = []
    if len(legend) < LEGEND_ENTRIES:
        problems.append(f"{len(legend)} of {LEGEND_ENTRIES} legend entries")
    for entry in legend:
        box = Box(*entry["box"])
        if box.right - box.left <= 0:
            problems.append(f"legend entry {entry['text']!r} has no width")
    for first, second in combinations(legend, 2):
        if overlap(Box(*first["box"]), Box(*second["box"])):
            problems.append(f"legend entries {first['text']!r} and {second['text']!r} overlap")
    return problems


def dashboard_problems(charts: Sequence[Chart]) -> list[str]:
    drawn = [chart for chart in charts if chart["drawn"]]
    problems = []
    if len(drawn) < CHARTS:
        problems.append(f"{len(drawn)} of {CHARTS} charts drawn")
    categories = max((sum(bool(CATEGORY.fullmatch(t)) for t in chart["y_ticks"]) for chart in drawn), default=0)
    if categories < CATEGORIES:
        problems.append(f"{categories} of {CATEGORIES} category names with their share")
    for chart in drawn:
        problems += axis_problems(chart)
    return problems + legend_problems(drawn)


# Everything below needs the browser or the server.

MEASURE = """
() => {
  const box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const all = (root, selector) => [...root.querySelectorAll(selector)].filter((e) => e.textContent.trim());
  const texts = (root, selector) => all(root, selector).map((e) => ({text: e.textContent, box: box(e)}));
  // The symbol and the text of an entry. Its invisible click area always touches the next one.
  const entry = (e) => {
    const parts = [...e.querySelectorAll('.layers, .legendtext')].map(box).filter((b) => b[2] > b[0]);
    const edge = (pick, side) => parts.length ? pick(...parts.map((b) => b[side])) : 0;
    return {text: e.textContent,
            box: [edge(Math.min, 0), edge(Math.min, 1), edge(Math.max, 2), edge(Math.max, 3)]};
  };
  return [...document.querySelectorAll('.plotly-graph-div')].map((chart, i) => ({
    title: chart.closest('.card')?.querySelector('.card-header')?.textContent.trim() ?? `chart ${i + 1}`,
    drawn: chart.checkVisibility({visibilityProperty: true, opacityProperty: true}) && chart.clientWidth > 0
      && chart.querySelector('.main-svg .trace') !== null,
    box: box(chart),
    axis: texts(chart, '.xtick text, .ytick text, .xtitle, .ytitle'),
    y_ticks: all(chart, '.ytick text').map((e) => e.textContent),
    legend: [...chart.querySelectorAll('.legend .traces')].map(entry),
  }));
}
"""

# True once the charts are drawn and nothing has moved for 20 frames in a row. It is called once per frame.
SETTLED = f"""
(count) => {{
  const charts = ({MEASURE})();
  const now = JSON.stringify(charts);
  const same = document.readyState === 'complete' && now === window.lastMeasurement;
  window.framesUnchanged = same ? window.framesUnchanged + 1 : 0;
  window.lastMeasurement = now;
  return window.framesUnchanged >= 20 && charts.filter((c) => c.drawn).length >= count;
}}
"""


class QuietHandler(SimpleHTTPRequestHandler):
    # Python reads the types from the Windows registry, where .js can be text/plain, and a module would not load.
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def serve(site: Path) -> Iterator[str]:
    """Serve the folder on a free port of this computer only, and give its origin."""
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(site))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()


@contextmanager
def fresh_page(browser: "Browser", origin: str, log: Log) -> Iterator["Page"]:
    def guard(route: "Route") -> None:
        if route.request.url.startswith(f"{origin}/"):
            route.continue_()
        else:
            log.blocked.append(route.request.url)
            route.abort()

    def on_console(message: "ConsoleMessage") -> None:
        if message.type == "error":
            log.console.append(ConsoleError(message.text, message.location.get("url", "")))

    with browser.new_context(viewport={"width": 1280, "height": 900}) as context:
        context.route("**/*", guard)
        page = context.new_page()
        page.on("console", on_console)
        page.on("pageerror", lambda error: log.javascript.append(error.message))
        yield page


def check_dashboard(browser: "Browser", origin: str, timeout: int) -> list[str]:
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    log, problems = Log(), []
    with fresh_page(browser, origin, log) as page:
        page.goto(f"{origin}/index.html")
        try:
            page.wait_for_function(SETTLED, arg=CHARTS, timeout=timeout)
        except PlaywrightTimeout:
            problems.append(f"not ready after {timeout / 1000:.0f} s")
        problems += dashboard_problems(page.evaluate(MEASURE))
    return problems + log_problems(log)


def check_dbt_docs(browser: "Browser", origin: str, timeout: int) -> list[str]:
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    log, problems = Log(), []
    with fresh_page(browser, origin, log) as page:
        page.goto(f"{origin}/dbt-docs/index.html")
        try:
            # The list starts folded, and the page of a model unfolds it down to that model.
            page.locator(".app-menu").get_by_text("olist_dw", exact=True).first.wait_for(timeout=timeout)
            page.goto(f"{origin}/dbt-docs/index.html#!/model/model.olist_dw.fact_orders")
            page.locator(".app-menu").get_by_text("fact_orders", exact=True).first.wait_for(timeout=timeout)
        except PlaywrightTimeout:
            problems.append("the model list does not show fact_orders")
    return problems + log_problems(log, [origin + path for path in DBT_DOCS_KNOWN])


def report(name: str, problems: Sequence[str], seconds: float) -> None:
    print(f"{name}: {'FAILED' if problems else 'ok'} in {seconds:.1f} s", flush=True)
    for problem in problems:
        print(f"  {problem}", flush=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the rendered site in headless Chromium.")
    parser.add_argument("site", nargs="?", type=Path, default=SITE)
    parser.add_argument("--loads", type=int, default=10, help="how often the dashboard is loaded (default: 10)")
    parser.add_argument("--timeout", type=int, default=TIMEOUT, help="milliseconds per load (default: 30000)")
    args = parser.parse_args(argv)

    # Not at the top, because the tests import this file and Playwright is in its own dependency group.
    from playwright.sync_api import sync_playwright

    passed = 0
    checks = [(f"Load {number} of {args.loads}", check_dashboard) for number in range(1, args.loads + 1)]
    checks.append(("dbt docs", check_dbt_docs))
    with serve(args.site) as origin, sync_playwright() as playwright, playwright.chromium.launch() as browser:
        for name, check in checks:
            start = time.monotonic()
            problems = check(browser, origin, args.timeout)
            report(name, problems, time.monotonic() - start)
            passed += not problems
    print(f"{passed} of {len(checks)} checks passed")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
