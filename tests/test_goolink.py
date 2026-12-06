from __future__ import annotations

from ptz_bridge.backend.goolink import KEEPALIVE, ZOOM_IN, ZOOM_OUT


def test_frame_sizes() -> None:
    assert len(KEEPALIVE) == 16
    assert len(ZOOM_IN) == 36
    assert len(ZOOM_OUT) == 36


def test_zoom_command_ids() -> None:
    assert ZOOM_IN[16:20] == bytes.fromhex("01061000")
    assert ZOOM_OUT[16:20] == bytes.fromhex("01051000")
