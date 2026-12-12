from __future__ import annotations

import time
from typing import Any

from fastapi import Request

from app.repositories.auth_repo import auth_repo
from app.services.auth_service import (
    decode_access_jwt,
    digest,
    extract_session_token,
)
from app.utils.http import fail


async def require_session(request: Request) -> dict[str, Any]:
    token = extract_session_token(request)
    if token:
        user = await auth_repo.find_session_user(
            digest(token), int(time.time() * 1000)
        )
        if user:
            return user

    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        claims = decode_access_jwt(auth_header[7:].strip())
        if claims and claims.get("sub", "").isdigit():
            db_user = await auth_repo.find_user_by_id(int(claims["sub"]))
            if db_user and db_user.get("verified"):
                return {
                    "id": int(db_user["id"]),
                    "email": db_user["email"],
                    "name": db_user["name"],
                    "role": db_user.get("role", "member"),
                }

    fail(401, "Sign in to continue.")
    raise AssertionError("unreachable")
