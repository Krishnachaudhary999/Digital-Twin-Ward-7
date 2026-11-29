"""Tests use a throw-away SQLite file unless DATABASE_URL is set (CI also runs them on Postgres).
Never point DATABASE_URL at a production database when running tests."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="twin-test-")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp}/test.db")   # CI may pass a Postgres URL
os.environ.pop("ADMIN_TOKEN", None)
