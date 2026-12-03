"""Root pytest setup: keep tests independent of a developer's .env.

database.py calls load_dotenv() and builds its engine at import time. load_dotenv never overrides a
variable that is already set, so pinning DATABASE_URL here, before any test imports the app, makes every
test use the app's own SQLite default (the value it falls back to with no .env), whatever .env says.
Tests that need another database still set their own (monkeypatch or a temp engine).
"""
import os

os.environ["DATABASE_URL"] = "sqlite:///./skateiq.db"
