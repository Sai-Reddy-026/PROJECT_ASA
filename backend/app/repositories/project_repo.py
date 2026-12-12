from __future__ import annotations

import hashlib
import re
import time
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING, ReturnDocument

from app.database.mongo import mongo


class ProjectRepository:
    async def list_projects(
        self,
        user_id: int,
        search: str | None = None,
        limit: int | None = None,
        skip: int = 0,
    ) -> list[dict[str, Any]]:
        db = mongo.get_db()
        filt: dict[str, Any] = {"user_id": user_id}
        if search and search.strip():
            pattern = re.escape(search.strip())
            filt["$or"] = [
                {"name": {"$regex": pattern, "$options": "i"}},
                {"repo": {"$regex": pattern, "$options": "i"}},
            ]
        cursor = db["projects"].find(filt).sort("id", DESCENDING)
        if skip > 0:
            cursor = cursor.skip(skip)
        if limit is not None and limit > 0:
            cursor = cursor.limit(limit)
        return await cursor.to_list(length=limit or 500)

    async def find_project_for_user(
        self, project_id: int, user_id: int
    ) -> dict[str, Any] | None:
        db = mongo.get_db()
        return await db["projects"].find_one({"id": project_id, "user_id": user_id})

    async def find_project_by_ingest_token(
        self, project_id: int, token_hash: str
    ) -> dict[str, Any] | None:
        db = mongo.get_db()
        return await db["projects"].find_one(
            {"id": project_id, "ingest_token_hash": token_hash}
        )

    async def create_project_with_files(
        self,
        user_id: int,
        user_oid: ObjectId | None,
        name: str,
        repo: str,
        demo: bool,
        config: dict[str, Any],
        files: list[dict[str, str]],
    ) -> dict[str, Any]:
        db = mongo.get_db()
        now_ms = int(time.time() * 1000)
        async with mongo.transaction() as session:
            project_id = await mongo.next_id("projects", session=session)
            project_oid = ObjectId()
            project_doc = {
                "_id": project_oid,
                "id": project_id,
                "user_id": user_id,
                "user_oid": user_oid,
                "name": name,
                "repo": repo,
                "demo": demo,
                "config": config,
                "ingest_token_hash": None,
                "created_at_ms": now_ms,
                "updated_at_ms": now_ms,
            }
            try:
                await db["projects"].insert_one(project_doc, session=session)
                if files:
                    file_docs = [
                        {
                            "_id": ObjectId(),
                            "project_id": project_id,
                            "project_oid": project_oid,
                            "path": f["path"],
                            "body": f["body"],
                            "size_bytes": len(f["body"].encode("utf-8")),
                            "updated_at_ms": now_ms,
                        }
                        for f in files
                    ]
                    await db["project_files"].insert_many(file_docs, session=session)
            except Exception:
                if session is None:
                    await db["project_files"].delete_many({"project_id": project_id})
                    await db["projects"].delete_one({"id": project_id})
                raise
            return project_doc

    async def update_project_ingest_token(
        self, project_id: int, token_hash: str
    ) -> None:
        db = mongo.get_db()
        await db["projects"].update_one(
            {"id": project_id},
            {
                "$set": {
                    "ingest_token_hash": token_hash,
                    "updated_at_ms": int(time.time() * 1000),
                }
            },
        )

    async def update_project_settings(
        self, project_id: int, name: str, config: dict[str, Any]
    ) -> None:
        db = mongo.get_db()
        await db["projects"].update_one(
            {"id": project_id},
            {
                "$set": {
                    "name": name,
                    "config": config,
                    "updated_at_ms": int(time.time() * 1000),
                }
            },
        )

    async def replace_project_files_and_repo(
        self,
        project_id: int,
        project_oid: ObjectId | None,
        repo: str,
        files: list[dict[str, str]],
    ) -> None:
        db = mongo.get_db()
        now_ms = int(time.time() * 1000)
        file_docs = [
            {
                "_id": ObjectId(),
                "project_id": project_id,
                "project_oid": project_oid,
                "path": f["path"],
                "body": f["body"],
                "size_bytes": len(f["body"].encode("utf-8")),
                "updated_at_ms": now_ms,
            }
            for f in files
        ]
        async with mongo.transaction() as session:
            backup_files = (
                await db["project_files"].find({"project_id": project_id}).to_list(length=10000)
                if session is None
                else []
            )
            try:
                await db["project_files"].delete_many(
                    {"project_id": project_id}, session=session
                )
                if file_docs:
                    await db["project_files"].insert_many(file_docs, session=session)
                await db["projects"].update_one(
                    {"id": project_id},
                    {"$set": {"repo": repo, "updated_at_ms": now_ms}},
                    session=session,
                )
                await db["proposals"].update_many(
                    {"project_id": project_id},
                    {"$set": {"used": True}},
                    session=session,
                )
            except Exception:
                if session is None:
                    await db["project_files"].delete_many({"project_id": project_id})
                    if backup_files:
                        await db["project_files"].insert_many(backup_files)
                raise

    async def list_file_paths(self, project_id: int) -> list[str]:
        db = mongo.get_db()
        cursor = (
            db["project_files"]
            .find({"project_id": project_id}, {"path": 1, "_id": 0})
            .sort("path", ASCENDING)
        )
        docs = await cursor.to_list(length=10000)
        return [d["path"] for d in docs]

    async def get_files_for_scan(self, project_id: int) -> list[dict[str, Any]]:
        db = mongo.get_db()
        cursor = (
            db["project_files"]
            .find({"project_id": project_id}, {"path": 1, "body": 1, "_id": 0})
            .sort("path", ASCENDING)
        )
        return await cursor.to_list(length=10000)

    async def get_file(self, project_id: int, path: str) -> dict[str, Any] | None:
        db = mongo.get_db()
        return await db["project_files"].find_one(
            {"project_id": project_id, "path": path},
            {"path": 1, "body": 1, "_id": 0},
        )

    async def upsert_file(
        self,
        project_id: int,
        project_oid: ObjectId | None,
        path: str,
        body: str,
    ) -> None:
        db = mongo.get_db()
        await db["project_files"].update_one(
            {"project_id": project_id, "path": path},
            {
                "$set": {
                    "project_id": project_id,
                    "project_oid": project_oid,
                    "path": path,
                    "body": body,
                    "size_bytes": len(body.encode("utf-8")),
                    "updated_at_ms": int(time.time() * 1000),
                },
                "$setOnInsert": {"_id": ObjectId()},
            },
            upsert=True,
        )

    async def delete_file(self, project_id: int, path: str) -> None:
        db = mongo.get_db()
        await db["project_files"].delete_one({"project_id": project_id, "path": path})

    async def insert_scan(
        self,
        project_id: int,
        project_oid: ObjectId | None,
        time_iso: str,
        duration: int,
        findings: list[dict[str, Any]],
        score: int,
    ) -> int:
        db = mongo.get_db()
        scan_id = await mongo.next_id("scans")
        await db["scans"].insert_one(
            {
                "_id": ObjectId(),
                "id": scan_id,
                "project_id": project_id,
                "project_oid": project_oid,
                "time": time_iso,
                "duration": duration,
                "findings": findings,
                "score": score,
            }
        )
        return scan_id

    async def latest_scan(self, project_id: int) -> dict[str, Any] | None:
        db = mongo.get_db()
        doc = await db["scans"].find_one(
            {"project_id": project_id}, sort=[("id", DESCENDING)]
        )
        if not doc:
            return None
        return {
            "id": int(doc["id"]),
            "project": int(doc["project_id"]),
            "time": doc["time"],
            "duration": int(doc["duration"]),
            "findings": doc["findings"],
            "score": int(doc["score"]),
        }

    async def list_scans(
        self, project_id: int, limit: int | None = None, skip: int = 0
    ) -> list[dict[str, Any]]:
        db = mongo.get_db()
        cursor = (
            db["scans"]
            .find({"project_id": project_id})
            .sort("id", DESCENDING)
        )
        if skip > 0:
            cursor = cursor.skip(skip)
        if limit is not None and limit > 0:
            cursor = cursor.limit(limit)
        docs = await cursor.to_list(length=limit or 500)
        return [
            {
                "id": int(d["id"]),
                "time": d["time"],
                "duration": int(d["duration"]),
                "score": int(d["score"]),
                "count": len(d.get("findings") or []),
            }
            for d in docs
        ]

    async def get_scan(self, project_id: int, scan_id: int) -> dict[str, Any] | None:
        db = mongo.get_db()
        doc = await db["scans"].find_one({"project_id": project_id, "id": scan_id})
        if not doc:
            return None
        return {
            "id": int(doc["id"]),
            "project": int(doc["project_id"]),
            "time": doc["time"],
            "duration": int(doc["duration"]),
            "findings": doc["findings"],
            "score": int(doc["score"]),
        }

    async def insert_event(
        self,
        project_id: int,
        project_oid: ObjectId | None,
        time_iso: str,
        record: dict[str, Any],
    ) -> int:
        db = mongo.get_db()
        event_id = await mongo.next_id("events")
        await db["events"].insert_one(
            {
                "_id": ObjectId(),
                "id": event_id,
                "project_id": project_id,
                "project_oid": project_oid,
                "time": time_iso,
                "record": record,
            }
        )
        return event_id

    async def list_events(
        self,
        project_id: int,
        limit: int = 500,
        severity: str | None = None,
        status: str | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        db = mongo.get_db()
        filt: dict[str, Any] = {"project_id": project_id}
        if severity and severity != "All":
            filt["record.severity"] = severity
        if status and status != "All":
            filt["record.status"] = status
        if search and search.strip():
            pattern = re.escape(search.strip())
            filt["$or"] = [
                {"record.category": {"$regex": pattern, "$options": "i"}},
                {"record.location": {"$regex": pattern, "$options": "i"}},
                {"record.ip": {"$regex": pattern, "$options": "i"}},
            ]
        docs = (
            await db["events"]
            .find(filt)
            .sort("id", DESCENDING)
            .limit(limit)
            .to_list(length=limit)
        )
        return [{"id": int(d["id"]), "time": d["time"], **d["record"]} for d in docs]

    async def get_event(
        self, project_id: int, event_id: int
    ) -> dict[str, Any] | None:
        db = mongo.get_db()
        doc = await db["events"].find_one(
            {"project_id": project_id, "id": event_id}
        )
        if not doc:
            return None
        return {"id": int(doc["id"]), "time": doc["time"], **doc["record"]}

    async def list_chats(
        self, project_id: int, limit: int | None = None, reverse: bool = False
    ) -> list[dict[str, Any]]:
        db = mongo.get_db()
        direction = DESCENDING if reverse else ASCENDING
        cursor = (
            db["chats"]
            .find(
                {"project_id": project_id},
                {"role": 1, "content": 1, "provider": 1, "model": 1, "_id": 0},
            )
            .sort("id", direction)
        )
        if limit is not None:
            cursor = cursor.limit(limit)
        docs = await cursor.to_list(length=limit or 5000)
        if reverse:
            docs.reverse()
        return docs

    async def append_chat_pair(
        self,
        project_id: int,
        project_oid: ObjectId | None,
        question: str,
        answer: str,
        provider: str | None = None,
        model: str | None = None,
    ) -> None:
        db = mongo.get_db()
        now_ms = int(time.time() * 1000)
        for role, content in (("user", question), ("assistant", answer)):
            chat_id = await mongo.next_id("chats")
            doc: dict[str, Any] = {
                "_id": ObjectId(),
                "id": chat_id,
                "project_id": project_id,
                "project_oid": project_oid,
                "role": role,
                "content": content,
                "created_at_ms": now_ms,
            }
            if role == "assistant" and provider:
                doc["provider"] = provider
            if role == "assistant" and model:
                doc["model"] = model
            await db["chats"].insert_one(doc)

    @staticmethod
    def compute_snapshot_hash(files: list[dict[str, Any]]) -> str:
        hasher = hashlib.sha256()
        for item in sorted(files, key=lambda d: str(d.get("path") or "")):
            path = str(item.get("path") or "")
            body = str(item.get("body") or "")
            file_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
            hasher.update(f"{path}\0{file_hash}\n".encode("utf-8"))
        return hasher.hexdigest()

    async def get_snapshot_hash(self, project_id: int) -> str:
        files = await self.get_files_for_scan(project_id)
        return self.compute_snapshot_hash(files)

    @staticmethod
    def _serialize_ai_review(
        doc: dict[str, Any], current_snapshot_hash: str | None = None
    ) -> dict[str, Any]:
        snap = str(doc.get("snapshot_hash") or "")
        return {
            "id": int(doc["id"]),
            "project": int(doc["project_id"]),
            "snapshotHash": snap,
            "snapshotStale": (
                current_snapshot_hash is not None and snap != current_snapshot_hash
            ),
            "time": doc["time"],
            "duration": int(doc.get("duration") or 0),
            "status": doc.get("status", "running"),
            "partial": bool(doc.get("partial")),
            "provider": doc.get("provider", ""),
            "model": doc.get("model", ""),
            "score": doc.get("score"),
            "scoreExplanation": doc.get("score_explanation"),
            "scoreReasons": doc.get("score_reasons") or [],
            "progress": doc.get("progress") or {},
            "coverage": doc.get("coverage") or {},
            "findings": doc.get("findings") or [],
            "error": doc.get("error"),
            "scopeNote": doc.get("scope_note") or "",
        }

    async def create_ai_review(
        self,
        project_id: int,
        project_oid: ObjectId | None,
        snapshot_hash: str,
        time_iso: str,
        provider: str,
        model: str,
        progress: dict[str, Any],
        coverage: dict[str, Any],
    ) -> int:
        db = mongo.get_db()
        review_id = await mongo.next_id("ai_reviews")
        await db["ai_reviews"].insert_one(
            {
                "_id": ObjectId(),
                "id": review_id,
                "project_id": project_id,
                "project_oid": project_oid,
                "snapshot_hash": snapshot_hash,
                "time": time_iso,
                "duration": 0,
                "status": "running",
                "partial": False,
                "provider": provider,
                "model": model,
                "score": None,
                "score_explanation": None,
                "score_reasons": [],
                "progress": progress,
                "coverage": coverage,
                "findings": [],
                "error": None,
                "scope_note": "Completed review covers only the listed scope; it does not claim every possible defect was found.",
            }
        )
        return review_id

    async def update_ai_review(self, review_id: int, fields: dict[str, Any]) -> None:
        db = mongo.get_db()
        await db["ai_reviews"].update_one({"id": review_id}, {"$set": fields})

    async def latest_ai_review(
        self, project_id: int, current_snapshot_hash: str | None = None
    ) -> dict[str, Any] | None:
        db = mongo.get_db()
        doc = await db["ai_reviews"].find_one(
            {"project_id": project_id}, sort=[("id", DESCENDING)]
        )
        if not doc:
            return None
        return self._serialize_ai_review(doc, current_snapshot_hash)

    async def list_ai_reviews(
        self,
        project_id: int,
        current_snapshot_hash: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        db = mongo.get_db()
        docs = (
            await db["ai_reviews"]
            .find({"project_id": project_id})
            .sort("id", DESCENDING)
            .limit(limit)
            .to_list(length=limit)
        )
        return [
            {
                "id": int(d["id"]),
                "time": d["time"],
                "duration": int(d.get("duration") or 0),
                "status": d.get("status", "failed"),
                "partial": bool(d.get("partial")),
                "provider": d.get("provider", ""),
                "model": d.get("model", ""),
                "score": d.get("score"),
                "count": len(d.get("findings") or []),
                "snapshotHash": str(d.get("snapshot_hash") or ""),
                "snapshotStale": (
                    current_snapshot_hash is not None
                    and str(d.get("snapshot_hash") or "") != current_snapshot_hash
                ),
                "error": d.get("error"),
            }
            for d in docs
        ]

    async def get_ai_review(
        self,
        project_id: int,
        review_id: int,
        current_snapshot_hash: str | None = None,
    ) -> dict[str, Any] | None:
        db = mongo.get_db()
        doc = await db["ai_reviews"].find_one(
            {"project_id": project_id, "id": review_id}
        )
        if not doc:
            return None
        return self._serialize_ai_review(doc, current_snapshot_hash)

    async def create_proposal(
        self,
        project_id: int,
        project_oid: ObjectId | None,
        path: str,
        original: str,
        updated: str,
        explanation: str,
    ) -> int:
        db = mongo.get_db()
        proposal_id = await mongo.next_id("proposals")
        await db["proposals"].insert_one(
            {
                "_id": ObjectId(),
                "id": proposal_id,
                "project_id": project_id,
                "project_oid": project_oid,
                "path": path,
                "original": original,
                "updated": updated,
                "explanation": explanation,
                "used": False,
                "created_at_ms": int(time.time() * 1000),
            }
        )
        return proposal_id

    async def apply_proposal(self, project_id: int, proposal_id: int) -> bool:
        db = mongo.get_db()
        now_ms = int(time.time() * 1000)
        async with mongo.transaction() as session:
            proposal = await db["proposals"].find_one_and_update(
                {"id": proposal_id, "project_id": project_id, "used": False},
                {"$set": {"used": True}},
                return_document=ReturnDocument.BEFORE,
                session=session,
            )
            if not proposal:
                return False
            res = await db["project_files"].update_one(
                {
                    "project_id": project_id,
                    "path": proposal["path"],
                    "body": proposal["original"],
                },
                {
                    "$set": {
                        "body": proposal["updated"],
                        "size_bytes": len(proposal["updated"].encode("utf-8")),
                        "updated_at_ms": now_ms,
                    }
                },
                session=session,
            )
            if res.modified_count == 0:
                if session is None:
                    await db["proposals"].update_one(
                        {"id": proposal_id},
                        {"$set": {"used": False}},
                    )
                return False
            return True


project_repo = ProjectRepository()
