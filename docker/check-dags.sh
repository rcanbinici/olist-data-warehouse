#!/usr/bin/env bash
# Checks that the DAGs import, inside the Airflow image and without the stack: no network, no database, no credentials.
#   docker build -f docker/Dockerfile -t olist-dag-check .
#   bash docker/check-dags.sh
set -euo pipefail
cd "$(dirname "$0")/.."

# Git Bash would rewrite the paths inside the container.
export MSYS_NO_PATHCONV=1

mounts=(-v ./dags:/opt/airflow/dags:ro -v ./docker/check_dags.py:/opt/olist/check_dags.py:ro)
# One mount per entry, because a mount of dbt/ would hide the packages in the image.
for path in dbt/*; do
  case "$path" in
    dbt/dbt_packages | dbt/logs | dbt/target | dbt/sqlfluff_libs) ;;
    *) mounts+=(-v "./$path:/opt/olist/$path:ro") ;;
  esac
done

# Airflow itself puts the DAG folder on the import path. Cosmos would store the output of dbt ls in Airflow's database.
docker run --rm --network none "${mounts[@]}" \
  -e PYTHONPATH=/opt/airflow/dags \
  -e AIRFLOW__CORE__LOAD_EXAMPLES=false \
  -e AIRFLOW__CORE__DAGBAG_IMPORT_TIMEOUT=120 \
  -e AIRFLOW__COSMOS__ENABLE_CACHE_DBT_LS=false \
  -e AIRFLOW__COSMOS__ENABLE_TELEMETRY=false \
  -e BQ_PROJECT=placeholder \
  olist-dag-check python /opt/olist/check_dags.py
