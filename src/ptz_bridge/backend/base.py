from __future__ import annotations

from typing import Protocol

from ..models import Capabilities, Preset, PtzStatus


class BackendError(Exception):
    """A camera backend failed."""


class Unsupported(BackendError):
    """The camera does not support the requested operation."""


class Backend(Protocol):
    capabilities: Capabilities

    async def start(self) -> None: ...

    async def close(self) -> None: ...

    async def get_status(self) -> PtzStatus: ...

    async def continuous_move(self, vx: float, vy: float) -> None: ...

    async def stop(self) -> None: ...

    async def relative_move(self, dx: float, dy: float) -> None: ...

    async def absolute_move(self, x: float, y: float) -> None: ...

    async def get_presets(self) -> list[Preset]: ...

    async def set_preset(self, name: str) -> str: ...

    async def goto_preset(self, token: str) -> None: ...

    async def remove_preset(self, token: str) -> None: ...
