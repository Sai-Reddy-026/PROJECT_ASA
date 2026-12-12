from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from app.ai.prompts import REVIEW_SYSTEM_PROMPT, SCORE_SYSTEM_PROMPT
from app.ai.provider_client import infer
from app.models.schemas import EXCLUDED_DIRECTORIES
from app.repositories.project_repo import project_repo
from app.utils.http import AppError, fail, iso_now

_EXTRA_EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".next",
    "coverage",
    "target",
    ".idea",
    ".vscode",
}
_LOCKFILE_RE = re.compile(
    r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|.*-lock\.json)$",
    re.IGNORECASE,
)
_MINIFIED_RE = re.compile(r"\.(min\.js|min\.css|bundle\.js|map)$", re.IGNORECASE)
_SECRET_PATH_RE = re.compile(
    r"(^|/)(\.env($|\.(?!example$)[^/]+)|.*\.(pem|key|p12|pfx|sqlite|db)|id_(rsa|ed25519)|.*credentials.*\.json)$",
    re.IGNORECASE,
)
_SUPPORTED_REVIEW_EXT_RE = re.compile(
    r"\.(js|jsx|ts|tsx|mjs|cjs|py|json|yml|yaml|toml|md|html|css|sql|sh)$|^Dockerfile$|\.env\.example$",
    re.IGNORECASE,
)

_SECRET_VALUE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
        "<REDACTED_PRIVATE_KEY>",
    ),
    (
        re.compile(r"(mongodb(?:\+srv)?|postgres(?:ql)?|mysql|redis)://([^:\s/@]+):([^@\s]+)@", re.IGNORECASE),
        r"\1://\2:<REDACTED_SECRET>@",
    ),
    (
        re.compile(r"\b(sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,})\b"),
        "<REDACTED_SECRET>",
    ),
    (
        re.compile(
            r"(?im)^(\s*(?:export\s+)?[A-Z0-9_]*(?:API_KEY|SECRET|PASSWORD|PASS|TOKEN|PRIVATE_KEY)[A-Z0-9_]*\s*[=:]\s*[\"']?)([^\s\"'#\n]{6,})([\"']?)"
        ),
        r"\1<REDACTED_SECRET>\3",
    ),
]

REVIEW_UNIT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "severity": {"type": "string"},
                    "category": {"type": "string"},
                    "path": {"type": "string"},
                    "startLine": {"type": "integer"},
                    "endLine": {"type": "integer"},
                    "evidence": {"type": "string"},
                    "suggestion": {"type": "string"},
                    "securityImpact": {"type": "string"},
                    "needsVerification": {"type": "boolean"},
                },
                "required": [
                    "description",
                    "severity",
                    "path",
                    "startLine",
                    "endLine",
                    "evidence",
                    "suggestion",
                ],
            },
        }
    },
    "required": ["findings"],
}

SCORE_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "score": {"type": "integer"},
        "summary": {"type": "string"},
        "judgments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "findingId": {"type": "string"},
                    "securityImpact": {"type": "string"},
                    "usedInScore": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["findingId", "securityImpact", "usedInScore", "reason"],
            },
        },
    },
    "required": ["score", "summary", "judgments"],
}


def sanitize_source_text(text: str) -> str:
    cleaned = text
    for pattern, repl in _SECRET_VALUE_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


def _is_binary_text(body: str) -> bool:
    if "\x00" in body:
        return True
    sample = body[:4096]
    if not sample:
        return False
    bad = sum(1 for ch in sample if ord(ch) < 32 and ch not in ("\n", "\r", "\t"))
    return (bad / len(sample)) > 0.05


def _chunk_char_limit(provider: str) -> int:
    raw = os.getenv("AI_REVIEW_CHUNK_CHARS", "").strip()
    if raw.isdigit() and int(raw) >= 500:
        return int(raw)
    return 8500 if provider == "ollama" else 22000


def _max_review_units() -> int:
    raw = os.getenv("AI_REVIEW_MAX_UNITS", "").strip()
    if raw.isdigit() and int(raw) >= 1:
        return int(raw)
    return 40


def _module_group_key(path: str) -> str:
    low = path.lower()
    for token, group in (
        ("auth", "auth"),
        ("access", "auth"),
        ("settings", "settings"),
        ("schema", "settings"),
        ("assistant", "assistant"),
        ("analyst", "assistant"),
        ("monitor", "telemetry"),
        ("geomap", "telemetry"),
        ("ingest", "telemetry"),
        ("code", "code_security"),
        ("analysis", "code_security"),
        ("github", "source_import"),
        ("source", "source_import"),
        ("project", "projects"),
        ("test", "tests"),
    ):
        if token in low:
            return group
    parts = path.split("/")
    return parts[0] if len(parts) > 1 else "root"


