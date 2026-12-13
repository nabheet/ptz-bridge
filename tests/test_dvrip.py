from __future__ import annotations

import asyncio

import pytest

from ptz_bridge.backend import dvrip
from ptz_bridge.backend.base import BackendError
from ptz_bridge.backend.dvrip import (
    HEADER,
    KEEPALIVE,
    MAX_REPLY,
    DvripBackend,
    DvripClient,
    DvripConnectionLost,
    _address,
    _alive_seconds,
    _code,
    _direction,
    _parse_reply,
    _reply_length,
    _session_id,
    sofia_hash,
)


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
            self, command: str, preset: int, step: int = 3, pattern: str = "SetBegin"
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
        ("DirectionRight", -1, 3, "SetBegin"),
    ]


@pytest.mark.asyncio
async def test_lost_connection_redials_once() -> None:
    class FakeClient:
        session = 1

        def __init__(self) -> None:
            self.calls: list[str] = []
            self.connects = 0

        async def connect(self) -> None:
            self.connects += 1
            self.session = 2

        async def ptz(
            self, command: str, preset: int, step: int = 3, pattern: str = "SetBegin"
        ) -> None:
            self.calls.append(command)
            if len(self.calls) == 1:
                raise DvripConnectionLost("socket died")

        async def close(self) -> None:
            return None

    client = FakeClient()
    backend = DvripBackend(client)

    await backend.continuous_move(0.5, 0.0)

    assert client.calls == ["DirectionRight", "DirectionRight"]
    assert client.connects == 1


@pytest.mark.asyncio
async def test_protocol_error_is_not_retried() -> None:
    class FakeClient:
        session = 1

        def __init__(self) -> None:
            self.calls = 0
            self.connects = 0

        async def connect(self) -> None:
            self.connects += 1

        async def ptz(
            self, command: str, preset: int, step: int = 3, pattern: str = "SetBegin"
        ) -> None:
            self.calls += 1
            raise BackendError("DVRIP PTZ failed: 606")

        async def close(self) -> None:
            return None

    client = FakeClient()
    backend = DvripBackend(client)

    with pytest.raises(BackendError):
        await backend.continuous_move(0.5, 0.0)

    assert client.calls == 1
    assert client.connects == 0


@pytest.mark.asyncio
async def test_write_error_drops_the_socket() -> None:
    class FakeWriter:
        def write(self, data: bytes) -> None:
            raise OSError(104, "Connection reset by peer")

        def close(self) -> None:
            return None

        async def wait_closed(self) -> None:
            return None

    client = DvripClient("192.0.2.10", 34567, "admin", "secret")
    client._writer = FakeWriter()  # type: ignore[assignment]
    client._reader = object()  # type: ignore[assignment]
    client.session = 7

    with pytest.raises(DvripConnectionLost):
        await client._request(1400, {"Name": "OPPTZControl"})

    assert client.session == 0
    assert client._writer is None
    assert client._reader is None


def test_code_keeps_device_text_on_one_line() -> None:
    assert _code(606) == "606"
    assert "\n" not in _code("bad\ncode")
    assert len(_code("x" * 200)) <= 24


@pytest.mark.asyncio
async def test_keepalive_reconnects_after_unusable_reply(monkeypatch) -> None:
    client = DvripClient("192.0.2.10", 34567, "admin", "secret")
    client.session = 5
    reconnected = False

    async def bad_request(message: int, payload: dict) -> dict:
        raise BackendError("DVRIP returned invalid JSON: boom")

    async def fake_reconnect() -> None:
        nonlocal reconnected
        reconnected = True

    monkeypatch.setattr(client, "_request", bad_request)
    monkeypatch.setattr(client, "_reconnect", fake_reconnect)

    await client._keepalive_once()

    assert reconnected is True
    assert client.session == 0


def test_session_id_rejects_bad_login_replies() -> None:
    assert _session_id({"SessionID": "0x1f"}) == 0x1F
    with pytest.raises(BackendError):
        _session_id({})
    with pytest.raises(BackendError):
        _session_id({"SessionID": "not-hex"})
    with pytest.raises(BackendError):
        _session_id({"SessionID": 31})


def test_alive_seconds_handles_bad_interval() -> None:
    assert _alive_seconds({"AliveInterval": 45}) == 45.0
    assert _alive_seconds({"AliveInterval": "nonsense"}) == 30.0
    assert _alive_seconds({"AliveInterval": 1}) == 5.0


@pytest.mark.asyncio
async def test_keepalive_failed_reply_reconnects(monkeypatch) -> None:
    client = DvripClient("192.0.2.10", 34567, "admin", "secret")
    client.session = 5
    reconnected = False

    async def refused_request(message: int, payload: dict) -> dict:
        return {"Ret": 606}

    async def fake_reconnect() -> None:
        nonlocal reconnected
        reconnected = True

    monkeypatch.setattr(client, "_request", refused_request)
    monkeypatch.setattr(client, "_reconnect", fake_reconnect)

    await client._keepalive_once()

    assert reconnected is True
    assert client.session == 0


