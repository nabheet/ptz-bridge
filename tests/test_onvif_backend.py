from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from ptz_bridge.backend.onvif import OnvifBackend


@pytest.mark.asyncio
async def test_continuous_move_sends_timeout(monkeypatch) -> None:
    backend = OnvifBackend("http://192.0.2.1/onvif/device_service")
    captured: dict[str, str] = {}

    async def fake_post(url: str, inner: str, action: str | None = None) -> ET.Element:
        captured["inner"] = inner
        return ET.Element("ok")

    monkeypatch.setattr(backend, "_post", fake_post)

    await backend.continuous_move(1.0, 0.0)

    assert "PT10S" in captured["inner"]
    assert "ContinuousMove" in captured["inner"]
