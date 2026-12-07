from __future__ import annotations

from ptz_bridge.backend.goolink import KEEPALIVE, ZOOM_IN, ZOOM_OUT


def test_frame_sizes() -> None:
    assert len(KEEPALIVE) == 16
    assert len(ZOOM_IN) == 36
    assert len(ZOOM_OUT) == 36


def test_zoom_command_ids() -> None:
    assert ZOOM_IN[16:20] == bytes.fromhex("01061000")
    assert ZOOM_OUT[16:20] == bytes.fromhex("01051000")


def test_stop_frame() -> None:
    from ptz_bridge.backend.goolink import ZOOM_STOP

    assert len(ZOOM_STOP) == 36
    assert ZOOM_STOP[16:20] == bytes.fromhex("01001000")
    assert ZOOM_STOP[20:24] == bytes.fromhex("04000000")


async def test_stop_zoom_sends_frame() -> None:
    from ptz_bridge.backend.goolink import ZOOM_STOP, GoolinkClient

    class FakeWriter:
        def __init__(self) -> None:
            self.writes: list[bytes] = []

        def write(self, data: bytes) -> None:
            self.writes.append(data)

        async def drain(self) -> None:
            return None

    client = GoolinkClient("127.0.0.1", 30000, "/nonexistent")
    writer = FakeWriter()
    client._writer = writer

    await client.stop_zoom()

    assert writer.writes == [ZOOM_STOP]
