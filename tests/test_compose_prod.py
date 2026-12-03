"""D24: the droplet stack (infra/docker-compose.prod.yml), checked without Docker. Static checks only: starting it
needs `docker compose -f infra/docker-compose.prod.yml --env-file .env up` on the droplet."""
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PROD = ROOT / "infra" / "docker-compose.prod.yml"
SECRETS = {"PUCKIQ_DB_PASSWORD", "AIRFLOW_DB_PASSWORD", "AIRFLOW_FERNET_KEY", "AIRFLOW_JWT_SECRET", "JWT_SECRET_KEY",
           "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "PUCKIQ_LAKE_URL", "PUCKIQ_DOMAIN"}
AIRFLOW = ["airflow-init", "airflow-apiserver", "airflow-scheduler", "airflow-dag-processor"]


@pytest.fixture(scope="module")
def raw():
    return PROD.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def services(raw):
    return yaml.safe_load(raw)["services"]


def test_only_https_is_public(services):
    for name, svc in services.items():
        for port in svc.get("ports", []):
            public = not str(port).startswith("127.0.0.1:")
            assert not public or (name == "caddy" and str(port) in {"80:80", "443:443"}), (name, port)
    assert "ports" not in services["app"]                     # only Caddy reaches it...
    assert services["app"]["environment"]["FORWARDED_ALLOW_IPS"] == "*"   # ...so its client address is trusted


def test_every_secret_is_required_and_has_no_default(raw):
    for name in SECRETS:
        uses = re.findall(r"\$\{" + name + r"(:[?-][^}]*)?\}", raw)
        assert uses and all(u.startswith(":?") for u in uses), name


def test_no_local_object_store_in_production(services):
    """The lake is AWS S3 (D24): no RustFS, and an empty endpoint so boto talks to AWS."""
    assert "rustfs" not in services and "lake-bucket" not in services
    for name in AIRFLOW:
        assert services[name]["environment"]["PUCKIQ_S3_ENDPOINT"] == ""


def test_pipeline_state_lives_in_the_data_volume(services):
    env = services["airflow-scheduler"]["environment"]
    for key in ("PUCKIQ_WAREHOUSE", "PUCKIQ_ARTIFACTS", "PUCKIQ_MODEL_SUMMARY"):
        assert env[key].startswith("/opt/puckiq-data/"), key
    assert "..:/opt/puckiq:ro" in services["airflow-scheduler"]["volumes"]


def test_dags_start_paused_until_the_cutover(services):
    """Only one machine may write live picks (D24): the droplet's DAGs wait for someone to unpause them."""
    assert services["airflow-scheduler"]["environment"]["AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION"] == "true"


def test_app_migrates_before_it_serves(services):
    cmd = " ".join(services["app"]["command"])
    assert cmd.index("alembic upgrade head") < cmd.index("nhl_daily_predictions.py")
    assert services["app"]["environment"]["ENVIRONMENT"] == "production"


def test_caddy_proxies_the_domain_to_the_app():
    caddy = (ROOT / "infra" / "caddy" / "Caddyfile").read_text(encoding="utf-8")
    assert "{$PUCKIQ_DOMAIN}" in caddy and "reverse_proxy app:8001" in caddy


def test_scheduler_waits_for_the_lake_and_the_app_db(services):
    deps = services["airflow-scheduler"]["depends_on"]
    assert deps["lake-check"]["condition"] == "service_completed_successfully"
    assert deps["postgres"]["condition"] == "service_healthy"


@pytest.mark.parametrize("script", ["bootstrap-droplet.sh", "first-boot.sh", "deploy.sh"])
def test_droplet_scripts_stop_on_the_first_error_and_pipe_nothing_into_a_shell(script):
    text = (ROOT / "infra" / script).read_text(encoding="utf-8")
    assert "set -euo pipefail" in text
    assert not re.search(r"(curl|wget)[^\n|]*\|\s*(sudo\s+)?(ba)?sh", text)


def test_first_boot_never_unpauses_the_dags():
    """The droplet starts writing live picks only at the cutover (D24), by a person, in the Airflow UI."""
    text = (ROOT / "infra" / "first-boot.sh").read_text(encoding="utf-8")
    assert "unpause" not in text.replace("unpause them", "")


def test_lake_check_lists_only_what_the_pipeline_user_may_list(raw):
    """infra/aws/pipeline-policy.json allows ListBucket under the prefix only; listing the bucket root would fail."""
    import json
    policy = json.loads((ROOT / "infra" / "aws" / "pipeline-policy.json").read_text(encoding="utf-8"))
    actions = {a for s in policy["Statement"] for a in s["Action"]}
    assert actions == {"s3:ListBucket", "s3:GetObject", "s3:PutObject"}          # no delete, no bucket admin
    assert "fs.ls(root)" in raw and 'fs.ls(root.split("/")[0])' not in raw
