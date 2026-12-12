from __future__ import annotations

import re
import time
from typing import Any

from bson import ObjectId

from app.repositories.project_repo import project_repo
from app.utils.http import iso_now

RULES: list[tuple[str, str, str, str, re.Pattern[str], str]] = [
    (
        "eval",
        "Dynamic code evaluation",
        "High",
        "Code execution",
        re.compile(r"\beval\s*\("),
        "Replace dynamic evaluation with an explicit parser for the expected input.",
    ),
    (
        "tls",
        "TLS verification disabled",
        "Critical",
        "Transport security",
        re.compile(r"rejectUnauthorized\s*:\s*false|verify\s*=\s*False"),
        "Enable certificate validation and configure a trusted CA.",
    ),
    (
        "html",
        "Raw HTML insertion",
        "High",
        "Output handling",
        re.compile(r"\.innerHTML\s*="),
        "Prefer textContent for untrusted text.",
    ),
    (
        "hash",
        "Weak digest algorithm",
        "Medium",
        "Cryptography",
        re.compile(r"createHash\(\s*[\"'](md5|sha1)[\"']|hashlib\.md5\("),
        "Review digest usage. Use a current algorithm where collision resistance matters.",
    ),
    (
        "cookie",
        "HTTP-only protection disabled",
        "Medium",
        "Session management",
        re.compile(r"httpOnly\s*:\s*false"),
        "Enable the HttpOnly cookie attribute.",
    ),
]

SEVERITY_WEIGHTS = {"Critical": 12, "High": 7, "Medium": 3}


async def run_scan(project_id: int, project_oid: ObjectId | None = None) -> int:
    start = time.perf_counter()
    findings: list[dict[str, Any]] = []
    files = await project_repo.get_files_for_scan(project_id)
    for file_doc in files:
        path = file_doc["path"]
        lines = re.split(r"\r?\n", file_doc["body"])
        for index, line in enumerate(lines):
            for rule_id, title, severity, category, pattern, solution in RULES:
                if pattern.search(line):
                    findings.append(
                        {
                            "id": f"{rule_id}:{path}:{index + 1}",
                            "title": title,
                            "severity": severity,
                            "category": category,
                            "path": path,
                            "line": index + 1,
                            "evidence": line[:400],
                            "solution": solution,
                        }
                    )
    penalty = sum(SEVERITY_WEIGHTS.get(f["severity"], 1) for f in findings)
    score = max(0, 100 - penalty)
    duration_ms = round((time.perf_counter() - start) * 1000)
    return await project_repo.insert_scan(
        project_id=project_id,
        project_oid=project_oid,
        time_iso=iso_now(),
        duration=duration_ms,
        findings=findings,
        score=score,
    )


async def latest_scan(project_id: int) -> dict[str, Any] | None:
    return await project_repo.latest_scan(project_id)
