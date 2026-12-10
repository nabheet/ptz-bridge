from __future__ import annotations

import asyncio

import pytest

from ptz_bridge.backend.fake import FakeBackend
from ptz_bridge.config import CalibrationConfig
from ptz_bridge.models import Preset, PtzStatus
from ptz_bridge.motion import Mover


@pytest.mark.asyncio
async def test_move_fov_pulses_and_stops() -> None:
    backend = FakeBackend()
    mover = Mover(
        backend,
        CalibrationConfig(
            pan_seconds_per_fov=0.1,
            tilt_seconds_per_fov=0.1,
            latency=0.0,
        ),
    )

    await mover.move_fov(0.5, 0.0)

    assert ("continuous", 1.0, 0.0) in backend.calls
    assert ("stop",) in backend.calls
    assert mover.moving is False


@pytest.mark.asyncio
async def test_move_home_reverses_tracked_offsets() -> None:
    backend = FakeBackend()
    backend.capabilities.position = False
    mover = Mover(
        backend,
        CalibrationConfig(
            pan_seconds_per_fov=0.1,
            tilt_seconds_per_fov=0.1,
            pan_units_per_second=0.25,
            latency=0.0,
        ),
    )

    await mover.move_fov(0.5, 0.0)
    backend.calls.clear()
    await mover.move_home()

    assert ("continuous", -1.0, 0.0) in backend.calls
    assert ("stop",) in backend.calls


@pytest.mark.asyncio
async def test_virtual_preset_recalls_position() -> None:
    backend = FakeBackend()
    backend.pan = 0.5
    backend.tilt = -0.5
    backend.capabilities.presets = False
    mover = Mover(backend, CalibrationConfig(pan_seconds_per_fov=0.01, latency=0.0))
    from ptz_bridge.presets import PresetManager

    presets = PresetManager(
        backend,
        mover,
        presets={"home": {"pan": 0.5, "tilt": -0.5}},
    )

    assert [preset.name for preset in await presets.get_presets()] == ["home"]
    await presets.goto_preset("1")
    await presets.goto_preset("home")
    assert backend.calls == []


@pytest.mark.asyncio
async def test_short_move_is_skipped_without_min_pulse() -> None:
    backend = FakeBackend()
    mover = Mover(
        backend,
        CalibrationConfig(
            pan_seconds_per_fov=1.0,
            latency=0.1,
        ),
    )

    await mover.move_fov(0.05, 0.0)

    assert backend.calls == []


@pytest.mark.asyncio
async def test_min_pulse_keeps_short_move() -> None:
    backend = FakeBackend()
    mover = Mover(
        backend,
        CalibrationConfig(
            pan_seconds_per_fov=1.0,
            latency=0.1,
            min_pulse=0.06,
        ),
    )

    await mover.move_fov(0.05, 0.0)

    assert ("continuous", 1.0, 0.0) in backend.calls
    assert ("stop",) in backend.calls


@pytest.mark.asyncio
async def test_invert_pan_flips_direction_and_keeps_home() -> None:
    backend = FakeBackend()
    backend.capabilities.position = False
    mover = Mover(
        backend,
        CalibrationConfig(
            pan_seconds_per_fov=0.1,
            pan_units_per_second=0.25,
            latency=0.0,
            invert_pan=True,
        ),
    )

    await mover.move_fov(0.5, 0.0)
    assert ("continuous", -1.0, 0.0) in backend.calls

    backend.calls.clear()
    await mover.move_home()
    assert ("continuous", 1.0, 0.0) in backend.calls


@pytest.mark.asyncio
async def test_invert_tilt_flips_direction() -> None:
    backend = FakeBackend()
    mover = Mover(
        backend,
        CalibrationConfig(
            tilt_seconds_per_fov=0.1,
            latency=0.0,
            invert_tilt=True,
        ),
    )

    await mover.move_fov(0.0, 0.5)

    assert ("continuous", 0.0, -1.0) in backend.calls


