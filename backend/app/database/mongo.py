from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator
from urllib.parse import parse_qsl, urlparse

import certifi
from bson import ObjectId
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import (
    ConfigurationError,
    OperationFailure,
    PyMongoError,
    ServerSelectionTimeoutError,
)

from app.config.settings import redact_mongo_uri, settings
from app.utils.http import AppError


def _classify_mongo_error(exc: Exception, uri: str) -> str:
    """Format a safe, credential-free MongoDB error message."""
    target = redact_mongo_uri(uri)
    if isinstance(exc, OperationFailure):
        return (
            f"MongoDB authentication failed for {target}. "
            "Verify the MONGO_URI username, password, and authSource. "
            "Atlas database users usually authenticate against admin."
        )
    if isinstance(exc, ConfigurationError):
        return (
            f"Invalid MONGO_URI configuration or SRV lookup failure for {target}. "
            "Verify your MongoDB Atlas connection string."
        )
    if isinstance(exc, ServerSelectionTimeoutError):
        raw_err = str(exc).lower()
        if "tlsv1_alert_internal_error" in raw_err or "tlsv1 alert internal error" in raw_err:
            return (
                f"TLS handshake rejected by MongoDB Atlas ({target}). "
                "Ensure your current IP is allowlisted in Atlas Network Access "
                "(or 0.0.0.0/0 for development) and Cluster0 is active (not paused)."
            )
        return (
            f"Unable to reach MongoDB server ({target}). "
            "Verify MongoDB Atlas Network Access IP allowlist and internet connectivity."
        )
    return f"MongoDB connection failed ({target}): {type(exc).__name__}"


def serialize_value(val: Any) -> Any:
    if isinstance(val, ObjectId):
        return str(val)
    if isinstance(val, list):
        return [serialize_value(item) for item in val]
    if isinstance(val, dict):
        return {k: serialize_value(v) for k, v in val.items()}
    return val


def serialize_doc(doc: dict[str, Any] | None, include_oid: bool = False) -> dict[str, Any] | None:
    if doc is None:
        return None
    out: dict[str, Any] = {}
    for k, v in doc.items():
        if k == "_id":
            if include_oid:
                out["_id"] = str(v)
            continue
        out[k] = serialize_value(v)
    return out


def mongo_client_options(uri: str) -> dict[str, Any]:
    options: dict[str, Any] = {
        "serverSelectionTimeoutMS": 5000,
        "connectTimeoutMS": 5000,
        "appname": "asa-security-analyst",
    }
    parsed = urlparse(uri)
    if parsed.scheme == "mongodb+srv":
        if not any(
            key.lower() == "authsource"
            for key, _value in parse_qsl(parsed.query, keep_blank_values=True)
        ):
            options["authSource"] = "admin"
        options["tlsCAFile"] = certifi.where()
    elif "tls=true" in parsed.query.lower() or "ssl=true" in parsed.query.lower():
        options["tlsCAFile"] = certifi.where()
    return options


