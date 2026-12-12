from __future__ import annotations

import ipaddress
import re
from typing import Any

from app.config.settings import settings
from app.utils.http import fail, format_bytes

SUPPORTED_SOURCE_FILE_RE = re.compile(r"\.(js|jsx|ts|tsx|mjs|cjs|py|json)$", re.IGNORECASE)
EXCLUDED_DIRECTORIES = {"node_modules", "dist", "build", "vendor"}
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def is_eligible_source_path(file_path: str) -> bool:
    if (
        not isinstance(file_path, str)
        or not file_path
        or len(file_path) > 260
        or not SUPPORTED_SOURCE_FILE_RE.search(file_path)
        or file_path.lower().endswith("lock.json")
    ):
        return False
    segments = re.split(r"[\\/]", file_path)
    return not any(
        not seg or seg.startswith(".") or seg in EXCLUDED_DIRECTORIES
        for seg in segments
    )


def text_field(value: Any, max_len: int) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= max_len


def valid_email(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= 254 and bool(EMAIL_RE.match(value))


def strong_password(value: Any) -> bool:
    return isinstance(value, str) and 10 <= len(value) <= 200


def validate_files(files: Any) -> list[dict[str, str]]:
    limits = settings.import_limits
    if not isinstance(files, list) or not files:
        fail(400, "Select at least 1 supported source file.")
    if len(files) > limits.max_files:
        fail(
            422,
            f"Selected {len(files):,} source files, which exceeds the {limits.max_files:,} file limit.",
        )
    seen: set[str] = set()
    total_bytes = 0
    validated: list[dict[str, str]] = []
    for item in files:
        if (
            not isinstance(item, dict)
            or not is_eligible_source_path(item.get("path"))
            or not isinstance(item.get("body"), str)
        ):
            fail(400, "Unsupported or malformed source file entry.")
        path = item["path"]
        body = item["body"]
        if path in seen:
            fail(400, f"Duplicate file path detected: {path}.")
        file_bytes = len(body.encode("utf-8"))
        if file_bytes > limits.max_file_bytes:
            fail(
                422,
                f'File "{path}" is {format_bytes(file_bytes)}, which exceeds the {format_bytes(limits.max_file_bytes)} per-file limit.',
            )
        total_bytes += file_bytes
        seen.add(path)
        validated.append({"path": path, "body": body})
    if total_bytes > limits.max_total_bytes:
        fail(
            422,
            f"Source snapshot is {format_bytes(total_bytes)} ({len(files):,} files), which exceeds the {format_bytes(limits.max_total_bytes)} total limit.",
        )
    return validated


def validate_event_data(body: dict[str, Any]) -> dict[str, Any]:
    req_count = body.get("requests")
    if req_count is not None:
        if (
            isinstance(req_count, bool)
            or not isinstance(req_count, int)
            or req_count < 0
            or req_count > 1_000_000_000
        ):
            fail(400, "Invalid request count.")
    ip_raw = str(body.get("ip") or "")
    try:
        ipaddress.ip_address(ip_raw)
    except ValueError:
        fail(400, "Provide category, valid IP, severity and event status.")
    if (
        not text_field(body.get("category"), 100)
        or body.get("severity") not in ("Critical", "High", "Medium", "Low")
        or body.get("status") not in ("Detected", "Under investigation", "Blocked")
    ):
        fail(400, "Provide category, valid IP, severity and event status.")

    lat = body.get("lat")
    lng = body.get("lng")
    if lat is not None or lng is not None:
        if (
            isinstance(lat, bool)
            or isinstance(lng, bool)
            or not isinstance(lat, (int, float))
            or not isinstance(lng, (int, float))
            or abs(float(lat)) > 85
            or abs(float(lng)) > 180
        ):
            fail(400, "Invalid coordinates.")

    return {
        "requests": req_count,
        "category": body["category"].strip(),
        "ip": ip_raw,
        "severity": body["severity"],
        "status": body["status"],
        "location": str(body.get("location") or "Unknown")[:100],
        "lat": float(lat) if lat is not None else None,
        "lng": float(lng) if lng is not None else None,
        "target": str(body.get("target") or "/")[:150],
    }


def _parse_coordinates(lat: Any, lng: Any) -> tuple[float | None, float | None]:
    if lat is None and lng is None:
        return (None, None)
    if (
        isinstance(lat, bool)
        or isinstance(lng, bool)
        or not isinstance(lat, (int, float))
        or not isinstance(lng, (int, float))
        or abs(float(lat)) > 85
        or abs(float(lng)) > 180
    ):
        fail(400, "Enter both server coordinates or leave both empty.")
    return (float(lat), float(lng))


def validate_project_settings(
    body: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scope = body.get("scope")
    if scope not in (None, "project", "preferences", "model"):
        fail(400, "Invalid settings scope.")
    if scope is not None and existing is None:
        fail(400, "Existing project configuration is required for scoped updates.")

    prev_cfg = (existing.get("config") or {}) if existing else {}
    prev_name = str((existing or {}).get("name") or "")
    prev_provider = (
        prev_cfg.get("provider")
        if prev_cfg.get("provider") in ("openai", "ollama")
        else "ollama"
    )
    prev_model = str(prev_cfg.get("model") or "")

    if scope == "project":
        name_val = body.get("name")
        if not text_field(name_val, 64):
            fail(400, "Enter a project name under 64 characters.")
        parsed_lat, parsed_lng = _parse_coordinates(body.get("lat"), body.get("lng"))
        return {
            "scope": scope,
            "name": name_val.strip(),
            "config": {
                "stack": str(body.get("stack") or "")[:100],
                "model": prev_model,
                "provider": prev_provider,
                "lat": parsed_lat,
                "lng": parsed_lng,
                "serverLocation": str(body.get("serverLocation") or "")[:100],
                "compact": bool(prev_cfg.get("compact")),
                "notifications": bool(prev_cfg.get("notifications")),
            },
        }

    if scope == "preferences":
        if not text_field(prev_name, 64):
            fail(400, "Project name is invalid.")
        return {
            "scope": scope,
            "name": prev_name.strip(),
            "config": {
                "stack": str(prev_cfg.get("stack") or "")[:100],
                "model": prev_model,
                "provider": prev_provider,
                "lat": prev_cfg.get("lat"),
                "lng": prev_cfg.get("lng"),
                "serverLocation": str(prev_cfg.get("serverLocation") or "")[:100],
                "compact": bool(body.get("compact")),
                "notifications": bool(body.get("notifications")),
            },
        }

    if scope == "model":
        if body.get("provider") not in ("openai", "ollama") or not text_field(
            body.get("model"), 120
        ):
            fail(400, "Select a valid provider and model name.")
        if not text_field(prev_name, 64):
            fail(400, "Project name is invalid.")
        return {
            "scope": scope,
            "name": prev_name.strip(),
            "config": {
                "stack": str(prev_cfg.get("stack") or "")[:100],
                "model": body["model"].strip(),
                "provider": body["provider"],
                "lat": prev_cfg.get("lat"),
                "lng": prev_cfg.get("lng"),
                "serverLocation": str(prev_cfg.get("serverLocation") or "")[:100],
                "compact": bool(prev_cfg.get("compact")),
                "notifications": bool(prev_cfg.get("notifications")),
            },
        }

    if (
        not text_field(body.get("name"), 64)
        or not text_field(body.get("model"), 120)
        or body.get("provider") not in ("openai", "ollama")
    ):
        fail(400, "Check project and model fields.")
    parsed_lat, parsed_lng = _parse_coordinates(body.get("lat"), body.get("lng"))
    return {
        "scope": None,
        "name": body["name"].strip(),
        "config": {
            "stack": str(body.get("stack") or "")[:100],
            "model": body["model"].strip(),
            "provider": body["provider"],
            "lat": parsed_lat,
            "lng": parsed_lng,
            "serverLocation": str(body.get("serverLocation") or "")[:100],
            "compact": bool(body.get("compact")),
            "notifications": bool(body.get("notifications")),
        },
    }
