"""T0.5 and the second rename: the project is called YunoPuck everywhere except where an outside system still uses an
old name (SkateIQ, then PuckIQ, which is also the name of an unrelated hockey site, puckiq.com)."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Files that keep an old name on purpose:
# - deploy files: changing them is a deploy change (user's OK needed)
# - historical docs: already labelled "SkateIQ era"; rewriting history would misrepresent it
# - plan.md: the project log, which talks about both renames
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
    r"A71as/SkateIQ",  # GitHub repo, until the owner renames it to YunoPuck
    r"Coding\\SkateIQ",  # the clone's folder on the owner's PC (named after the repo; renamed with it)
    r"formerly (SkateIQ|PuckIQ)( and (SkateIQ|PuckIQ))?",
    r"skateiq\.db",  # existing local SQLite database file
    r"skateiq_user",  # Postgres role in existing volumes
    r"POSTGRES_DB:-skateiq\b",  # Postgres database in existing volumes
    r":5432/skateiq\b",
    # AWS resources made under the old name; S3 buckets and stacks can't be renamed (D25)
    r"puckiq-lake[\w<>-]*",
    r"puckiq-server[\w-]*",
    r"--profile puckiq\b",  # the owner's AWS CLI profile in ~/.aws/config
    r"profile `puckiq`",
    r"puckiq-pipeline",  # the git branch on GitHub
    r"puckiq-venv",  # WSL virtualenv on the owner's PC (a venv's paths are absolute; renaming breaks it)
    r"puckiq-data",  # WSL data folder on the owner's PC
]

OLD_NAME = r"(?i)skate\s*-?iq|puck\s*-?iq"
TEXT_SUFFIXES = {".py", ".md", ".yml", ".yaml", ".toml", ".html", ".sh", ".txt", ".example", ".sql", ".cfg", ".ini",
                 ".js", ".css", ".json", ".ps1", ".ini", ".mako"}


def _tracked_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    for rel in out.splitlines():
        path = ROOT / rel
        if rel in KEEP_FILES or not path.is_file():
            continue
        if path.suffix in TEXT_SUFFIXES or path.name in {"Dockerfile", ".env.example", ".gitignore", ".dockerignore"}:
            yield rel, path


def test_no_old_name_outside_allowed_identifiers():
    leftovers = []
    for rel, path in _tracked_files():
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            stripped = line
            for pattern in ALLOWED:
                stripped = re.sub(pattern, "", stripped)
            if re.search(OLD_NAME, stripped):
                leftovers.append(f"{rel}:{n}: {line.strip()}")
    assert not leftovers, "old name still present:\n" + "\n".join(leftovers[:80])


def test_no_tracked_path_uses_an_old_name():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    paths = [rel for rel in out.splitlines() if re.search(OLD_NAME, rel) and rel not in KEEP_FILES]
    assert not paths, paths


def test_app_name_default_is_yunopuck():
    # config.py can't be imported on pydantic v2 (BaseSettings moved to pydantic-settings), so read the source.
    source = (ROOT / "config.py").read_text(encoding="utf-8")
    assert re.search(r'APP_NAME: str = "YunoPuck"', source)
    assert re.search(r"^APP_NAME=YunoPuck$", (ROOT / ".env.example").read_text(encoding="utf-8"), re.M)


def test_base_exception_renamed():
    import exceptions

    assert issubclass(exceptions.DatabaseException, exceptions.YunoPuckException)
    assert not hasattr(exceptions, "SkateIQException") and not hasattr(exceptions, "PuckIQException")


def test_pipeline_package_is_yunopuck():
    import yunopuck.lake  # noqa: F401
    assert not (ROOT / "src" / "puckiq").exists()


def test_no_link_to_a_repo_that_does_not_exist_yet():
    # The GitHub repo is still A71as/SkateIQ until the owner renames it.
    leftovers = [
        rel
        for rel, path in _tracked_files()
        if re.search(r"A71as/(PuckIQ|YunoPuck)", path.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert not leftovers


@pytest.mark.parametrize("template", ["base.html", "index.html", "analytics.html", "model.html"])
def test_page_titles_say_yunopuck(template):
    """The pages moved from nhl_html.py / analytics_html.py into Jinja2 templates (site revamp)."""
    html = (ROOT / "templates" / template).read_text(encoding="utf-8")
    assert re.search(r"\{% block title %\}YunoPuck", html)


@pytest.mark.parametrize("template", ["base.html", "index.html", "analytics.html", "model.html"])
def test_visible_text_has_no_old_name(template):
    """Markup can split a word ("PUCK<tspan>IQ</tspan>" in the SVG wordmark), which the raw-text check above misses.
    Strip the tags and check what a visitor actually reads."""
    html = (ROOT / "templates" / template).read_text(encoding="utf-8")
    text = re.sub(r"<[^>]+>", "", re.sub(r'href="[^"]*"', "", html))
    assert not re.search(OLD_NAME, text)


def test_wordmark_reads_yunopuck():
    html = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
    svg = re.search(r'<a class="wordmark".*?</a>', html, re.S).group(0)
    assert re.sub(r"<[^>]+>|\s", "", svg.split("<text", 1)[1].split(">", 1)[1]).startswith("YUNOPUCK")
