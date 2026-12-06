from __future__ import annotations

# Importing the backend package registers the built-in drivers.
from . import backend as _backend  # noqa: F401
from .backend.base import Backend
from .config import CameraConfig
from .registry import create, drivers, register

__all__ = ["build_backend", "create", "drivers", "register"]


def build_backend(camera: CameraConfig) -> Backend:
    """Build the backend registered for ``camera.driver``."""
    return create(camera)
