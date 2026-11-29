"""Push provider abstraction and non-network providers."""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PushMessage:
    """A notification to deliver to one device."""

    title: str
    body: str
    data: dict[str, str] = field(default_factory=dict)


class PushProvider(ABC):
    """Sends a push message to a single device token."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    async def send(self, token: str, message: PushMessage) -> bool:
        """Return True when the message was accepted by the backend."""


class NoOpPushProvider(PushProvider):
    """Used when no push backend is configured; delivery is skipped."""

    @property
    def name(self) -> str:
        return "noop"

    async def send(self, token: str, message: PushMessage) -> bool:
        logger.debug(f"Push skipped (no provider configured): {message.title}")
        return False


class FakePushProvider(PushProvider):
    """Records messages in memory for tests."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, PushMessage]] = []

    @property
    def name(self) -> str:
        return "fake"

    async def send(self, token: str, message: PushMessage) -> bool:
        self.sent.append((token, message))
        return True