def plan_review_scope(
    files: list[dict[str, Any]],
    provider: str,
) -> dict[str, Any]:
    """Filter snapshot files, redact secret literals, group related modules, and chunk by size."""
    reviewed_candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    missing_scope: list[str] = []
    files_by_path: dict[str, str] = {}

    for doc in files:
        path = str(doc.get("path") or "")
        body = doc.get("body")
        if not path or not isinstance(body, str):
            continue
        segments = re.split(r"[\\/]", path)
        if any(
            seg in EXCLUDED_DIRECTORIES or seg in _EXTRA_EXCLUDED_DIRS
            for seg in segments
        ):
            skipped.append({"path": path, "reason": "Excluded dependency or build directory"})
            continue
        if _LOCKFILE_RE.search(path) or _MINIFIED_RE.search(path):
            skipped.append({"path": path, "reason": "Excluded lockfile or generated bundle"})
            continue
        if _SECRET_PATH_RE.search(path):
            skipped.append({"path": path, "reason": "Excluded secret/key file"})
            continue
        if _is_binary_text(body):
            skipped.append({"path": path, "reason": "Binary or non-text file excluded"})
            continue
        if not _SUPPORTED_REVIEW_EXT_RE.search(path):
            skipped.append({"path": path, "reason": "Unsupported file type for text review"})
            continue
        if not body.strip():
            skipped.append({"path": path, "reason": "Empty file"})
            continue

        files_by_path[path] = body
        sanitized = sanitize_source_text(body)
        lines = re.split(r"\r?\n", sanitized)
        reviewed_candidates.append(
            {
                "path": path,
                "lines": lines,
                "group": _module_group_key(path),
            }
        )

    char_limit = _chunk_char_limit(provider)
    units: list[list[dict[str, Any]]] = []

    # Sort by feature/module group first so frontend/backend/test modules travel together when small.
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in reviewed_candidates:
        grouped.setdefault(entry["group"], []).append(entry)

    current_unit: list[dict[str, Any]] = []
    current_chars = 0

    def flush_unit():
        nonlocal current_unit, current_chars
        if current_unit:
            units.append(current_unit)
            current_unit = []
            current_chars = 0

    for group_name in sorted(grouped.keys()):
        for entry in grouped[group_name]:
            lines: list[str] = entry["lines"]
            total_lines = len(lines)
            numbered_lines = [f"{i + 1:4d} | {line}" for i, line in enumerate(lines)]
            header_overhead = len(f"=== FILE: {entry['path']} (lines 1-{total_lines} of {total_lines}) ===\n")
            full_len = header_overhead + sum(len(l) + 1 for l in numbered_lines)

            if full_len <= char_limit:
                if current_unit and current_chars + full_len > char_limit:
                    flush_unit()
                current_unit.append(
                    {
                        "path": entry["path"],
                        "startLine": 1,
                        "endLine": total_lines,
                        "totalLines": total_lines,
                        "text": f"=== FILE: {entry['path']} (lines 1-{total_lines} of {total_lines}) ===\n"
                        + "\n".join(numbered_lines),
                    }
                )
                current_chars += full_len
            else:
                flush_unit()
                start = 0
                overlap = 6
                while start < total_lines:
                    chunk_buf: list[str] = []
                    chunk_chars = 0
                    end = start
                    while end < total_lines:
                        line_str = numbered_lines[end]
                        if chunk_buf and chunk_chars + len(line_str) + 1 > char_limit:
                            break
                        chunk_buf.append(line_str)
                        chunk_chars += len(line_str) + 1
                        end += 1
                    units.append(
                        [
                            {
                                "path": entry["path"],
                                "startLine": start + 1,
                                "endLine": end,
                                "totalLines": total_lines,
                                "text": (
                                    f"=== FILE: {entry['path']} (lines {start + 1}-{end} of {total_lines}) ===\n"
                                    + "\n".join(chunk_buf)
                                ),
                            }
                        ]
                    )
                    if end >= total_lines:
                        break
                    start = max(start + 1, end - overlap)
    flush_unit()

    max_units = _max_review_units()
    unscheduled_slices: list[dict[str, Any]] = []
    if len(units) > max_units:
        for unit in units[max_units:]:
            for sl in unit:
                reason = f"Skipped: exceeded per-review limit ({max_units} review units)"
                unscheduled_slices.append(
                    {
                        "path": sl["path"],
                        "startLine": sl["startLine"],
                        "endLine": sl["endLine"],
                        "reason": reason,
                    }
                )
                missing_scope.append(
                    f"{sl['path']} (lines {sl['startLine']}-{sl['endLine']}): {reason}"
                )
        units = units[:max_units]

    if not units:
        missing_scope.append("No eligible source, test, or configuration files found in snapshot.")

    return {
        "units": units,
        "skipped": skipped,
        "unscheduled": unscheduled_slices,
        "missingScope": missing_scope,
        "filesByPath": files_by_path,
        "totalFiles": len(files),
    }


