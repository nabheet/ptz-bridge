# AGENTS.md

ONVIF PTZ bridge for Frigate. It presents a field-of-view-capable PTZ camera
to Frigate and translates moves to camera backends that do not advertise
field-of-view support.
Global OpenCode rules apply in addition to this file.

## Layout

- `src/ptz_bridge/`: ONVIF server (`onvif/`), motion, presets, homing, config,
  registry, CLI, and `backend/` adapters (`onvif`, `foscam`, `dvrip`, `fake`).
- `tests/`: pytest suite, hermetic with no cameras or network.
- `docs/`: architecture, backends, configuration, logging, troubleshooting.
- `examples/`: `config.yaml` and `docker-compose.yaml`.
- `Dockerfile`, `pyproject.toml`, `uv.lock`.

## Commands

CI installs `pip install -e '.[dev,homing]'` on Python 3.13, then:

```bash
ruff check src tests
pytest -q
```

`CONTRIBUTING.md` uses `uv venv` and
`uv pip install -e '.[dev,homing]'`. Run with
`uv run ptz-bridge serve -c config.yaml`. The `calibration` and `homing` extras
add `numpy` and `opencv-python-headless`.

## Traps

- Camera-specific quirks belong in a backend, not the ONVIF server. A new
  backend registers with `@register("<name>")` and must be imported in
  `backend/__init__.py`.
- Never log passwords, WSSE headers, GooLink login frames, or Foscam CGI URLs.
  Credentials come from environment variables or Docker secrets.
- The bridge is plain HTTP for a local network; do not expose it.
- CI publishes the container image to GitHub Container Registry on `main`
  pushes and semver tags; branches do not publish.
