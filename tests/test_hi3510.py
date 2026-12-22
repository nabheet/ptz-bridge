from __future__ import annotations

import base64
from collections.abc import Callable

import httpx
import pytest

from ptz_bridge.backend.base import BackendError, Unsupported
from ptz_bridge.backend.hi3510 import Hi3510Backend, _direction
from ptz_bridge.config import CameraConfig
from ptz_bridge.factory import build_backend


@pytest.fixture
def mock_http(monkeypatch) -> Callable:
    """Route every httpx client created by the backend to a handler."""

    def install(handler: Callable[[httpx.Request], httpx.Response]) -> None:
        real_client = httpx.AsyncClient
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
        )

    return install


@pytest.fixture
def requests(mock_http) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="[Success] ptz ok")

    mock_http(handler)
    return seen


@pytest.mark.parametrize(
    ("vx", "vy", "expected"),
    [
        (1.0, 0.0, "right"),
        (-1.0, 0.0, "left"),
        (0.0, 1.0, "up"),
        (0.0, -1.0, "down"),
        (0.8, 0.3, "right"),
        (-0.3, -0.8, "down"),
        (0.5, 0.5, "right"),
        (0.0, 0.0, None),
        (0.005, -0.005, None),
    ],
)
def test_direction_uses_the_dominant_axis(vx: float, vy: float, expected: str | None) -> None:
    assert _direction(vx, vy) == expected


async def test_move_and_stop_requests(requests) -> None:
    backend = Hi3510Backend("http://camera/", "user", "secret")

    await backend.continuous_move(-0.5, 0.0)
    assert (await backend.get_status()).moving is True
    await backend.stop()
    assert (await backend.get_status()).moving is False
    await backend.close()

    assert [request.url.path for request in requests] == ["/cgi-bin/hi3510/ptzctrl.cgi"] * 2
    assert [dict(request.url.params) for request in requests] == [
        {"-act": "left", "-step": "0", "-speed": "32"},
        {"-act": "stop", "-step": "0", "-speed": "0"},
    ]
    expected = "Basic " + base64.b64encode(b"user:secret").decode()
    assert requests[0].headers["Authorization"] == expected
    assert "secret" not in str(requests[0].url)
    assert all(request.headers["Connection"] == "close" for request in requests)


@pytest.mark.parametrize(("velocity", "speed"), [(0.011, "1"), (1.0, "63"), (2.0, "63")])
async def test_speed_is_clamped(requests, velocity: float, speed: str) -> None:
    backend = Hi3510Backend("http://camera")
    await backend.continuous_move(velocity, 0.0)
    assert requests[0].url.params["-speed"] == speed


async def test_zero_velocity_stops(requests) -> None:
    backend = Hi3510Backend("http://camera")
    await backend.continuous_move(0.0, 0.0)
    assert requests[0].url.params["-act"] == "stop"


async def test_home_preset(requests) -> None:
    backend = Hi3510Backend("http://camera", home_preset=4)

    assert [(item.token, item.name) for item in await backend.get_presets()] == [("4", "home")]
    await backend.goto_preset("4")
    await backend.goto_preset("home")
    with pytest.raises(BackendError, match="unknown preset 5"):
        await backend.goto_preset("5")

    assert [request.url.path for request in requests] == ["/cgi-bin/hi3510/preset.cgi"] * 2
    assert [dict(request.url.params) for request in requests] == [
        {"-act": "goto", "-number": "4"}
    ] * 2


async def test_http_error_does_not_expose_the_url(mock_http) -> None:
    mock_http(lambda _request: httpx.Response(400))
    backend = Hi3510Backend("http://user:secret@camera")

    with pytest.raises(BackendError) as caught:
        await backend.continuous_move(1.0, 0.0)

    assert str(caught.value) == "hi3510 ptzctrl right failed: HTTP 400"
    assert caught.value.__suppress_context__
    assert (await backend.get_status()).moving is False


async def test_connection_error_is_a_backend_error(mock_http) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    mock_http(refuse)
    backend = Hi3510Backend("http://camera")
    with pytest.raises(BackendError, match="hi3510 ptzctrl stop failed: ConnectError"):
        await backend.stop()


async def test_unsupported_operations() -> None:
    backend = Hi3510Backend("http://camera")
    with pytest.raises(Unsupported):
        await backend.relative_move(0.1, 0.0)
    with pytest.raises(Unsupported):
        await backend.absolute_move(0.1, 0.0)
    with pytest.raises(Unsupported):
        await backend.set_preset("door")
    with pytest.raises(Unsupported):
        await backend.remove_preset("1")


@pytest.mark.parametrize(("configured", "expected"), [(None, 1), (0, 0), (3, 3)])
def test_builder(configured: int | None, expected: int) -> None:
    backend = build_backend(
        CameraConfig(
            name="cam", port=1, driver="hi3510", url="http://camera", home_preset=configured
        )
    )
    assert isinstance(backend, Hi3510Backend)
    assert backend.home_preset == expected


def test_builder_requires_url() -> None:
    with pytest.raises(ValueError, match="requires url"):
        build_backend(CameraConfig(name="cam", port=1, driver="hi3510"))
