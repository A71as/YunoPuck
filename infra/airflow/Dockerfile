# Airflow image for the YunoPuck DAGs. Build context is the repo root (see infra/docker-compose.yml).
# The repo itself is not copied in: Compose mounts it read-only at /opt/yunopuck, so DAG and
# pipeline edits show up without a rebuild.
FROM apache/airflow:3.4.0-python3.12

USER root
# dbt gets its own venv; /opt/yunopuck-data is where the named data volume mounts. Creating it here,
# owned by the airflow user, makes a new volume start out writable by the tasks.
RUN mkdir -p /opt/dbt-venv /opt/yunopuck-data/warehouse /opt/yunopuck-data/dbt \
    && chown -R airflow:0 /opt/dbt-venv /opt/yunopuck-data
USER airflow

COPY infra/airflow/requirements-dbt.txt infra/airflow/requirements-pipeline.txt /tmp/
# Pinning apache-airflow alongside the pipeline packages stops pip from upgrading or downgrading Airflow.
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" -r /tmp/requirements-pipeline.txt \
    && python -m venv /opt/dbt-venv \
    && /opt/dbt-venv/bin/pip install --no-cache-dir -r /tmp/requirements-dbt.txt
