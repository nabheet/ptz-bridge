from __future__ import annotations

from pathlib import Path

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
