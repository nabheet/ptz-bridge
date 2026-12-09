from __future__ import annotations

import logging
import xml.etree.ElementTree as ET

import httpx

from ..config import CameraConfig
from ..models import Capabilities, Preset, PtzStatus
from ..onvif import soap
from ..registry import register
from .base import BackendError

logger = logging.getLogger(__name__)


class FoscamBackend:
    """Foscam CGI PTZ backend.

    Foscam exposes movement as start/stop CGI commands; there is no position
    readout on the R2. Presets are real and handled by the camera.
    """

    capabilities = Capabilities(relative=False, absolute=False, presets=True, position=False)

    def __init__(
        self,
        url: str,
        username: str,
        password: str,
        timeout: float = 8.0,
    ) -> None:
        self.url = url.rstrip("/") + "/cgi-bin/CGIProxy.fcgi"
        self.username = username
        self.password = password
        self._client = httpx.AsyncClient(timeout=timeout)
        self._moving = False

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        await self._client.aclose()

    async def _cmd(self, cmd: str, **params: str) -> ET.Element:
        logger.debug("Foscam %s", cmd)
        query = {
            "usr": self.username,
            "pwd": self.password,
            "cmd": cmd,
            **params,
        }
        response = await self._client.get(self.url, params=query)
        response.raise_for_status()
        root = ET.fromstring(response.content)
        result = soap.child_text(root, "result")
        if result != "0":
            logger.warning("Foscam %s failed: result=%s", cmd, result)
            raise BackendError(f"Foscam {cmd} failed: result={result}")
        return root

    async def get_status(self) -> PtzStatus:
        return PtzStatus(moving=self._moving)

    async def continuous_move(self, vx: float, vy: float) -> None:
        command = _direction(vx, vy)
        if command is None:
            await self.stop()
            return
        await self._cmd(command)
        self._moving = True

    async def stop(self) -> None:
        await self._cmd("ptzStopRun")
        self._moving = False

    async def relative_move(self, dx: float, dy: float) -> None:
        raise BackendError("Foscam has no relative move")

    async def absolute_move(self, x: float, y: float) -> None:
        raise BackendError("Foscam has no absolute move")

    async def get_presets(self) -> list[Preset]:
        root = await self._cmd("getPTZPresetPointList")
        presets: list[Preset] = []
        for element in root.iter():
            token = _preset_token(element.tag)
            if token is None or element.text is None:
                continue
            name = element.text.strip()
            if name:
                presets.append(Preset(token=token, name=name))
        return presets

    async def set_preset(self, name: str) -> str:
        await self._cmd("ptzAddPresetPoint", name=name)
        for preset in await self.get_presets():
            if preset.name == name:
                return preset.token
        raise BackendError("preset was created but not listed")

    async def goto_preset(self, token: str) -> None:
        preset = await self._find_preset(token)
        await self._cmd("ptzGotoPresetPoint", name=preset.name)

    async def remove_preset(self, token: str) -> None:
        preset = await self._find_preset(token)
        await self._cmd("ptzDeletePresetPoint", name=preset.name)

    async def _find_preset(self, token: str) -> Preset:
        match = next(
            (
                preset
                for preset in await self.get_presets()
                if preset.token == token or preset.name.lower() == token.lower()
            ),
            None,
        )
        if match is None:
            raise BackendError(f"unknown preset {token}")
        return match


def _preset_token(tag: str) -> str | None:
    name = soap.local(tag)
    for prefix in ("preset", "point"):
        if name.startswith(prefix):
            token = name.removeprefix(prefix)
            if token.isdigit():
                return token
    return None


def _direction(vx: float, vy: float) -> str | None:
    if vx > 0.01 and vy > 0.01:
        return "ptzMoveTopRight"
    if vx < -0.01 and vy > 0.01:
        return "ptzMoveTopLeft"
    if vx > 0.01 and vy < -0.01:
        return "ptzMoveBottomRight"
    if vx < -0.01 and vy < -0.01:
        return "ptzMoveBottomLeft"
    if vx > 0.01:
        return "ptzMoveRight"
    if vx < -0.01:
        return "ptzMoveLeft"
    if vy > 0.01:
        return "ptzMoveUp"
    if vy < -0.01:
        return "ptzMoveDown"
    return None


@register("foscam")
def build_foscam(camera: CameraConfig) -> FoscamBackend:
    if not camera.username or not camera.password:
        raise ValueError(f"{camera.name}: foscam requires username and password")
    return FoscamBackend(camera.url, camera.username, camera.password)
