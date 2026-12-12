# Architecture

## The problem

Frigate autotracking requires three things from a PTZ:

1. `RelativePanTiltTranslationSpace` containing `TranslationSpaceFov`.
2. A `MoveStatus` that reports `MOVING` / `IDLE`.
3. A preset named `home` to return to.

Cheap cameras often fail one or more. `ptz-bridge` supplies them.

## Layers

```text
Frigate
  │  ONVIF SOAP (FOV relative moves, MoveStatus, presets)
  ▼
ONVIF façade (aiohttp)
  │  parse SOAP, dispatch Device/Media/PTZ
  ▼
CameraRuntime
  │  FOV → motion, virtual presets, status
  ▼
Mover / PresetManager
  │  pulses, timing, calibration
  ▼
Backend adapter
  │  ONVIF / Foscam CGI / custom
  ▼
Camera
```

## FOV translation

Frigate's FOV unit is defined so that `1.0` shifts the view by half a frame.
The bridge maps that to a timed move:

```text
seconds = abs(fov) * seconds_per_fov
```

`seconds_per_fov` is measured per axis during calibration. The Mover starts a
continuous move, waits, then stops. A new move cancels the old one.

For cameras that support relative generic moves, the same calibration can be
expressed as `units_per_second`; `move_generic` uses that instead.

## MoveStatus

Frigate waits for the PTZ to stop before taking the next frame. The bridge
reports `MOVING` while a pulse is in flight and `IDLE` otherwise. For cameras
with a real status, the backend value is OR'd in.

## Virtual presets

If the camera has presets, the bridge passes `GetPresets` / `SetPreset` /
`GotoPreset` through. If not, it stores `(pan, tilt, zoom)` and returns the
camera there with a relative move. The garage camera is the motivating case:
`SetPreset` returns HTTP 400 and `GetPresets` is empty, so `home` is virtual.

## Calibration

The first version takes manual values from `config.yaml`. The calibration CLI
(next) will:

1. Move a known pulse.
2. Capture a frame before and after.
3. Estimate the shift with phase correlation.
4. Write `seconds_per_fov` per axis.

## Backends

A backend implements a small protocol: status, continuous move, stop, optional
relative/absolute move, and optional presets. It declares capabilities so the
façade knows what to advertise and what to emulate.

Current backends:

- `onvif` — generic ONVIF, with no-auth, HTTP Digest, or WSSE UsernameToken.
- `foscam` — Foscam CGI `CGIProxy.fcgi` commands.
- `fake` — tests.

A backend for a new protocol is one class.

## Security

The façade is plain HTTP and unauthenticated. It is designed for a trusted LAN.
Camera credentials should come from environment variables or Docker secrets.
Do not expose the bridge to the internet.
