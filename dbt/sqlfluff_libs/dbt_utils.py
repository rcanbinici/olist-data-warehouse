"""Stands in for the dbt_utils package while sqlfluff renders the models. Only the shape of the SQL matters."""

from collections.abc import Sequence


def generate_surrogate_key(field_list: Sequence[str]) -> str:
    return f"md5(concat({', '.join(field_list)}))"


def date_spine(datepart: str, start_date: str, end_date: str) -> str:
    return f"select {start_date} as date_{datepart}"
