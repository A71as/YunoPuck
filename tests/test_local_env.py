"""On the server the repo (with the root-only .env, mode 600) is mounted into the Airflow containers, which run as
the airflow user. Secrets reach the containers through compose, never by reading .env, so a .env the process can't
read must be skipped, not crash the import: first boot failed with PermissionError on /opt/yunopuck/.env."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MODULES = ["auth.py", "config.py", "database.py", "nhl_daily_predictions.py", "migrate_live_scores.py"]


def test_an_unreadable_env_file_is_skipped(monkeypatch):
    import dotenv
    import local_env

    def denied(*args, **kwargs):
        raise PermissionError(13, "Permission denied", "/opt/yunopuck/.env")

    monkeypatch.setattr(dotenv, "load_dotenv", denied)
    assert local_env.load_local_env() is False


def test_a_readable_env_file_is_loaded(tmp_path, monkeypatch):
    import local_env
    env = tmp_path / ".env"
    env.write_text("YUNOPUCK_LOCAL_ENV_PROBE=1\n", encoding="utf-8")
    monkeypatch.delenv("YUNOPUCK_LOCAL_ENV_PROBE", raising=False)
    assert local_env.load_local_env(env) is True
    import os
    assert os.environ.pop("YUNOPUCK_LOCAL_ENV_PROBE") == "1"


def test_no_module_calls_load_dotenv_directly():
    direct = [m for m in MODULES if re.search(r"^\s*load_dotenv\(", (REPO / m).read_text(encoding="utf-8"), re.M)]
    assert not direct