class MongoManager:
    def __init__(self) -> None:
        self.client: AsyncMongoClient | None = None
        self.db: AsyncDatabase | None = None
        self.supports_transactions: bool = False
        self.last_error: str | None = None

    async def connect(self) -> None:
        try:
            settings.validate_mongo_config()
        except Exception as exc:
            self.last_error = str(exc)
            raise
        if self.client is not None:
            self.last_error = None
            return
        uri = settings.mongodb_uri
        client: AsyncMongoClient | None = None
        try:
            client = AsyncMongoClient(uri, **mongo_client_options(uri))
            hello = await client.admin.command("hello")
            self.supports_transactions = bool(
                hello.get("setName") or hello.get("msg") == "isdbgrid"
            )
            self.client = client
            self.db = client[settings.mongodb_database]
            await self.ensure_indexes()
            self.last_error = None
        except Exception as exc:
            if client is not None:
                await client.close()
            self.client = None
            self.db = None
            self.supports_transactions = False
            msg = _classify_mongo_error(exc, uri)
            self.last_error = msg
            raise RuntimeError(msg) from exc

    async def disconnect(self) -> None:
        if self.client is not None:
            await self.client.close()
            self.client = None
            self.db = None
            self.supports_transactions = False

    def get_db(self) -> AsyncDatabase:
        if self.db is None:
            raise AppError(
                503,
                self.last_error
                or "MongoDB connection is not initialized. Set MONGO_URI in .env and restart the backend.",
            )
        return self.db

    async def health_check(self) -> dict[str, Any]:
        if self.client is None or self.db is None:
            return {
                "connected": False,
                "engine": "mongodb",
                "database": settings.mongodb_database,
                "error": self.last_error,
            }
        try:
            await self.client.admin.command("ping")
            self.last_error = None
            return {
                "connected": True,
                "engine": "mongodb",
                "database": settings.mongodb_database,
                "transactions": self.supports_transactions,
            }
        except PyMongoError as exc:
            self.last_error = _classify_mongo_error(exc, settings.mongodb_uri)
            return {
                "connected": False,
                "engine": "mongodb",
                "database": settings.mongodb_database,
                "error": self.last_error,
            }

    async def ensure_indexes(self) -> None:
        db = self.get_db()
        await db["users"].create_index([("id", ASCENDING)], unique=True)
        await db["users"].create_index([("email", ASCENDING)], unique=True)

        await db["otp_challenges"].create_index(
            [("email", ASCENDING), ("purpose", ASCENDING)],
            unique=True,
        )

        await db["sessions"].create_index([("token_hash", ASCENDING)], unique=True)
        await db["sessions"].create_index([("user_id", ASCENDING)])
        await db["sessions"].create_index([("expires_ms", ASCENDING)])

        await db["projects"].create_index([("id", ASCENDING)], unique=True)
        await db["projects"].create_index(
            [("user_id", ASCENDING), ("id", DESCENDING)]
        )
        await db["projects"].create_index(
            [("ingest_token_hash", ASCENDING)],
            unique=True,
            partialFilterExpression={"ingest_token_hash": {"$type": "string"}},
        )

        await db["project_files"].create_index(
            [("project_id", ASCENDING), ("path", ASCENDING)],
            unique=True,
        )

        await db["scans"].create_index([("id", ASCENDING)], unique=True)
        await db["scans"].create_index(
            [("project_id", ASCENDING), ("id", DESCENDING)]
        )

        await db["events"].create_index([("id", ASCENDING)], unique=True)
        await db["events"].create_index(
            [("project_id", ASCENDING), ("id", DESCENDING)]
        )

        await db["chats"].create_index([("id", ASCENDING)], unique=True)
        await db["chats"].create_index(
            [("project_id", ASCENDING), ("id", ASCENDING)]
        )

        await db["proposals"].create_index([("id", ASCENDING)], unique=True)
        await db["proposals"].create_index(
            [("project_id", ASCENDING), ("id", ASCENDING)]
        )

        await db["ai_reviews"].create_index([("id", ASCENDING)], unique=True)
        await db["ai_reviews"].create_index(
            [("project_id", ASCENDING), ("id", DESCENDING)]
        )

    async def next_id(
        self,
        sequence: str,
        session: AsyncClientSession | None = None,
    ) -> int:
        db = self.get_db()
        doc = await db["counters"].find_one_and_update(
            {"_id": sequence},
            {"$inc": {"seq": 1}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        return int(doc["seq"])

    async def sync_counter(self, sequence: str, min_value: int) -> None:
        db = self.get_db()
        await db["counters"].update_one(
            {"_id": sequence},
            {"$max": {"seq": int(min_value)}},
            upsert=True,
        )

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncClientSession | None]:
        if self.client is None or not self.supports_transactions:
            yield None
            return
        async with self.client.start_session() as session:
            async with await session.start_transaction():
                yield session

    def safe_target_summary(self) -> str:
        base = redact_mongo_uri(settings.mongodb_uri)
        db_name = settings.mongodb_database
        if base == "<unset>":
            return f"{base}/{db_name}"
        if urlparse(base).path.lstrip("/").split("/", 1)[0] == db_name:
            return base
        return f"{base.rstrip('/')}/{db_name}"


mongo = MongoManager()
