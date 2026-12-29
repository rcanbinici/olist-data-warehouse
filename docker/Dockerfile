# Airflow with the pipeline next to it. olist-dw and dbt have their own virtualenv, because their dependencies and those
# of Airflow would restrict each other.
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM apache/airflow:3.4.1-python3.12

# Airflow's own environment. The constraints file is the set of versions that this Airflow release was tested with.
# Cosmos is not in it, so its version is pinned here.
RUN pip install --no-cache-dir \
    "apache-airflow==3.4.1" \
    "astronomer-cosmos==1.16.1" \
    "apache-airflow-providers-smtp==3.2.2" \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-3.4.1/constraints-3.12.txt"

USER root
COPY --from=uv /uv /usr/local/bin/uv
# The folder that the commands run in. data/ has to be writable: load-bigquery puts its temporary files there.
RUN install -d -o airflow -g 0 -m 775 /opt/olist /opt/olist/data /opt/olist/dbt
USER airflow
WORKDIR /opt/olist

# The pipeline's environment, exactly as in uv.lock. The dependencies are a layer of their own, so that a change in src/
# does not install them again.
ENV UV_PROJECT_ENVIRONMENT=/opt/olist/venv UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_NO_CACHE=1
COPY --chown=airflow:0 pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-group dev --no-install-project
COPY --chown=airflow:0 src ./src
RUN uv sync --locked --no-group dev --no-editable

# The dbt packages, so that no run needs the network. Compose mounts the rest of dbt/ over this folder.
COPY --chown=airflow:0 dbt ./dbt
RUN /opt/olist/venv/bin/dbt deps --project-dir dbt && rm -rf dbt/logs dbt/target
