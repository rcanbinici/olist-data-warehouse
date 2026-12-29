"""Which olist-dw commands create the bronze partitions of a load date. Kept apart from the DAG: it needs no Airflow."""

from datetime import date

REAL_FILES_DATE = date(2018, 10, 18)
DAY2_SELLERS_DATE = date(2018, 10, 25)


def ingest_commands(load_date: date) -> list[list[str]]:
    """Return the commands in their order, or none for a date without a source. All of them can run again."""
    ingest = ["ingest", "--load-date", load_date.isoformat()]
    if load_date == REAL_FILES_DATE:
        return [["download"], ingest]  # The download only checks the files if they are already there.
    if load_date == DAY2_SELLERS_DATE:
        return [["make-day2", "--seed", "42"], [*ingest, "--sellers-day2"]]
    return []
