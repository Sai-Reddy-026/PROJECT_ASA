from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, Request, status

from app.middleware.security import rate_limit
from app.models.schemas import validate_event_data
from app.repositories.project_repo import project_repo
from app.utils.http import fail, iso_now

router = APIRouter(prefix="/api/ingest", tags=["ingest"])


async def _json_dict(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


@router.post(
    "/{project_id}",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(240, "ingest"))],
)
async def ingest_event(project_id: int, request: Request):
    auth_header = request.headers.get("authorization", "")
    key = auth_header.removeprefix("Bearer ").strip() if auth_header.startswith("Bearer ") else ""
    if not key:
        fail(401, "Invalid ingestion token.")
    token_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()
    project = await project_repo.find_project_by_ingest_token(project_id, token_hash)
    if not project:
        fail(401, "Invalid ingestion token.")

    body = await _json_dict(request)
    data = validate_event_data(body)
    await project_repo.insert_event(
        project_id=project_id,
        project_oid=project.get("_id"),
        time_iso=iso_now(),
        record={**data, "source": "Runtime"},
    )
    return {"ok": True}
