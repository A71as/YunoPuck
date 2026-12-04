"""D24/D25: the production stack (infra/docker-compose.prod.yml) and the AWS server that runs it
(infra/aws/server.yml), checked without Docker or AWS. Static checks only: starting it needs the CloudFormation stack
and `docker compose -f infra/docker-compose.prod.yml --env-file .env up` on the server."""
import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PROD = ROOT / "infra" / "docker-compose.prod.yml"
SECRETS = {"YUNOPUCK_DB_PASSWORD", "AIRFLOW_DB_PASSWORD", "AIRFLOW_FERNET_KEY", "AIRFLOW_JWT_SECRET", "JWT_SECRET_KEY",
           "YUNOPUCK_LAKE_URL", "YUNOPUCK_DOMAIN"}
AIRFLOW = ["airflow-init", "airflow-apiserver", "airflow-scheduler", "airflow-dag-processor"]
SHELL_PIPE = r"(curl|wget)[^\n|]*\|\s*(sudo\s+)?(ba)?sh"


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
        assert services[name]["environment"]["YUNOPUCK_S3_ENDPOINT"] == ""


def test_pipeline_state_lives_in_the_data_volume(services):
    env = services["airflow-scheduler"]["environment"]
    for key in ("YUNOPUCK_WAREHOUSE", "YUNOPUCK_ARTIFACTS", "YUNOPUCK_MODEL_SUMMARY"):
        assert env[key].startswith("/opt/yunopuck-data/"), key
    assert "..:/opt/yunopuck:ro" in services["airflow-scheduler"]["volumes"]


def test_dags_start_paused_until_the_cutover(services):
    """Only one machine may write live picks (D24): the server's DAGs wait for someone to unpause them."""
    assert services["airflow-scheduler"]["environment"]["AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION"] == "true"


def test_app_migrates_before_it_serves(services):
    cmd = " ".join(services["app"]["command"])
    assert cmd.index("alembic upgrade head") < cmd.index("nhl_daily_predictions.py")
    assert services["app"]["environment"]["ENVIRONMENT"] == "production"


def test_caddy_proxies_the_domain_to_the_app():
    caddy = (ROOT / "infra" / "caddy" / "Caddyfile").read_text(encoding="utf-8")
    assert "{$YUNOPUCK_DOMAIN}" in caddy and "reverse_proxy app:8001" in caddy


def test_scheduler_waits_for_the_lake_and_the_app_db(services):
    deps = services["airflow-scheduler"]["depends_on"]
    assert deps["lake-check"]["condition"] == "service_completed_successfully"
    assert deps["postgres"]["condition"] == "service_healthy"


@pytest.mark.parametrize("script", ["bootstrap-server.sh", "first-boot.sh", "deploy.sh"])
def test_server_scripts_stop_on_the_first_error_and_pipe_nothing_into_a_shell(script):
    text = (ROOT / "infra" / script).read_text(encoding="utf-8")
    assert "set -euo pipefail" in text
    assert not re.search(SHELL_PIPE, text)


def test_first_boot_never_unpauses_the_dags():
    """The server starts writing live picks only at the cutover (D24), by a person, in the Airflow UI."""
    text = (ROOT / "infra" / "first-boot.sh").read_text(encoding="utf-8")
    assert "unpause" not in text.replace("unpause them", "")


def test_lake_credentials_come_from_the_server_role(raw, services):
    """D25: no long-lived AWS key anywhere in the stack. boto, s3fs and DuckDB's credential chain read the EC2 role's
    rotating credentials from the instance metadata service."""
    assert "AWS_ACCESS_KEY_ID" not in raw and "AWS_SECRET_ACCESS_KEY" not in raw
    for name in AIRFLOW + ["lake-check"]:
        assert services[name]["environment"]["AWS_REGION"] == "${AWS_REGION:-us-east-2}", name


# --- the server (D25): infra/aws/server.yml, written in plain YAML (Fn:: and Ref, no ! tags) so safe_load reads it

