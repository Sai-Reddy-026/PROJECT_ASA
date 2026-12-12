from __future__ import annotations

import asyncio
import base64
import re
import time
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from app.config.settings import settings
from app.models.schemas import (
    EXCLUDED_DIRECTORIES,
    is_eligible_source_path,
    validate_files,
)
from app.utils.http import fail, format_bytes

_OWNER_REPO_RE = re.compile(r"^([\w-]+)/([\w.-]+)$")


def parse_github_repo(repo_input: Any) -> str:
    if not isinstance(repo_input, str) or not repo_input.strip():
        fail(
            400,
            "Enter a GitHub repository as owner/repository or https://github.com/owner/repository.",
        )
    raw = repo_input.strip()
    lower = raw.lower()
    if (
        lower.startswith("http://")
        or lower.startswith("https://")
        or lower.startswith("github.com/")
        or lower.startswith("www.github.com/")
    ):
        normalized_url = raw if "://" in raw else f"https://{raw}"
        try:
            parsed = urlparse(normalized_url)
        except ValueError:
            fail(
                400,
                "Invalid GitHub repository URL. Enter https://github.com/owner/repository or owner/repository.",
            )
        host = (parsed.hostname or "").lower()
        if host not in ("github.com", "www.github.com"):
            fail(
                400,
                "Unsupported repository host. Enter a github.com URL or owner/repository.",
            )
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) < 2:
            fail(
                400,
                "Incomplete GitHub repository URL. Use https://github.com/owner/repository.",
            )
        if len(parts) > 2 and parts[2] != "tree":
            fail(
                400,
                "Invalid GitHub repository URL. Use https://github.com/owner/repository.",
            )
        repo_name = re.sub(r"\.git$", "", parts[1], flags=re.IGNORECASE)
        owner_repo = f"{parts[0]}/{repo_name}"
    else:
        owner_repo = re.sub(r"\.git$", "", raw, flags=re.IGNORECASE).rstrip("/")

    if not _OWNER_REPO_RE.match(owner_repo) or ".." in owner_repo:
        fail(
            400,
            "Invalid GitHub repository format. Enter owner/repository or https://github.com/owner/repository.",
        )
    return owner_repo


