"""The rules of the page check, on small made-up measurements. They need neither a browser nor Playwright."""

import urllib.request
from pathlib import Path

import pytest
from check_page import DBT_DOCS_KNOWN, Chart, ConsoleError, Log, Text, dashboard_problems, log_problems, serve

LEGEND: list[Text] = [
    {"text": "one", "box": [0, 0, 100, 20]},
    {"text": "two", "box": [120, 0, 220, 20]},
    {"text": "three", "box": [240, 0, 340, 20]},
]


def chart(title: str, *, ticks: list[str] | None = None, legend: list[Text] | None = None) -> Chart:
    return {
        "title": title,
        "drawn": True,
        "box": [0, 0, 400, 300],
        "axis": [{"text": "Jan", "box": [10, 280, 40, 295]}],
        "y_ticks": ticks or ["0", "1"],
        "legend": legend or [],
    }


@pytest.fixture
def charts() -> list[Chart]:
    """A page without problems."""
    return [
        chart("GMV"),
        chart("Orders"),
        chart("Delivery", legend=list(LEGEND)),
        chart("Categories", ticks=[f"category {number} · {number}.5%" for number in range(12)]),
    ]


def test_a_complete_page_has_no_problems(charts: list[Chart]) -> None:
    assert dashboard_problems(charts) == []


def test_a_missing_chart_is_a_problem(charts: list[Chart]) -> None:
    assert dashboard_problems(charts[1:]) == ["3 of 4 charts drawn"]


def test_a_chart_that_is_not_drawn_does_not_count(charts: list[Chart]) -> None:
    charts[0]["drawn"] = False

    assert dashboard_problems(charts) == ["3 of 4 charts drawn"]


@pytest.mark.parametrize("name", ["toys", "toys 9.9%", "toys · 9%", "toys · 9.99%", " · 9.9%", "toys · 9.9% more"])
def test_a_category_without_its_share_is_a_problem(charts: list[Chart], name: str) -> None:
    charts[3]["y_ticks"][0] = name

    assert dashboard_problems(charts) == ["11 of 12 category names with their share"]


@pytest.mark.parametrize(
    "box",
    [[-5, 280, 40, 295], [380, 280, 405, 295], [10, -5, 40, 10], [10, 290, 40, 305]],
    ids=["left", "right", "top", "bottom"],
)
def test_an_axis_text_outside_the_chart_is_a_problem(charts: list[Chart], box: list[float]) -> None:
    charts[0]["axis"][0]["box"] = box

    assert dashboard_problems(charts) == ["GMV: axis text 'Jan' is outside the chart"]


def test_an_axis_text_without_width_is_a_problem(charts: list[Chart]) -> None:
    charts[0]["axis"][0]["box"] = [10, 280, 10, 295]

    assert dashboard_problems(charts) == ["GMV: axis text 'Jan' has no width"]


def test_a_chart_without_axis_texts_is_a_problem(charts: list[Chart]) -> None:
    charts[0]["axis"] = []

    assert dashboard_problems(charts) == ["GMV: no axis text"]


def test_legend_entries_that_overlap_on_one_row_are_a_problem(charts: list[Chart]) -> None:
    charts[2]["legend"][1] = {"text": "two", "box": [90, 1, 220, 21]}

    assert dashboard_problems(charts) == ["legend entries 'one' and 'two' overlap"]


def test_legend_entries_on_different_rows_do_not_overlap(charts: list[Chart]) -> None:
    # The rows of a legend can touch or share a few pixels.
    charts[2]["legend"][2] = {"text": "three", "box": [0, 18, 100, 38]}

    assert dashboard_problems(charts) == []


def test_a_missing_or_empty_legend_entry_is_a_problem(charts: list[Chart]) -> None:
    charts[2]["legend"] = [LEGEND[0], {"text": "two", "box": [0, 0, 0, 0]}]

    assert dashboard_problems(charts) == ["2 of 3 legend entries", "legend entry 'two' has no width"]


def test_every_error_of_the_browser_is_a_problem() -> None:
    log = Log(["x is not defined"], [ConsoleError("Failed to load resource: 404", "http://a/b.js")], ["https://c/d"])

    assert log_problems(log) == [
        "JavaScript error: x is not defined",
        "console error: Failed to load resource: 404 (http://a/b.js)",
        "request to another origin: https://c/d",
    ]


def test_only_the_exact_known_files_may_be_missing() -> None:
    known = [f"http://a{path}" for path in DBT_DOCS_KNOWN]
    accepted = [ConsoleError("Failed to load resource: 404", url) for url in known]
    other_file = ConsoleError("Failed to load resource: 404", f"{known[0]}x")
    other_error = ConsoleError("something else", known[0])

    problems = log_problems(Log(console=[*accepted, other_file, other_error]), known)

    assert problems == [
        f"console error: Failed to load resource: 404 ({known[0]}x)",
        f"console error: something else ({known[0]})",
    ]


def test_the_server_is_local_and_sends_scripts_as_javascript() -> None:
    Path("site").mkdir()
    Path("site/a.js").write_text("1", encoding="utf-8")

    with serve(Path("site")) as origin, urllib.request.urlopen(f"{origin}/a.js") as response:
        assert origin.startswith("http://127.0.0.1:")
        assert response.headers["Content-Type"] == "text/javascript"
