"""Generic Webhook Ingestion Adapter."""

from datetime import UTC, datetime
from typing import Any

from app.core.models.incident import IncidentSeverity
from app.integrations.ingestion.adapters.base import BaseIngestionAdapter, NormalizedAlert


class GenericWebhookAdapter(BaseIngestionAdapter):
    """Parses arbitrary JSON alert payloads into normalized alerts."""

    @property
    def source_name(self) -> str:
        return "generic_webhook"

    def parse(self, payload: dict[str, Any]) -> list[NormalizedAlert]:
        title = (
            payload.get("title")
            or payload.get("name")
            or payload.get("summary")
            or "External Incident Alert"
        )
        description = payload.get("description") or payload.get("details") or payload.get("message")
        raw_sev = str(payload.get("severity", "P2")).upper()

        if raw_sev in ["P1", "CRITICAL", "HIGH"]:
            severity = IncidentSeverity.P1.value
        elif raw_sev in ["P2", "ERROR", "MAJOR"]:
            severity = IncidentSeverity.P2.value
        elif raw_sev in ["P3", "WARN", "WARNING"]:
            severity = IncidentSeverity.P3.value
        elif raw_sev in ["P4", "INFO", "LOW"]:
            severity = IncidentSeverity.P4.value
        else:
            severity = IncidentSeverity.P2.value

        external_id = payload.get("external_id") or payload.get("id")
        correlation_id = payload.get("correlation_id") or payload.get("group_id")
        service_name = payload.get("service") or payload.get("service_name")

        return [
            NormalizedAlert(
                title=title,
                description=description,
                severity=severity,
                source=self.source_name,
                external_id=str(external_id) if external_id else None,
                correlation_id=str(correlation_id) if correlation_id else None,
                service_name=service_name,
                timestamp=datetime.now(UTC),
                raw_payload=payload,
            )
        ]
