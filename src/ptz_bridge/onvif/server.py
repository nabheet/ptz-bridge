from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime
from xml.sax.saxutils import escape

from aiohttp import web

from .. import __version__
from ..backend.base import Backend, BackendError, Unsupported
from ..config import CameraConfig, ServerConfig
from ..homing import Homer, HomingError, available
from ..logging import trace
from ..motion import Mover
from ..presets import PresetManager
from . import soap

logger = logging.getLogger(__name__)

FOV = "http://www.onvif.org/ver10/tptz/PanTiltSpaces/TranslationSpaceFov"
GENERIC_TRANSLATION = "http://www.onvif.org/ver10/tptz/PanTiltSpaces/TranslationGenericSpace"
GENERIC_POSITION = "http://www.onvif.org/ver10/tptz/PanTiltSpaces/PositionGenericSpace"
GENERIC_VELOCITY = "http://www.onvif.org/ver10/tptz/PanTiltSpaces/VelocityGenericSpace"
GENERIC_SPEED = "http://www.onvif.org/ver10/tptz/PanTiltSpaces/GenericSpeedSpace"
ZOOM_POSITION = "http://www.onvif.org/ver10/tptz/ZoomSpaces/PositionGenericSpace"
ZOOM_TRANSLATION = "http://www.onvif.org/ver10/tptz/ZoomSpaces/ZoomTranslationGenericSpace"
ZOOM_VELOCITY = "http://www.onvif.org/ver10/tptz/ZoomSpaces/VelocityGenericSpace"
ZOOM_SPEED = "http://www.onvif.org/ver10/tptz/ZoomSpaces/ZoomGenericSpeedSpace"

PROFILE = "PROFILE_000"
NODE = "NODE_000"
CONFIG = "PTZ_000"


