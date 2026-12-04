"""T0.5: the project is called PuckIQ everywhere except where an outside system still uses the old name."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Files that keep the old name on purpose:
# - deploy files: changing them is a deploy change (user's OK needed; new droplet is T0.9)
# - historical docs: already labelled "SkateIQ era"; rewriting history would misrepresent it
# - plan.md: the project log, which talks about the rename itself
KEEP_FILES = {
    ".github/workflows/deploy.yml",
    "deploy.sh",
    "deploy-webhook.sh",
    "docker-compose.prod.yml",
    "render.yaml",
    "docs/CODE_AUDIT_REPORT.md",
    "docs/DEPLOYMENT.md",
    "docs/DOCKER_QUICKSTART.md",
    "docs/FEATURES.md",
    "docs/IMPLEMENTATION_GUIDE.md",
    "plan.md",
    "tests/test_rename.py",
}

# Identifiers bound to outside systems or existing data (renaming them orphans data or breaks links).
ALLOWED = [
    r"A71as/SkateIQ",  # GitHub repo (rename is in the Human queue)
    r"Coding\\SkateIQ",  # the clone's folder on the owner's PC (named after the repo; renamed with it)
    r"formerly SkateIQ",
    r"skateiq\.db",  # existing local SQLite database file
    r"skateiq_user",  # Postgres role in existing volumes
    r"POSTGRES_DB:-skateiq\b",  # Postgres database in existing volumes
    r":5432/skateiq\b",
]

TEXT_SUFFIXES = {".py", ".md", ".yml", ".yaml", ".toml", ".html", ".sh", ".txt", ".example", ".sql", ".cfg", ".ini"}


def _tracked_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    for rel in out.splitlines():
        path = ROOT / rel
        if rel in KEEP_FILES or not path.is_file():
            continue
        if path.suffix in TEXT_SUFFIXES or path.name in {"Dockerfile", ".env.example"}:
            yield rel, path


def test_no_old_name_outside_allowed_identifiers():
    leftovers = []
    for rel, path in _tracked_files():
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            stripped = line
            for pattern in ALLOWED:
                stripped = re.sub(pattern, "", stripped)
            if re.search(r"(?i)skate\s*-?iq", stripped):
                leftovers.append(f"{rel}:{n}: {line.strip()}")
    assert not leftovers, "old name still present:\n" + "\n".join(leftovers)


def test_app_name_default_is_puckiq():
    # config.py can't be imported on pydantic v2 (BaseSettings moved to pydantic-settings), so read the source.
    source = (ROOT / "config.py").read_text(encoding="utf-8")
    assert re.search(r'APP_NAME: str = "PuckIQ"', source)
    assert re.search(r"^APP_NAME=PuckIQ$", (ROOT / ".env.example").read_text(encoding="utf-8"), re.M)


def test_base_exception_renamed():
    import exceptions

    assert issubclass(exceptions.DatabaseException, exceptions.PuckIQException)
    assert not hasattr(exceptions, "SkateIQException")


def test_no_link_to_a_repo_that_does_not_exist_yet():
    # The GitHub repo is still A71as/SkateIQ until the user renames it (Human queue).
    leftovers = [
        rel
        for rel, path in _tracked_files()
        if "A71as/PuckIQ" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert not leftovers


@pytest.mark.parametrize("template", ["base.html", "index.html", "analytics.html", "model.html"])
def test_page_titles_say_puckiq(template):
    """The pages moved from nhl_html.py / analytics_html.py into Jinja2 templates (site revamp)."""
    html = (ROOT / "templates" / template).read_text(encoding="utf-8")
    assert re.search(r"\{% block title %\}PuckIQ", html)
