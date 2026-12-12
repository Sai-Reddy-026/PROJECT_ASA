from __future__ import annotations

import json
import re
from typing import Any

from app.ai.prompts import (
    ANALYST_SYSTEM_PROMPT,
    EXPLAIN_SYSTEM_PROMPT,
    PROPOSAL_SYSTEM_PROMPT,
)
from app.ai.provider_client import infer
from app.models.schemas import text_field
from app.repositories.project_repo import project_repo
from app.services.analysis_service import latest_scan
from app.utils.http import fail


async def build_project_context(
    project: dict[str, Any],
    selected_incident: dict[str, Any] | None = None,
) -> dict[str, Any]:
    project_id = int(project["id"])
    latest = await latest_scan(project_id)
    snapshot_hash = await project_repo.get_snapshot_hash(project_id)
    latest_review = await project_repo.latest_ai_review(project_id, snapshot_hash)
    events = await project_repo.list_events(project_id, limit=10)
    recent_events = [
        {k: v for k, v in ev.items() if k != "id"} for ev in events
    ]
    context: dict[str, Any] = {
        "project": project["name"],
        "latestFindings": (
            latest_review["findings"][:20]
            if latest_review and latest_review.get("findings")
            else (latest["findings"][:20] if latest else [])
        ),
        "latestAiReview": (
            {
                "status": latest_review["status"],
                "score": latest_review["score"],
                "provider": latest_review["provider"],
                "model": latest_review["model"],
                "partial": latest_review["partial"],
                "snapshotStale": latest_review["snapshotStale"],
                "scoreExplanation": latest_review["scoreExplanation"],
            }
            if latest_review
            else None
        ),
        "latestScannerFindings": (latest["findings"][:20] if latest else []),
        "recentEvents": recent_events,
    }
    if selected_incident is not None:
        context["selectedIncident"] = {
            "id": selected_incident["id"],
            "timestamp": selected_incident["time"],
            "source": selected_incident.get("source", "Unknown"),
            "category": selected_incident["category"],
            "severity": selected_incident["severity"],
            "approximateLocation": selected_incident.get("location") or None,
            "coordinates": (
                {
                    "latitude": selected_incident.get("lat"),
                    "longitude": selected_incident.get("lng"),
                }
                if selected_incident.get("lat") is not None
                and selected_incident.get("lng") is not None
                else None
            ),
            "upstreamReportedMitigationStatus": selected_incident["status"],
        }
    return context


async def investigate_with_analyst(
    project: dict[str, Any],
    question: str,
    history: list[dict[str, str]],
    api_key: str | None = None,
    selected_incident: dict[str, Any] | None = None,
) -> str:
    context = await build_project_context(project, selected_incident)
    config = dict(project.get("config") or {})
    clean_history = [
        {"role": m["role"], "content": m["content"]}
        for m in history
        if isinstance(m.get("role"), str) and isinstance(m.get("content"), str)
    ]
    return await infer(
        {**config, "apiKey": api_key},
        [
            {"role": "system", "content": ANALYST_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(context)},
            *clean_history,
            {"role": "user", "content": question},
        ],
    )


async def explain_finding_with_model(
    project: dict[str, Any],
    finding: dict[str, Any],
    source_body: str,
    api_key: str | None = None,
) -> dict[str, Any]:
    config = dict(project.get("config") or {})
    lines = re.split(r"\r?\n", source_body)
    start = max(1, int(finding.get("startLine") or finding.get("line") or 1))
    end = max(start, int(finding.get("endLine") or start))
    ctx_start = max(1, start - 25)
    ctx_end = min(len(lines), end + 25)
    excerpt = "\n".join(
        f"{idx:4d} | {lines[idx - 1]}" for idx in range(ctx_start, ctx_end + 1)
    )
    explanation = await infer(
        {**config, "apiKey": api_key},
        [
            {"role": "system", "content": EXPLAIN_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "finding": finding,
                        "excerptRange": {"startLine": ctx_start, "endLine": ctx_end},
                        "sourceExcerpt": excerpt[:16000],
                    }
                ),
            },
        ],
    )
    return {
        "findingId": finding["id"],
        "path": finding["path"],
        "startLine": start,
        "endLine": end,
        "explanation": explanation.strip(),
        "provider": str(config.get("provider") or ""),
        "model": str(config.get("model") or ""),
    }


PROPOSAL_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "updated": {"type": "string"},
        "explanation": {"type": "string"},
    },
    "required": ["updated", "explanation"],
}


async def propose_code_fix(
    project: dict[str, Any],
    finding: dict[str, Any],
    original_source: str,
    api_key: str | None = None,
) -> dict[str, str]:
    config = dict(project.get("config") or {})
    raw = await infer(
        {**config, "apiKey": api_key, "responseSchema": PROPOSAL_RESPONSE_SCHEMA},
        [
            {"role": "system", "content": PROPOSAL_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {"finding": finding, "source": original_source}
                ),
            },
        ],
        json_mode=True,
    )
    return _parse_proposal_response(raw, original_source)


def _parse_proposal_response(raw: str, original_source: str) -> dict[str, str]:
    """Validate and normalize an LLM fix-proposal JSON payload."""
    cleaned = re.sub(r"^```(?:json)?\s*", "", (raw or "").strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    if not cleaned:
        fail(502, "Model returned an empty proposal response. Retry or check model settings.")
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        fail(502, "Model returned malformed JSON instead of a fix proposal. Retry or check model settings.")
    if not isinstance(parsed, dict):
        fail(502, "Model returned an invalid proposal structure instead of a JSON object.")

    updated = parsed.get("updated")
    if updated is None:
        updated = parsed.get("updatedFile")
    if updated is None:
        updated = parsed.get("updated_file")
    explanation = parsed.get("explanation")

    if not isinstance(updated, str) or not updated.strip():
        fail(422, "Model proposal did not include usable updated file contents.")
    if not isinstance(explanation, str) or not explanation.strip():
        fail(422, "Model proposal did not include a fix explanation.")
    if not text_field(updated, 96000) or not text_field(explanation, 8000):
        fail(422, "Model proposal exceeded allowed field size or text constraints.")
    if updated == original_source or updated.strip() == original_source.strip():
        fail(422, "Model did not produce a code change for this finding.")
    return {"updated": updated, "explanation": explanation.strip()}
