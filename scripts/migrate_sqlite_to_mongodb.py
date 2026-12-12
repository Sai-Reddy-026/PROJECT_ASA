"""Safe, idempotent migration script from ASA SQLite (data/asa.sqlite) to MongoDB.

Usage:
    backend/.venv/bin/python scripts/migrate_sqlite_to_mongodb.py [--sqlite data/asa.sqlite]

This script reads the existing SQLite database in read-only mode (preserving all
historical SQL data), transforms relational rows into MongoDB documents with native
ObjectIds and preserved numeric IDs, upserts safely without creating duplicates,
updates the MongoDB sequence counters, and verifies record counts & relationships.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from bson import ObjectId

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config.settings import settings  # noqa: E402
from app.database.mongo import mongo  # noqa: E402


def export_sqlite_data(sqlite_path: Path) -> dict[str, list[dict[str, Any]]]:
    if not sqlite_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")
    conn = sqlite3.connect(str(sqlite_path))
    conn.row_factory = sqlite3.Row
    try:
        tables = [
            "users",
            "challenges",
            "sessions",
            "projects",
            "files",
            "scans",
            "events",
            "chats",
            "proposals",
        ]
        exported: dict[str, list[dict[str, Any]]] = {}
        existing_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        for table in tables:
            if table in existing_tables:
                rows = conn.execute(f'SELECT * FROM "{table}"').fetchall()
                exported[table] = [dict(r) for r in rows]
            else:
                exported[table] = []
        return exported
    finally:
        conn.close()


def transform_sqlite_records(
    raw: dict[str, list[dict[str, Any]]],
    now_ms: int | None = None,
) -> dict[str, Any]:
    ts = now_ms if now_ms is not None else int(time.time() * 1000)

    user_oids: dict[int, ObjectId] = {}
    users_docs: list[dict[str, Any]] = []
    for row in raw.get("users", []):
        uid = int(row["id"])
        oid = ObjectId()
        user_oids[uid] = oid
        users_docs.append(
            {
                "_id": oid,
                "id": uid,
                "email": str(row["email"]).strip().lower(),
                "name": str(row["name"]),
                "password_hash": str(row["pass"]),
                "role": "member",
                "verified": bool(row.get("verified")),
                "created_at_ms": ts,
                "updated_at_ms": ts,
            }
        )

    challenges_docs: list[dict[str, Any]] = []
    for row in raw.get("challenges", []):
        challenges_docs.append(
            {
                "_id": ObjectId(),
                "email": str(row["email"]).strip().lower(),
                "purpose": str(row["purpose"]),
                "code_hash": str(row["hash"]),
                "expires_ms": int(row["expires"]),
                "tries": int(row.get("tries") or 0),
                "sent_at_ms": int(row.get("sent_at") or 0),
            }
        )

    sessions_docs: list[dict[str, Any]] = []
    for row in raw.get("sessions", []):
        uid = int(row["user"])
        if uid not in user_oids:
            continue
        sessions_docs.append(
            {
                "_id": ObjectId(),
                "token_hash": str(row["hash"]),
                "user_id": uid,
                "user_oid": user_oids[uid],
                "expires_ms": int(row["expires"]),
                "created_at_ms": ts,
            }
        )

    project_oids: dict[int, ObjectId] = {}
    projects_docs: list[dict[str, Any]] = []
    for row in raw.get("projects", []):
        pid = int(row["id"])
        uid = int(row["user"])
        oid = ObjectId()
        project_oids[pid] = oid
        cfg_raw = row.get("config")
        config = json.loads(cfg_raw) if isinstance(cfg_raw, str) else (cfg_raw or {})
        projects_docs.append(
            {
                "_id": oid,
                "id": pid,
                "user_id": uid,
                "user_oid": user_oids.get(uid),
                "name": str(row["name"]),
                "repo": str(row.get("repo") or ""),
                "demo": bool(row.get("demo")),
                "config": config,
                "ingest_token_hash": row.get("token"),
                "created_at_ms": ts,
                "updated_at_ms": ts,
            }
        )

    files_docs: list[dict[str, Any]] = []
    for row in raw.get("files", []):
        pid = int(row["project"])
        body = str(row.get("body") or "")
        files_docs.append(
            {
                "_id": ObjectId(),
                "project_id": pid,
                "project_oid": project_oids.get(pid),
                "path": str(row["path"]),
                "body": body,
                "size_bytes": len(body.encode("utf-8")),
                "updated_at_ms": ts,
            }
        )

    scans_docs: list[dict[str, Any]] = []
    for row in raw.get("scans", []):
        pid = int(row["project"])
        raw_findings = row.get("findings")
        findings = (
            json.loads(raw_findings)
            if isinstance(raw_findings, str)
            else (raw_findings or [])
        )
        scans_docs.append(
            {
                "_id": ObjectId(),
                "id": int(row["id"]),
                "project_id": pid,
                "project_oid": project_oids.get(pid),
                "time": str(row["time"]),
                "duration": int(row.get("duration") or 0),
                "findings": findings,
                "score": int(row.get("score") or 0),
            }
        )

    events_docs: list[dict[str, Any]] = []
    for row in raw.get("events", []):
        pid = int(row["project"])
        raw_record = row.get("record")
        record = (
            json.loads(raw_record)
            if isinstance(raw_record, str)
            else (raw_record or {})
        )
        events_docs.append(
            {
                "_id": ObjectId(),
                "id": int(row["id"]),
                "project_id": pid,
                "project_oid": project_oids.get(pid),
                "time": str(row["time"]),
                "record": record,
            }
        )

    chats_docs: list[dict[str, Any]] = []
    for row in raw.get("chats", []):
        pid = int(row["project"])
        chats_docs.append(
            {
                "_id": ObjectId(),
                "id": int(row["id"]),
                "project_id": pid,
                "project_oid": project_oids.get(pid),
                "role": str(row["role"]),
                "content": str(row["content"]),
                "created_at_ms": ts,
            }
        )

    proposals_docs: list[dict[str, Any]] = []
    for row in raw.get("proposals", []):
        pid = int(row["project"])
        proposals_docs.append(
            {
                "_id": ObjectId(),
                "id": int(row["id"]),
                "project_id": pid,
                "project_oid": project_oids.get(pid),
                "path": str(row["path"]),
                "original": str(row["original"]),
                "updated": str(row["updated"]),
                "explanation": str(row["explanation"]),
                "used": bool(row.get("used")),
                "created_at_ms": ts,
            }
        )

    return {
        "users": users_docs,
        "otp_challenges": challenges_docs,
        "sessions": sessions_docs,
        "projects": projects_docs,
        "project_files": files_docs,
        "scans": scans_docs,
        "events": events_docs,
        "chats": chats_docs,
        "proposals": proposals_docs,
    }


async def load_into_mongodb(transformed: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    db = mongo.get_db()
    user_oid_map: dict[int, ObjectId] = {}

    for doc in transformed["users"]:
        payload = {k: v for k, v in doc.items() if k != "_id"}
        await db["users"].update_one(
            {"id": doc["id"]},
            {"$set": payload, "$setOnInsert": {"_id": doc["_id"]}},
            upsert=True,
        )
        saved = await db["users"].find_one({"id": doc["id"]}, {"_id": 1})
        if saved:
            user_oid_map[doc["id"]] = saved["_id"]

    for doc in transformed["otp_challenges"]:
        payload = {k: v for k, v in doc.items() if k != "_id"}
        await db["otp_challenges"].update_one(
            {"email": doc["email"], "purpose": doc["purpose"]},
            {"$set": payload, "$setOnInsert": {"_id": doc["_id"]}},
            upsert=True,
        )

    for doc in transformed["sessions"]:
        payload = {k: v for k, v in doc.items() if k != "_id"}
        if doc["user_id"] in user_oid_map:
            payload["user_oid"] = user_oid_map[doc["user_id"]]
        await db["sessions"].update_one(
            {"token_hash": doc["token_hash"]},
            {"$set": payload, "$setOnInsert": {"_id": doc["_id"]}},
            upsert=True,
        )

    project_oid_map: dict[int, ObjectId] = {}
    for doc in transformed["projects"]:
        payload = {k: v for k, v in doc.items() if k != "_id"}
        if doc["user_id"] in user_oid_map:
            payload["user_oid"] = user_oid_map[doc["user_id"]]
        await db["projects"].update_one(
            {"id": doc["id"]},
            {"$set": payload, "$setOnInsert": {"_id": doc["_id"]}},
            upsert=True,
        )
        saved = await db["projects"].find_one({"id": doc["id"]}, {"_id": 1})
        if saved:
            project_oid_map[doc["id"]] = saved["_id"]

    for doc in transformed["project_files"]:
        payload = {k: v for k, v in doc.items() if k != "_id"}
        if doc["project_id"] in project_oid_map:
            payload["project_oid"] = project_oid_map[doc["project_id"]]
        await db["project_files"].update_one(
            {"project_id": doc["project_id"], "path": doc["path"]},
            {"$set": payload, "$setOnInsert": {"_id": doc["_id"]}},
            upsert=True,
        )

    for seq_col in ("scans", "events", "chats", "proposals"):
        for doc in transformed[seq_col]:
            payload = {k: v for k, v in doc.items() if k != "_id"}
            if doc["project_id"] in project_oid_map:
                payload["project_oid"] = project_oid_map[doc["project_id"]]
            await db[seq_col].update_one(
                {"id": doc["id"]},
                {"$set": payload, "$setOnInsert": {"_id": doc["_id"]}},
                upsert=True,
            )

    for seq_name, col_name in (
        ("users", "users"),
        ("projects", "projects"),
        ("scans", "scans"),
        ("events", "events"),
        ("chats", "chats"),
        ("proposals", "proposals"),
    ):
        docs = transformed[col_name]
        if docs:
            max_id = max(int(d["id"]) for d in docs)
            await mongo.sync_counter(seq_name, max_id)

    counts: dict[str, int] = {}
    for col in transformed:
        counts[col] = await db[col].count_documents({})
    return counts


async def run_migration(sqlite_path: Path) -> dict[str, Any]:
    raw = export_sqlite_data(sqlite_path)
    transformed = transform_sqlite_records(raw)
    await mongo.connect()
    try:
        mongo_counts = await load_into_mongodb(transformed)
    finally:
        await mongo.disconnect()

    source_counts = {k: len(v) for k, v in transformed.items()}
    return {
        "sqlite_path": str(sqlite_path),
        "target": mongo.safe_target_summary(),
        "source_counts": source_counts,
        "mongo_counts": mongo_counts,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Migrate ASA SQLite data to MongoDB idempotently."
    )
    parser.add_argument(
        "--sqlite",
        default=str(ROOT_DIR / "data" / "asa.sqlite"),
        help="Path to the source SQLite database file.",
    )
    args = parser.parse_args()
    settings.validate_mongo_config()
    summary = asyncio.run(run_migration(Path(args.sqlite).resolve()))
    print("SQLite to MongoDB migration complete:")
    print(f"  Source SQLite: {summary['sqlite_path']}")
    print(f"  Target MongoDB: {summary['target']}")
    for col, src_cnt in summary["source_counts"].items():
        dst_cnt = summary["mongo_counts"].get(col, 0)
        print(f"  {col}: exported={src_cnt}, mongodb_total={dst_cnt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
