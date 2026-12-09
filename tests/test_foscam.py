from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from ptz_bridge.backend.foscam import FoscamBackend, _preset_token
from ptz_bridge.models import Preset


def test_point_presets_are_parsed() -> None:
    xml = """
    <CGI_Result>
      <result>0</result><cnt>2</cnt>
      <point0>Home</point0><point4>scene03</point4>
      <preset5>legacy</preset5>
      <point6></point6>
      <point7> </point7>
    </CGI_Result>
    """
    root = ET.fromstring(xml)
    found = {
        token: (element.text or "").strip()
        for element in root.iter()
        if (token := _preset_token(element.tag)) is not None
        and (element.text or "").strip()
    }
    assert found == {"0": "Home", "4": "scene03", "5": "legacy"}


@pytest.mark.asyncio
async def test_preset_commands_use_the_preset_name(monkeypatch) -> None:
    backend = FoscamBackend("http://camera", "user", "pass")
    calls: list[tuple[str, dict[str, str]]] = []

    async def fake_cmd(cmd: str, **params: str) -> ET.Element:
        calls.append((cmd, params))
        return ET.fromstring("<CGI_Result><result>0</result></CGI_Result>")

    async def fake_presets() -> list[Preset]:
        return [Preset(token="5", name="home")]

    monkeypatch.setattr(backend, "_cmd", fake_cmd)
    monkeypatch.setattr(backend, "get_presets", fake_presets)

    await backend.goto_preset("5")
    await backend.goto_preset("home")
    await backend.remove_preset("5")

    assert calls == [
        ("ptzGotoPresetPoint", {"name": "home"}),
        ("ptzGotoPresetPoint", {"name": "home"}),
        ("ptzDeletePresetPoint", {"name": "home"}),
    ]
