from __future__ import annotations

import pytest

from ptz_bridge.backend.dvrip import DvripBackend, _address, _direction, sofia_hash


def test_sofia_hash_is_stable() -> None:
    assert sofia_hash("123456") == "nTBCS19C"


def test_directions() -> None:
    assert _direction(0.5, 0) == "DirectionRight"
    assert _direction(-0.5, 0) == "DirectionLeft"
    assert _direction(0, 0.5) == "DirectionUp"
    assert _direction(0, -0.5) == "DirectionDown"
    assert _direction(0.5, 0.5) == "DirectionRightUp"
    assert _direction(-0.5, 0.5) == "DirectionLeftUp"
    assert _direction(0.5, -0.5) == "DirectionRightDown"
    assert _direction(-0.5, -0.5) == "DirectionLeftDown"
    assert _direction(0, 0) is None


def test_address_with_and_without_scheme() -> None:
    assert _address("192.0.2.10") == ("192.0.2.10", 34567)
    assert _address("dvrip://camera:1234") == ("camera", 1234)


def test_no_zoom_or_position() -> None:
    assert DvripBackend.capabilities.zoom is False
    assert DvripBackend.capabilities.position is False


@pytest.mark.asyncio
async def test_stop_sends_stop_pattern() -> None:
    class FakeClient:
        session = 1

        def __init__(self) -> None:
            self.calls: list[tuple[str, int, int, str]] = []

        async def ptz(
            self, command: str, preset: int, step: int = 3, pattern: str = "Start"
        ) -> None:
            self.calls.append((command, preset, step, pattern))

        async def close(self) -> None:
            return None

    client = FakeClient()
    backend = DvripBackend(client)

    await backend.continuous_move(0.5, 0.0)
    await backend.stop()

    assert client.calls == [
        ("DirectionRight", 65535, 3, "Start"),
        ("DirectionRight", 65535, 3, "Stop"),
    ]
