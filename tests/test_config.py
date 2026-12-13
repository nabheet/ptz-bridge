from __future__ import annotations

from pathlib import Path

import pytest

from ptz_bridge.config import load_config


def write_config(tmp_path: Path, camera: dict) -> Path:
    lines = [
        "cameras:",
        "  test:",
        f"    port: {camera['port']}",
        f"    driver: {camera.get('driver', 'onvif')}",
    ]
    for key in ("password", "password_env", "password_file"):
        if key in camera:
            lines.append(f"    {key}: {camera[key]}")
    path = tmp_path / "config.yaml"
    path.write_text("\n".join(lines) + "\n")
    return path


def test_password_file_is_read(tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text("hunter2\n")
    config = load_config(write_config(tmp_path, {"port": 1, "password_file": secret}))
    assert config.cameras[0].password == "hunter2"


def test_password_env_wins_over_file(tmp_path: Path, monkeypatch) -> None:
    secret = tmp_path / "secret"
    secret.write_text("from-file")
    monkeypatch.setenv("CAM_PASSWORD", "from-env")
    config = load_config(
        write_config(
            tmp_path,
            {"port": 1, "password_file": secret, "password_env": "CAM_PASSWORD"},
        )
    )
    assert config.cameras[0].password == "from-env"


def test_goolink_config_is_parsed(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "\n".join(
            [
                "cameras:",
                "  garage:",
                "    port: 8890",
                "    driver: onvif",
                "    goolink:",
                "      host: 192.0.2.10",
                "      port: 30000",
                "      login_file: /run/secrets/GOOLINK_LOGIN",
                "      step_interval: 0.8",
            ]
        )
        + "\n"
    )
    camera = load_config(path).cameras[0]
    assert camera.goolink_host == "192.0.2.10"
    assert camera.goolink_port == 30000
    assert camera.goolink_login_file == "/run/secrets/GOOLINK_LOGIN"
    assert camera.goolink_step_interval == 0.8


def test_log_level_is_parsed(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "server:\n  log_level: debug\ncameras:\n  test:\n    port: 1\n"
    )
    assert load_config(path).log_level == "debug"


def test_calibration_flags_are_parsed(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "\n".join(
            [
                "cameras:",
                "  front_door:",
                "    port: 8892",
                "    driver: dvrip",
                "    calibration:",
                "      latency: 0.1",
                "      min_pulse: 0.06",
                "      invert_pan: true",
                "      continuous_scale: 0.4",
            ]
        )
        + "\n"
    )
    calibration = load_config(path).cameras[0].calibration
    assert calibration.min_pulse == 0.06
    assert calibration.invert_pan is True
    assert calibration.invert_tilt is False
    assert calibration.continuous_scale == 0.4


def test_homing_config_is_parsed(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "\n".join(
            [
                "cameras:",
                "  garage:",
                "    port: 8890",
                "    homing:",
                "      reference: /state/garage-home.jpg",
                "      snapshot_url: http://f:5000/api/garage/latest.jpg",
            ]
        )
        + "\n"
    )
    homing = load_config(path).cameras[0].homing
    assert homing is not None
    assert homing.references == ["/state/garage-home.jpg"]
    assert homing.snapshot_url == "http://f:5000/api/garage/latest.jpg"
    assert homing.threshold == 0.30


def test_homing_references_list_is_parsed(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "\n".join(
            [
                "cameras:",
                "  garage:",
                "    port: 8890",
                "    homing:",
                "      references:",
                "        - /state/garage-home.jpg",
                "        - /state/garage-home-night.jpg",
                "      snapshot_url: http://f:5000/api/garage/latest.jpg",
            ]
        )
        + "\n"
    )
    homing = load_config(path).cameras[0].homing
    assert homing is not None
    assert homing.references == [
        "/state/garage-home.jpg",
        "/state/garage-home-night.jpg",
    ]


def test_preset_config_is_parsed(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "\n".join(
            [
                "cameras:",
                "  front_door:",
                "    port: 8892",
                "    driver: dvrip",
                "    home_preset: 3",
                "    preset_url: http://192.0.2.10:8899/onvif/ptz_service",
                "    preset_profile: '000'",
            ]
        )
        + "\n"
    )
    camera = load_config(path).cameras[0]
    assert camera.home_preset == 3
    assert camera.preset_url == "http://192.0.2.10:8899/onvif/ptz_service"
    assert camera.preset_profile == "000"


def test_backend_move_status_defaults_to_true(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, {"port": 1}))
    assert config.cameras[0].backend_move_status is True


def test_backend_move_status_can_be_disabled(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "cameras:\n  test:\n    port: 1\n    backend_move_status: false\n"
    )
    assert load_config(path).cameras[0].backend_move_status is False


def test_backend_move_status_rejects_non_boolean(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        'cameras:\n  test:\n    port: 1\n    backend_move_status: "false"\n'
    )
    with pytest.raises(ValueError, match="backend_move_status must be a boolean"):
        load_config(path)
