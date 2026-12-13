from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from xml.sax.saxutils import escape

import httpx

from .backend.base import Backend, BackendError, Unsupported
from .models import Preset, PtzStatus

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class VirtualPreset:
    token: str
    name: str
    pan: float
    tilt: float
    zoom: float | None = None


class PresetManager:
    """Real presets when the camera has them, virtual presets otherwise."""

    def __init__(
        self,
        backend: Backend,
        mover,
        presets: dict[str, dict[str, float]] | None = None,
        state_path: str | None = None,
        homer=None,
        home_preset: int | None = None,
        preset_url: str | None = None,
        preset_profile: str = "000",
    ) -> None:
        self.backend = backend
        self.mover = mover
        self.homer = homer
        self.home_preset = home_preset
        self.preset_url = preset_url
        self.preset_profile = preset_profile
        self.state_path = Path(state_path) if state_path else None
        self._virtual: dict[str, VirtualPreset] = {}
        self._next_token = 1
        for name, position in (presets or {}).items():
            self._add(name, position["pan"], position["tilt"], position.get("zoom"))
        self._load()

    def _add(self, name: str, pan: float, tilt: float, zoom: float | None) -> str:
        token = str(self._next_token)
        self._next_token += 1
        self._virtual[token] = VirtualPreset(token, name, pan, tilt, zoom)
        return token

    def _load(self) -> None:
        if not self.state_path or not self.state_path.exists():
            return
        data = json.loads(self.state_path.read_text())
        for item in data:
            self._virtual[item["token"]] = VirtualPreset(**item)
            if item["token"].isdigit():
                self._next_token = max(self._next_token, int(item["token"]) + 1)

    def _save(self) -> None:
        if not self.state_path:
            return
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(
            json.dumps([asdict(item) for item in self._virtual.values()], indent=2)
        )

    async def get_presets(self) -> list[Preset]:
        if self.backend.capabilities.presets:
            return await self.backend.get_presets()
        return [Preset(token=item.token, name=item.name) for item in self._virtual.values()]

    async def set_preset(self, name: str) -> str:
        if self.backend.capabilities.presets:
            return await self.backend.set_preset(name)
        status = await self.backend.get_status()
        if status.pan is None or status.tilt is None:
            raise Unsupported("camera does not report a position; use a configured preset")
        token = self._add(name, status.pan, status.tilt, status.zoom)
        self._save()
        logger.debug(
            "saved preset %s token=%s pan=%s tilt=%s",
            name,
            token,
            status.pan,
            status.tilt,
        )
        return token

    def _find(self, token: str) -> VirtualPreset | None:
        preset = self._virtual.get(token)
        if preset is None:
            preset = next(
                (item for item in self._virtual.values() if item.name == token),
                None,
            )
        return preset

    async def goto_preset(self, token: str) -> None:
        logger.debug("goto preset %s", token)
        preset = None if self.backend.capabilities.presets else self._find(token)
        named_home = token.lower() == "home" or (
            preset is not None and preset.name.lower() == "home"
        )
        camera_home = self.home_preset is not None and self.preset_url is not None
        if named_home and camera_home:
            await self._goto_home_preset()
            return
        home_check = named_home or (
            self.homer is not None and await self._is_home(token)
        )
        if home_check:
            reset_zoom = getattr(self.mover, "reset_zoom", None)
            if reset_zoom is not None and self.backend.capabilities.zoom:
                try:
                    await reset_zoom()
                except (BackendError, OSError) as exc:
                    logger.warning("zoom reset failed for %s: %s", token, exc)
        if self.homer is not None and home_check:
            if await self.homer.home():
                return
            if camera_home:
                logger.warning(
                    "homing failed for %s; recalling camera preset %s",
                    token,
                    self.home_preset,
                )
                await self._goto_home_preset()
                return
            logger.warning("homing failed for %s; leaving the camera in place", token)
            return
        if self.backend.capabilities.presets:
            presets = await self.backend.get_presets()
            match = next((item for item in presets if item.token == token), None)
            if match is None:
                match = next(
                    (item for item in presets if item.name.lower() == token.lower()),
                    None,
                )
            if match is None:
                raise BackendError(f"unknown preset {token}")
            await self.backend.goto_preset(match.token)
            return
        if preset is None:
            raise BackendError(f"unknown preset {token}")
        if preset.name == "home" and not self.backend.capabilities.position:
            await self.mover.move_home()
            return
        await self.mover.move_to(
            PtzStatus(pan=preset.pan, tilt=preset.tilt, zoom=preset.zoom)
        )

    async def _goto_home_preset(self) -> None:
        assert self.home_preset is not None
        assert self.preset_url is not None
        body = (
            '<?xml version="1.0"?>'
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>'
            '<tptz:GotoPreset xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl">'
            f"<tptz:ProfileToken>{escape(self.preset_profile)}</tptz:ProfileToken>"
            f"<tptz:PresetToken>{self.home_preset}</tptz:PresetToken>"
            "</tptz:GotoPreset></s:Body></s:Envelope>"
        )
        last_error: object = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    response = await client.post(
                        self.preset_url,
                        content=body,
                        headers={"Content-Type": "application/soap+xml"},
                    )
                if (
                    response.status_code == 200
                    and "GotoPresetResponse" in response.text
                ):
                    logger.info("recalled home preset %s", self.home_preset)
                    return
                last_error = f"HTTP {response.status_code}"
            except httpx.HTTPError as exc:
                last_error = exc
            if attempt < 2:
                await asyncio.sleep(0.5)
        raise BackendError(f"home preset recall failed: {last_error}")

    async def _is_home(self, token: str) -> bool:
        if self.backend.capabilities.presets:
            try:
                presets = await self.backend.get_presets()
            except BackendError:
                return False
            match = next((item for item in presets if item.token == token), None)
            if match is None:
                match = next(
                    (item for item in presets if item.name.lower() == token.lower()),
                    None,
                )
            return match is not None and match.name.lower() == "home"
        preset = self._find(token)
        return preset is not None and preset.name.lower() == "home"

    async def remove_preset(self, token: str) -> None:
        logger.debug("remove preset %s", token)
        if self.backend.capabilities.presets:
            await self.backend.remove_preset(token)
            return
        preset = self._find(token)
        if preset is not None:
            self._virtual.pop(preset.token, None)
            self._save()
