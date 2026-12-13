from __future__ import annotations

import httpx
import pytest

from ptz_bridge.backend.fake import FakeBackend
from ptz_bridge.models import Capabilities, PtzStatus
from ptz_bridge.presets import PresetManager

PRESET_URL = "http://camera.invalid/onvif/ptz_service"


class FakeResponse:
    status_code = 200
    text = "<tptz:GotoPresetResponse/>"


class FakeClient:
    calls: list[tuple[str, str]] = []

    def __init__(self, *args, **kwargs) -> None:
        return None

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args) -> bool:
        return False

    async def post(self, url: str, content: str = "", headers: dict | None = None):
        FakeClient.calls.append((url, content))
        return FakeResponse()


class FakeMover:
    def __init__(self) -> None:
        self.moves: list[PtzStatus] = []
        self.homed = 0
        self.zoom_resets = 0

    async def move_to(self, target: PtzStatus) -> None:
        self.moves.append(target)

    async def move_home(self) -> None:
        self.homed += 1

    async def reset_zoom(self) -> None:
        self.zoom_resets += 1


class FakeHomer:
    def __init__(self, result: bool) -> None:
        self.result = result
        self.calls = 0

    async def home(self) -> bool:
        self.calls += 1
        return self.result


@pytest.fixture(autouse=True)
def fake_http(monkeypatch):
    FakeClient.calls = []
    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)


def make_manager(homer=None, home_preset=None, preset_url=None) -> PresetManager:
    backend = FakeBackend()
    backend.capabilities = Capabilities(
        relative=False, absolute=False, presets=False, position=False
    )
    return PresetManager(
        backend,
        FakeMover(),
        presets={"home": {"pan": 0.0, "tilt": 0.0}},
        homer=homer,
        home_preset=home_preset,
        preset_url=preset_url,
    )


async def test_home_by_virtual_name_uses_camera_preset() -> None:
    homer = FakeHomer(result=True)
    manager = make_manager(homer=homer, home_preset=3, preset_url=PRESET_URL)

    await manager.goto_preset("1")

    assert homer.calls == 0
    assert len(FakeClient.calls) == 1
    assert "<tptz:PresetToken>3</tptz:PresetToken>" in FakeClient.calls[0][1]


async def test_home_by_token_string_uses_camera_preset() -> None:
    manager = make_manager(home_preset=3, preset_url=PRESET_URL)

    await manager.goto_preset("home")

    assert len(FakeClient.calls) == 1


async def test_homing_failure_falls_back_to_camera_preset() -> None:
    backend = FakeBackend()
    await backend.set_preset("home")
    backend.capabilities = Capabilities(
        relative=False, absolute=False, presets=True, position=False
    )
    homer = FakeHomer(result=False)
    manager = PresetManager(
        backend,
        FakeMover(),
        homer=homer,
        home_preset=3,
        preset_url=PRESET_URL,
    )

    await manager.goto_preset("1")

    assert homer.calls == 1
    assert len(FakeClient.calls) == 1
    assert "<tptz:PresetToken>3</tptz:PresetToken>" in FakeClient.calls[0][1]


async def test_homing_failure_without_preset_leaves_camera_alone() -> None:
    homer = FakeHomer(result=False)
    manager = make_manager(homer=homer)

    await manager.goto_preset("home")

    assert homer.calls == 1
    assert FakeClient.calls == []
    assert manager.mover.moves == []


async def test_real_preset_token_wins_over_virtual_name() -> None:
    backend = FakeBackend()
    await backend.set_preset("side")
    backend.capabilities = Capabilities(
        relative=False, absolute=False, presets=True, position=False
    )
    manager = PresetManager(
        backend,
        FakeMover(),
        presets={"home": {"pan": 0.0, "tilt": 0.0}},
        home_preset=3,
        preset_url=PRESET_URL,
    )

    await manager.goto_preset("1")

    assert FakeClient.calls == []
    assert ("goto", "1") in backend.calls


async def test_other_preset_still_moves() -> None:
    backend = FakeBackend()
    backend.capabilities = Capabilities(
        relative=False, absolute=False, presets=False, position=False
    )
    manager = PresetManager(
        backend,
        FakeMover(),
        presets={"lawn": {"pan": 0.4, "tilt": -0.2}},
    )

    await manager.goto_preset("lawn")

    assert len(manager.mover.moves) == 1
    assert manager.mover.moves[0].pan == 0.4
    assert manager.mover.moves[0].tilt == -0.2
    assert manager.mover.zoom_resets == 0


async def test_home_resets_zoom_without_homer() -> None:
    backend = FakeBackend()
    backend.capabilities = Capabilities(
        relative=False, absolute=True, presets=False, position=True, zoom=True
    )
    manager = PresetManager(
        backend,
        FakeMover(),
        presets={"home": {"pan": 0.5, "tilt": -0.9}},
    )

    await manager.goto_preset("home")

    assert manager.mover.zoom_resets == 1
    assert len(manager.mover.moves) == 1
    assert manager.mover.moves[0].pan == 0.5
    assert manager.mover.moves[0].tilt == -0.9


async def test_home_moves_when_zoom_reset_fails() -> None:
    class FailingZoomMover(FakeMover):
        async def reset_zoom(self) -> None:
            raise OSError("zoom offline")

    backend = FakeBackend()
    backend.capabilities = Capabilities(
        relative=False, absolute=True, presets=False, position=True, zoom=True
    )
    manager = PresetManager(
        backend,
        FailingZoomMover(),
        presets={"home": {"pan": 0.5, "tilt": -0.9}},
    )

    await manager.goto_preset("home")

    assert len(manager.mover.moves) == 1
    assert manager.mover.moves[0].pan == 0.5
