"""Prometheus Alertmanager Webhook Ingestion Adapter."""

import json
import logging
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from app.core.models.incident import IncidentSeverity
from app.integrations.ingestion.adapters.base import BaseIngestionAdapter, NormalizedAlert

logger = logging.getLogger(__name__)


class AlertmanagerAdapter(BaseIngestionAdapter):
    """Parses Prometheus Alertmanager webhook payloads into normalized IncidentIQ alerts."""

    @property
    def source_name(self) -> str:
        return "alertmanager"

    def map_severity(self, raw_severity: str | None) -> str:
        """Map Alertmanager severity labels to IncidentIQ P1-P4 standard."""
        s = (raw_severity or "").lower().strip()
        if s in ["critical", "fatal", "page"]:
            return IncidentSeverity.P1.value
        elif s in ["warning", "warn", "error"]:
            return IncidentSeverity.P2.value
        elif s in ["moderate", "medium"]:
            return IncidentSeverity.P3.value
        elif s in ["info", "information", "low"]:
            return IncidentSeverity.P4.value
        return IncidentSeverity.P2.value

    def parse(self, payload: dict[str, Any]) -> list[NormalizedAlert]:
        """Parse Alertmanager payload."""
        alerts_list = payload.get("alerts", [])
        if not alerts_list and "commonLabels" in payload:
            alerts_list = [payload]

        normalized: list[NormalizedAlert] = []

        for item in alerts_list:
            labels = item.get("labels", {})
            annotations = item.get("annotations", {})

            alertname = labels.get("alertname", "Unknown Alert")
            service = labels.get("service") or labels.get("app") or labels.get("job")
            raw_severity = labels.get("severity")
            severity = self.map_severity(raw_severity)

            summary = annotations.get("summary") or annotations.get("message") or alertname
            description = annotations.get("description") or annotations.get("details")

            fingerprint = (
                item.get("fingerprint")
                or sha256(json.dumps(labels, sort_keys=True).encode()).hexdigest()
            )
            correlation_id = payload.get("groupKey") or fingerprint
            state = item.get("status", payload.get("status", "firing"))
            if state not in {"firing", "resolved"} or not labels:
                raise ValueError("Expected an alert state and labels")
            started = datetime.fromisoformat(item["startsAt"]) if item.get("startsAt") else None
            end = (
                datetime.fromisoformat(item["endsAt"])
                if state == "resolved" and item.get("endsAt")
                else None
            )
            if any(t is not None and t.tzinfo is None for t in (started, end)):
                raise ValueError("Include a timezone")
            if started and end and end < started:
                raise ValueError("Invalid alert dates")
            ts = (end if state == "resolved" else started) or datetime.now(UTC)
            normalized.append(
                NormalizedAlert(
                    title=summary,
                    description=description,
                    severity=severity,
                    source=self.source_name,
                    external_id=fingerprint,
                    correlation_id=correlation_id,
                    service_name=service,
                    timestamp=ts,
                    raw_payload=item,
                    resolved=state == "resolved",
                    started_at=started,
                )
            )

        return normalized
