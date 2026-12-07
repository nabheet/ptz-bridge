from __future__ import annotations

import base64
import hashlib
import logging
import os
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from xml.sax.saxutils import escape

import httpx

from ..config import CameraConfig
from ..logging import trace
from ..models import Capabilities, Preset, PtzStatus
from ..onvif import soap
from ..registry import register
from .base import BackendError
from .goolink import GoolinkClient

logger = logging.getLogger(__name__)

WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
PASSWORD_DIGEST = (
    "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest"
)
BASE64 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary"
ZOOM_VELOCITY = "http://www.onvif.org/ver10/tptz/ZoomSpaces/ZoomGenericSpeedSpace"
ZOOM_POSITION = "http://www.onvif.org/ver10/tptz/ZoomSpaces/PositionGenericSpace"


class OnvifBackend:
    def __init__(
        self,
        url: str,
        ptz_url: str | None = None,
        profile: str = "PROFILE_000",
        username: str | None = None,
        password: str | None = None,
        auth: str = "none",
        capabilities: Capabilities | None = None,
        timeout: float = 10.0,
        goolink: GoolinkClient | None = None,
    ) -> None:
        self.url = url
        self.ptz_url = ptz_url or url.replace("/device_service", "/ptz_service")
        self.profile = profile
        self.username = username
        self.password = password
        self.auth = auth
        self.capabilities = capabilities or Capabilities()
        self.goolink = goolink
        client_auth = (
            httpx.DigestAuth(username, password)
            if auth == "digest" and username and password
            else None
        )
        self._client = httpx.AsyncClient(timeout=timeout, auth=client_auth)

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        if self.goolink is not None:
            await self.goolink.close()
        await self._client.aclose()

    def _wsse_header(self) -> str:
        if not self.username or not self.password:
            raise BackendError("WSSE auth requires username and password")
        nonce = os.urandom(16)
        created = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        digest = base64.b64encode(
            hashlib.sha1(nonce + created.encode() + self.password.encode()).digest()
        ).decode()
        return (
            f'<s:Header><wsse:Security xmlns:wsse="{WSSE}" xmlns:wsu="{WSU}" '
            's:mustUnderstand="1"><wsse:UsernameToken>'
            f"<wsse:Username>{escape(self.username)}</wsse:Username>"
            f'<wsse:Password Type="{PASSWORD_DIGEST}">{digest}</wsse:Password>'
            f'<wsse:Nonce EncodingType="{BASE64}">{base64.b64encode(nonce).decode()}</wsse:Nonce>'
            f"<wsu:Created>{created}</wsu:Created>"
            "</wsse:UsernameToken></wsse:Security></s:Header>"
        )

    async def _post(self, url: str, inner: str, action: str | None = None) -> ET.Element:
        header = self._wsse_header() if self.auth == "wsse" else ""
        content_type = "application/soap+xml; charset=utf-8"
        if action:
            content_type += f'; action="{action}"'
        response = await self._client.post(
            url,
            content=soap.envelope(inner, header),
            headers={"Content-Type": content_type},
        )
        trace(logger, "ONVIF %s %s -> %d", action, url, response.status_code)
        if response.status_code >= 400:
            logger.warning("ONVIF %s failed with HTTP %d", action, response.status_code)
            raise BackendError(f"ONVIF HTTP {response.status_code}: {response.text[:200]}")
        try:
            return ET.fromstring(response.content)
        except ET.ParseError as exc:
            raise BackendError(f"invalid ONVIF response: {response.text[:200]}") from exc

    def _ptz(self, inner: str, action: str) -> str:
        return (
            f'<tptz:{action} xmlns:tptz="{soap.NS_TPTZ}" xmlns:tt="{soap.NS_TT}">'
            f"{inner}</tptz:{action}>"
        )

    @staticmethod
    def _position(root: ET.Element) -> tuple[float | None, float | None, float | None]:
        pan = tilt = zoom = None
        for element in root.iter():
            if soap.local(element.tag) != "Position":
                continue
            for item in element.iter():
                name = soap.local(item.tag)
                if name == "PanTilt":
                    pan = _float(soap.attr(item, "x"))
                    tilt = _float(soap.attr(item, "y"))
                elif name == "Zoom":
                    zoom = _float(soap.attr(item, "x"))
            break
        return pan, tilt, zoom

    @staticmethod
    def _moving(root: ET.Element) -> bool:
        for element in root.iter():
            if soap.local(element.tag) == "MoveStatus":
                return any(
                    (item.text or "").strip().upper() == "MOVING"
                    for item in element.iter()
                )
        return False

    async def get_status(self) -> PtzStatus:
        root = await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>",
                "GetStatus",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/GetStatus",
        )
        pan, tilt, zoom = self._position(root)
        return PtzStatus(pan=pan, tilt=tilt, zoom=zoom, moving=self._moving(root))

    async def continuous_move(self, vx: float, vy: float) -> None:
        await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>"
                f'<tptz:Velocity><tt:PanTilt x="{vx}" y="{vy}"/></tptz:Velocity>'
                "<tptz:Timeout>PT10S</tptz:Timeout>",
                "ContinuousMove",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/ContinuousMove",
        )

    async def continuous_zoom(self, vz: float) -> None:
        if self.goolink is None:
            raise BackendError("GooLink zoom is not configured")
        logger.debug("GooLink zoom velocity %.3f", vz)
        await self.goolink.start_zoom(vz)

    async def absolute_zoom(self, z: float) -> None:
        await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>"
                f'<tptz:Position><tt:Zoom x="{z}" space="{ZOOM_POSITION}"/>'
                "</tptz:Position>",
                "AbsoluteMove",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/AbsoluteMove",
        )

    async def stop(self) -> None:
        if self.goolink is not None:
            await self.goolink.stop_zoom()
        await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>"
                "<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom>",
                "Stop",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/Stop",
        )

    async def relative_move(self, dx: float, dy: float) -> None:
        await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>"
                f'<tptz:Translation><tt:PanTilt x="{dx}" y="{dy}" '
                'space="http://www.onvif.org/ver10/tptz/PanTiltSpaces/TranslationGenericSpace"/>'
                "</tptz:Translation>",
                "RelativeMove",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/RelativeMove",
        )

    async def absolute_move(self, x: float, y: float) -> None:
        await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>"
                f'<tptz:Position><tt:PanTilt x="{x}" y="{y}" '
                'space="http://www.onvif.org/ver10/tptz/PanTiltSpaces/PositionGenericSpace"/>'
                "</tptz:Position>",
                "AbsoluteMove",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/AbsoluteMove",
        )

    async def get_presets(self) -> list[Preset]:
        root = await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>",
                "GetPresets",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/GetPresets",
        )
        result = []
        for element in root.iter():
            if soap.local(element.tag) != "Preset":
                continue
            token = soap.attr(element, "token")
            if token:
                result.append(Preset(token=token, name=soap.child_text(element, "Name") or token))
        return result

    async def set_preset(self, name: str) -> str:
        root = await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>"
                f"<tptz:PresetName>{escape(name)}</tptz:PresetName>",
                "SetPreset",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/SetPreset",
        )
        for element in root.iter():
            if soap.local(element.tag) == "PresetToken" and element.text:
                return element.text.strip()
        raise BackendError("SetPreset returned no token")

    async def goto_preset(self, token: str) -> None:
        await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>"
                f"<tptz:PresetToken>{escape(token)}</tptz:PresetToken>",
                "GotoPreset",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/GotoPreset",
        )

    async def remove_preset(self, token: str) -> None:
        await self._post(
            self.ptz_url,
            self._ptz(
                f"<tptz:ProfileToken>{escape(self.profile)}</tptz:ProfileToken>"
                f"<tptz:PresetToken>{escape(token)}</tptz:PresetToken>",
                "RemovePreset",
            ),
            "http://www.onvif.org/ver20/ptz/wsdl/RemovePreset",
        )


def _float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        return None


@register("onvif")
def build_onvif(camera: CameraConfig) -> OnvifBackend:
    goolink = None
    if camera.goolink_host and camera.goolink_login_file:
        goolink = GoolinkClient(
            camera.goolink_host,
            camera.goolink_port,
            camera.goolink_login_file,
            step_interval=camera.goolink_step_interval,
        )
    return OnvifBackend(
        url=camera.url,
        ptz_url=camera.ptz_url,
        profile=camera.profile,
        username=camera.username,
        password=camera.password,
        auth=camera.auth,
        capabilities=camera.capabilities,
        goolink=goolink,
    )
