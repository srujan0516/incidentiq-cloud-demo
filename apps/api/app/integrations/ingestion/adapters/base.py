"""Base Ingestion Adapter Interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass
class NormalizedAlert:
    """Standardized alert representation produced by ingestion adapters."""

    title: str
    description: str | None
    severity: str  # P1, P2, P3, P4
    source: str
    external_id: str | None
    correlation_id: str | None
    service_name: str | None
    timestamp: datetime
    raw_payload: dict[str, Any]
    resolved: bool = False
    started_at: datetime | None = None


class BaseIngestionAdapter(ABC):
    """Abstract base class for monitoring system webhook adapters."""

    @property
    @abstractmethod
    def source_name(self) -> str:
        """Name of the telemetry source (e.g. 'alertmanager', 'datadog')."""
        pass

    @abstractmethod
    def parse(self, payload: dict[str, Any]) -> list[NormalizedAlert]:
        """Convert incoming webhook payload into a list of normalized alerts."""
        pass
