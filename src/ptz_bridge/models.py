from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class PtzStatus:
    """Camera PTZ position. Values are in the camera's generic -1..1 space."""

    pan: float | None = None
    tilt: float | None = None
    zoom: float | None = None
    moving: bool = False


@dataclass(slots=True)
class Preset:
    token: str
    name: str


@dataclass(slots=True)
class Capabilities:
    relative: bool = True
    absolute: bool = True
    presets: bool = True
    zoom: bool = False
    position: bool = True
