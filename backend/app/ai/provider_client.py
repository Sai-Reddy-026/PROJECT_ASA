from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.config.settings import settings
from app.utils.http import AppError, fail

_GEMINI_FLASH_PREFERRED = [
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.6-flash",
]
_NON_TEXT_FLASH_TOKENS = (
    "tts",
    "image",
    "audio",
    "live",
    "robotics",
    "customtools",
    "omni",
)


async def infer(
    options: dict[str, Any],
    messages: list[dict[str, Any]],
    json_mode: bool = False,
    response_schema: dict[str, Any] | None = None,
) -> str:
    provider = options.get("provider")
    model = options.get("model")
    api_key = options.get("apiKey")
    if (
        provider not in ("openai", "ollama")
        or not isinstance(model, str)
        or not model.strip()
        or len(model) > 120
    ):
        fail(400, "Choose a provider and enter its model name.")

    cloud = provider == "openai"
    key = api_key or settings.ai.openai_api_key
    if cloud and not key:
        fail(422, "Enter an API key in Settings or set OPENAI_API_KEY on the server.")

    endpoint = settings.ai.openai_base_url if cloud else settings.ai.ollama_url
    body: dict[str, Any] = {
        "model": model.strip(),
        "messages": messages,
        "stream": False,
    }
    if json_mode:
        if cloud:
            body["response_format"] = {"type": "json_object"}
            body["temperature"] = 0
        else:
            schema = response_schema or options.get("responseSchema")
            body["format"] = schema if isinstance(schema, dict) else "json"
            body["options"] = {"temperature": 0}

    headers = {"Content-Type": "application/json"}
    if cloud:
        headers["Authorization"] = f"Bearer {key}"

    target_url = endpoint + ("/chat/completions" if cloud else "/api/chat")
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(target_url, headers=headers, json=body)
    except httpx.TimeoutException:
        fail(504, "The model provider timed out. Check the service and retry.")
    except httpx.HTTPError:
        fail(
            503,
            "Cannot reach the model provider. Check its address and that the service is running.",
        )

    if not response.is_success:
        model_missing = False
        try:
            err_payload = response.json()
            raw_msg = (
                err_payload.get("error", {}).get("message")
                if isinstance(err_payload.get("error"), dict)
                else err_payload.get("error")
            )
            if isinstance(raw_msg, str):
                normalized = raw_msg.lower()
                model_missing = (
                    not cloud
                    and "model" in normalized
                    and ("not found" in normalized or "does not exist" in normalized)
                )
        except Exception:
            pass
        if model_missing:
            fail(
                422,
                "The selected Ollama model is no longer available. Refresh installed models and select a tag.",
            )
        fail(
            502,
            f"Model provider returned HTTP {response.status_code}. Check credentials, model availability and quota.",
        )

    result = response.json()
    if cloud:
        choices = result.get("choices") or []
        answer = (
            choices[0].get("message", {}).get("content")
            if choices and isinstance(choices[0], dict)
            else None
        )
    else:
        answer = (
            result.get("message", {}).get("content")
            if isinstance(result.get("message"), dict)
            else None
        )
    if not isinstance(answer, str) or not answer.strip():
        fail(502, "Provider returned no text.")
    return answer[:32000]


async def list_ollama_models(timeout_seconds: float = 2.5) -> list[str]:
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.get(f"{settings.ai.ollama_url}/api/tags")
    except httpx.TimeoutException:
        fail(504, "Timed out while checking Ollama. Check the service and retry.")
    except httpx.HTTPError:
        fail(503, "Cannot reach Ollama. Check OLLAMA_URL and that Ollama is running.")

    if not response.is_success:
        fail(
            502,
            f"Ollama returned HTTP {response.status_code} while listing installed models.",
        )
    try:
        payload = response.json()
    except ValueError:
        fail(502, "Ollama returned an invalid installed-model list.")
    raw_models = payload.get("models") if isinstance(payload, dict) else None
    if raw_models is None:
        raw_models = []
    if not isinstance(raw_models, list):
        fail(502, "Ollama returned an invalid installed-model list.")
    return [
        tag
        for item in raw_models
        if isinstance(item, dict)
        for tag in [item.get("name") or item.get("model")]
        if isinstance(tag, str) and tag
    ]


async def check_ollama_status(timeout_seconds: float = 2.5) -> dict[str, Any]:
    try:
        models = await list_ollama_models(timeout_seconds)
        return {"reachable": True, "models": models, "error": None}
    except AppError as exc:
        return {
            "reachable": False,
            "models": [],
            "error": exc.message,
        }


def default_cloud_model() -> str:
    """Return the default cloud model identifier matching OPENAI_BASE_URL."""
    base_url = settings.ai.openai_base_url.lower()
    if "googleapis.com" in base_url:
        return "gemini-3.5-flash-lite"
    return "gpt-4o-mini"


