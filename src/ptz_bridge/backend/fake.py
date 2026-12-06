from __future__ import annotations

from ..models import Capabilities, Preset, PtzStatus
from .base import BackendError


class FakeBackend:
    """In-memory backend for tests and the simulator."""

    capabilities = Capabilities()

    def __init__(self) -> None:
        self.pan = 0.0
        self.tilt = 0.0
        self.zoom = 0.0
        self.moving = False
        self.calls: list[tuple] = []
        self._presets: dict[str, Preset] = {}
        self._next_preset = 1

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get_status(self) -> PtzStatus:
        return PtzStatus(self.pan, self.tilt, self.zoom, self.moving)

    async def continuous_move(self, vx: float, vy: float) -> None:
        self.calls.append(("continuous", vx, vy))
        self.moving = True

    async def continuous_zoom(self, vz: float) -> None:
        self.calls.append(("zoom", vz))
        self.moving = True

    async def absolute_zoom(self, z: float) -> None:
        self.calls.append(("absolute_zoom", z))

    async def stop(self) -> None:
        self.calls.append(("stop",))
        self.moving = False

    async def relative_move(self, dx: float, dy: float) -> None:
        self.calls.append(("relative", dx, dy))
        self.pan = _clip(self.pan + dx)
        self.tilt = _clip(self.tilt + dy)

    async def absolute_move(self, x: float, y: float) -> None:
        self.calls.append(("absolute", x, y))
        self.pan = _clip(x)
        self.tilt = _clip(y)

    async def get_presets(self) -> list[Preset]:
        return list(self._presets.values())

    async def set_preset(self, name: str) -> str:
        token = str(self._next_preset)
        self._next_preset += 1
        self._presets[token] = Preset(token=token, name=name)
        return token

    async def goto_preset(self, token: str) -> None:
        if token not in self._presets:
            raise BackendError(f"unknown preset {token}")
        self.calls.append(("goto", token))

    async def remove_preset(self, token: str) -> None:
        self._presets.pop(token, None)


def _clip(value: float) -> float:
    return max(-1.0, min(1.0, value))
