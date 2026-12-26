"""Evidence Normalization and Sanitization Engine.

Standardizes disparate telemetry and change records into a unified,
bounded, and prompt-injection-safe evidence representation.
"""

import re
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


def sanitize_untrusted_text(text: str, max_length: int = 2000) -> str:
    """Sanitize raw logs or payloads to prevent prompt injection and context bloat.

    Removes system instruction attempts and restricts length.
    """
    if not text:
        return ""
    # Strip null bytes and normalize whitespace
    cleaned = text.replace("\x00", "").strip()
    # Mask common prompt injection directives
    cleaned = re.sub(
        r"(ignore previous instructions|system prompt|disregard instructions)",
        "[REDACTED_DIRECTIVE]",
        cleaned,
        flags=re.IGNORECASE,
    )
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length] + "... [TRUNCATED]"
    return cleaned


class NormalizedEvidenceItem(BaseModel):
    """Normalized in-memory evidence payload ready for database persistence and RAG."""

    evidence_type: str
    source: str
    title: str
    content: str
    structured_data: dict[str, Any] = Field(default_factory=dict)
    reliability_score: float = 1.0
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EvidenceNormalizer:
    """Normalizes alerts, deployments, logs, and metrics into standardized evidence."""

    @staticmethod
    def from_alert(
        alert_title: str,
        description: str | None,
        source: str,
        raw_payload: dict[str, Any] | None = None,
        timestamp: datetime | None = None,
    ) -> NormalizedEvidenceItem:
        """Normalize an alert into an evidence record."""
        sanitized_desc = sanitize_untrusted_text(description or "No description provided")
        content = f"Alert: {alert_title}\nSource: {source}\nDetails: {sanitized_desc}"
        return NormalizedEvidenceItem(
            evidence_type="alert",
            source=source,
            title=alert_title,
            content=content,
            structured_data=raw_payload or {},
            reliability_score=0.90,
            timestamp=timestamp or datetime.now(UTC),
        )

    @staticmethod
    def from_deployment(
        service_name: str,
        commit_sha: str,
        branch: str,
        environment: str,
        deployed_by: str,
        timestamp: datetime,
        pr_number: int | None = None,
        pr_title: str | None = None,
    ) -> NormalizedEvidenceItem:
        """Normalize deployment record into evidence."""
        pr_info = f" | PR #{pr_number}: {pr_title}" if pr_number else ""
        content = (
            f"Deployment to {environment} for service '{service_name}' at {timestamp.isoformat()}.\n"
            f"Commit: {commit_sha[:8]} (branch: {branch}){pr_info}\n"
            f"Deployed by: {deployed_by}"
        )
        return NormalizedEvidenceItem(
            evidence_type="deployment",
            source="ci/cd",
            title=f"Deployment of {service_name} ({commit_sha[:8]})",
            content=content,
            structured_data={
                "service": service_name,
                "commit_sha": commit_sha,
                "branch": branch,
                "environment": environment,
                "pr_number": pr_number,
            },
            reliability_score=1.0,
            timestamp=timestamp,
        )

    @staticmethod
    def from_log(
        service_name: str,
        log_message: str,
        level: str = "ERROR",
        timestamp: datetime | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> NormalizedEvidenceItem:
        """Normalize log telemetry into evidence."""
        sanitized_log = sanitize_untrusted_text(log_message, max_length=1500)
        content = f"Log [{level.upper()}] from service '{service_name}': {sanitized_log}"
        return NormalizedEvidenceItem(
            evidence_type="log",
            source="logs",
            title=f"Error Log in {service_name}: {log_message[:80]}",
            content=content,
            structured_data=metadata or {"service": service_name, "level": level},
            reliability_score=0.75,
            timestamp=timestamp or datetime.now(UTC),
        )

    @staticmethod
    def from_metric(
        metric_name: str,
        service_name: str,
        value: float,
        threshold: float,
        unit: str = "",
        timestamp: datetime | None = None,
    ) -> NormalizedEvidenceItem:
        """Normalize metric anomaly into evidence."""
        content = (
            f"Metric Anomaly: '{metric_name}' on service '{service_name}' measured {value}{unit} "
            f"(threshold: {threshold}{unit})"
        )
        return NormalizedEvidenceItem(
            evidence_type="metric",
            source="metrics",
            title=f"Metric Spike: {metric_name} on {service_name}",
            content=content,
            structured_data={
                "metric_name": metric_name,
                "service": service_name,
                "value": value,
                "threshold": threshold,
            },
            reliability_score=0.85,
            timestamp=timestamp or datetime.now(UTC),
        )
