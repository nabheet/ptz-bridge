# Contributing

## Setup

Requires Python 3.13 and [uv](https://docs.astral.sh/uv/).

```bash
uv venv
uv pip install -e '.[dev,homing]'
```

## Checks

```bash
ruff check src tests
pytest -q
```

Both run in CI. Keep tests hermetic: no real cameras or network access.

## Adding a backend

1. Add `src/ptz_bridge/backend/<name>.py`.
2. Implement the backend protocol from `backend/base.py`.
3. Register it with `@register("<name>")`.
4. Import it in `backend/__init__.py` so it registers on startup.
5. Add tests and one line to the backend table in the README.

Backends may implement optional zoom methods (`continuous_zoom`,
`absolute_zoom`) when the camera supports them.

## Adding a protocol detail

Keep camera-specific quirks in the backend, not in the ONVIF server. The server
is responsible for ONVIF semantics: FOV translation, MoveStatus, presets, and
zoom advertisement.

## Security

- Never log passwords, login frames, WSSE headers, or CGI URLs containing `pwd=`.
- Use `password_env` or `password_file` in examples.
- Do not commit captures that contain credentials.

## Pull requests

- Keep changes focused.
- Update `docs/` and `README.md` when behavior or configuration changes.
- Include the `ruff` and `pytest` results in the PR description.
