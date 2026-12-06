from __future__ import annotations

import logging
import warnings
from collections.abc import Callable
from importlib.metadata import entry_points
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .backend.base import Backend
    from .config import CameraConfig

logger = logging.getLogger(__name__)

BackendBuilder = Callable[["CameraConfig"], "Backend"]

ENTRY_POINT_GROUP = "ptz_bridge.backends"

_REGISTRY: dict[str, BackendBuilder] = {}
_ENTRY_POINTS_LOADED = False


def register(
    driver: str,
    builder: BackendBuilder | None = None,
):
    """Register a backend builder.

    Can be used as ``@register("onvif")`` or ``register("onvif", builder)``.
    """

    def decorate(func: BackendBuilder) -> BackendBuilder:
        _REGISTRY[driver] = func
        logger.debug("registered backend driver %r", driver)
        return func

    if builder is not None:
        return decorate(builder)
    return decorate


def create(camera: CameraConfig) -> Backend:
    _load_entry_points()
    try:
        builder = _REGISTRY[camera.driver]
    except KeyError:
        available = ", ".join(drivers()) or "none"
        raise ValueError(
            f"unknown backend driver {camera.driver!r}; available: {available}"
        ) from None
    return builder(camera)


def drivers() -> list[str]:
    _load_entry_points()
    return sorted(_REGISTRY)


def _load_entry_points() -> None:
    global _ENTRY_POINTS_LOADED
    if _ENTRY_POINTS_LOADED:
        return
    _ENTRY_POINTS_LOADED = True
    for entry_point in entry_points(group=ENTRY_POINT_GROUP):
        try:
            register(entry_point.name, entry_point.load())
        except Exception as exc:  # noqa: BLE001
            warnings.warn(
                f"could not load backend entry point {entry_point.name!r}: {exc}",
                RuntimeWarning,
                stacklevel=2,
            )