async def import_github_repository(repo_input: Any) -> dict[str, Any]:
    repo = parse_github_repo(repo_input)
    limits = settings.import_limits
    gh = settings.github
    timeout_s = gh.timeout_ms / 1000.0
    deadline = time.monotonic() + timeout_s
    semaphore = asyncio.Semaphore(gh.concurrency)

    def remaining_timeout() -> float:
        rem = deadline - time.monotonic()
        if rem <= 0:
            fail(
                504,
                f'GitHub import timed out after {round(timeout_s)}s while reading "{repo}".',
            )
        return rem

    headers: dict[str, str] = {
        "User-Agent": "ASA-Source-Review",
        "Accept": "application/vnd.github+json",
    }
    if gh.token:
        headers["Authorization"] = f"Bearer {gh.token}"

    async with httpx.AsyncClient(follow_redirects=True) as client:

        async def gh_fetch(url: str) -> Any:
            async with semaphore:
                rem = remaining_timeout()
                try:
                    response = await client.get(url, headers=headers, timeout=rem)
                except httpx.TimeoutException:
                    fail(
                        504,
                        f'GitHub import timed out after {round(timeout_s)}s while reading "{repo}".',
                    )
                except httpx.RequestError as exc:
                    fail(
                        503,
                        f"Network error reaching GitHub API ({exc}).",
                    )

            if not response.is_success:
                gh_message = ""
                try:
                    err_body = response.json()
                    if isinstance(err_body, dict) and isinstance(
                        err_body.get("message"), str
                    ):
                        gh_message = err_body["message"].strip()
                except Exception:
                    pass

                is_rate_limited = response.status_code == 429 or (
                    response.status_code == 403
                    and (
                        response.headers.get("x-ratelimit-remaining") == "0"
                        or bool(re.search(r"rate limit", gh_message, re.IGNORECASE))
                    )
                )
                if is_rate_limited:
                    reset_hint = ""
                    reset_hdr = response.headers.get("x-ratelimit-reset")
                    if reset_hdr and reset_hdr.isdigit():
                        reset_mins = max(
                            1,
                            round((int(reset_hdr) - time.time() + 59) // 60),
                        )
                        reset_hint = f" (resets in ~{reset_mins} min)"
                    fail(
                        429,
                        f"GitHub API rate limit exceeded{reset_hint}. Configure a server-side GITHUB_TOKEN or try again later.",
                    )
                if response.status_code == 404:
                    fail(
                        404,
                        f'GitHub repository "{repo}" was not found or is private/inaccessible.',
                    )
                if response.status_code in (401, 403):
                    detail = f": {gh_message}" if gh_message else ""
                    fail(
                        403,
                        f'Access to GitHub repository "{repo}" was denied (HTTP {response.status_code}{detail}).',
                    )
                if response.status_code == 409:
                    fail(
                        422,
                        f'GitHub repository "{repo}" is empty (no commits or files).',
                    )
                detail = f": {gh_message}" if gh_message else ""
                fail(
                    502,
                    f'GitHub API error for "{repo}" (HTTP {response.status_code}{detail}).',
                )

            try:
                return response.json()
            except Exception:
                fail(502, f'GitHub returned an invalid JSON response for "{repo}".')

        async def fetch_raw_text(item_path: str, default_branch: str) -> str:
            encoded_branch = "/".join(
                quote(part, safe="") for part in default_branch.split("/")
            )
            encoded_path = "/".join(
                quote(part, safe="") for part in item_path.split("/")
            )
            raw_url = f"https://raw.githubusercontent.com/{repo}/{encoded_branch}/{encoded_path}"
            async with semaphore:
                rem = remaining_timeout()
                try:
                    response = await client.get(
                        raw_url,
                        headers={"User-Agent": "ASA-Source-Review"},
                        timeout=rem,
                    )
                except httpx.TimeoutException:
                    fail(
                        504,
                        f'GitHub import timed out after {round(timeout_s)}s while reading "{repo}".',
                    )
                except httpx.RequestError as exc:
                    fail(
                        503,
                        f'Network error downloading "{item_path}" from GitHub ({exc}).',
                    )
            if not response.is_success:
                if response.status_code == 429:
                    fail(
                        429,
                        "GitHub rate limit exceeded while downloading repository files. Configure a server-side GITHUB_TOKEN or try again later.",
                    )
                fail(
                    502,
                    f'GitHub could not download "{item_path}" from "{repo}" (HTTP {response.status_code}).',
                )
            return response.text

        base = f"{gh.api_base_url}/repos/{repo}"
        use_raw_github = gh.api_base_url == "https://api.github.com" and not gh.token

        meta = await gh_fetch(base)
        default_branch = meta.get("default_branch") if isinstance(meta, dict) else None
        if not default_branch:
            fail(422, f'Could not determine default branch for "{repo}".')

        recursive = await gh_fetch(
            f"{base}/git/trees/{quote(default_branch, safe='')}?recursive=1"
        )
        if not isinstance(recursive, dict) or not isinstance(recursive.get("tree"), list):
            fail(502, f'GitHub returned an invalid file listing for "{repo}".')

        if not recursive.get("truncated"):
            items = [
                entry
                for entry in recursive["tree"]
                if entry.get("type") == "blob"
                and is_eligible_source_path(entry.get("path", ""))
            ]
        else:
            items = []
            max_tree_requests = 500
            tree_requests = 0
            queue: list[tuple[str, str]] = [(quote(default_branch, safe=""), "")]

            while queue:
                batch = queue[: gh.concurrency]
                del queue[: gh.concurrency]

                async def fetch_tree_dir(dir_sha: str, prefix: str) -> tuple[str, list[dict[str, Any]]]:
                    nonlocal tree_requests
                    tree_requests += 1
                    if tree_requests > max_tree_requests:
                        fail(
                            422,
                            f'Repository "{repo}" directory listing exceeded {max_tree_requests} subdirectories after GitHub truncated the recursive tree.',
                        )
                    tree_data = await gh_fetch(f"{base}/git/trees/{dir_sha}")
                    if isinstance(tree_data, dict) and tree_data.get("truncated"):
                        fail(
                            422,
                            f'GitHub truncated a directory listing inside "{repo}" ({prefix or "root"}). Import a smaller subdirectory.',
                        )
                    entries = (
                        tree_data.get("tree")
                        if isinstance(tree_data, dict) and isinstance(tree_data.get("tree"), list)
                        else []
                    )
                    return prefix, entries

                results = await asyncio.gather(
                    *(fetch_tree_dir(sha, prefix) for sha, prefix in batch)
                )
                for prefix, entries in results:
                    for entry in entries:
                        name = entry.get("path", "")
                        full_path = f"{prefix}/{name}" if prefix else name
                        if entry.get("type") == "tree":
                            if (
                                name
                                and not name.startswith(".")
                                and name not in EXCLUDED_DIRECTORIES
                            ):
                                queue.append((entry["sha"], full_path))
                        elif entry.get("type") == "blob" and is_eligible_source_path(
                            full_path
                        ):
                            items.append({**entry, "path": full_path})
                            if len(items) > limits.max_files:
                                fail(
                                    422,
                                    f'Repository "{repo}" exceeds the {limits.max_files:,} file limit (found more than {limits.max_files:,} supported files).',
                                )

        if not items:
            fail(
                422,
                f'No supported source files found in "{repo}" (excluded hidden paths, lockfiles, and build/dependency directories).',
            )
        if len(items) > limits.max_files:
            fail(
                422,
                f'Repository "{repo}" has {len(items):,} supported files, exceeding the {limits.max_files:,} file limit.',
            )
        oversized = next(
            (item for item in items if int(item.get("size") or 0) > limits.max_file_bytes),
            None,
        )
        if oversized:
            fail(
                422,
                f'File "{oversized["path"]}" is {format_bytes(int(oversized["size"]))}, exceeding the {format_bytes(limits.max_file_bytes)} per-file limit.',
            )
        total_bytes = sum(int(item.get("size") or 0) for item in items)
        if total_bytes > limits.max_total_bytes:
            fail(
                422,
                f'Repository "{repo}" supported files total {format_bytes(total_bytes)} ({len(items):,} files), exceeding the {format_bytes(limits.max_total_bytes)} total limit.',
            )

        async def fetch_item(item: dict[str, Any]) -> dict[str, str]:
            if use_raw_github:
                body = await fetch_raw_text(item["path"], default_branch)
                return {"path": item["path"], "body": body}
            blob = await gh_fetch(f"{base}/git/blobs/{item['sha']}")
            content = blob.get("content") if isinstance(blob, dict) else ""
            if not isinstance(content, str):
                content = ""
            if isinstance(blob, dict) and blob.get("encoding") == "base64":
                body = base64.b64decode(content).decode("utf-8", errors="replace")
            else:
                body = content
            return {"path": item["path"], "body": body}

        files = await asyncio.gather(*(fetch_item(item) for item in items))
        return {"repo": repo, "files": validate_files(files)}
