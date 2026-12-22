from __future__ import annotations

import pytest

from ptz_bridge.backend.fake import FakeBackend
from ptz_bridge.config import CameraConfig
from ptz_bridge.factory import build_backend, drivers
from ptz_bridge.registry import register


def test_builtin_drivers_are_registered() -> None:
    assert {"onvif", "foscam", "dvrip", "hi3510"} <= set(drivers())


def test_register_and_build_custom_driver() -> None:
    @register("test-fake")
    def build(_camera: CameraConfig) -> FakeBackend:
        return FakeBackend()

    camera = CameraConfig(name="test", port=1, driver="test-fake")
    assert isinstance(build_backend(camera), FakeBackend)


def test_unknown_driver_lists_available() -> None:
    with pytest.raises(ValueError, match="unknown backend driver"):
        build_backend(CameraConfig(name="test", port=1, driver="nope"))