def default_ai_config() -> tuple[str, str]:
    """Return synchronous (provider, model) defaults without faking uninstalled tags."""
    if settings.ai.openai_api_key:
        return ("openai", default_cloud_model())
    return ("ollama", "")


async def resolve_default_ai_config() -> tuple[str, str]:
    """Resolve initial (provider, model) defaults using live installed Ollama tags when configured."""
    if settings.ai.openai_api_key:
        return ("openai", default_cloud_model())
    ollama = await check_ollama_status(timeout_seconds=1.5)
    models = ollama.get("models") or []
    if models:
        preferred = next((m for m in models if m == "qwen2.5:3b"), models[0])
        return ("ollama", preferred)
    return ("ollama", "")


async def list_openai_models(
    api_key: str | None = None,
    verify_flash: bool = True,
) -> dict[str, Any]:
    """List available cloud models; for Gemini endpoints, verify which Flash IDs respond cleanly."""
    key = (api_key or "").strip() or settings.ai.openai_api_key
    if not key:
        fail(422, "Enter an API key in Settings or set OPENAI_API_KEY on the server.")

    base = settings.ai.openai_base_url
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"})
    except httpx.TimeoutException:
        fail(504, "Timed out while querying cloud provider models.")
    except httpx.HTTPError:
        fail(503, "Cannot reach the configured cloud AI endpoint. Check OPENAI_BASE_URL.")

    if not resp.is_success:
        fail(
            502 if resp.status_code >= 500 else 422,
            f"Cloud provider returned HTTP {resp.status_code} while listing models. Check API key and endpoint.",
        )

    try:
        payload = resp.json()
    except ValueError:
        fail(502, "Cloud provider returned an invalid model list.")

    raw_data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(raw_data, list):
        fail(502, "Cloud provider returned an invalid model list.")

    all_ids = [
        str(item.get("id", "")).removeprefix("models/")
        for item in raw_data
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item.get("id")
    ]
    is_gemini = "googleapis.com" in base.lower()
    if not is_gemini:
        return {
            "models": all_ids,
            "verifiedFlash": [],
            "defaultModel": default_cloud_model() if default_cloud_model() in all_ids else (all_ids[0] if all_ids else ""),
        }

    flash_candidates: list[str] = []
    for preferred in _GEMINI_FLASH_PREFERRED:
        if preferred in all_ids and preferred not in flash_candidates:
            flash_candidates.append(preferred)
    for mid in all_ids:
        low = mid.lower()
        if "flash" not in low:
            continue
        if any(tok in low for tok in _NON_TEXT_FLASH_TOKENS):
            continue
        if mid not in flash_candidates:
            flash_candidates.append(mid)

    if not verify_flash or not flash_candidates:
        return {
            "models": flash_candidates or all_ids,
            "verifiedFlash": [],
            "defaultModel": flash_candidates[0] if flash_candidates else default_cloud_model(),
        }

    # Verify the top Flash candidates directly against chat/completions to filter out deprecated/404 IDs.
    probe_targets = flash_candidates[:8]
    verified: list[str] = []
    unusable: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=5.0) as probe_client:
        async def probe_one(model_id: str) -> tuple[str, int, str]:
            try:
                r = await probe_client.post(
                    f"{base}/chat/completions",
                    headers=headers,
                    json={
                        "model": model_id,
                        "messages": [{"role": "user", "content": "OK"}],
                        "max_tokens": 1,
                        "stream": False,
                    },
                )
                return (model_id, r.status_code, "" if r.is_success else r.text[:160])
            except Exception as exc:
                return (model_id, 0, type(exc).__name__)

        results = await asyncio.gather(*(probe_one(mid) for mid in probe_targets))

    for model_id, status_code, detail in results:
        if 200 <= status_code < 300:
            verified.append(model_id)
        else:
            unusable.append({"id": model_id, "status": status_code, "reason": detail})

    return {
        "models": verified if verified else flash_candidates,
        "verifiedFlash": verified,
        "unusable": unusable,
        "defaultModel": (
            "gemini-3.5-flash-lite"
            if "gemini-3.5-flash-lite" in verified
            else (verified[0] if verified else (flash_candidates[0] if flash_candidates else default_cloud_model()))
        ),
    }


def check_openai_status() -> dict[str, Any]:
    return {
        "baseUrl": settings.ai.openai_base_url,
        "hasServerKey": bool(settings.ai.openai_api_key),
        "defaultModel": default_cloud_model(),
    }


async def get_ai_status() -> dict[str, Any]:
    return {
        "ollama": await check_ollama_status(),
        "openai": check_openai_status(),
    }
