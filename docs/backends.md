# Adding a backend

A backend is the only camera-specific code. It implements move, stop, and
optionally status and presets. The ONVIF façade, FOV translation, `MoveStatus`,
virtual presets, HTTP server, and Docker packaging are shared.

## Contract

```python
from ptz_bridge.models import Capabilities, Preset, PtzStatus


class MyCamBackend:
    capabilities = Capabilities(
        relative=False,   # camera has a native relative move
        absolute=False,   # camera has a native absolute move
        presets=True,     # camera stores presets itself
        position=True,    # get_status returns pan/tilt
        zoom=False,
    )

    async def start(self) -> None: ...
    async def close(self) -> None: ...

    async def get_status(self) -> PtzStatus: ...
    async def continuous_move(self, vx: float, vy: float) -> None: ...
    async def stop(self) -> None: ...

    # Only if capabilities say so:
    async def relative_move(self, dx: float, dy: float) -> None: ...
    async def absolute_move(self, x: float, y: float) -> None: ...
    async def get_presets(self) -> list[Preset]: ...
    async def set_preset(self, name: str) -> str: ...
    async def goto_preset(self, token: str) -> None: ...
    async def remove_preset(self, token: str) -> None: ...
```

`vx` and `vy` are in `-1..1`; positive is right and up. `get_status` values are
generic ONVIF `-1..1` units.

## Register it

```python
from ptz_bridge.registry import register


@register("mycam")
def build_mycam(camera):
    return MyCamBackend(camera.url, camera.username, camera.password)
```

The built-in backends register themselves when `ptz_bridge.backend` is imported.
For a third-party package, expose the builder as an entry point:

```toml
[project.entry-points."ptz_bridge.backends"]
mycam = "mycam_plugin:build_mycam"
```

The registry is `ptz_bridge.registry`; `ptz_bridge.factory.build_backend` is a
thin wrapper around `registry.create`.

## Configure it

```yaml
cameras:
  driveway:
    port: 8892
    driver: mycam
    url: http://192.168.1.60
    username: admin
    password_env: MYCAM_PASSWORD
    capabilities:
      relative: false
      absolute: false
      presets: true
      position: false
    calibration:
      pan_seconds_per_fov: 1.0
      tilt_seconds_per_fov: 1.0
```

## Test it

Use `FakeBackend` for the façade tests and a small fake HTTP server for the
backend. `tests/test_server.py` shows the pattern. Run:

```bash
pytest -q
ruff check src tests
```

## When it gets harder

- **No position and no presets**: the bridge cannot return to `home` reliably.
  Give the camera real presets, or add position feedback to the backend.
- **P2P/binary protocols**: more work, but still just the same contract.
- **Odd auth**: keep it inside the backend; the façade never sees it.
