"""scripts/make_env.py: create a local .env with random values for the Compose stack's blank secrets."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "make_env.py"
GENERATED = ["YUNOPUCK_DB_PASSWORD", "AIRFLOW_DB_PASSWORD", "RUSTFS_ACCESS_KEY", "RUSTFS_SECRET_KEY",
             "AIRFLOW_FERNET_KEY", "AIRFLOW_JWT_SECRET", "JWT_SECRET_KEY"]


def run(tmp_path, *args):
    return subprocess.run([sys.executable, str(SCRIPT), "--example", str(ROOT / ".env.example"),
                           "--out", str(tmp_path / ".env"), *args], capture_output=True, text=True)


def values(path):
    return dict(re.findall(r"^([A-Z0-9_]+)=(.*)$", path.read_text(encoding="utf-8"), re.M))


def test_fills_every_compose_secret_without_printing_it(tmp_path):
    result = run(tmp_path)
    assert result.returncode == 0, result.stderr
    env = values(tmp_path / ".env")
    for name in GENERATED:
        assert len(env[name]) >= 20, name
        assert env[name] not in result.stdout + result.stderr, f"{name} was printed"
        assert re.fullmatch(r"[A-Za-z0-9_\-=]+", env[name]), f"{name} is not URL-safe"
    assert len(set(env[n] for n in GENERATED)) == len(GENERATED)  # all different


def test_fernet_key_is_valid(tmp_path):
    from cryptography.fernet import Fernet

    run(tmp_path)
    Fernet(values(tmp_path / ".env")["AIRFLOW_FERNET_KEY"].encode())  # raises if malformed


def test_everything_else_is_copied_unchanged(tmp_path):
    run(tmp_path)
    example = values(ROOT / ".env.example")
    env = values(tmp_path / ".env")
    assert set(env) == set(example) - {"DATABASE_URL"}
    for name in set(example) - set(GENERATED) - {"DATABASE_URL"}:
        assert env[name] == example[name], name


def test_placeholder_database_url_is_commented_out(tmp_path):
    # The example's DATABASE_URL points at a database that doesn't exist; left active it sent the app
    # (and the app's tests) to whatever Postgres listens on localhost:5432. Commented out, the app keeps
    # its SQLite default until you point it somewhere real.
    run(tmp_path)
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert not re.search(r"^DATABASE_URL=", text, re.M)
    assert re.search(r"^# DATABASE_URL=postgresql://", text, re.M)


def test_never_overwrites_an_existing_env(tmp_path):
    (tmp_path / ".env").write_text("KEEP=me\n", encoding="utf-8")
    result = run(tmp_path)
    assert result.returncode != 0
    assert (tmp_path / ".env").read_text(encoding="utf-8") == "KEEP=me\n"


@pytest.mark.parametrize("name", GENERATED)
def test_example_still_ships_blank_or_placeholder(name):
    # The repo's example must never carry a real value for these.
    example = values(ROOT / ".env.example")
    assert example[name] in ("", "your-jwt-secret-key-here"), name
