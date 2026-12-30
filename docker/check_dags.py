"""Load the DAGs as Airflow does and check them. Runs inside the image: docker/check-dags.sh.

It fails if a DAG cannot be imported, and if the reporting layer has a task on BigQuery: that layer is for DuckDB only.
"""

import sys
from collections import Counter

from airflow.dag_processing.dagbag import DagBag


def is_reporting_on_bigquery(task_id: str) -> bool:
    """Cosmos puts the tasks of a dbt target into the group dbt_<target>, for example dbt_duckdb.rpt_kpis.run."""
    group, *names = task_id.split(".")
    return group == "dbt_bigquery" and any(name.startswith("rpt_") for name in names)


def main() -> int:
    bag = DagBag("/opt/airflow/dags")
    problems = [f"{file}: import error\n{error}" for file, error in bag.import_errors.items()]
    if not bag.dags:
        problems.append("No DAG was found.")
    for dag in bag.dags.values():
        task_ids = [task.task_id for task in dag.tasks]
        groups = Counter(task_id.split(".")[0] for task_id in task_ids if task_id.startswith("dbt_"))
        counts = ", ".join(f"{group} {count}" for group, count in sorted(groups.items()))
        print(f"{dag.dag_id}: {len(task_ids)} tasks, of these {counts or 'no dbt tasks'}")
        problems += [
            f"{dag.dag_id}: {task_id} builds the reporting layer on BigQuery"
            for task_id in sorted(task_ids)
            if is_reporting_on_bigquery(task_id)
        ]
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