@pytest.mark.asyncio
async def test_close_releases_an_active_move() -> None:
    class FakeClient:
        session = 1

        def __init__(self) -> None:
            self.calls: list[tuple[str, int, int, str]] = []
            self.closed = False

        async def ptz(
            self, command: str, preset: int, step: int = 3, pattern: str = "SetBegin"
        ) -> None:
            self.calls.append((command, preset, step, pattern))

        async def close(self) -> None:
            self.closed = True

    client = FakeClient()
    backend = DvripBackend(client)
    backend._direction = "DirectionLeft"

    await backend.close()

    assert client.calls == [("DirectionLeft", -1, 3, "SetBegin")]
    assert client.closed is True


def test_parse_reply_requires_an_object() -> None:
    assert _parse_reply(b'{"Ret": 100}') == {"Ret": 100}
    with pytest.raises(BackendError):
        _parse_reply(b"[]")
    with pytest.raises(BackendError):
        _parse_reply(b"not json")


def test_session_id_rejects_values_the_header_cannot_carry() -> None:
    assert _session_id({"SessionID": "0x1f"}) == 0x1F
    with pytest.raises(BackendError):
        _session_id({"SessionID": "0x0"})
    with pytest.raises(BackendError):
        _session_id({"SessionID": "100000000"})
    with pytest.raises(BackendError):
        _session_id({"SessionID": "-1"})


@pytest.mark.asyncio
async def test_keepalive_treats_explicit_null_ret_as_failure(monkeypatch) -> None:
    client = DvripClient("192.0.2.10", 34567, "admin", "secret")
    client.session = 5
    reconnected = False

    async def null_request(message: int, payload: dict) -> dict:
        return {"Ret": None}

    async def fake_reconnect() -> None:
        nonlocal reconnected
        reconnected = True

    monkeypatch.setattr(client, "_request", null_request)
    monkeypatch.setattr(client, "_reconnect", fake_reconnect)

    await client._keepalive_once()

    assert reconnected is True


@pytest.mark.asyncio
async def test_close_always_closes_the_client() -> None:
    class FakeClient:
        session = 0

        def __init__(self) -> None:
            self.closed = False

        async def connect(self) -> None:
            raise OSError("network down")

        async def close(self) -> None:
            self.closed = True

    client = FakeClient()
    backend = DvripBackend(client)
    backend._direction = "DirectionUp"

    await backend.close()

    assert client.closed is True


def test_oversized_reply_length_is_refused() -> None:
    header = HEADER.pack(255, 0, 1, 1, KEEPALIVE, MAX_REPLY + 1)
    with pytest.raises(BackendError):
        _reply_length(header)


def test_parse_reply_rejects_invalid_utf8() -> None:
    with pytest.raises(BackendError):
        _parse_reply(b"\xff\xfe")


def test_alive_seconds_rejects_infinite_intervals() -> None:
    assert _alive_seconds({"AliveInterval": float("inf")}) == 30.0
    assert _alive_seconds({"AliveInterval": float("nan")}) == 30.0
    assert _alive_seconds({"AliveInterval": 99_999}) == 300.0


@pytest.mark.asyncio
async def test_a_silent_peer_times_out_and_drops_the_socket(monkeypatch) -> None:
    class SilentReader:
        async def readexactly(self, size: int) -> bytes:
            await asyncio.sleep(10)
            return b""

    class FakeWriter:
        def write(self, data: bytes) -> None:
            return None

        async def drain(self) -> None:
            return None

        def close(self) -> None:
            return None

        async def wait_closed(self) -> None:
            return None

    monkeypatch.setattr(dvrip, "REQUEST_TIMEOUT", 0.05)
    client = DvripClient("192.0.2.10", 34567, "admin", "secret")
    client._writer = FakeWriter()  # type: ignore[assignment]
    client._reader = SilentReader()  # type: ignore[assignment]
    client.session = 9

    with pytest.raises(DvripConnectionLost):
        await client._request(KEEPALIVE, {"Name": "KeepAlive"})

    assert client.session == 0
    assert client._reader is None
    assert client._writer is None


@pytest.mark.asyncio
async def test_failed_redial_is_a_backend_error() -> None:
    class FakeClient:
        session = 1

        def __init__(self) -> None:
            self.calls = 0

        async def connect(self) -> None:
            raise OSError("network down")

        async def ptz(
            self, command: str, preset: int, step: int = 3, pattern: str = "SetBegin"
        ) -> None:
            self.calls += 1
            raise DvripConnectionLost("socket died")

        async def close(self) -> None:
            return None

    backend = DvripBackend(FakeClient())

    with pytest.raises(BackendError):
        await backend.continuous_move(0.5, 0.0)


@pytest.mark.asyncio
async def test_ptz_payload_carries_the_pattern_and_preset(monkeypatch) -> None:
    client = DvripClient("192.0.2.10", 34567, "admin", "secret")
    client.session = 1
    sent: dict = {}

    async def fake_request(message: int, payload: dict) -> dict:
        sent.update(payload)
        return {"Ret": 100}

    monkeypatch.setattr(client, "_request", fake_request)

    await client.ptz("DirectionRight", 65535, 3)
    parameter = sent["OPPTZControl"]["Parameter"]
    assert parameter["Pattern"] == "Start"
    assert parameter["Preset"] == 65535

    await client.ptz("DirectionRight", -1, 3, pattern="SetBegin")
    parameter = sent["OPPTZControl"]["Parameter"]
    assert parameter["Pattern"] == "SetBegin"
    assert parameter["Preset"] == -1
