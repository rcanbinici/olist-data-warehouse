# ADR-0006: Orchestration

Date: 2026-12-29 · Status: accepted

## Context
The pipeline is a sequence of commands: ingest, load the raw tables, and dbt. The snapshot needs one run per load date,
in order. There are two historical load dates, 2018-10-18 and 2018-10-25, and every other day has no data. DuckDB
allows one writer at a time. The quality tests must fail the pipeline on a new problem, and `dq_findings` still has to
be built, so that it can say what the problem is ([ADR-0005](0005-data-quality.md)). Everything has to run on a laptop
with Docker.

## Decision
- **One DAG, one run per load date.** The logical date is the load date and the `as_of` of the snapshot. For a cron
  string, Airflow 3 uses the scheduled time itself as the logical date. The schedule is weekly, on the Thursdays of the
  two load dates, with an end date after the second one, so nothing is ever scheduled. The runs come from a backfill.
- **A run sees only its own past.** `load-duckdb`, `load-bigquery` and `check-raw` have the option `--until`, which
  leaves out later load dates. The first run therefore builds the warehouse as it was on 2018-10-18, although bronze
  already has both dates.
- **Two environments in one image.** `olist-dw` and dbt are installed from `uv.lock` into their own virtualenv.
  Airflow's environment has only Airflow, Cosmos and the providers, with the versions from Airflow's constraints file.
- **Cosmos runs dbt, one task per model,** in local mode with the dbt of the other environment. There is one task group
  per target, because BigQuery has no snapshot, and the parameter `target` chooses between them.
- **Tests with several parents are tasks of their own.** Cosmos would otherwise run them with each parent, and a
  quality test that fails on a staging model would stop `dq_findings`.
- **A pool with one slot for DuckDB.** Every task that opens the database runs in it.
- **Its own database.** The DAG writes `data/airflow/warehouse.duckdb`. The containers do not see
  `data/warehouse.duckdb`, because only `data/raw`, `data/bronze` and `data/airflow` are mounted.
- **Freshness in every run.** On the DuckDB path, `dbt source freshness` runs after the load and checks `_ingested_at`.
- **Two retries with exponential backoff** on every task, and an e-mail when a task has failed for the last time and
  when the run has failed. Mailpit receives the messages, so no mail account is needed.
- **BigQuery only by hand.** The DAG refuses the target `bigquery` in any run that is not manual. The Google
  credentials are in a second Compose file, which is used only for these runs.
- **A small Airflow.** LocalExecutor, no Celery or Redis, and no triggerer, because no task is deferrable. Nothing
  starts by itself with Docker Desktop.

## Consequences
- **Relationship and quality tests no longer stop the marts.** In `dbt build`, a failed relationship test between
  staging models skips everything after it. In the DAG these tests are tasks at the end of their own branch, so the
  marts are built anyway. The run still fails and still sends the alerts. Tests with one parent stop what follows, as
  before.
- **An older load date cannot run again after a newer one.** The raw tables go back to the older date, but the snapshot
  keeps its newer versions, so the test that compares the snapshot with `dim_seller` fails. To rebuild the history,
  reset the DAG's database and run the backfill again. Running the latest load date again is safe.
- A backfill does not use the `max_active_runs` of the DAG; its own default is 10. The command needs `--max-active-runs
  1`, or both load dates would write into the database in turns.
- `load-bigquery --until` refuses a date that BigQuery is already past, because the sandbox cannot delete rows.
- **DuckDB runs are slow and small, BigQuery runs are faster and need more memory.** The DAG makes one dbt call per
  task. On DuckDB the pool runs them one at a time: about 11 minutes, with up to 1.8 GiB of memory for all containers
  together. That is much longer than one `dbt build`. The BigQuery tasks are not in that pool, so up to four dbt
  processes run at once (`AIRFLOW__CORE__PARALLELISM` is 4). The measured run took 5 min 23 s and up to 2,573 MiB.
- That BigQuery run made 165 query jobs and no load job. It processed 566 MiB and was billed for 1.81 GiB, mostly
  because of the minimum per query: the 125 jobs billed at exactly 10 MiB make up 1.22 GiB of the 1.81. This is the same
  as for one `dbt build`, so one task per model costs time but no extra bytes.
- `airflow dags test` registers a real run. If the DAG is not paused, the scheduler also picks up tasks of that run,
  with its own settings and against the DAG's database. The DAG has to be paused first and unpaused afterwards. The exit
  code of the command reflects the state of the run: 0 for success, 1 for a failed run.
- A failed data test is retried like any other task, although it gives the same result again.
- Cosmos 1.16.1 states no support for Airflow 3.4.1. The compatibility rests on this build and these runs, so check the
  Cosmos release notes before upgrading either of them.

## Rejected alternatives
- dbt in Airflow's environment: the two sets of dependencies would restrict each other at every upgrade.
- Cosmos in Docker mode: Airflow would need access to the Docker socket, and every model would start a container.
- CeleryExecutor: it adds a broker and workers, but all tasks run on one machine.
- One task with `dbt build`: the graph, the retries and the logs would not show which model failed.
- A daily schedule that skips days without data: almost every run would be empty.
- Loading all load dates on every run: a backfill of 2018-10-18 would already contain the sellers of 2018-10-25.
- Sharing `data/warehouse.duckdb`: a run would block the command line, and a test of the DAG would change its data.
- Webhook alerts: they need an account with an outside service, and a fresh clone would not have one.
- Retries without backoff: a cause that needs a moment to go away, such as a locked file, would use up every try.
