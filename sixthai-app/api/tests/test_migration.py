"""The Alembic migration builds the same schema as the models, and startup applies it."""
from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from app import db as app_db
from app.config import get_settings


def test_migration_matches_models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    app_db.reset_caches()
    from app.main import migrate
    migrate()
    insp = inspect(create_engine(url))
    tables = set(insp.get_table_names()) - {"alembic_version"}
    assert tables == set(app_db.Base.metadata.tables)
    for name, table in app_db.Base.metadata.tables.items():
        cols = {c["name"] for c in insp.get_columns(name)}
        assert cols == {c.name for c in table.columns}, name
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    with create_engine(url).connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), app_db.Base.metadata)
    assert diff == []
    get_settings.cache_clear()
    app_db.reset_caches()


def test_startup_runs_migrations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 's.db'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MIGRATE_ON_START", "true")
    monkeypatch.setenv("ADMIN_EMAIL", "boss@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "boss-password-1")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    get_settings.cache_clear()
    app_db.reset_caches()
    from app.main import create_app
    with TestClient(create_app()) as c:
        c.get("/api/health")
        r = c.post("/api/auth/login", json={"email": "boss@example.com",
                                            "password": "boss-password-1"},
                   headers={"X-CSRF-Token": c.cookies.get("csrf") or ""})
        assert r.status_code == 200 and r.json()["role"] == "admin"
    app_db.get_engine().dispose()
    get_settings.cache_clear()
    app_db.reset_caches()
