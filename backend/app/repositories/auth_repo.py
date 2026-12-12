from __future__ import annotations

import time
from typing import Any

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.database.mongo import mongo
from app.utils.http import fail


class AuthRepository:
    async def find_user_by_email(self, email: str) -> dict[str, Any] | None:
        db = mongo.get_db()
        return await db["users"].find_one({"email": email})

    async def find_user_by_id(self, user_id: int) -> dict[str, Any] | None:
        db = mongo.get_db()
        return await db["users"].find_one({"id": user_id})

    async def create_user(
        self,
        email: str,
        name: str,
        password_hash: str,
        role: str = "member",
    ) -> dict[str, Any]:
        db = mongo.get_db()
        user_id = await mongo.next_id("users")
        now_ms = int(time.time() * 1000)
        doc = {
            "_id": ObjectId(),
            "id": user_id,
            "email": email,
            "name": name,
            "password_hash": password_hash,
            "role": role,
            "verified": False,
            "created_at_ms": now_ms,
            "updated_at_ms": now_ms,
        }
        try:
            await db["users"].insert_one(doc)
        except DuplicateKeyError:
            fail(
                409,
                "Account exists or is awaiting verification. Use Sign in or Verify account.",
            )
        return doc

    async def delete_unverified_user(self, email: str) -> None:
        db = mongo.get_db()
        await db["users"].delete_one({"email": email, "verified": False})

    async def update_user_password(self, email: str, password_hash: str) -> None:
        db = mongo.get_db()
        async with mongo.transaction() as session:
            await db["users"].update_one(
                {"email": email},
                {
                    "$set": {
                        "password_hash": password_hash,
                        "updated_at_ms": int(time.time() * 1000),
                    }
                },
                session=session,
            )
            user = await db["users"].find_one({"email": email}, session=session)
            if user:
                await db["sessions"].delete_many(
                    {"user_id": user["id"]},
                    session=session,
                )

    async def update_user_name(self, user_id: int, name: str) -> None:
        db = mongo.get_db()
        await db["users"].update_one(
            {"id": user_id},
            {"$set": {"name": name, "updated_at_ms": int(time.time() * 1000)}},
        )

    async def get_challenge(self, email: str, purpose: str) -> dict[str, Any] | None:
        db = mongo.get_db()
        return await db["otp_challenges"].find_one({"email": email, "purpose": purpose})

    async def upsert_challenge(
        self,
        email: str,
        purpose: str,
        code_hash: str,
        expires_ms: int,
        sent_at_ms: int,
        tries: int = 0,
    ) -> None:
        db = mongo.get_db()
        await db["otp_challenges"].update_one(
            {"email": email, "purpose": purpose},
            {
                "$set": {
                    "email": email,
                    "purpose": purpose,
                    "code_hash": code_hash,
                    "expires_ms": expires_ms,
                    "tries": tries,
                    "sent_at_ms": sent_at_ms,
                }
            },
            upsert=True,
        )

    async def increment_challenge_tries(self, email: str, purpose: str) -> None:
        db = mongo.get_db()
        await db["otp_challenges"].update_one(
            {"email": email, "purpose": purpose},
            {"$inc": {"tries": 1}},
        )

    async def delete_challenge(self, email: str, purpose: str) -> None:
        db = mongo.get_db()
        await db["otp_challenges"].delete_one({"email": email, "purpose": purpose})

    async def create_session(
        self,
        token_hash: str,
        user_id: int,
        user_oid: ObjectId,
        expires_ms: int,
    ) -> None:
        db = mongo.get_db()
        await db["sessions"].insert_one(
            {
                "_id": ObjectId(),
                "token_hash": token_hash,
                "user_id": user_id,
                "user_oid": user_oid,
                "expires_ms": expires_ms,
                "created_at_ms": int(time.time() * 1000),
            }
        )

    async def find_session_user(self, token_hash: str, now_ms: int) -> dict[str, Any] | None:
        db = mongo.get_db()
        sess = await db["sessions"].find_one(
            {"token_hash": token_hash, "expires_ms": {"$gt": now_ms}}
        )
        if not sess:
            return None
        user = await db["users"].find_one({"id": sess["user_id"]})
        if not user:
            return None
        return {
            "id": int(user["id"]),
            "email": user["email"],
            "name": user["name"],
            "role": user.get("role", "member"),
        }

    async def delete_session(self, token_hash: str) -> None:
        db = mongo.get_db()
        await db["sessions"].delete_one({"token_hash": token_hash})

    async def verify_user_and_consume_challenge(
        self,
        email: str,
        purpose: str,
    ) -> None:
        db = mongo.get_db()
        async with mongo.transaction() as session:
            await db["otp_challenges"].delete_one(
                {"email": email, "purpose": purpose},
                session=session,
            )
            await db["users"].update_one(
                {"email": email},
                {"$set": {"verified": True, "updated_at_ms": int(time.time() * 1000)}},
                session=session,
            )


auth_repo = AuthRepository()
