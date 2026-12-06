from __future__ import annotations

from .backend.base import Backend
from .backend.foscam import FoscamBackend
from .backend.onvif import OnvifBackend
from .config import CameraConfig


def build_backend(camera: CameraConfig) -> Backend:
    if camera.driver == "onvif":
        return OnvifBackend(
            url=camera.url,
            ptz_url=camera.ptz_url,
            profile=camera.profile,
            username=camera.username,
            password=camera.password,
            auth=camera.auth,
            capabilities=camera.capabilities,
        )
    if camera.driver == "foscam":
        if not camera.username or not camera.password:
            raise ValueError(f"{camera.name}: foscam requires username and password")
        return FoscamBackend(camera.url, camera.username, camera.password)
    raise ValueError(f"{camera.name}: unknown driver {camera.driver!r}")