def _strip_code_fences(raw: str) -> str:
    cleaned = re.sub(r"^```(?:json)?\s*", "", (raw or "").strip(), flags=re.IGNORECASE)
    return re.sub(r"\s*```$", "", cleaned).strip()


def _parse_json_dict(raw: str, error_context: str) -> dict[str, Any]:
    cleaned = _strip_code_fences(raw)
    if not cleaned:
        fail(502, f"{error_context}: model returned an empty response.")
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        fail(502, f"{error_context}: model returned malformed JSON.")
    if not isinstance(parsed, dict):
        fail(502, f"{error_context}: expected a JSON object.")
    return parsed


def _normalize_severity(raw: Any) -> str:
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low == "critical":
            return "Critical"
        if low == "high":
            return "High"
        if low == "medium":
            return "Medium"
        if low == "low":
            return "Low"
    return "Medium"


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _strip_evidence_gutter(text: str) -> str:
    """Remove accidental `<line> | ` prefixes when a model copies prompt line gutters."""
    return re.sub(r"(?m)^\s*\d+\s*\|\s?", "", text).strip()


def _locate_evidence_span(lines: list[str], norm_ev: str) -> tuple[int, int] | None:
    """Locate a single normalized evidence match across snapshot lines when narrow lines drift."""
    if len(norm_ev) < 8:
        return None
    matches: list[tuple[int, int]] = []
    n = len(lines)
    for start_idx in range(n):
        acc = ""
        for end_idx in range(start_idx, min(n, start_idx + 20)):
            part = _norm_ws(lines[end_idx])
            if not part:
                continue
            acc = f"{acc} {part}".strip() if acc else part
            if norm_ev == acc or norm_ev in acc:
                matches.append((start_idx + 1, end_idx + 1))
                break
            if len(acc) > len(norm_ev) + 120:
                break
    if len(matches) == 1:
        return matches[0]
    return None


def _resolve_snapshot_path(raw_path: Any, unit_paths: set[str], files_by_path: dict[str, str]) -> str | None:
    if not isinstance(raw_path, str):
        return None
    candidate = re.sub(r":\d+(?:-\d+)?$", "", raw_path.strip()).lstrip("./")
    if candidate in files_by_path:
        return candidate
    if candidate in unit_paths:
        return candidate
    by_basename = [p for p in unit_paths if p.endswith("/" + candidate) or p == candidate]
    if len(by_basename) == 1:
        return by_basename[0]
    all_basename = [p for p in files_by_path if p.endswith("/" + candidate)]
    if len(all_basename) == 1:
        return all_basename[0]
    return None


