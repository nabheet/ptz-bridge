from __future__ import annotations

import logging

import httpx

from ..config import CameraConfig
from ..models import Capabilities, Preset, PtzStatus
from ..registry import register
from .base import BackendError, Unsupported

logger = logging.getLogger(__name__)

_DEADZONE = 0.01
_MAX_SPEED = 63


class Hi3510Backend:
    """HiSilicon hi3510 CGI PTZ backend.

    Movement is start/stop: ``-step=0`` moves until ``-act=stop``. There is no
    position readout. The preset list cannot be read, so only the configured
    home preset is exposed.
    """

    capabilities = Capabilities(relative=False, absolute=False, presets=True, position=False)

    def __init__(
        self,
        url: str,
        username: str = "admin",
        password: str = "",
        home_preset: int = 1,
        timeout: float = 8.0,
    ) -> None:
        self.url = url.rstrip("/") + "/cgi-bin/hi3510"
        self.home_preset = home_preset
        self._client = httpx.AsyncClient(
            auth=httpx.BasicAuth(username, password),
            # Some cameras drop reused connections, which can lose a stop command.
            headers={"Connection": "close"},
            timeout=timeout,
        )
        self._moving = False

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        await self._client.aclose()

    async def _cgi(self, script: str, act: str, **params: int) -> None:
        logger.debug("hi3510 %s %s %s", script, act, params)
        query = {"-act": act, **{f"-{key}": str(value) for key, value in params.items()}}
        try:
            response = await self._client.get(f"{self.url}/{script}.cgi", params=query)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # httpx puts the full URL, including any embedded credentials, in its message.
            raise BackendError(
                f"hi3510 {script} {act} failed: HTTP {exc.response.status_code}"
            ) from None
        except httpx.HTTPError as exc:
            raise BackendError(f"hi3510 {script} {act} failed: {type(exc).__name__}") from exc

    async def get_status(self) -> PtzStatus:
        return PtzStatus(moving=self._moving)

    async def continuous_move(self, vx: float, vy: float) -> None:
        act = _direction(vx, vy)
        if act is None:
            await self.stop()
            return
        speed = max(1, min(_MAX_SPEED, round(max(abs(vx), abs(vy)) * _MAX_SPEED)))
        await self._cgi("ptzctrl", act, step=0, speed=speed)
        self._moving = True

    async def stop(self) -> None:
        await self._cgi("ptzctrl", "stop", step=0, speed=0)
        self._moving = False

    async def relative_move(self, dx: float, dy: float) -> None:
        raise Unsupported("hi3510 has no relative move")

    async def absolute_move(self, x: float, y: float) -> None:
        raise Unsupported("hi3510 has no absolute move")

    async def get_presets(self) -> list[Preset]:
        return [Preset(token=str(self.home_preset), name="home")]

    async def set_preset(self, name: str) -> str:
        raise Unsupported("hi3510 presets cannot be created through the bridge")

    async def goto_preset(self, token: str) -> None:
        if token != str(self.home_preset) and token.lower() != "home":
            raise BackendError(f"unknown preset {token}")
        await self._cgi("preset", "goto", number=self.home_preset)

    async def remove_preset(self, token: str) -> None:
        raise Unsupported("hi3510 presets cannot be removed through the bridge")


def _direction(vx: float, vy: float) -> str | None:
    """Return the dominant-axis direction.

    The protocol has diagonals, but some cameras reject them with HTTP 400.
    """
    if max(abs(vx), abs(vy)) < _DEADZONE:
        return None
    if abs(vx) >= abs(vy):
        return "right" if vx > 0 else "left"
    return "up" if vy > 0 else "down"


@register("hi3510")
def build_hi3510(camera: CameraConfig) -> Hi3510Backend:
    if not camera.url:
        raise ValueError(f"{camera.name}: hi3510 requires url")
    return Hi3510Backend(
        camera.url,
        camera.username or "admin",
        camera.password or "",
        home_preset=1 if camera.home_preset is None else camera.home_preset,
    )
