from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.ai.provider_client import (
    get_ai_status,
    infer,
    list_ollama_models,
    list_openai_models,
)
from app.database.mongo import mongo
from app.middleware.auth import require_session
from app.middleware.security import rate_limit
from app.models.schemas import text_field
from app.services.auth_service import get_otp_delivery_channel
from app.utils.http import fail

_STARTED_AT = time.monotonic()

public_health_router = APIRouter(prefix="/api/health", tags=["health"])
ai_status_router = APIRouter(prefix="/api/ai", tags=["ai"])


@public_health_router.get("")
async def health_check():
    db = await mongo.health_check()
    return {
        "ok": bool(db.get("connected")),
        "service": "asa-backend",
        "database": db,
        "otpDelivery": get_otp_delivery_channel(),
        "uptimeSeconds": round(time.monotonic() - _STARTED_AT),
    }


@ai_status_router.get("/status")
async def ai_status(_user=Depends(require_session)):
    return await get_ai_status()


@ai_status_router.get("/ollama/models")
async def ollama_models(_user=Depends(require_session)):
    return {"models": await list_ollama_models()}


@ai_status_router.post("/openai/models", dependencies=[Depends(rate_limit(10, "openai_models"))])
async def openai_models(
    request: Request,
    _user=Depends(require_session),
):
    try:
        body: Any = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    api_key = body.get("apiKey") if isinstance(body.get("apiKey"), str) else None
    verify = bool(body.get("verify", True))
    return await list_openai_models(api_key=api_key, verify_flash=verify)


@ai_status_router.post("/test", dependencies=[Depends(rate_limit(10, "model_test"))])
async def test_ai_model(
    request: Request,
    _user=Depends(require_session),
):
    try:
        body: Any = await request.json()
    except Exception:
        fail(400, "Invalid model test request.")
    if not isinstance(body, dict):
        fail(400, "Invalid model test request.")
    provider = body.get("provider")
    model = body.get("model")
    if provider not in ("ollama", "openai") or not text_field(model, 120):
        fail(400, "Choose a provider and enter its model name.")

    selected_model = model.strip()
    if provider == "ollama":
        installed = await list_ollama_models()
        if selected_model not in installed:
            fail(
                422,
                "The selected Ollama model is not installed. Refresh installed models and select a tag.",
            )

    answer = await infer(
        {
            "provider": provider,
            "model": selected_model,
            "apiKey": body.get("apiKey") if isinstance(body.get("apiKey"), str) else None,
        },
        [
            {
                "role": "user",
                "content": "Reply with a short greeting confirming the model is ready.",
            }
        ],
    )
    if not isinstance(answer, str) or not answer.strip():
        fail(502, "Model provider returned no text.")
    return {"ok": True, "provider": provider, "model": selected_model}
