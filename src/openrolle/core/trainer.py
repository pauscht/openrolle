"""The port the core talks to. The core knows nothing about Bluetooth."""

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from openrolle.core.models import Telemetry


@runtime_checkable
class Trainer(Protocol):
    async def connect(self) -> None: ...

    def telemetry(self) -> AsyncIterator[Telemetry]: ...

    async def set_grade(self, grade_percent: float) -> None: ...
