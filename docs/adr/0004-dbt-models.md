# ADR-0004: dbt models

Date: 2026-12-29 · Status: accepted

## Context
The raw tables hold strings, with one load date for every table except the sellers, which have two. The same models have
to build a star schema on DuckDB and on the BigQuery sandbox, which has no `MERGE` and where Terraform owns the
datasets. Some facts about the data shape the models:

- Every order has a new `customer_id`. The 99,441 orders belong to 96,096 people, identified by `customer_unique_id`.
- 2,961 orders have several payments and 547 have several reviews. `review_id` is not unique on its own.
- 775 orders have no items, 1 has no payment, and 8 delivered orders have no delivery date.
- 610 products have no category, and 13 products are in 2 categories without a translation.
- All orders are older than the first load of the sellers.

## Decision
- **dbt is a dependency group** that `uv sync` installs by default. CI leaves it out until a CI step runs dbt.
- **The profile is in the repository** and reads the project and the location from environment variables. A BigQuery
  query that would read more than 1 GiB fails, which guards the monthly query quota of the sandbox.
- **One schema per layer.** `generate_schema_name` returns exactly the existing names. On BigQuery the macro that
  creates a schema raises an error instead, so dbt can never create a dataset.
- **Strict casts.** A plain cast on DuckDB turns '3.7' into the integer 4 and rounds '1.005' to 1.01, so the macros
  check the text first. A view casts nothing until a query reads the column; a test therefore reads every cast column.
- **Amounts have two decimals in both databases.** On DuckDB they are `numeric(18, 2)`. BigQuery allows no precision in
  a cast, so there they are plain `NUMERIC`; the check of the text guarantees at most two decimals, and the values are
  equal.
- **Civil time.** Timestamps are `DATETIME` on BigQuery and `TIMESTAMP` on DuckDB: local time, without a time zone.
- **`dim_seller` is computed in SQL** from the load dates, so both databases get the same type-2 dimension. The first
  version of a seller is valid from 1900-01-01, which stands for the beginning of time. `valid_to` is exclusive, and
  null for the current version.
- **A snapshot next to it, on DuckDB only.** It takes one load date per run. The timestamp strategy on `_load_date`
  would see a change in every seller on every load. The check strategy compares the location, and with `updated_at` set
  to `_load_date` it writes the load date and not the run time into `dbt_valid_from`. A test checks that the snapshot
  and `dim_seller` hold the same versions.
- **Old load dates do not reach the snapshot.** Repeating 2018-10-18 after 2018-10-25 would record all 155 moved sellers
  as moving back. The input of the snapshot is empty for a load date older than the newest version.
- **Deterministic ties.** The latest review of an order is the one with the latest answer time, then the higher
  `review_id`. The latest location of a customer comes from the order with the latest purchase time, then the higher
  `order_id`. The creation date of a review would leave 31 orders with tied reviews and different scores.
- **Missing values are visible.** A product without a category gets `unknown`, and a category without a translation
  keeps its Portuguese name. An order without items has totals of 0; the order without a payment has a null payment
  total.
- **Natural keys, except for sellers.** Only `dim_seller` has several rows per ID, so only it needs a surrogate key.
  Date keys are dates.
- **sqlfluff without dbt.** The hook runs in its own environment. It uses the dbt stand-ins of sqlfluff, reads our
  macros from `dbt/macros`, and finds small stand-ins for `target`, `adapter`, `dbt` and `dbt_utils` in
  `dbt/sqlfluff_libs`. It lints the DuckDB version of the SQL. The snapshot is defined in YAML, because sqlfluff cannot
  read the `snapshot` tag.

## Consequences
- dbt forces two downgrades in the lock file: protobuf from 7.37.1 to 6.33.6, because dbt requires a version below 7,
  and python-dateutil from 4.0.0 to 2.9.0.post0, because metricflow requires a version below 2.10 and dbt-common one
  below 3.0. All tests and a live `check-raw` against BigQuery passed with them.
- On a fresh database the snapshot has to run once per load date, in order, before `dbt build`. A build without these
  runs records only the earliest load date, so the test that compares the snapshot with `dim_seller` fails. Running the
  snapshot for the later load dates and building again repairs it.
- No real order is younger than the day-2 load, so every item refers to the first version of its seller.
- SQL that differs between the databases is only in macros. sqlfluff does not see the BigQuery side of them.
- The marts on BigQuery are replaced by every build, and every build uses up about 47 MiB of the lifetime storage. Views
  and tables expire after 60 days.

## Rejected alternatives
- dbt as a main dependency: the `olist-dw` package does not import it.
- A profile in `~/.dbt`: a fresh clone would not run without a file that is not in the repository.
- dbt's default schema names: `olist_staging_marts` would be a new dataset outside Terraform.
- History only in the snapshot: BigQuery would have no seller history, and the snapshot cannot be rebuilt in one run.
- `customer_id` as the customer: every customer would have exactly one order, so nobody would ever come back.
- A payments fact: no planned question needs single payments, and the total per order is in `fact_orders`.
- No packages: `dbt_utils` has tested macros for the date spine, the hashed key and the test for combined keys.
- Lenient casts (`try_cast`, `safe_cast`): a wrong value would become null without anyone noticing.
