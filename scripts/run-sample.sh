#!/usr/bin/env bash
# Builds the whole DuckDB pipeline on the committed sample. CI, the publishing workflow and the README all use this file.
#   bash scripts/run-sample.sh           # the pipeline with all its tests
#   bash scripts/run-sample.sh --docs    # the same, then the dbt docs in dbt/target/static_index.html
# It writes to .sample-run/ and to dbt's own folders, and never to data/.
set -euo pipefail
cd "$(dirname "$0")/.."

docs=false
case "${1:-}" in
  "") ;;
  --docs) docs=true ;;
  *) echo "Usage: bash scripts/run-sample.sh [--docs]" >&2; exit 2 ;;
esac

export OLIST_MANIFEST=tests/fixtures/olist_sample/manifest.json OLIST_DATA_DIR=.sample-run
export DBT_PROJECT_DIR=dbt DBT_PROFILES_DIR=dbt PYTHONUTF8=1
export DBT_SEND_ANONYMOUS_USAGE_STATS=false

# CI shows this script as one step, so it prints the duration of every command itself.
run() {
  local start=$SECONDS
  echo "+ $*"
  uv run --locked "$@"
  echo "= $((SECONDS - start)) s: $*"
}

run olist-dw download --from-dir tests/fixtures/olist_sample
run olist-dw ingest --load-date 2018-10-18
run olist-dw make-day2 --seed 42
run olist-dw ingest --load-date 2018-10-25 --sellers-day2
run olist-dw load-duckdb
run olist-dw check-raw --skip-bigquery
run dbt deps
run dbt run --select stg_sellers
run dbt snapshot --vars 'as_of: 2018-10-18'
run dbt snapshot --vars 'as_of: 2018-10-25'
# sample_run turns on the test that every data-quality check finds something in the sample.
run dbt build --vars '{sample_run: true}'
# Parsing opens no connection, so the project does not have to exist.
BQ_PROJECT=placeholder run dbt parse --target bigquery

if "$docs"; then
  run dbt docs generate --static
fi
