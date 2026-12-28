"""Stands in for dbt's adapter while sqlfluff renders the models."""


def get_relation(database: str, schema: str, identifier: str) -> str:
    return f"{schema}.{identifier}"
