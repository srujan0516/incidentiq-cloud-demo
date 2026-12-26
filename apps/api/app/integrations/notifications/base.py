"""Notification Adapter Base Interfaces."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class NotificationMessage:
    """Standardized outgoing notification payload."""

    title: str
    body: str
    severity: str  # P1, P2, P3, P4 or LOW, MEDIUM, HIGH, CRITICAL
    target_channel: str | None = None
    metadata: dict[str, Any] | None = None


class NotificationAdapter(ABC):
    """Abstract interface for dispatching notifications to external channels."""

    @property
    @abstractmethod
    def channel_name(self) -> str:
        """Name of the notification channel (e.g. 'slack', 'email')."""
        pass

    @abstractmethod
    async def send(self, message: NotificationMessage) -> bool:
        """Send a notification message. Returns True on success."""
        pass