class CameraRuntime:
    def __init__(
        self,
        config: CameraConfig,
        backend: Backend,
        mover: Mover,
        presets: PresetManager,
    ) -> None:
        self.config = config
        self.backend = backend
        self.mover = mover
        self.presets = presets

    async def device(self, operation: str, element, base: str) -> str:
        if operation == "GetDeviceInformation":
            return (
                "<tds:GetDeviceInformationResponse>"
                f"<tds:Manufacturer>{escape(self.config.manufacturer)}</tds:Manufacturer>"
                f"<tds:Model>{escape(self.config.model)}</tds:Model>"
                f"<tds:FirmwareVersion>{escape(__version__)}</tds:FirmwareVersion>"
                "<tds:SerialNumber>ptz-bridge</tds:SerialNumber>"
                "<tds:HardwareId>ptz-bridge</tds:HardwareId>"
                "</tds:GetDeviceInformationResponse>"
            )
        if operation == "GetCapabilities":
            return (
                "<tds:GetCapabilitiesResponse><tds:Capabilities>"
                f"<tds:Device><tds:XAddr>{base}/onvif/device_service</tds:XAddr></tds:Device>"
                f"<tds:Media><tds:XAddr>{base}/onvif/media_service</tds:XAddr></tds:Media>"
                f"<tds:PTZ><tds:XAddr>{base}/onvif/ptz_service</tds:XAddr></tds:PTZ>"
                "</tds:Capabilities></tds:GetCapabilitiesResponse>"
            )
        if operation == "GetServices":
            return (
                "<tds:GetServicesResponse>"
                + _service(soap.NS_TDS, f"{base}/onvif/device_service")
                + _service(soap.NS_TRT, f"{base}/onvif/media_service")
                + _service(soap.NS_TPTZ, f"{base}/onvif/ptz_service")
                + "</tds:GetServicesResponse>"
            )
        if operation == "GetSystemDateAndTime":
            now = datetime.now(UTC)
            return (
                "<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime>"
                "<tt:DateTimeType>Manual</tt:DateTimeType>"
                "<tt:DaylightSavings>false</tt:DaylightSavings>"
                "<tt:UTCDateTime><tt:Time>"
                f"<tt:Hour>{now.hour}</tt:Hour><tt:Minute>{now.minute}</tt:Minute>"
                f"<tt:Second>{now.second}</tt:Second></tt:Time><tt:Date>"
                f"<tt:Year>{now.year}</tt:Year><tt:Month>{now.month}</tt:Month>"
                f"<tt:Day>{now.day}</tt:Day></tt:Date></tt:UTCDateTime>"
                "</tds:SystemDateAndTime></tds:GetSystemDateAndTimeResponse>"
            )
        raise Unsupported(f"device operation {operation} is not supported")

    async def media(self, operation: str, element, base: str) -> str:
        if operation in {"GetProfiles", "GetProfile"}:
            zoom_absolute = ""
            zoom_relative = ""
            zoom_continuous = ""
            if self.backend.capabilities.zoom:
                zoom_absolute = (
                    f"<tt:DefaultAbsoluteZoomPositionSpace>{ZOOM_POSITION}"
                    "</tt:DefaultAbsoluteZoomPositionSpace>"
                )
                zoom_relative = (
                    f"<tt:DefaultRelativeZoomTranslationSpace>{ZOOM_TRANSLATION}"
                    "</tt:DefaultRelativeZoomTranslationSpace>"
                )
                zoom_continuous = (
                    f"<tt:DefaultContinuousZoomVelocitySpace>{ZOOM_VELOCITY}"
                    "</tt:DefaultContinuousZoomVelocitySpace>"
                )
            return (
                "<trt:GetProfilesResponse>"
                f'<trt:Profiles token="{PROFILE}" fixed="true">'
                "<tt:Name>mainStream</tt:Name>"
                "<tt:VideoSourceConfiguration token=\"VSC_000\">"
                "<tt:Name>VideoSource</tt:Name><tt:UseCount>1</tt:UseCount>"
                "<tt:SourceToken>V_SRC_000</tt:SourceToken>"
                '<tt:Bounds x="0" y="0" width="1920" height="1080"/>'
                "</tt:VideoSourceConfiguration>"
                "<tt:VideoEncoderConfiguration token=\"VEC_000\">"
                "<tt:Name>H264</tt:Name><tt:UseCount>1</tt:UseCount>"
                "<tt:Encoding>H264</tt:Encoding>"
                "<tt:Resolution><tt:Width>1920</tt:Width><tt:Height>1080</tt:Height></tt:Resolution>"
                "<tt:Quality>5</tt:Quality>"
                "</tt:VideoEncoderConfiguration>"
                f"<tt:PTZConfiguration token=\"{CONFIG}\">"
                "<tt:Name>PTZ</tt:Name><tt:UseCount>1</tt:UseCount>"
                f"<tt:NodeToken>{NODE}</tt:NodeToken>"
                f"{zoom_absolute}"
                f"<tt:DefaultRelativePanTiltTranslationSpace>{FOV}</tt:DefaultRelativePanTiltTranslationSpace>"
                f"{zoom_relative}"
                f"<tt:DefaultContinuousPanTiltVelocitySpace>{GENERIC_VELOCITY}</tt:DefaultContinuousPanTiltVelocitySpace>"
                f"{zoom_continuous}"
                "<tt:DefaultPTZSpeed><tt:PanTilt x=\"0.5\" y=\"0.5\" space=\""
                f"{GENERIC_SPEED}\"/><tt:Zoom x=\"0.5\" space=\"{ZOOM_SPEED}\"/>"
                "</tt:DefaultPTZSpeed>"
                "<tt:DefaultPTZTimeout>PT5S</tt:DefaultPTZTimeout>"
                "</tt:PTZConfiguration>"
                "</trt:Profiles></trt:GetProfilesResponse>"
            )
        if operation == "GetVideoSources":
            return (
                "<trt:GetVideoSourcesResponse>"
                '<trt:VideoSources token="V_SRC_000">'
                "<tt:Framerate>25</tt:Framerate>"
                "<tt:Resolution><tt:Width>1920</tt:Width><tt:Height>1080</tt:Height></tt:Resolution>"
                "</trt:VideoSources></trt:GetVideoSourcesResponse>"
            )
        if operation == "GetStreamUri":
            return (
                "<trt:GetStreamUriResponse><trt:MediaUri>"
                "<tt:Uri>rtsp://127.0.0.1/stream</tt:Uri>"
                "<tt:InvalidAfterConnect>false</tt:InvalidAfterConnect>"
                "<tt:InvalidAfterReboot>false</tt:InvalidAfterReboot>"
                "<tt:Timeout>PT0S</tt:Timeout>"
                "</trt:MediaUri></trt:GetStreamUriResponse>"
            )
        if operation == "GetServiceCapabilities":
            return (
                "<trt:GetServiceCapabilitiesResponse>"
                "<trt:Capabilities/>"
                "</trt:GetServiceCapabilitiesResponse>"
            )
        raise Unsupported(f"media operation {operation} is not supported")

    async def ptz(self, operation: str, element) -> str:
        logger.debug("PTZ %s", operation)
        if operation == "GetNodes":
            return _get_nodes(self.backend.capabilities.zoom)
        if operation == "GetConfigurations":
            return _get_configurations(self.backend.capabilities.zoom)
        if operation == "GetConfigurationOptions":
            return _get_configuration_options(self.backend.capabilities.zoom)
        if operation == "GetServiceCapabilities":
            return (
                "<tptz:GetServiceCapabilitiesResponse>"
                '<tptz:Capabilities MaxPresets="32" EFlip="false" Reverse="false" '
                'MoveStatus="true" StatusPosition="true"/>'
                "</tptz:GetServiceCapabilitiesResponse>"
            )
        if operation == "GetStatus":
            return await self._get_status()
        if operation == "ContinuousMove":
            velocity = soap.child(element, "Velocity")
            pan_tilt = _pan_tilt(velocity)
            zoom = _zoom(velocity)
            timeout = _duration(soap.child_text(element, "Timeout"))
            if pan_tilt is None and zoom is None:
                await self.mover.stop()
            else:
                if pan_tilt is not None:
                    logger.debug(
                        "continuous move pan=%.3f tilt=%.3f timeout=%s",
                        pan_tilt[0],
                        pan_tilt[1],
                        timeout,
                    )
                    await self.mover.continuous(pan_tilt[0], pan_tilt[1], timeout)
                if zoom is not None:
                    logger.debug("continuous zoom %.3f", zoom)
                    await self._continuous_zoom(zoom)
            return "<tptz:ContinuousMoveResponse/>"
        if operation == "RelativeMove":
            translation = soap.child(element, "Translation")
            pan_tilt = _pan_tilt(translation)
            zoom = _zoom(translation)
            if pan_tilt is not None:
                dx, dy, space = pan_tilt
                if (space or "").endswith("TranslationSpaceFov"):
                    await self.mover.move_fov(dx, dy)
                else:
                    await self.mover.move_generic(dx, dy)
            if zoom is not None:
                if not self.backend.capabilities.zoom:
                    raise Unsupported("relative zoom is not supported")
                await self.mover.relative_zoom(zoom)
            return "<tptz:RelativeMoveResponse/>"
        if operation == "AbsoluteMove":
            position = soap.child(element, "Position")
            pan_tilt = _pan_tilt(position)
            zoom = _zoom(position)
            if pan_tilt is not None:
                if not self.backend.capabilities.absolute:
                    raise Unsupported("absolute move is not supported")
                await self.backend.absolute_move(pan_tilt[0], pan_tilt[1])
            if zoom is not None:
                if not self.backend.capabilities.zoom:
                    raise Unsupported("absolute zoom is not supported")
                await self._absolute_zoom(zoom)
            if pan_tilt is None and zoom is None:
                raise BackendError("AbsoluteMove has no position")
            return "<tptz:AbsoluteMoveResponse/>"
        if operation == "Stop":
            await self.mover.stop()
            return "<tptz:StopResponse/>"
        if operation == "GetPresets":
            return await self._get_presets()
        if operation == "SetPreset":
            name = soap.child_text(element, "PresetName") or "preset"
            token = await self.presets.set_preset(name)
            return (
                "<tptz:SetPresetResponse>"
                f"<tptz:PresetToken>{escape(token)}</tptz:PresetToken>"
                "</tptz:SetPresetResponse>"
            )
        if operation == "GotoPreset":
            token = soap.child_text(element, "PresetToken")
            if not token:
                raise BackendError("GotoPreset has no PresetToken")
            await self.presets.goto_preset(token)
            return "<tptz:GotoPresetResponse/>"
        if operation == "RemovePreset":
            token = soap.child_text(element, "PresetToken")
            if not token:
                raise BackendError("RemovePreset has no PresetToken")
            await self.presets.remove_preset(token)
            return "<tptz:RemovePresetResponse/>"
        raise Unsupported(f"PTZ operation {operation} is not supported")

    async def _get_status(self) -> str:
        status = await self.backend.get_status()
        trace(
            logger,
            "status pan=%s tilt=%s zoom=%s moving=%s",
            status.pan,
            status.tilt,
            status.zoom,
            status.moving,
        )
        moving = "MOVING" if (
            self.mover.moving
            or (self.config.backend_move_status and status.moving)
        ) else "IDLE"
        pan = status.pan
        tilt = status.tilt
        if not self.backend.capabilities.position:
            # Clients such as Frigate seed relative moves from GetStatus.Position.
            # Cameras without a real readout still need a position element.
            pan = 0.0 if pan is None else pan
            tilt = 0.0 if tilt is None else tilt
        zoom = status.zoom
        if zoom is None and self.backend.capabilities.zoom:
            # Frigate reads Position.Zoom.x whenever zooming is enabled.
            zoom = self.mover.zoom_position
        parts = []
        if pan is not None or tilt is not None:
            parts.append(
                "<tt:PanTilt "
                f'x="{pan or 0.0}" y="{tilt or 0.0}" '
                f'space="{GENERIC_POSITION}"/>'
            )
        if zoom is not None:
            parts.append(f'<tt:Zoom x="{zoom}" space="{ZOOM_POSITION}"/>')
        position = f"<tt:Position>{''.join(parts)}</tt:Position>" if parts else ""
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return (
            "<tptz:GetStatusResponse><tptz:PTZStatus>"
            f"{position}"
            f"<tt:MoveStatus><tt:PanTilt>{moving}</tt:PanTilt><tt:Zoom>IDLE</tt:Zoom></tt:MoveStatus>"
            f"<tt:UtcTime>{now}</tt:UtcTime>"
            "</tptz:PTZStatus></tptz:GetStatusResponse>"
        )

    async def _get_presets(self) -> str:
        presets = await self.presets.get_presets()
        body = "".join(
            f'<tptz:Preset token="{escape(preset.token)}">'
            f"<tt:Name>{escape(preset.name)}</tt:Name></tptz:Preset>"
            for preset in presets
        )
        return f"<tptz:GetPresetsResponse>{body}</tptz:GetPresetsResponse>"

    async def _continuous_zoom(self, vz: float) -> None:
        if not self.backend.capabilities.zoom:
            raise Unsupported("zoom is not supported")
        method = getattr(self.backend, "continuous_zoom", None)
        if method is None:
            raise Unsupported("backend does not support continuous zoom")
        await method(vz)

    async def _absolute_zoom(self, z: float) -> None:
        if not self.backend.capabilities.zoom:
            raise Unsupported("zoom is not supported")
        method = getattr(self.backend, "absolute_zoom", None)
        if method is None:
            raise Unsupported("backend does not support absolute zoom")
        await method(z)


