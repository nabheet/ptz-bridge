# Configuration

`ptz-bridge` reads one YAML file. `ptz-bridge serve -c config.yaml` runs it;
`ptz-bridge check -c config.yaml` validates and prints the cameras without
starting servers.

## Server

```yaml
server:
  host: 0.0.0.0
  log_level: info
```

| Key | Default | Description |
| --- | --- | --- |
| `host` | `0.0.0.0` | address the ONVIF servers listen on |
| `log_level` | `info` | `error`, `warning`, `info`, `debug`, or `trace` |

## Camera

```yaml
cameras:
  garage:
    port: 8890
    driver: onvif
    url: http://192.0.2.10/onvif/device_service
    ptz_url: http://192.0.2.10/onvif/ptz_service
    profile: PROFILE_000
    auth: none
    capabilities:
      relative: false
      absolute: false
      presets: false
      position: false
      zoom: true
    calibration:
      pan_seconds_per_fov: 1.25
      tilt_seconds_per_fov: 1.5
      pan_units_per_second: 0.2
      tilt_units_per_second: 0.15
      latency: 0.1
    presets:
      home:
        pan: 0.5
        tilt: -0.5
    state_path: /state/garage.json
```

| Key | Required | Description |
| --- | --- | --- |
| `port` | yes | ONVIF server port for this camera |
| `driver` | no | `onvif` (default), `foscam`, `dvrip`, or `hi3510` |
| `url` | yes | camera endpoint; driver-specific |
| `ptz_url` | no | ONVIF PTZ endpoint when it differs from `url` |
| `profile` | no | ONVIF media profile token |
| `username` | no | camera username |
| `password` | no | camera password; prefer `password_env` or `password_file` |
| `password_env` | no | environment variable containing the password |
| `password_file` | no | file containing the password, e.g. a Docker secret |
| `auth` | no | `none`, `digest`, or `wsse` |
| `capabilities` | no | what the backend can do; see below |
| `calibration` | no | timing used to translate FOV moves into pulses |
| `presets` | no | initial virtual presets |
| `state_path` | no | JSON file for virtual presets |
| `manufacturer` / `model` | no | values returned by `GetDeviceInformation` |
| `backend_move_status` | no | include the camera's pan/tilt `MoveStatus`; default `true` |

### Capabilities

```yaml
capabilities:
  relative: false
  absolute: false
  presets: false
  position: false
  zoom: false
```

- `relative` / `absolute`: backend supports native relative/absolute moves.
- `presets`: the camera has real presets; otherwise the bridge stores virtual ones.
- `position`: the camera reports a real pan/tilt position.
- `zoom`: the bridge advertises zoom and forwards zoom commands.

For cameras without `position`, the bridge still returns a zero position so
Frigate can initialize relative moves, and `home` is tracked in memory.

Set `backend_move_status: false` when a camera latches `MOVING` on pan/tilt
after a move and never reports `IDLE`. The bridge then reports only its own
pan/tilt move state. `Zoom` is always reported as `IDLE`. Leave the default
for cameras that report `PanTilt` correctly.

### Calibration

| Key | Meaning |
| --- | --- |
| `pan_seconds_per_fov` | seconds of pan movement per 1.0 FOV unit |
| `tilt_seconds_per_fov` | seconds of tilt movement per 1.0 FOV unit |
| `pan_units_per_second` | generic units per second of pan |
| `tilt_units_per_second` | generic units per second of tilt |
| `latency` | seconds subtracted from each pulse for command latency |
| `min_pulse` | shortest pulse the camera will actually act on, in seconds |
| `continuous_scale` | speed scale for manual continuous moves (1.0 = full) |
| `manual_seconds` | maximum duration of one manual move (0 = no cap) |
| `zoom_seconds_per_range` | seconds of zoom movement to traverse the full zoom range |
| `invert_pan` | flip the pan direction for cameras that move the wrong way |
| `invert_tilt` | flip the tilt direction |

Small FOV corrections can become too short for a camera to move. `latency` is
subtracted from every pulse, so a correction shorter than `latency` is dropped.
Set `min_pulse` to the shortest pulse the camera responds to (0.05–0.1 s is
typical) and every real move gets at least that long. Moves of zero are still
skipped, and the tracked home position is unaffected by the clamp.

`invert_pan` and `invert_tilt` flip the command direction for both continuous
and relative moves. They apply at the point where a velocity is sent to the
backend, so position tracking and home returns stay in logical coordinates and
an inverted axis still returns home correctly.

## Drivers

### `onvif`

Generic ONVIF PTZ. Use `ptz_url` when the camera serves PTZ on a different path.

### `foscam`

Foscam CGI PTZ. `url` is the camera base URL (for example
`http://192.0.2.20:88`). Requires `username` and `password`/`password_file`.
Presets are real camera presets when available.

### `dvrip`

Xiongmai DVRIP/Sofia on TCP 34567. `url` may be `dvrip://192.0.2.30:34567` or
just the host. Directional moves are start/stop commands; the bridge pulses
them for relative FOV moves.

### `hi3510`

