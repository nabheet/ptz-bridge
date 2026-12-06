from __future__ import annotations

import xml.etree.ElementTree as ET

from ptz_bridge.backend.foscam import _preset_token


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
