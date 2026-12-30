# ADR-0007: Serving

Date: 2026-12-29 · Status: accepted · Replaces the choice of Evidence in [ADR-0001](0001-tech-stack.md)

## Context
The dashboard answers five business questions and has to work as static files, without a login, a server or a running
database. [ADR-0001](0001-tech-stack.md) chose Evidence for it. Since then Evidence has a new product line, and its own
sources say this:

- The [migration guide](https://docs.evidence.dev/migration-guide.md) calls the earlier version "legacy" and describes
  it as a static website generator. Its latest release on [npm](https://www.npmjs.com/package/@evidence-dev/evidence) is
  40.1.8 of 2026-02-06. No page that we found says whether it is still maintained.
- Its successor, Evidence Core, is self-hosted as a server: the Docker image runs `evidence serve`. The
  [self-hosting page](https://docs.evidence.dev/self-host.md) says that "self-hosted sites are protected by HTTP Basic
  Auth". `EVIDENCE_AUTH_DISABLED=true` turns it off, for "trusted private networks".
- The [start page](https://docs.evidence.dev/index.md) says that Evidence Core "builds to a static site", but the
  [command reference](https://docs.evidence.dev/cli/commands.md) has no command for it.

Tables in the BigQuery sandbox expire after 60 days, so the dashboard cannot depend on them.

## Decision
- **Quarto renders the dashboard** (`format: dashboard`) with Python and Plotly to static HTML. There is no Shiny and no
  server, and the page opens from disk.
- **The metrics are defined in dbt.** The layer `reporting` has one table per question and one for the headline
  numbers, with descriptions and tests. The dashboard only formats them. Three tests tie the tables together: the months
  sum to the total GMV, the category shares to 1 and the customer groups to all customers.
- **DuckDB only.** The reporting layer is disabled on BigQuery, like the snapshot. No table there would have a reader.
- **CSV files in between, committed.** `olist-dw export-reporting` writes the reporting tables and `dq_findings` to
  `dashboard/data/`. The same data gives the same bytes: the rows are sorted, and floating-point numbers have six
  decimals. A change of a metric is visible in the diff, and rendering needs no warehouse. The files hold aggregates
  only, without customer or order IDs.
- **One window: purchases from 2017-01-01 to 2018-08-31.** The months outside it have between 1 and 324 orders and would
  look like a collapse of the business. The two dates are variables in `dbt_project.yml`.
- **One definition per term,** in a macro if several models need it:
  - A valid order is not canceled or unavailable. Every metric counts only valid orders.
  - GMV is items plus freight. Merchandise revenue, for sellers and categories, is items only.
  - The on-time rate is the share of delivered orders that arrived on or before the estimated day. It compares days, not
    times, because the estimate is a day.
  - A customer is a `customer_unique_id`. A seller is a `seller_id`, with all its versions together.
- **The estimate is shown next to the on-time rate.** AM, AP, RO and AC have the highest on-time rates although their
  median delivery takes 18 to 26 days, because the customers were told 38 to 48. AL, MA, SE, CE and PI are slow and
  late.
- **One scrolling page, no tabs.** Quarto hides inactive tabs with `display: none !important`, so Plotly sizes a chart
  that is drawn there against zero width. A resize event, a redraw and CSS overrides did not fix it cleanly. On one page
  no chart is in an inactive tab.
- **The dbt docs are one static page** next to the dashboard, from `dbt docs generate --static`.
- **The Python packages for rendering are a dependency group** that is not installed by default, so CI does not change.
- **Publishing comes in M8.** Until then the site is rendered locally and is not committed.

## Consequences
- The committed CSV files can be older than the models. After a change, `dbt build` and `export-reporting` have to run
  before the commit; nothing checks this yet.
- Quarto is a program of its own, outside `uv.lock`. [Running the project](../running.md#dashboard) names the
  version.
- **The DAG has more tasks without being changed.** Cosmos makes a task of every model, so the reporting layer adds 14
  tasks to a run on DuckDB: 87 dbt tasks instead of 73. A run on BigQuery keeps its 69. The DAG does not export
  anything, because it writes its own database.
- `index.html` contains all of plotly.js, about 4.7 MB. The site is about 12 MB, with the dbt docs.
- Quarto hides `<html>` while it lays out the dashboard, but the charts are drawn while the page loads. Depending on the
  timing, Plotly can then measure a text as 0 x 0 and leave it out or place it wrongly. This was measured with Quarto
  1.11.10. The category chart therefore has no text at its bars and no automatic margins: the share is part of the
  category name on the axis, and the margins are fixed. The legend of the delivery chart has a fixed entry width.
  Intercepting `Plotly.newPlot`, to draw the charts only after the page is shown, was tried and failed: no chart was
  drawn.
- `dbt docs generate` opens DuckDB for writing, although it only reads. The file had the same checksum afterwards.
- With the default target folder, the dbt docs contain no local paths. With an absolute `--target-path` they contain it
  once per compiled model and test. The site has to be searched for such paths before it is published.
- The city and the state in the seller ranking are those of the current version. For 2 of the 20 sellers this version is
  synthetic, and the dashboard marks them.

## Rejected alternatives
- Legacy Evidence: it is a static site generator, but its latest release is 40.1.8 of 2026-02-06 and its own
  documentation calls it legacy.
- Evidence Core: it runs as a server, and there is no documented command for a static export.
- [Observable Framework](https://github.com/observablehq/framework): a static site generator as well, but it needs
  Node.js and JavaScript for the charts, a second language in this repository. Its latest release is 1.13.4 of
  2026-03-02.
- Metrics in the dashboard code: they would have no tests and no descriptions.
- The dashboard reading the DuckDB file: every render would need the raw data and a full build.
- Parquet instead of CSV: a diff would not show what has changed.
- The full `jupyter` package: Quarto needs only `ipykernel`, `nbclient` and `pyyaml` from it.
