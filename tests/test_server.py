from __future__ import annotations

import pytest
from aiohttp.test_utils import TestClient, TestServer

from ptz_bridge.backend.fake import FakeBackend
from ptz_bridge.config import CalibrationConfig, CameraConfig
from ptz_bridge.models import Capabilities, PtzStatus
from ptz_bridge.motion import Mover
from ptz_bridge.onvif.server import CameraRuntime, make_app
from ptz_bridge.presets import PresetManager

NODES = """<?xml version="1.0"?><s:Envelope
 xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>
 <GetNodes xmlns="http://www.onvif.org/ver20/ptz/wsdl"/></s:Body></s:Envelope>"""

STATUS = """<?xml version="1.0"?><s:Envelope
 xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>
 <GetStatus xmlns="http://www.onvif.org/ver20/ptz/wsdl">
 <ProfileToken>PROFILE_000</ProfileToken></GetStatus></s:Body></s:Envelope>"""

CAPABILITIES = """<?xml version="1.0"?><s:Envelope
 xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>
 <GetServiceCapabilities
 xmlns="http://www.onvif.org/ver20/ptz/wsdl"/></s:Body></s:Envelope>"""

ZOOM = """<?xml version="1.0"?><s:Envelope
 xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>
 <ContinuousMove xmlns="http://www.onvif.org/ver20/ptz/wsdl">
 <ProfileToken>PROFILE_000</ProfileToken><Velocity>
 <Zoom xmlns="http://www.onvif.org/ver10/schema" x="0.5"
 space="http://www.onvif.org/ver10/tptz/ZoomSpaces/ZoomGenericSpeedSpace"/>
 </Velocity></ContinuousMove></s:Body></s:Envelope>"""

ABSOLUTE_ZOOM = """<?xml version="1.0"?><s:Envelope
 xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>
 <AbsoluteMove xmlns="http://www.onvif.org/ver20/ptz/wsdl">
 <ProfileToken>PROFILE_000</ProfileToken><Position>
 <Zoom xmlns="http://www.onvif.org/ver10/schema" x="0.4"
 space="http://www.onvif.org/ver10/tptz/ZoomSpaces/PositionGenericSpace"/>
 </Position></AbsoluteMove></s:Body></s:Envelope>"""

RELATIVE = """<?xml version="1.0"?><s:Envelope
 xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>
 <RelativeMove xmlns="http://www.onvif.org/ver20/ptz/wsdl"
 xmlns:tt="http://www.onvif.org/ver10/schema">
 <ProfileToken>PROFILE_000</ProfileToken><Translation>
 <tt:PanTilt x="0.5" y="0"
 space="http://www.onvif.org/ver10/tptz/PanTiltSpaces/TranslationSpaceFov"/>
 </Translation></RelativeMove></s:Body></s:Envelope>"""


def make_runtime() -> tuple[CameraRuntime, FakeBackend]:
    backend = FakeBackend()
    mover = Mover(
        backend,
        CalibrationConfig(
            pan_seconds_per_fov=0.1,
            tilt_seconds_per_fov=0.1,
            latency=0.0,
        ),
    )
    presets = PresetManager(backend, mover)
    runtime = CameraRuntime(
        CameraConfig(name="test", port=0),
        backend,
        mover,
        presets,
    )
    return runtime, backend


@pytest.mark.asyncio
async def test_get_nodes_advertises_fov() -> None:
    runtime, _ = make_runtime()
    async with TestClient(TestServer(make_app(runtime))) as client:
        response = await client.post(
            "/onvif/ptz_service",
            data=NODES,
            headers={"Content-Type": "application/soap+xml"},
        )
        text = await response.text()
    assert response.status == 200
    assert "TranslationSpaceFov" in text
    assert "MaximumNumberOfPresets" in text


@pytest.mark.asyncio
async def test_relative_move_reaches_backend() -> None:
    runtime, backend = make_runtime()
    async with TestClient(TestServer(make_app(runtime))) as client:
        response = await client.post(
            "/onvif/ptz_service",
            data=RELATIVE,
            headers={"Content-Type": "application/soap+xml"},
        )
    assert response.status == 200
    assert ("continuous", 1.0, 0.0) in backend.calls


@pytest.mark.asyncio
async def test_service_capabilities_advertise_move_status() -> None:
    runtime, _ = make_runtime()
    async with TestClient(TestServer(make_app(runtime))) as client:
        response = await client.post(
            "/onvif/ptz_service",
            data=CAPABILITIES,
            headers={"Content-Type": "application/soap+xml"},
        )
        text = await response.text()
    assert response.status == 200
    assert 'MoveStatus="true"' in text
    assert 'StatusPosition="true"' in text


@pytest.mark.asyncio
async def test_zoom_advertised_only_when_enabled() -> None:
    runtime, backend = make_runtime()
    async with TestClient(TestServer(make_app(runtime))) as client:
        response = await client.post(
            "/onvif/ptz_service",
            data=NODES,
            headers={"Content-Type": "application/soap+xml"},
        )
        text = await response.text()
        assert "ContinuousZoomVelocitySpace" not in text

        backend.capabilities = Capabilities(zoom=True)
        response = await client.post(
            "/onvif/ptz_service",
            data=NODES,
            headers={"Content-Type": "application/soap+xml"},
        )
        text = await response.text()
    assert "ContinuousZoomVelocitySpace" in text


@pytest.mark.asyncio
async def test_continuous_zoom_reaches_backend() -> None:
    runtime, backend = make_runtime()
    backend.capabilities = Capabilities(zoom=True)
    async with TestClient(TestServer(make_app(runtime))) as client:
        response = await client.post(
            "/onvif/ptz_service",
            data=ZOOM,
            headers={"Content-Type": "application/soap+xml"},
        )
    assert response.status == 200
    assert ("zoom", 0.5) in backend.calls


@pytest.mark.asyncio
async def test_absolute_zoom_reaches_backend() -> None:
    runtime, backend = make_runtime()
    backend.capabilities = Capabilities(zoom=True)
    async with TestClient(TestServer(make_app(runtime))) as client:
        response = await client.post(
            "/onvif/ptz_service",
            data=ABSOLUTE_ZOOM,
            headers={"Content-Type": "application/soap+xml"},
        )
    assert response.status == 200
    assert ("absolute_zoom", 0.4) in backend.calls


@pytest.mark.asyncio
async def test_status_emits_zero_position_without_readout() -> None:
    class NoPositionBackend(FakeBackend):
        capabilities = Capabilities(position=False)

        async def get_status(self) -> PtzStatus:
            return PtzStatus()

    backend = NoPositionBackend()
    mover = Mover(backend, CalibrationConfig(latency=0.0))
    runtime = CameraRuntime(
        CameraConfig(name="test", port=0),
        backend,
        mover,
        PresetManager(backend, mover),
    )
    async with TestClient(TestServer(make_app(runtime))) as client:
        response = await client.post(
            "/onvif/ptz_service",
            data=STATUS,
            headers={"Content-Type": "application/soap+xml"},
        )
        text = await response.text()
    assert response.status == 200
    assert "<tt:Position>" in text
    assert 'x="0.0" y="0.0"' in text


@pytest.mark.asyncio
async def test_status_reports_idle_and_position() -> None:
    runtime, _ = make_runtime()
    async with TestClient(TestServer(make_app(runtime))) as client:
        response = await client.post(
            "/onvif/ptz_service",
            data=STATUS,
            headers={"Content-Type": "application/soap+xml"},
        )
        text = await response.text()
    assert response.status == 200
    assert "IDLE" in text
    assert "<tt:PanTilt" in text
