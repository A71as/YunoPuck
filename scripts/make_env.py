"""Create a local .env from .env.example, filling the Docker Compose stack's secrets with random values.

    python scripts/make_env.py

Only the listed secrets are generated, and only where the example leaves them blank or as a placeholder;
every other line is copied unchanged. The values are written to .env and never printed. An existing .env is
never overwritten. These are local development secrets: real credentials (AWS, a Discord webhook) are still
yours to type in.
"""
import argparse
import base64
import os
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDERS = {"", "your-jwt-secret-key-here"}
GENERATORS = {
    "YUNOPUCK_DB_PASSWORD": lambda: secrets.token_urlsafe(32),
    "AIRFLOW_DB_PASSWORD": lambda: secrets.token_urlsafe(32),
    "RUSTFS_ACCESS_KEY": lambda: secrets.token_urlsafe(24),
    "RUSTFS_SECRET_KEY": lambda: secrets.token_urlsafe(40),
    # what cryptography.fernet.Fernet.generate_key() returns, without the dependency (runs on a bare server)
    "AIRFLOW_FERNET_KEY": lambda: base64.urlsafe_b64encode(os.urandom(32)).decode(),
    "AIRFLOW_JWT_SECRET": lambda: secrets.token_urlsafe(48),
    "JWT_SECRET_KEY": lambda: secrets.token_urlsafe(48),
}


def render(example: str) -> tuple[str, list[str]]:
    filled = []

    def fill(match: re.Match) -> str:
        name, value = match.group(1), match.group(2)
        if name in GENERATORS and value.strip() in PLACEHOLDERS:
            filled.append(name)
            return f"{name}={GENERATORS[name]()}"
        return match.group(0)

    text = re.sub(r"^([A-Z0-9_]+)=(.*)$", fill, example, flags=re.M)
    # The example's DATABASE_URL is a placeholder for a database that doesn't exist. Left active, it would
    # send the app (and its tests) to whatever Postgres listens on localhost. Commented out, the app keeps its
    # SQLite default; point it at the Compose stack's database yourself if you want that.
    text = re.sub(r"^DATABASE_URL=", "# DATABASE_URL=", text, flags=re.M)
    return text, filled


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--example", default=str(ROOT / ".env.example"))
    parser.add_argument("--out", default=str(ROOT / ".env"))
    args = parser.parse_args()

    out = Path(args.out)
    if out.exists():
        print(f"{out} already exists; not touching it. Delete it first to start over.", file=sys.stderr)
        return 1
    text, filled = render(Path(args.example).read_text(encoding="utf-8"))
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out}; generated {len(filled)} values: {', '.join(filled)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
