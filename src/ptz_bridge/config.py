from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .models import Capabilities


@dataclass(slots=True)
class CalibrationConfig:
    """How long the camera takes to traverse one FOV unit, per axis."""

    pan_seconds_per_fov: float = 1.0
    tilt_seconds_per_fov: float = 1.0
    pan_units_per_second: float = 0.25
    tilt_units_per_second: float = 0.15
    latency: float = 0.05
    min_pulse: float = 0.0
    continuous_scale: float = 1.0
    manual_seconds: float = 0.0
    zoom_seconds_per_range: float = 5.0
    invert_pan: bool = False
    invert_tilt: bool = False


@dataclass(slots=True)
class HomingConfig:
    """Visual homing against one or more reference frames."""

    references: list[str]
    snapshot_url: str
    settle: float = 0.9
    threshold: float = 0.30
    tolerance: float = 8.0
    max_iterations: int = 8
    max_step: float = 0.6
    search_step: float = 0.4
    search_reach: float = 1.6
    search_tilt_step: float = 0.3
    search_tilt_reach: float = 0.9
    timeout: float = 5.0
    mask_top: float = 0.14
    mask_width: float = 0.30
    mask_bottom: float = 0.0
    mask_bottom_width: float = 0.35
    marker: list[float] | None = None
    marker_threshold: float = 0.15
    refresh: bool = True
    refresh_score: float = 0.60


@dataclass(slots=True)
class CameraConfig:
    name: str
    port: int
    driver: str = "onvif"
    url: str = ""
    ptz_url: str | None = None
    profile: str = "PROFILE_000"
    username: str | None = None
    password: str | None = None
    auth: str = "none"
    capabilities: Capabilities = field(default_factory=Capabilities)
    calibration: CalibrationConfig = field(default_factory=CalibrationConfig)
    presets: dict[str, dict[str, float]] = field(default_factory=dict)
    state_path: str | None = None
    manufacturer: str = "ptz-bridge"
    model: str = "ptz-bridge"
    backend_move_status: bool = True
    goolink_host: str | None = None
    goolink_port: int = 30000
    goolink_login_file: str | None = None
    goolink_step_interval: float = 0.25
    home_preset: int | None = None
    preset_url: str | None = None
    preset_profile: str = "000"
    homing: HomingConfig | None = None


@dataclass(slots=True)
class ServerConfig:
    host: str = "0.0.0.0"
    log_level: str | None = None
    cameras: list[CameraConfig] = field(default_factory=list)


def _homing_from_dict(data: dict) -> HomingConfig:
    values = dict(data)
    if "references" in values:
        values["references"] = [str(item) for item in values["references"]]
    elif "reference" in values:
        values["references"] = [values.pop("reference")]
    if "marker" in values and values["marker"] is not None:
        values["marker"] = [float(item) for item in values["marker"]]
    return HomingConfig(**values)


def _boolean(name: str, value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean")
    return value


def _camera_from_dict(name: str, data: dict) -> CameraConfig:
    caps = Capabilities(**data.get("capabilities", {}))
    calibration = CalibrationConfig(**data.get("calibration", {}))
    password = data.get("password")
    password_env = data.get("password_env")
    password_file = data.get("password_file")
    if password_env:
        import os

        password = os.environ.get(password_env)
    elif password_file:
        password = Path(password_file).read_text().strip()
    goolink = data.get("goolink") or {}
    homing_data = data.get("homing")
    return CameraConfig(
        name=name,
        port=int(data["port"]),
        driver=data.get("driver", "onvif"),
        url=data.get("url", ""),
        ptz_url=data.get("ptz_url"),
        profile=data.get("profile", "PROFILE_000"),
        username=data.get("username"),
        password=password,
        auth=data.get("auth", "none"),
        capabilities=caps,
        calibration=calibration,
        presets=data.get("presets", {}),
        state_path=data.get("state_path"),
        manufacturer=data.get("manufacturer", "ptz-bridge"),
        model=data.get("model", "ptz-bridge"),
        backend_move_status=_boolean(
            "backend_move_status", data.get("backend_move_status", True)
        ),
        goolink_host=goolink.get("host"),
        goolink_port=int(goolink.get("port", 30000)),
        goolink_login_file=goolink.get("login_file"),
        goolink_step_interval=float(goolink.get("step_interval", 0.25)),
        home_preset=(
            int(data["home_preset"])
            if data.get("home_preset") is not None
            else None
        ),
        preset_url=data.get("preset_url"),
        preset_profile=data.get("preset_profile", "000"),
        homing=_homing_from_dict(homing_data) if homing_data else None,
    )


def load_config(path: str | Path) -> ServerConfig:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    server = raw.get("server", {})
    cameras = [
        _camera_from_dict(name, data)
        for name, data in (raw.get("cameras") or {}).items()
    ]
    return ServerConfig(
        host=server.get("host", "0.0.0.0"),
        log_level=server.get("log_level"),
        cameras=cameras,
    )
