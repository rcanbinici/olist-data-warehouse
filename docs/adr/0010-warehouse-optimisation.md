# ADR-0010: Partitioning and clustering on BigQuery

Date: 2026-12-30 · Status: accepted

## Context
Without a layout, BigQuery reads the needed columns of a table completely, whatever a query filters on. Partitions and
clustering let it skip rows. Both have to fit the queries that read the marts, and two facts limit the choice:

- **The sandbox deletes a partition 60 days after its date.** That is why the raw tables have none
  ([ADR-0003](0003-raw-tables.md)). A partition of 2017 by date would be gone at once.
- **The facts are small:** 21.3 MB and 17.8 MB before this change.

The dashboard reads DuckDB and never BigQuery ([ADR-0007](0007-serving.md)). So the upstream queries here are the ones
that an analyst would run on the BigQuery marts. Five queries in `dbt/analyses/` stand for them. They ask the questions
of the reporting layer, mostly for a shorter time.

## Decision
- **Both facts are partitioned by a range of integers.** Google documents that [integer-range partitioned tables don't
  support partition expiration](https://docs.cloud.google.com/bigquery/docs/managing-partitioned-tables). It does not
  say what such a table gets in a dataset with default expirations for tables and for partitions, as ours have. The real
  tables showed it: no partition expiration, and the usual table expiration of 60 days. Every build creates the marts
  again, so that is not new.
- **The column is `purchase_month_key`,** the purchase month as an integer: 201801. It is in both facts and in both
  databases, so the marts keep one schema. Almost every question is about a period, and the number is readable in a
  query.
- **The range is 201601 to 202012,** the years of `dim_date`. Months without orders and numbers such as 201613 take no
  partition. `fact_orders` has 25 partitions and `fact_order_items` 24; the limit of BigQuery is 10,000.
- **A test guards the range.** BigQuery puts a value outside it into the partition `__UNPARTITIONED__`, without an
  error. The range and the test read the same two variables in `dbt_project.yml`. Other tests check that the key is
  never null and that it matches the purchase date.
- **`fact_orders` is clustered by `purchase_date_key`, then `customer_unique_id`.** Every query on orders filters on the
  date. The delivery by state joins the customer, and the headline numbers and the repeat customers group by it.
- **`fact_order_items` is clustered by `seller_key`, then `product_id`.** The seller ranking joins the first and the
  category mix the second.
- **BigQuery only.** The macro `fact_layout` sets the configuration for that target. On DuckDB the SQL of the two facts
  has one more column and is otherwise the same.
- **The reporting layer does not filter on the month key.** It runs on DuckDB, which has no partitions, and its window
  holds 99.6% of the orders.

## Measurement
Measured on 2026-12-30 with `scripts/measure_bigquery.py`, on the full dataset and without the query cache. "Before" is
the state without partitions and clustering. "After" has two forms of each query: with a filter on the purchase date
only, and with a filter on the month key as well. `revenue_of_some_sellers` has no filter on the time, so its two forms
are the same.

Bytes processed:

| Query | Before | After, date only | After, date and month key |
|---|---:|---:|---:|
| `monthly_gmv_2018`: 8 months | 5,069,845 | 2,752,318 | 3,184,246 |
| `delivery_by_state_2018_q1`: 3 months, joins `dim_customer` | 11,259,519 | 5,274,911 | 5,444,575 |
| `seller_ranking_2018_05`: 1 month of both facts | 15,855,567 | 1,316,291 | 1,434,675 |
| `gmv_reporting_window`: 20 months, the control | 5,069,845 | 5,052,113 | 5,844,849 |
| `revenue_of_some_sellers`: a range of `seller_key` | 5,632,500 | 5,632,100 | 5,632,100 |

Bytes billed, and the estimate of a dry run after the change:

| Query | Billed before | Billed after, both forms | Estimate, date only | Estimate, date and month key |
|---|---:|---:|---:|---:|
| `monthly_gmv_2018` | 10,485,760 | 10,485,760 | 5,069,845 | 3,184,246 |
| `delivery_by_state_2018_q1` | 20,971,520 | 20,971,520 | 11,259,519 | 5,444,575 |
| `seller_ranking_2018_05` | 31,457,280 | 31,457,280 | 15,855,567 | 1,434,675 |
| `gmv_reporting_window` | 10,485,760 | 10,485,760 | 5,069,845 | 5,844,849 |
| `revenue_of_some_sellers` | 10,485,760 | 10,485,760 | 5,632,500 | 5,632,500 |

Size of the facts, from `INFORMATION_SCHEMA.PARTITIONS`:

| Table | Rows | Bytes before | Bytes after | Partitions | Largest partition |
|---|---:|---:|---:|---:|---:|
| `fact_orders` | 99,441 | 21,285,305 | 22,080,833 | 25 | 1,674,093 (201711) |
| `fact_order_items` | 112,650 | 17,798,700 | 18,699,900 | 24 | 1,438,390 (201711) |

### What it shows
- **Partitions by month work.** With the filter on the month key, the ranking of one month processes 91% less than
  before, and the eight months of 2018 process 37% less.
- **The date filter alone skips the other months, too.** With it the two queries process 92% and 46% less, because they
  do not read the month key. We did not expect this. It also happens on `fact_order_items`, which is not clustered by
  the date. Our explanation is that each partition holds the dates of one month only and BigQuery knows the smallest and
  largest date of each storage block. The [documentation](https://docs.cloud.google.com/bigquery/docs/clustered-tables)
  describes this for clustered and partitioning columns only, so nobody should rely on it for the items.
- **The filter on the month key makes the saving known before the query runs.** With the date only, the estimate is
  still the whole table. A limit such as `maximum_bytes_billed` is [checked against the
  estimate](https://docs.cloud.google.com/bigquery/docs/best-practices-costs), so a cheap query could fail. The filter
  is not free: it reads 8 more bytes per row. That is why the control processes 15% more with it than before.
- **A join does not carry the filter.** A query on both facts has to filter both, as `seller_ranking_2018_05` does.

### What it does not show
- **No cost is saved.** BigQuery bills [at least 10 MB per table](https://cloud.google.com/bigquery/pricing) that a
  query reads, and none of the five reads more than that from one table. The billed bytes are the same before and after.
- **No gain from clustering.** `revenue_of_some_sellers` saves 400 bytes. These are the 8 items of the three smallest
  months, none of them from one of these sellers, so it is a result of the partitions. BigQuery skips whole blocks, and
  the result fits one block per partition: the largest has 1.7 MB. Google expects a benefit for
  [tables or partitions over 64 MB](https://docs.cloud.google.com/bigquery/docs/clustered-tables).
- **The seller ranking and the category mix would not read less through clustering at any size.** They join on
  the seller and the product but do not filter on them. A query for one seller would.
- **Nothing about speed.** We did not measure it, and at this size the difference would be noise.

## At the scale of a real shop
With 1,000 times the orders, `fact_orders` would have about 22 GB and a month about 1 GB:

- The billed bytes would follow the processed bytes, because the minimum would no longer matter.
- A partition would have many blocks, so the clustering could skip some of them: single days in the orders, single
  sellers in the items.
- With a billing account, partitions would not expire by default. The facts would then be partitioned by month on
  `purchase_date_key` itself. The date filter would be enough, and the extra column could go.
- The models would be incremental and replace only the latest months, instead of writing every partition in every build.
- `require_partition_filter` would refuse a query that reads all years by mistake.

## Consequences
- A change of the partitions or of the clustering cannot replace a table. dbt drops it and creates it again, and logs
  "Hard refreshing" in its debug log. This change dropped each fact once; the next build replaced `fact_orders` without
  a drop. If the creation fails after a drop, the table is missing until the next good build.
- An order from 2021 or later makes the test of the range fail. The range then has to grow in `dbt_project.yml`, which
  drops the facts once more. `dim_date` has to grow as well.
- The new column adds 8 bytes per row, 1.7 MB in both facts together.

## Rejected alternatives
- **Partitions by date, by month or by day:** the sandbox deletes them, because all orders are older than 60 days.
- **No partitions:** the billed bytes would be the same today, but every query would read all years, and the layout
  would not suit a larger shop.
- **Partitioned raw tables:** they are loaded once and have one or two load dates. The staging models read them
  completely, and a new layout would cost another load of about 88 MiB of the lifetime storage.
- **Partitioned or clustered dimensions:** the largest, `dim_customer`, has 5.5 MB, and the queries read the dimensions
  completely for a join.
- **Months since January 2016 (0, 1, 2, ...) as the key:** no gaps in the range, but nobody can read it in a query.
- **`order_status` as a clustering column:** 97% of the orders are delivered, and the usual filter removes 1.2%.
- **`order_id` as a clustering column:** both facts are joined on it in bulk, and almost no query looks for one order.
- **`require_partition_filter` now:** the tests read whole tables and would have to work around it.
