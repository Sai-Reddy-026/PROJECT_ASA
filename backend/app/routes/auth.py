from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.config.settings import settings
from app.middleware.security import rate_limit
from app.services.auth_service import get_otp_delivery_channel, handle_auth_action

router = APIRouter(prefix="/api/auth", tags=["auth"])


async def _json_dict(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


@router.get("/delivery")
async def get_auth_delivery():
    return {
        "ok": True,
        "delivery": get_otp_delivery_channel(),
        "otpExpirySeconds": round(settings.otp_expiry_ms / 1000),
        "resendCooldownSeconds": round(settings.otp_resend_cooldown_ms / 1000),
    }


@router.post("/resend", dependencies=[Depends(rate_limit(10, "auth_resend")), Depends(rate_limit(25, "auth"))])
async def post_resend(request: Request, response: Response):
    body = await _json_dict(request)
    return await handle_auth_action("resend", body, request, response)


@router.post("/recover", dependencies=[Depends(rate_limit(10, "auth_recover")), Depends(rate_limit(25, "auth"))])
async def post_recover(request: Request, response: Response):
    body = await _json_dict(request)
    return await handle_auth_action("recover", body, request, response)


@router.post("/{action}", dependencies=[Depends(rate_limit(25, "auth"))])
async def post_auth_action(action: str, request: Request, response: Response):
    body = await _json_dict(request)
    return await handle_auth_action(action, body, request, response)
