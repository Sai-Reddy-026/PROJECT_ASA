from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

from app.database.mongo import mongo
from app.repositories.auth_repo import auth_repo
from app.repositories.project_repo import project_repo
from app.services.auth_service import hash_password, verify_password
from app.utils.http import AppError
from scripts.migrate_sqlite_to_mongodb import (
    export_sqlite_data,
    load_into_mongodb,
    transform_sqlite_records,
)

LIVE_URI = (
    os.getenv("TEST_MONGO_URI")
    or os.getenv("TEST_MONGODB_URI")
    or os.getenv("MONGO_URI")
    or os.getenv("MONGODB_URI")
    or ""
)

pytestmark = pytest.mark.skipif(
    not LIVE_URI,
    reason="MONGO_URI / TEST_MONGO_URI not configured; real MongoDB connectivity tests skipped.",
)


@pytest.mark.asyncio
async def test_real_mongodb_connectivity_crud_indexes_and_migration(
    monkeypatch: pytest.MonkeyPatch,
):
    test_db_name = f"asa_test_{uuid.uuid4().hex[:10]}"
    monkeypatch.setenv("MONGO_URI", LIVE_URI)
    monkeypatch.setenv("MONGODB_URI", LIVE_URI)
    monkeypatch.setenv("MONGODB_DATABASE", test_db_name)

    await mongo.connect()
    try:
        health = await mongo.health_check()
        assert health["connected"] is True
        assert health["database"] == test_db_name

        # Duplicate email protection via unique index
        user = await auth_repo.create_user(
            email="live-mongo@example.test",
            name="Live Mongo",
            password_hash=hash_password("Live-Password-123"),
        )
        assert user["id"] == 1
        assert verify_password("Live-Password-123", user["password_hash"])

        with pytest.raises(AppError) as dup_exc:
            await auth_repo.create_user(
                email="live-mongo@example.test",
                name="Duplicate",
                password_hash=hash_password("Live-Password-123"),
            )
        assert dup_exc.value.status == 409

        # Create project & files & scan
        proj = await project_repo.create_project_with_files(
            user_id=user["id"],
            user_oid=user["_id"],
            name="Mongo Live Project",
            repo="Local folder",
            demo=False,
            config={"provider": "ollama", "model": "qwen2.5:3b"},
            files=[{"path": "app.ts", "body": "eval('1');"}],
        )
        assert proj["id"] == 1
        assert await project_repo.list_file_paths(proj["id"]) == ["app.ts"]

        # Real SQLite -> MongoDB idempotent migration test into isolated collection/db
        sqlite_path = Path(__file__).resolve().parents[2] / "data" / "asa.sqlite"
        if sqlite_path.exists():
            raw = export_sqlite_data(sqlite_path)
            transformed = transform_sqlite_records(raw)
            counts1 = await load_into_mongodb(transformed)
            counts2 = await load_into_mongodb(transformed)
            assert counts1 == counts2
    finally:
        if mongo.client is not None:
            await mongo.client.drop_database(test_db_name)
        await mongo.disconnect()
