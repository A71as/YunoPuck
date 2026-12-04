"""Load the repo's .env for local development, and skip it when this process may not read it.

On the server the repo is mounted read-only into the Airflow containers, which run as the airflow user, and the
server's .env (secrets, root-only, mode 600) sits in it. Compose already passes every value the containers need,
so an unreadable .env is skipped instead of failing the import (first boot, 2026-12-04).
"""
import logging
from pathlib import Path
from typing import Optional, Union

import dotenv

logger = logging.getLogger(__name__)
REPO_ENV = Path(__file__).resolve().parent / ".env"


def load_local_env(path: Optional[Union[str, Path]] = None) -> bool:
    """True if a .env was loaded. Never overrides a variable that is already set."""
    try:
        return dotenv.load_dotenv(path or REPO_ENV, override=False)
    except PermissionError:
        logger.debug("skipping %s: not readable by this user", path or REPO_ENV)
        return False
