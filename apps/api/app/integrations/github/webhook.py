"""GitHub Webhook Signature Verification and Event Processing."""

import hashlib
import hmac
import logging
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)


def verify_github_signature(
    payload_bytes: bytes, signature_header: str | None, secret: str | None = None
) -> bool:
    """Verify HMAC-SHA256 signature from GitHub's X-Hub-Signature-256 header.

    GitHub sends the header in format: 'sha256=<hex_digest>'
    Uses hmac.compare_digest to prevent timing attacks.
    """
    secret_key = settings.GITHUB_WEBHOOK_SECRET if secret is None else secret
    if (
        not secret_key
        or not secret_key.strip()
        or (settings.is_production and secret_key == "test_webhook_secret_12345")
    ):
        logger.warning("GitHub webhook signing secret is unavailable")
        return False

    if not signature_header:
        logger.warning("Missing X-Hub-Signature-256 header")
        return False

    if not signature_header.startswith("sha256="):
        logger.warning("Invalid signature header format (missing 'sha256=' prefix)")
        return False

    expected_hash = signature_header[len("sha256=") :]
    mac = hmac.new(secret_key.encode("utf-8"), msg=payload_bytes, digestmod=hashlib.sha256)
    computed_hash = mac.hexdigest()

    return hmac.compare_digest(expected_hash, computed_hash)


def normalize_pr_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized fields from GitHub 'pull_request' webhook event."""
    pr_data = payload.get("pull_request", {})
    repo_data = payload.get("repository", {})
    sender_data = payload.get("sender", {})

    return {
        "action": payload.get("action", "opened"),
        "pr_number": pr_data.get("number") or payload.get("number"),
        "title": pr_data.get("title", "Untitled PR"),
        "author": pr_data.get("user", {}).get("login") or sender_data.get("login", "unknown"),
        "state": pr_data.get("state", "open"),
        "head_sha": pr_data.get("head", {}).get("sha", ""),
        "base_sha": pr_data.get("base", {}).get("sha", ""),
        "head_branch": pr_data.get("head", {}).get("ref", "head"),
        "base_branch": pr_data.get("base", {}).get("ref", "main"),
        "html_url": pr_data.get("html_url"),
        "merged": pr_data.get("merged", False),
        "merged_at": pr_data.get("merged_at"),
        "repo_id": repo_data.get("id"),
        "repo_name": repo_data.get("name"),
        "repo_full_name": repo_data.get("full_name"),
        "installation_id": payload.get("installation", {}).get("id"),
    }


def normalize_push_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized fields from GitHub 'push' webhook event."""
    repo_data = payload.get("repository", {})
    commits = payload.get("commits", [])

    return {
        "ref": payload.get("ref", ""),
        "branch": payload.get("ref", "").replace("refs/heads/", ""),
        "head_commit_sha": payload.get("after", ""),
        "commits_count": len(commits),
        "commits": commits,
        "pusher": payload.get("pusher", {}).get("name", "unknown"),
        "repo_id": repo_data.get("id"),
        "repo_full_name": repo_data.get("full_name"),
        "installation_id": payload.get("installation", {}).get("id"),
    }