def _validate_finding_against_snapshot(
    raw: Any,
    unit_slices: list[dict[str, Any]],
    files_by_path: dict[str, str],
) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    description = str(raw.get("description") or "").strip()
    suggestion = str(raw.get("suggestion") or "").strip()
    evidence = _strip_evidence_gutter(str(raw.get("evidence") or ""))
    if not description or not suggestion or not evidence:
        return None

    unit_paths = {sl["path"] for sl in unit_slices}
    path = _resolve_snapshot_path(raw.get("path"), unit_paths, files_by_path)
    if not path:
        return None

    lines = re.split(r"\r?\n", files_by_path[path])
    total_lines = len(lines)
    if total_lines == 0:
        return None

    raw_start = raw.get("startLine")
    raw_end = raw.get("endLine")
    if not isinstance(raw_start, int) or isinstance(raw_start, bool) or raw_start < 1 or raw_start > total_lines:
        return None
    start_line = raw_start
    end_line = (
        raw_end
        if isinstance(raw_end, int) and not isinstance(raw_end, bool) and raw_end >= start_line
        else start_line
    )
    end_line = min(end_line, total_lines)

    # Check whether the cited evidence actually appears in the snapshot around startLine..endLine
    window_start = max(1, start_line - 2)
    window_end = min(total_lines, end_line + 2)
    window_text = _norm_ws("\n".join(lines[window_start - 1 : window_end]))
    norm_ev = _norm_ws(evidence)
    evidence_verified = bool(norm_ev and norm_ev in window_text)

    if not evidence_verified:
        span = _locate_evidence_span(lines, norm_ev)
        if span is not None:
            start_line, end_line = span
            evidence_verified = True

    needs_verification = bool(raw.get("needsVerification")) or (not evidence_verified)
    snapshot_snippet = "\n".join(lines[start_line - 1 : end_line])
    verified_evidence = snapshot_snippet[:600] if not evidence_verified and snapshot_snippet.strip() else evidence[:600]

    title = str(raw.get("title") or "").strip() or description.split(".")[0][:80]
    category = str(raw.get("category") or "Security").strip()[:60] or "Security"
    sec_impact = str(raw.get("securityImpact") or "").strip()[:400]

    return {
        "title": title[:120],
        "description": description[:1200],
        "severity": _normalize_severity(raw.get("severity")),
        "category": category,
        "path": path,
        "startLine": start_line,
        "endLine": end_line,
        "line": start_line,
        "evidence": verified_evidence,
        "suggestion": suggestion[:1000],
        "solution": suggestion[:1000],
        "securityImpact": sec_impact or None,
        "needsVerification": needs_verification,
    }


def _merge_reviewed_ranges(slices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_path: dict[str, list[tuple[int, int]]] = {}
    chunk_counts: dict[str, int] = {}
    for sl in slices:
        by_path.setdefault(sl["path"], []).append((sl["startLine"], sl["endLine"]))
        chunk_counts[sl["path"]] = chunk_counts.get(sl["path"], 0) + 1
    out: list[dict[str, Any]] = []
    for path in sorted(by_path.keys()):
        ranges = sorted(by_path[path])
        merged: list[tuple[int, int]] = []
        for s, e in ranges:
            if not merged or s > merged[-1][1] + 1:
                merged.append((s, e))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        for s, e in merged:
            out.append(
                {
                    "path": path,
                    "startLine": s,
                    "endLine": e,
                    "chunks": chunk_counts[path],
                }
            )
    return out


async def score_review_with_model(
    project: dict[str, Any],
    findings: list[dict[str, Any]],
    coverage: dict[str, Any],
    partial: bool,
    api_key: str | None = None,
) -> dict[str, Any]:
    config = dict(project.get("config") or {})
    provider = config.get("provider", "")
    model = config.get("model", "")
    payload = {
        "project": project["name"],
        "provider": provider,
        "model": model,
        "partialReview": partial,
        "coverage": {
            "reviewed": coverage.get("reviewed", []),
            "skippedCount": len(coverage.get("skipped") or []),
            "failedCount": len(coverage.get("failed") or []),
            "missingScope": coverage.get("missingScope") or [],
        },
        "findings": [
            {
                "id": f["id"],
                "severity": f["severity"],
                "category": f["category"],
                "title": f["title"],
                "description": f["description"],
                "path": f["path"],
                "startLine": f["startLine"],
                "endLine": f["endLine"],
                "securityImpact": f.get("securityImpact"),
                "needsVerification": f["needsVerification"],
            }
            for f in findings
        ],
    }

    raw = await infer(
        {**config, "apiKey": api_key, "responseSchema": SCORE_RESPONSE_SCHEMA},
        [
            {"role": "system", "content": SCORE_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload)},
        ],
        json_mode=True,
    )
    parsed = _parse_json_dict(raw, "Model security scoring failed")
    raw_score = parsed.get("score")
    if (
        isinstance(raw_score, bool)
        or not isinstance(raw_score, int)
        or raw_score < 0
        or raw_score > 100
    ):
        fail(502, "Model did not return a valid integer security score (0-100).")

    summary = parsed.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        fail(502, "Model did not provide an assessment explanation for the security score.")

    valid_ids = {f["id"]: f for f in findings}
    validated_judgments: list[dict[str, Any]] = []
    raw_judgments = parsed.get("judgments")
    if isinstance(raw_judgments, list):
        for item in raw_judgments:
            if not isinstance(item, dict):
                continue
            fid = item.get("findingId")
            reason = item.get("reason")
            impact = item.get("securityImpact")
            if not isinstance(fid, str) or fid not in valid_ids:
                continue
            if not isinstance(reason, str) or not reason.strip():
                continue
            finding = valid_ids[fid]
            validated_judgments.append(
                {
                    "findingId": fid,
                    "severity": finding["severity"],
                    "securityImpact": (
                        impact.strip()[:400]
                        if isinstance(impact, str) and impact.strip()
                        else (finding.get("securityImpact") or "No security impact cited")
                    ),
                    "usedInScore": bool(item.get("usedInScore", True)),
                    "reason": reason.strip()[:600],
                }
            )

    return {
        "score": raw_score,
        "summary": summary.strip()[:2500],
        "judgments": validated_judgments,
    }


