"""The mapping of load dates to commands. The DAG itself is tested in the Airflow container."""

from datetime import date

import pytest
from olist_ingest import ingest_commands

from olist_dw.cli import build_parser


def test_the_first_load_date_ingests_the_real_files() -> None:
    assert ingest_commands(date(2018, 10, 18)) == [["download"], ["ingest", "--load-date", "2018-10-18"]]


def test_the_second_load_date_ingests_the_synthetic_sellers() -> None:
    assert ingest_commands(date(2018, 10, 25)) == [
        ["make-day2", "--seed", "42"],
        ["ingest", "--load-date", "2018-10-25", "--sellers-day2"],
    ]


@pytest.mark.parametrize("load_date", [date(2018, 10, 17), date(2018, 10, 24), date(2018, 11, 1)])
def test_other_dates_have_no_source(load_date: date) -> None:
    assert ingest_commands(load_date) == []


@pytest.mark.parametrize("load_date", [date(2018, 10, 18), date(2018, 10, 25)])
def test_the_command_line_accepts_every_command(load_date: date) -> None:
    for command in ingest_commands(load_date):
        assert build_parser().parse_args(command).command == command[0]
