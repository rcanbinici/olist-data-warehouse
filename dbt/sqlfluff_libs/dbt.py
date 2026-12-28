"""Stands in for dbt's own macros while sqlfluff renders the models. Only the shape of the SQL matters."""


def datediff(first_date: str, second_date: str, datepart: str) -> str:
    return f"date_diff('{datepart}', {first_date}, {second_date})"