@pytest.fixture(scope="module")
def stack():
    return yaml.safe_load((ROOT / "infra" / "aws" / "server.yml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def resources(stack):
    return stack["Resources"]


@pytest.fixture(scope="module")
def lake_policy(resources):
    (policy,) = [p for p in resources["ServerRole"]["Properties"]["Policies"] if p["PolicyName"] == "puckiq-lake"]
    return policy["PolicyDocument"]


@pytest.fixture(scope="module")
def launch_data(resources):
    return resources["ServerLaunchTemplate"]["Properties"]["LaunchTemplateData"]


def test_lake_check_lists_only_what_the_server_role_may_list(raw, lake_policy):
    """The role allows ListBucket under the prefix only; listing the bucket root would fail."""
    actions = {a for s in lake_policy["Statement"] for a in s["Action"]}
    assert actions == {"s3:ListBucket", "s3:GetObject", "s3:PutObject"}          # no delete, no bucket admin
    assert "fs.ls(root)" in raw and 'fs.ls(root.split("/")[0])' not in raw


def test_server_role_is_for_ec2_only_and_reaches_only_the_lake_prefix(resources, lake_policy):
    role = resources["ServerRole"]["Properties"]
    (stmt,) = role["AssumeRolePolicyDocument"]["Statement"]
    assert stmt["Principal"] == {"Service": "ec2.amazonaws.com"} and stmt["Action"] == "sts:AssumeRole"
    assert role.get("Path", "/") == "/"              # the project's policies protect roles under /managed/
    managed = [m["Fn::Sub"] for m in role["ManagedPolicyArns"]]
    assert managed == ["arn:${AWS::Partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"]
    text = json.dumps(lake_policy)
    assert "${LakeBucket}" in text and "${LakePrefix}" in text and '"*"' not in text


def test_server_is_reachable_on_https_only(resources):
    """No SSH port: a person gets a shell and the Airflow UI through Session Manager (IAM-authenticated)."""
    (sg,) = [r for r in resources.values() if r["Type"] == "AWS::EC2::SecurityGroup"]
    ports = sorted((rule["FromPort"], rule["ToPort"]) for rule in sg["Properties"]["SecurityGroupIngress"])
    assert ports == [(80, 80), (443, 443)]


def test_server_requires_imdsv2_and_lets_containers_reach_it(launch_data):
    meta = launch_data["MetadataOptions"]
    assert meta["HttpTokens"] == "required"          # IMDSv2 only
    assert meta["HttpPutResponseHopLimit"] == 2      # one hop for the Docker bridge, or containers get no credentials


def test_server_disk_is_encrypted(launch_data):
    (disk,) = launch_data["BlockDeviceMappings"]
    assert disk["Ebs"]["Encrypted"] is True and disk["Ebs"]["VolumeType"] == "gp3"


def test_server_boot_script_sets_up_but_never_starts_the_stack(launch_data):
    """User data clones the public repo and runs the bootstrap; first boot waits for a person (the domain and the
    cutover are theirs)."""
    data = launch_data["UserData"]["Fn::Base64"]["Fn::Sub"]
    assert "set -euo pipefail" in data and "bash infra/bootstrap-server.sh" in data
    assert "first-boot" not in data and "docker compose" not in data
    assert not re.search(SHELL_PIPE, data)


def test_default_server_size_runs_on_the_free_plan(stack):
    """The free plan launches only free-tier-eligible types; c7i-flex.large is the eligible one with 4 GB."""
    assert stack["Parameters"]["InstanceType"]["Default"] == "c7i-flex.large"


def test_each_image_is_built_by_one_build_config(services):
    """Two services building the same image tag race: on the first server boot (2026-12-03) lake-check and the
    Airflow services built yunopuck-airflow:prod in parallel and the second export failed with "already exists".
    lake-check reuses the Airflow image instead of building it, and never pulls it from a registry."""
    builders = {}
    for name, svc in services.items():
        if "build" in svc:
            builders.setdefault(svc["image"], set()).add(json.dumps(svc["build"], sort_keys=True))
    assert all(len(configs) == 1 for configs in builders.values()), builders
    assert "build" not in services["lake-check"]
    assert services["lake-check"]["pull_policy"] == "never"


def test_every_s3_client_knows_the_bucket_region(raw, services):
    """botocore reads AWS_DEFAULT_REGION, not AWS_REGION: without it a client signs for us-east-1 and S3 refuses the
    redirected request ("No AWSAccessKey was presented"; lake-check on the server's first boot, 2026-12-04)."""
    for name in AIRFLOW + ["lake-check"]:
        env = services[name]["environment"]
        assert env["AWS_DEFAULT_REGION"] == "${AWS_REGION:-us-east-2}", name
    script = " ".join(services["lake-check"]["entrypoint"])
    assert 'client_kwargs={"region_name"' in script


def test_duckdb_fits_in_the_servers_memory(services):
    """First boot on the 4 GB server, 2026-12-04: the kernel killed dbt at 2.8 GB because the server's .env, copied
    from .env.example, capped DuckDB at 20 GB, so it never spilled to disk. The server cap leaves room for Airflow,
    Postgres and the app, and the example no longer sets a value for anyone to copy."""
    env = services["airflow-scheduler"]["environment"]
    assert env["YUNOPUCK_DUCKDB_MEMORY"] == "${YUNOPUCK_DUCKDB_MEMORY:-1500MB}"
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^YUNOPUCK_DUCKDB_MEMORY=$", example, re.M), "documented, with no value to copy"


def test_an_empty_duckdb_memory_setting_means_the_default(monkeypatch):
    import duckdb
    from yunopuck.warehouse import tune
    monkeypatch.setenv("YUNOPUCK_DUCKDB_MEMORY", "")
    limit = tune(duckdb.connect()).execute("select current_setting('memory_limit')").fetchone()[0]
    assert limit.endswith("GiB") and float(limit.split()[0]) > 18
    profile = (ROOT / "dbt" / "yunopuck" / "profiles.yml").read_text(encoding="utf-8")
    assert "env_var('YUNOPUCK_DUCKDB_MEMORY', '') or '20GB'" in profile
