"""T1.1: the local Docker Compose stack (Postgres, RustFS S3, Airflow, app), checked without Docker.

These are static checks of infra/docker-compose.yml and the Airflow image. They don't prove the stack
starts; that needs `docker compose -f infra/docker-compose.yml --env-file .env up` on a machine with Docker.
"""
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "infra" / "docker-compose.yml"
AIRFLOW_DIR = ROOT / "infra" / "airflow"

AIRFLOW_SERVICES = {"airflow-init", "airflow-apiserver", "airflow-scheduler", "airflow-dag-processor"}
EXPECTED = {"postgres", "rustfs", "lake-bucket", "airflow-db", "app"} | AIRFLOW_SERVICES
# Values that must come from the user's .env, with no default in the repo.
SECRETS = {
    "YUNOPUCK_DB_PASSWORD", "AIRFLOW_DB_PASSWORD", "RUSTFS_ACCESS_KEY", "RUSTFS_SECRET_KEY",
    "AIRFLOW_FERNET_KEY", "AIRFLOW_JWT_SECRET", "JWT_SECRET_KEY",
}


@pytest.fixture(scope="module")
def raw():
    return COMPOSE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def stack(raw):
    return yaml.safe_load(raw)


@pytest.fixture(scope="module")
def services(stack):
    return stack["services"]


def env(service):
    e = service.get("environment", {})
    return e if isinstance(e, dict) else dict(item.split("=", 1) for item in e)


def test_stack_has_every_service(services):
    assert set(services) == EXPECTED


def test_every_variable_is_documented_in_env_example(raw):
    used = set(re.findall(r"(?<!\$)\$\{([A-Z0-9_]+)", raw))  # $${X} is escaped: the container resolves it
    documented = set(re.findall(r"^([A-Z0-9_]+)=", (ROOT / ".env.example").read_text(encoding="utf-8"), re.M))
    assert used, "no variables found; is the file empty?"
    assert used <= documented, f"missing from .env.example: {sorted(used - documented)}"


def test_secrets_are_required_and_never_defaulted(raw):
    for name in SECRETS:
        uses = re.findall(r"\$\{" + name + r"([^}]*)\}", raw)
        assert uses, f"{name} is never used"
        for suffix in uses:
            assert suffix.startswith(":?"), f"${{{name}{suffix}}} must be required (${{{name}:?...}}), no default"


def test_no_literal_credentials(services):
    for name, svc in services.items():
        for key, value in env(svc).items():
            if re.search(r"PASSWORD|SECRET|ACCESS_KEY|FERNET", key):
                assert "${" in str(value), f"{name}.{key} is a literal; take it from .env"


def test_ports_listen_on_localhost_only(services):
    for name, svc in services.items():
        for port in svc.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name} publishes {port} beyond this machine"


def test_images_are_pinned(services):
    for name, svc in services.items():
        image = svc.get("image")
        if image and "build" not in svc:
            assert re.search(r":[\w.\-]+$", image) and not image.endswith(":latest"), f"{name}: unpinned {image}"


def test_startup_order(services):
    def waits(svc, dep):
        return services[svc]["depends_on"][dep]["condition"]

    assert waits("airflow-init", "airflow-db") == "service_healthy"
    for svc in AIRFLOW_SERVICES - {"airflow-init"}:
        assert waits(svc, "airflow-init") == "service_completed_successfully"
    assert waits("lake-bucket", "rustfs") == "service_healthy"
    assert waits("airflow-scheduler", "lake-bucket") == "service_completed_successfully"
    assert waits("airflow-scheduler", "postgres") == "service_healthy"
    assert waits("app", "postgres") == "service_healthy"
    for svc in ("postgres", "airflow-db", "rustfs", "airflow-apiserver"):
        assert "healthcheck" in services[svc], f"{svc} needs a healthcheck for depends_on"


def test_airflow_runs_the_pipeline_against_the_local_s3_lake(services):
    for name in AIRFLOW_SERVICES:
        e = env(services[name])
        assert e["AIRFLOW__CORE__EXECUTOR"] == "LocalExecutor"
        assert "@airflow-db:5432/" in e["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"]
        assert e["AIRFLOW__CORE__DAGS_FOLDER"] == "/opt/yunopuck/dags"
        assert e["AIRFLOW__CORE__LOAD_EXAMPLES"] in ("false", "False", False)
        assert e["YUNOPUCK_LAKE_URL"].startswith("s3://")
        assert e["YUNOPUCK_S3_ENDPOINT"] == "http://rustfs:9000"
        assert e["YUNOPUCK_WAREHOUSE"].startswith("/opt/yunopuck-data/")
        assert e["YUNOPUCK_DBT"] == "/opt/dbt-venv/bin/dbt"
        assert e["DBT_TARGET_PATH"].startswith("/opt/yunopuck-data/")  # the repo mount is read-only
        assert "@postgres:5432/" in e["DATABASE_URL"]  # export_predictions writes the app's served table
        assert "${RUSTFS_ACCESS_KEY" in e["AWS_ACCESS_KEY_ID"]


def test_repo_is_mounted_read_only_and_data_lives_in_a_volume(stack, services):
    for name in AIRFLOW_SERVICES:
        vols = services[name]["volumes"]
        assert "..:/opt/yunopuck:ro" in vols, f"{name} must see the repo read-only"
        assert any(v.startswith("yunopuck_data:/opt/yunopuck-data") for v in vols)
    assert {"yunopuck_data", "postgres_data", "airflow_db_data", "rustfs_data"} <= set(stack["volumes"])


def test_airflow_image_matches_and_pins_one_duckdb(services):
    dockerfile = (AIRFLOW_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM apache/airflow:3\.4\.0-python3\.12$", dockerfile, re.M)
    assert services["airflow-scheduler"]["build"]["dockerfile"] == "infra/airflow/Dockerfile"
    pins = {}
    for req in ("requirements-pipeline.txt", "requirements-dbt.txt"):
        text = (AIRFLOW_DIR / req).read_text(encoding="utf-8")
        match = re.search(r"^duckdb==([\d.]+)", text, re.M)
        assert match, f"{req} must pin duckdb exactly"
        pins[req] = match.group(1)
    # The pipeline and dbt open the same warehouse file, so they must run the same DuckDB.
    assert len(set(pins.values())) == 1, pins


@pytest.mark.parametrize("path", [".venv/", "private/", "lake/", "warehouse/", "ml/artifacts/", ".env"])
def test_app_image_build_context_excludes_local_data_and_private_files(path):
    # The app's Dockerfile does `COPY . .`, so anything not ignored ends up inside the image.
    ignored = {
        line.strip() for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert path in ignored


def test_root_compose_file_is_left_to_the_deploy_scripts():
    # deploy.yml / deploy-webhook.sh run plain `docker-compose` on the server, which reads this file.
    root = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert set(root["services"]) == {"postgres", "app"}