def make_app(runtime: CameraRuntime) -> web.Application:
    app = web.Application()

    @web.middleware
    async def no_auth(request, handler):
        return await handler(request)

    app.middlewares.append(no_auth)

    async def handle(request: web.Request) -> web.StreamResponse:
        try:
            operation, element = soap.parse(await request.read())
            logger.debug("SOAP %s %s", operation, request.path)
            base = f"{request.scheme}://{request.host}"
            if request.path.endswith("device_service"):
                inner = await runtime.device(operation, element, base)
            elif request.path.endswith("media_service"):
                inner = await runtime.media(operation, element, base)
            elif request.path.endswith("ptz_service"):
                inner = await runtime.ptz(operation, element)
            else:
                raise Unsupported(f"unknown path {request.path}")
            return web.Response(
                body=soap.envelope(inner),
                content_type="application/soap+xml",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("SOAP request failed: %s", exc)
            return web.Response(
                status=500,
                body=soap.fault(str(exc)),
                content_type="application/soap+xml",
            )

    for path in ("/onvif/device_service", "/onvif/media_service", "/onvif/ptz_service"):
        app.router.add_post(path, handle)
    return app


class Bridge:
    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self._runners: list[web.AppRunner] = []
        self._backends: list[Backend] = []

    async def start(self) -> None:
        from ..factory import build_backend

        for camera in self.config.cameras:
            backend = build_backend(camera)
            await backend.start()
            mover = Mover(backend, camera.calibration)
            homer = None
            if camera.homing is not None:
                if available():
                    try:
                        homer = Homer(camera.name, camera.homing, mover)
                        homer.load()
                    except HomingError as exc:
                        logger.warning(
                            "camera %s homing disabled: %s", camera.name, exc
                        )
                else:
                    logger.warning(
                        "camera %s homing configured but opencv is not installed",
                        camera.name,
                    )
            presets = PresetManager(
                backend,
                mover,
                presets=camera.presets,
                state_path=camera.state_path,
                homer=homer,
                home_preset=camera.home_preset,
                preset_url=camera.preset_url,
                preset_profile=camera.preset_profile,
            )
            runtime = CameraRuntime(camera, backend, mover, presets)
            runner = web.AppRunner(make_app(runtime))
            await runner.setup()
            site = web.TCPSite(runner, self.config.host, camera.port)
            await site.start()
            self._runners.append(runner)
            self._backends.append(backend)
            logger.info(
                "camera %s listening on %s:%d driver=%s",
                camera.name,
                self.config.host,
                camera.port,
                camera.driver,
            )

    async def close(self) -> None:
        logger.info("stopping ptz-bridge")
        for runner in self._runners:
            await runner.cleanup()
        for backend in self._backends:
            await backend.close()

    async def run_forever(self) -> None:
        await self.start()
        try:
            await asyncio.Event().wait()
        finally:
            await self.close()


def _service(namespace: str, address: str) -> str:
    return (
        "<tds:Service>"
        f"<tds:Namespace>{namespace}</tds:Namespace>"
        f"<tds:XAddr>{address}</tds:XAddr>"
        "<tds:Version><tt:Major>2</tt:Major><tt:Minor>0</tt:Minor></tds:Version>"
        "</tds:Service>"
    )


def _pan_tilt(element) -> tuple[float, float, str | None] | None:
    if element is None:
        return None
    for item in element.iter():
        if soap.local(item.tag) == "PanTilt":
            return (
                _number(soap.attr(item, "x")),
                _number(soap.attr(item, "y")),
                soap.attr(item, "space"),
            )
    return None


def _number(value: str | None) -> float:
    try:
        return float(value or 0)
    except ValueError:
        return 0.0


def _duration(value: str | None) -> float | None:
    if not value:
        return None
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?", value)
    if not match:
        return None
    hours, minutes, seconds = (float(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def _zoom(element) -> float | None:
    if element is None:
        return None
    for item in element.iter():
        if soap.local(item.tag) == "Zoom":
            return _number(soap.attr(item, "x"))
    return None


def _get_nodes(zoom: bool) -> str:
    spaces = (
        "<tt:AbsolutePanTiltPositionSpace>"
        f"<tt:URI>{GENERIC_POSITION}</tt:URI>"
        "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
        "<tt:YRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:YRange>"
        "</tt:AbsolutePanTiltPositionSpace>"
    )
    if zoom:
        spaces += (
            "<tt:AbsoluteZoomPositionSpace>"
            f"<tt:URI>{ZOOM_POSITION}</tt:URI>"
            "<tt:XRange><tt:Min>0.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "</tt:AbsoluteZoomPositionSpace>"
        )
    spaces += (
        "<tt:RelativePanTiltTranslationSpace>"
        f"<tt:URI>{FOV}</tt:URI>"
        "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
        "<tt:YRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:YRange>"
        "</tt:RelativePanTiltTranslationSpace>"
    )
    if zoom:
        spaces += (
            "<tt:RelativeZoomTranslationSpace>"
            f"<tt:URI>{ZOOM_TRANSLATION}</tt:URI>"
            "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "</tt:RelativeZoomTranslationSpace>"
        )
    spaces += (
        "<tt:ContinuousPanTiltVelocitySpace>"
        f"<tt:URI>{GENERIC_VELOCITY}</tt:URI>"
        "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
        "<tt:YRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:YRange>"
        "</tt:ContinuousPanTiltVelocitySpace>"
    )
    if zoom:
        spaces += (
            "<tt:ContinuousZoomVelocitySpace>"
            f"<tt:URI>{ZOOM_VELOCITY}</tt:URI>"
            "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "</tt:ContinuousZoomVelocitySpace>"
        )
    spaces += (
        f"<tt:PanTiltSpeedSpace><tt:URI>{GENERIC_SPEED}</tt:URI>"
        "<tt:XRange><tt:Min>0.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
        "</tt:PanTiltSpeedSpace>"
    )
    if zoom:
        spaces += (
            f"<tt:ZoomSpeedSpace><tt:URI>{ZOOM_SPEED}</tt:URI>"
            "<tt:XRange><tt:Min>0.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "</tt:ZoomSpeedSpace>"
        )
    return (
        "<tptz:GetNodesResponse>"
        f'<tptz:PTZNode token="{NODE}" FixedHomePosition="false">'
        "<tt:Name>PTZNode</tt:Name><tt:SupportedPTZSpaces>"
        f"{spaces}"
        "</tt:SupportedPTZSpaces>"
        "<tt:MaximumNumberOfPresets>32</tt:MaximumNumberOfPresets>"
        "<tt:HomeSupported>true</tt:HomeSupported>"
        "</tptz:PTZNode></tptz:GetNodesResponse>"
    )


def _get_configurations(zoom: bool) -> str:
    zoom_absolute = ""
    zoom_relative = ""
    zoom_continuous = ""
    zoom_limits = ""
    if zoom:
        zoom_absolute = (
            f"<tt:DefaultAbsoluteZoomPositionSpace>{ZOOM_POSITION}"
            "</tt:DefaultAbsoluteZoomPositionSpace>"
        )
        zoom_relative = (
            f"<tt:DefaultRelativeZoomTranslationSpace>{ZOOM_TRANSLATION}"
            "</tt:DefaultRelativeZoomTranslationSpace>"
        )
        zoom_continuous = (
            f"<tt:DefaultContinuousZoomVelocitySpace>{ZOOM_VELOCITY}"
            "</tt:DefaultContinuousZoomVelocitySpace>"
        )
        zoom_limits = (
            "<tt:ZoomLimits><tt:Range>"
            f"<tt:URI>{ZOOM_POSITION}</tt:URI>"
            "<tt:XRange><tt:Min>0.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "</tt:Range></tt:ZoomLimits>"
        )
    return (
        "<tptz:GetConfigurationsResponse>"
        f'<tptz:PTZConfiguration token="{CONFIG}">'
        "<tt:Name>PTZ</tt:Name><tt:UseCount>1</tt:UseCount>"
        f"<tt:NodeToken>{NODE}</tt:NodeToken>"
        f"<tt:DefaultAbsolutePantTiltPositionSpace>{GENERIC_POSITION}</tt:DefaultAbsolutePantTiltPositionSpace>"
        f"{zoom_absolute}"
        f"<tt:DefaultRelativePanTiltTranslationSpace>{FOV}</tt:DefaultRelativePanTiltTranslationSpace>"
        f"{zoom_relative}"
        f"<tt:DefaultContinuousPanTiltVelocitySpace>{GENERIC_VELOCITY}</tt:DefaultContinuousPanTiltVelocitySpace>"
        f"{zoom_continuous}"
        "<tt:DefaultPTZSpeed><tt:PanTilt x=\"0.5\" y=\"0.5\" space=\""
        f"{GENERIC_SPEED}\"/><tt:Zoom x=\"0.5\" space=\"{ZOOM_SPEED}\"/></tt:DefaultPTZSpeed>"
        "<tt:DefaultPTZTimeout>PT5S</tt:DefaultPTZTimeout>"
        "<tt:PanTiltLimits><tt:Range>"
        f"<tt:URI>{GENERIC_POSITION}</tt:URI>"
        "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
        "<tt:YRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:YRange>"
        "</tt:Range></tt:PanTiltLimits>"
        f"{zoom_limits}"
        "</tptz:PTZConfiguration></tptz:GetConfigurationsResponse>"
    )


def _get_configuration_options(zoom: bool) -> str:
    zoom_absolute = ""
    zoom_relative = ""
    zoom_continuous = ""
    if zoom:
        zoom_absolute = (
            "<tt:AbsoluteZoomPositionSpace>"
            f"<tt:URI>{ZOOM_POSITION}</tt:URI>"
            "<tt:XRange><tt:Min>0.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "</tt:AbsoluteZoomPositionSpace>"
        )
        zoom_relative = (
            "<tt:RelativeZoomTranslationSpace>"
            f"<tt:URI>{ZOOM_TRANSLATION}</tt:URI>"
            "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "</tt:RelativeZoomTranslationSpace>"
        )
        zoom_continuous = (
            "<tt:ContinuousZoomVelocitySpace>"
            f"<tt:URI>{ZOOM_VELOCITY}</tt:URI>"
            "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "</tt:ContinuousZoomVelocitySpace>"
        )
    return (
        "<tptz:GetConfigurationOptionsResponse><tptz:PTZConfigurationOptions>"
        "<tt:Spaces>"
        f"{zoom_absolute}"
        f"<tt:RelativePanTiltTranslationSpace><tt:URI>{FOV}</tt:URI>"
        "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
        "<tt:YRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:YRange>"
        "</tt:RelativePanTiltTranslationSpace>"
        f"{zoom_relative}"
        f"{zoom_continuous}"
        "</tt:Spaces>"
        "<tt:PTZTimeout><tt:Min>PT1S</tt:Min><tt:Max>PT60S</tt:Max></tt:PTZTimeout>"
        "</tptz:PTZConfigurationOptions></tptz:GetConfigurationOptionsResponse>"
    )
