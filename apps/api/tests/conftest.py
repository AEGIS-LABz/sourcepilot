"""Existing deterministic workflow tests run in an explicit isolated local mode."""
import os
import tempfile
from pathlib import Path

os.environ["APP_ENV"] = "test"
os.environ["AUTH_MODE"] = "local"
os.environ["SCRAPINGDOG_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
# Keep command-line verification away from the developer's retained SQLite projects.
_test_database = Path(tempfile.mkdtemp(prefix="sourcepilot-tests-")) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_test_database.as_posix()}"