async def execute_ai_review(
    review_id: int,
    project: dict[str, Any],
    api_key: str | None = None,
) -> dict[str, Any]:
    """Run scoped multi-file AI review and model-assigned scoring, persisting progress in MongoDB."""
    started = time.perf_counter()
    project_id = int(project["id"])
    config = dict(project.get("config") or {})
    provider = str(config.get("provider") or "")
    model = str(config.get("model") or "")

    files = await project_repo.get_files_for_scan(project_id)
    snapshot_hash = project_repo.compute_snapshot_hash(files)

    if provider not in ("ollama", "openai") or not model.strip():
        msg = "Select an AI provider and model in Settings before running AI Review."
        await project_repo.update_ai_review(
            review_id,
            {
                "status": "failed",
                "partial": True,
                "score": None,
                "error": msg,
                "duration": round((time.perf_counter() - started) * 1000),
                "progress": {"stage": "failed", "message": msg, "completedUnits": 0, "totalUnits": 0, "currentScope": ""},
            },
        )
        return (await project_repo.get_ai_review(project_id, review_id, snapshot_hash)) or {}

    if provider == "openai" and not ((api_key or "").strip()):
        from app.config.settings import settings

        if not settings.ai.openai_api_key:
            msg = "Enter an API key in Settings or set OPENAI_API_KEY on the server."
            await project_repo.update_ai_review(
                review_id,
                {
                    "status": "failed",
                    "partial": True,
                    "score": None,
                    "error": msg,
                    "duration": round((time.perf_counter() - started) * 1000),
                    "progress": {"stage": "failed", "message": msg, "completedUnits": 0, "totalUnits": 0, "currentScope": ""},
                },
            )
            return (await project_repo.get_ai_review(project_id, review_id, snapshot_hash)) or {}

    plan = plan_review_scope(files, provider)
    units: list[list[dict[str, Any]]] = plan["units"]
    skipped: list[dict[str, str]] = plan["skipped"]
    missing_scope: list[str] = list(plan["missingScope"])
    files_by_path: dict[str, str] = plan["filesByPath"]
    failed_slices: list[dict[str, Any]] = list(plan["unscheduled"])

    if not units:
        msg = "No eligible source, test, or configuration files available to review."
        coverage = {
            "reviewed": [],
            "skipped": skipped,
            "failed": failed_slices,
            "missingScope": missing_scope,
            "totalFilesInSnapshot": plan["totalFiles"],
            "reviewedFileCount": 0,
        }
        await project_repo.update_ai_review(
            review_id,
            {
                "status": "failed",
                "partial": True,
                "score": None,
                "coverage": coverage,
                "error": msg,
                "duration": round((time.perf_counter() - started) * 1000),
                "progress": {"stage": "failed", "message": msg, "completedUnits": 0, "totalUnits": 0, "currentScope": ""},
            },
        )
        return (await project_repo.get_ai_review(project_id, review_id, snapshot_hash)) or {}

    reviewed_slices: list[dict[str, Any]] = []
    raw_findings: list[dict[str, Any]] = []
    total_units = len(units)
    last_unit_error = ""

    for idx, unit_slices in enumerate(units, start=1):
        scope_label = ", ".join(
            f"{sl['path']}:{sl['startLine']}-{sl['endLine']}" for sl in unit_slices
        )
        await project_repo.update_ai_review(
            review_id,
            {
                "progress": {
                    "stage": "reviewing",
                    "message": f"Reviewing scope {idx} of {total_units} with {model}…",
                    "completedUnits": idx - 1,
                    "totalUnits": total_units,
                    "currentScope": scope_label,
                }
            },
        )
        prompt_body = "\n\n".join(sl["text"] for sl in unit_slices)
        try:
            raw = await infer(
                {**config, "apiKey": api_key, "responseSchema": REVIEW_UNIT_SCHEMA},
                [
                    {"role": "system", "content": REVIEW_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt_body},
                ],
                json_mode=True,
            )
            parsed = _parse_json_dict(raw, "Code review step failed")
            unit_findings = parsed.get("findings")
            if not isinstance(unit_findings, list):
                fail(502, "Code review step failed: findings must be a JSON array.")
            reviewed_slices.extend(unit_slices)
            for item in unit_findings:
                validated = _validate_finding_against_snapshot(
                    item, unit_slices, files_by_path
                )
                if validated is not None:
                    raw_findings.append(validated)
        except AppError as exc:
            last_unit_error = exc.message
            for sl in unit_slices:
                failed_slices.append(
                    {
                        "path": sl["path"],
                        "startLine": sl["startLine"],
                        "endLine": sl["endLine"],
                        "reason": exc.message,
                    }
                )
                missing_scope.append(
                    f"{sl['path']} (lines {sl['startLine']}-{sl['endLine']}): {exc.message}"
                )

    # Deduplicate overlapping findings and assign stable finding IDs
    deduped: list[dict[str, Any]] = []
    seen_keys: set[tuple[Any, ...]] = set()
    for item in raw_findings:
        key = (
            item["path"],
            item["startLine"],
            item["endLine"],
            item["title"].lower(),
        )
        if key in seen_keys:
            continue
        seen_keys.add(key)
        item["id"] = f"ai-{len(deduped) + 1}:{item['path']}:{item['startLine']}-{item['endLine']}"
        deduped.append(item)

    merged_reviewed = _merge_reviewed_ranges(reviewed_slices)
    reviewed_file_count = len({r["path"] for r in merged_reviewed})
    partial = bool(failed_slices or missing_scope)
    coverage = {
        "reviewed": merged_reviewed,
        "skipped": skipped,
        "failed": failed_slices,
        "missingScope": missing_scope,
        "totalFilesInSnapshot": plan["totalFiles"],
        "reviewedFileCount": reviewed_file_count,
    }

    if not reviewed_slices:
        err_msg = last_unit_error or "Model review failed across all source files."
        await project_repo.update_ai_review(
            review_id,
            {
                "status": "failed",
                "partial": True,
                "score": None,
                "findings": [],
                "coverage": coverage,
                "error": err_msg,
                "duration": round((time.perf_counter() - started) * 1000),
                "progress": {
                    "stage": "failed",
                    "message": err_msg,
                    "completedUnits": total_units,
                    "totalUnits": total_units,
                    "currentScope": "",
                },
            },
        )
        return (await project_repo.get_ai_review(project_id, review_id, snapshot_hash)) or {}

    await project_repo.update_ai_review(
        review_id,
        {
            "findings": deduped,
            "coverage": coverage,
            "partial": partial,
            "progress": {
                "stage": "scoring",
                "message": f"Scoring {len(deduped)} validated finding(s) with {model}…",
                "completedUnits": total_units,
                "totalUnits": total_units,
                "currentScope": "Final rubric evaluation",
            },
        },
    )

    try:
        assessment = await score_review_with_model(
            project=project,
            findings=deduped,
            coverage=coverage,
            partial=partial,
            api_key=api_key,
        )
    except AppError as exc:
        await project_repo.update_ai_review(
            review_id,
            {
                "status": "failed",
                "partial": partial,
                "score": None,
                "score_explanation": None,
                "score_reasons": [],
                "error": exc.message,
                "duration": round((time.perf_counter() - started) * 1000),
                "progress": {
                    "stage": "failed",
                    "message": exc.message,
                    "completedUnits": total_units,
                    "totalUnits": total_units,
                    "currentScope": "Scoring failed",
                },
            },
        )
        return (await project_repo.get_ai_review(project_id, review_id, snapshot_hash)) or {}

    final_status = "partial" if partial else "completed"
    await project_repo.update_ai_review(
        review_id,
        {
            "status": final_status,
            "partial": partial,
            "score": assessment["score"],
            "score_explanation": assessment["summary"],
            "score_reasons": assessment["judgments"],
            "error": None,
            "duration": round((time.perf_counter() - started) * 1000),
            "progress": {
                "stage": "done",
                "message": (
                    f"Partial review complete ({reviewed_file_count} file(s) covered)."
                    if partial
                    else f"Review complete ({reviewed_file_count} file(s) covered)."
                ),
                "completedUnits": total_units,
                "totalUnits": total_units,
                "currentScope": "",
            },
        },
    )
    return (await project_repo.get_ai_review(project_id, review_id, snapshot_hash)) or {}
