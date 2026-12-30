"""The whole pipeline for one load date: ingest, load the raw tables, and dbt with one task per model.

The logical date of a run is its load date. docs/running.md#airflow explains the backfill, the alerts and
the manual BigQuery run.
"""

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from airflow.providers.smtp.notifications.smtp import SmtpNotifier
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Param, TriggerRule, task
from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
from cosmos import DbtTaskGroup, ExecutionConfig, ProfileConfig, ProjectConfig, RenderConfig
from cosmos.constants import InvocationMode, LoadMode, TestBehavior
from olist_ingest import ingest_commands

HOME = Path("/opt/olist")
OLIST_DW = HOME / "venv/bin/olist-dw"
DBT = HOME / "venv/bin/dbt"
DBT_PROJECT = HOME / "dbt"

# DuckDB has one writer. This pool has one slot, and every task that opens the database runs in it.
DUCKDB_POOL = "duckdb"

ALERT_ADDRESSES = {"from_email": "airflow@olist-dw.local", "to": "data-team@olist-dw.local"}

task_alert = SmtpNotifier(
    **ALERT_ADDRESSES,
    subject="[olist-dw] Task {{ ti.task_id }} failed for load date {{ ds }}",
    html_content=(
        "<p>The last try failed.</p>"
        "<ul><li>DAG: {{ dag.dag_id }}</li><li>Task: {{ ti.task_id }}</li><li>Load date: {{ ds }}</li>"
        "<li>Try: {{ ti.try_number }} of {{ ti.max_tries + 1 }}</li></ul>"
        '<p><a href="{{ ti.log_url }}">Open the log</a></p>'
    ),
)

# Airflow gives this callback the task that finished last, which need not be the one that failed.
run_alert = SmtpNotifier(
    **ALERT_ADDRESSES,
    subject="[olist-dw] Run {{ run_id }} failed",
    html_content=(
        "<p>The run failed. Every failed task has its own message.</p>"
        "<ul><li>DAG: {{ dag.dag_id }}</li><li>Run: {{ run_id }}</li><li>Load date: {{ ds }}</li>"
        "<li>Reason: {{ reason }}</li><li>Last task: {{ ti.task_id }}, try {{ ti.try_number }}</li></ul>"
        '<p><a href="{{ ti.log_url }}">Open the log of the last task</a></p>'
    ),
)


def dbt_models(target: str, operator_args: dict[str, object]) -> DbtTaskGroup:
    """One task per model, snapshot and set of tests. The graph is built per target: only DuckDB has the snapshot."""
    return DbtTaskGroup(
        group_id=f"dbt_{target}",
        # The packages are in the image.
        project_config=ProjectConfig(DBT_PROJECT, install_dbt_deps=False),
        profile_config=ProfileConfig(
            profile_name="olist_dw", target_name=target, profiles_yml_filepath=DBT_PROJECT / "profiles.yml"
        ),
        execution_config=ExecutionConfig(dbt_executable_path=DBT, invocation_mode=InvocationMode.SUBPROCESS),
        render_config=RenderConfig(
            dbt_executable_path=DBT,
            load_method=LoadMode.DBT_LS,
            invocation_mode=InvocationMode.SUBPROCESS,
            test_behavior=TestBehavior.AFTER_EACH,
            # A test with several parents runs after all of them. Without this, the quality tests would run with their
            # staging model, and a new problem would stop dq_findings, which has to report it.
            should_detach_multiple_parents_tests=True,
            emit_datasets=False,
        ),
        operator_args={"vars": {"as_of": "{{ ds }}"}, **operator_args},
    )


with DAG(
    dag_id="olist_pipeline",
    description="Olist: bronze, raw tables and dbt models for one load date",
    doc_md=__doc__,
    # Every Thursday, the weekday of both load dates. For a cron string, the logical date is the scheduled time itself.
    schedule="0 0 * * 4",
    start_date=datetime(2018, 10, 18, tzinfo=UTC),
    # The end of the day, so that a manual run can still use the last load date: two runs cannot share a logical date.
    end_date=datetime(2018, 10, 25, 23, 59, 59, tzinfo=UTC),
    catchup=False,
    max_active_runs=1,
    # Nothing is ever scheduled after the end date, so the DAG does not have to start paused.
    is_paused_upon_creation=False,
    default_args={
        "retries": 2,
        "retry_delay": timedelta(seconds=20),
        "retry_exponential_backoff": 2,
        "on_failure_callback": task_alert,
    },
    on_failure_callback=run_alert,
    params={
        "target": Param("duckdb", enum=["duckdb", "bigquery"], description="bigquery works in manual runs only"),
        "fail_first_try": Param(False, type="boolean", description="Demo: check_raw fails on its first try"),
        "fail_always": Param(False, type="boolean", description="Demo: check_raw fails on every try"),
    },
    tags=["olist"],
):

    @task
    def ingest(ds: str) -> None:
        """Create the bronze partitions of the load date, or do nothing if they exist."""
        commands = ingest_commands(datetime.fromisoformat(ds).date())
        if not commands:
            raise AirflowSkipException(f"There is no source for {ds}.")
        for command in commands:
            subprocess.run([OLIST_DW, *command], cwd=HOME, check=True)

    @task.branch(trigger_rule=TriggerRule.NONE_FAILED)
    def choose_target(params: dict[str, object], dag_run: object) -> str:
        if params["target"] == "bigquery" and dag_run.run_type != "manual":
            raise AirflowFailException("The target bigquery is only for manual runs.")
        return f"load_{params['target']}"

    load_duckdb = BashOperator(
        task_id="load_duckdb",
        bash_command=f"{OLIST_DW} load-duckdb --until {{{{ ds }}}}",
        cwd=str(HOME),
        pool=DUCKDB_POOL,
    )
    # The demo parameters act here, because this task only reads: a failure leaves nothing half done.
    check_raw = BashOperator(
        task_id="check_raw",
        bash_command=(
            "{% if params.fail_always or (params.fail_first_try and ti.try_number == 1) %}"
            "echo 'Failing on purpose: a demo parameter is set.'; exit 1\n"
            "{% endif %}"
            f"{OLIST_DW} check-raw --skip-bigquery --until {{{{ ds }}}}"
        ),
        cwd=str(HOME),
        pool=DUCKDB_POOL,
    )
    # Reads _ingested_at, so it says whether the load of this run really wrote the raw tables.
    source_freshness = BashOperator(
        task_id="source_freshness",
        bash_command=f"{DBT} source freshness --project-dir dbt --profiles-dir dbt --target duckdb",
        cwd=str(HOME),
        env={"DBT_TARGET_PATH": "/tmp/dbt-freshness", "DBT_LOG_PATH": "/tmp/dbt-freshness"},
        append_env=True,
        pool=DUCKDB_POOL,
    )
    # load-bigquery compares the row counts and checksums itself, so this path needs no check_raw.
    load_bigquery = BashOperator(
        task_id="load_bigquery",
        bash_command=f"{OLIST_DW} load-bigquery --until {{{{ ds }}}}",
        cwd=str(HOME),
    )

    target = choose_target()
    ingest() >> target >> [load_duckdb, load_bigquery]
    load_duckdb >> check_raw >> source_freshness >> dbt_models("duckdb", {"pool": DUCKDB_POOL})
    load_bigquery >> dbt_models("bigquery", {})