@pytest.mark.asyncio
async def test_invert_pan_applies_to_continuous_move() -> None:
    backend = FakeBackend()
    mover = Mover(backend, CalibrationConfig(invert_pan=True, invert_tilt=True))

    await mover.continuous(1.0, 0.5)

    assert ("continuous", -1.0, -0.5) in backend.calls


@pytest.mark.asyncio
async def test_continuous_move_is_scaled() -> None:
    backend = FakeBackend()
    mover = Mover(backend, CalibrationConfig(continuous_scale=0.4))

    await mover.continuous(1.0, -0.5)

    assert ("continuous", 0.4, -0.2) in backend.calls


@pytest.mark.asyncio
async def test_manual_seconds_caps_continuous_move() -> None:
    backend = FakeBackend()
    mover = Mover(backend, CalibrationConfig(manual_seconds=0.15))

    await mover.continuous(1.0, 0.0)

    assert mover._task is not None
    mover._task.cancel()
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_relative_zoom_tracks_position_and_stops() -> None:
    backend = FakeBackend()
    mover = Mover(backend, CalibrationConfig(zoom_seconds_per_range=0.01))

    await mover.relative_zoom(0.5)

    assert ("zoom", 1.0) in backend.calls
    assert ("stop",) in backend.calls
    assert mover.zoom_position == pytest.approx(0.5)

    await mover.relative_zoom(-0.2)

    assert ("zoom", -1.0) in backend.calls
    assert mover.zoom_position == pytest.approx(0.3)


@pytest.mark.asyncio
async def test_reset_zoom_returns_to_widest() -> None:
    backend = FakeBackend()
    mover = Mover(backend, CalibrationConfig(zoom_seconds_per_range=0.01))
    mover.zoom_position = 0.6

    await mover.reset_zoom()

    assert ("zoom", -1.0) in backend.calls
    assert ("stop",) in backend.calls
    assert mover.zoom_position == 0.0


@pytest.mark.asyncio
async def test_real_preset_resolves_name_to_token() -> None:
    backend = FakeBackend()
    backend.capabilities.presets = True
    backend._presets["5"] = Preset(token="5", name="home")
    mover = Mover(backend, CalibrationConfig())
    from ptz_bridge.presets import PresetManager

    presets = PresetManager(backend, mover)

    await presets.goto_preset("home")

    assert ("goto", "5") in backend.calls


@pytest.mark.asyncio
async def test_failed_homing_leaves_camera_in_place() -> None:
    class FailingHomer:
        async def home(self) -> bool:
            return False

    backend = FakeBackend()
    backend.capabilities.position = False
    backend.capabilities.presets = False
    mover = Mover(backend, CalibrationConfig(pan_seconds_per_fov=0.01))
    from ptz_bridge.presets import PresetManager

    presets = PresetManager(
        backend,
        mover,
        presets={"home": {"pan": 0.0, "tilt": 0.0}},
        homer=FailingHomer(),
    )

    await presets.goto_preset("home")

    assert backend.calls == []


@pytest.mark.asyncio
async def test_home_preset_bypasses_homing(monkeypatch) -> None:
    backend = FakeBackend()
    mover = Mover(backend, CalibrationConfig())
    from ptz_bridge.presets import PresetManager

    calls = []

    async def fake_goto(self) -> None:
        calls.append("preset")

    monkeypatch.setattr(PresetManager, "_goto_home_preset", fake_goto)
    presets = PresetManager(
        backend,
        mover,
        home_preset=3,
        preset_url="http://example.invalid",
        homer=object(),
    )

    await presets.goto_preset("home")

    assert calls == ["preset"]
    assert backend.calls == []


@pytest.mark.asyncio
async def test_move_to_uses_absolute_when_supported() -> None:
    backend = FakeBackend()
    backend.capabilities.absolute = True
    backend.capabilities.position = True
    mover = Mover(backend, CalibrationConfig())

    await mover.move_to(PtzStatus(pan=0.3, tilt=-1.1))

    assert ("absolute", 0.3, -1.1) in backend.calls