HiSilicon hi3510 CGI PTZ, found in some inexpensive cameras without ONVIF.
Tested with a WESECUU light bulb camera (model `T-CP8040LF-W3M`).
`url` is the camera base URL (for example `http://192.0.2.40`). `username`
defaults to `admin` and the password to blank. The bridge pulses relative moves
using `calibration`.

The camera's preset list cannot be read, so only `home` is exposed. It recalls
camera preset `home_preset` (default `1`); `preset_url` is not needed. Diagonal
moves use the dominant axis because some cameras reject diagonal commands.

## GooLink zoom

Some cameras expose a working zoom only through their vendor P2P channel, even
though ONVIF advertises a stub. For those, keep pan/tilt on ONVIF and add a
GooLink zoom endpoint:

```yaml
cameras:
  garage:
    driver: onvif
    # ...
    goolink:
      host: 192.0.2.10
      port: 30000
      login_file: /run/secrets/GOOLINK_LOGIN
```

`login_file` is a Docker secret containing the GooLink login frame captured
from the vendor app. The bridge only sends zoom steps; it never logs the frame.

Each GooLink zoom command is one fixed increment (about 0.26x on the cameras
tested). `step_interval` is the delay between increments while a zoom command
is held; raise it to make a short press send a single step:

```yaml
    goolink:
      host: 192.0.2.10
      port: 30000
      login_file: /run/secrets/GOOLINK_LOGIN
      step_interval: 0.8
```

If the camera password changes, re-capture and update the secret.

### Autotrack zoom

Frigate can ask the camera to zoom while it tracks an object. Use relative
zooming so the bridge does not need a zoom position readout:

```yaml
      autotracking:
        enabled: true
        zooming: relative
        zoom_factor: 0.25
```

`zoom_factor` controls how aggressively Frigate zooms in: lower values keep
more scene in view. Frigate sends each zoom request as a fraction of the full
range. The bridge holds the GooLink zoom for
`fraction * zoom_seconds_per_range`, then sends the stop frame. Measure
`zoom_seconds_per_range` by timing one full zoom-out-to-max move; a short hold
is not linear, so a value measured from a full move tracks better.

The bridge tracks an estimated zoom position and reports it in `GetStatus`, so
Frigate can reason about the current level. Before visual homing it zooms back
out to the widest setting, because the reference frames are captured wide.

## Visual homing

Cameras that report no position can only dead-reckon `home`, and dead reckoning
drifts with every move. Homing replaces it with image matching against a
reference frame captured at the view the camera should return to.

```yaml
cameras:
  garage:
    homing:
      references:
        - /state/garage-home.jpg
        - /state/garage-home-night.jpg
      snapshot_url: http://f:5000/api/garage/latest.jpg
```

Capture a reference while the camera is pointed at the desired home view:

```bash
ptz-bridge home capture -c config.yaml --camera garage
```

Add `--output` to write a second reference, for example an IR frame captured
after dark. Reference frames can be mixed freely: the matcher scores the live
frame against each one and uses the best match, so a daytime and an IR frame
cover day and night without any mode switching.

When a client recalls the `home` preset, the bridge fetches a live frame,
measures the translation against the references, converts it to FOV units,
moves, and repeats until the shift is inside `tolerance` pixels. If the view is
too far off to recognise, it pans in `search_step` increments up to
`search_reach` before falling back to dead reckoning.

| Key | Default | Meaning |
| --- | --- | --- |
| `references` | required | one or more images of the home view |
| `snapshot_url` | required | URL returning a JPEG of the current frame |
| `settle` | `0.9` | seconds to wait after a move before measuring |
| `threshold` | `0.30` | minimum phase-correlation score to trust a match |
| `tolerance` | `8.0` | pixels of residual shift that count as aligned |
| `max_iterations` | `8` | refinement moves per recall |
| `max_step` | `0.6` | largest single correction, in FOV units |
| `search_step` | `0.4` | pan step for the coarse search |
| `search_reach` | `1.6` | maximum pan offset for the coarse search |
| `search_tilt_step` | `0.3` | tilt step for the coarse search |
| `search_tilt_reach` | `0.9` | maximum tilt offset for the coarse search |
| `timeout` | `5.0` | snapshot request timeout, seconds |
| `mask_top` | `0.14` | fraction of the top of the frame to ignore |
| `mask_width` | `0.30` | fraction of the left side to ignore |
| `marker` | none | `[x, y, width, height]` of a permanent feature, fractions of the frame |
| `marker_threshold` | `0.30` | minimum template score to trust the marker |

The masked corner is where cameras burn in their timestamp; left in, it would
dominate the correlation. When `marker` is set, the bridge extracts that patch
from the first reference and locates it in the live frame with template
matching. A tree trunk, lamp post, or house corner is far more stable than the
whole frame across lighting and season changes. If the marker scores below
`marker_threshold`, the bridge falls back to full-frame correlation. Homing
assumes the zoom is the same as the reference frame. `snapshot_url` may point at
Frigate (`/api/<camera>/latest.jpg`) or at the camera's own snapshot endpoint.

## Security

- Keep passwords in environment variables or files, never in committed YAML.
- The bridge speaks plain HTTP and is intended for a trusted LAN.
- Do not expose the bridge or its ports to the internet.
