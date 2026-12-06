# ptz-bridge

An ONVIF PTZ bridge for [Frigate](https://frigate.video). Frigate sees a normal
FOV-capable PTZ camera; the bridge translates ONVIF PTZ calls into whatever the
camera actually speaks.

Built for cameras that work locally but are not good enough for Frigate's
autotracker: Xiongmai/Fullhan cameras with a stubbed `GetNodes`, Foscam cameras
that only expose PTZ over CGI, and anything else that can move but cannot
advertise `TranslationSpaceFov`.

## Why

Frigate autotracking requires:

- ONVIF `RelativePanTiltTranslationSpace` containing `TranslationSpaceFov`
- a working `MoveStatus`
- a PTZ preset named `home` (Frigate's `return_preset`)

Many inexpensive PTZ cameras fail one or more of these. `ptz-bridge` supplies
them in software:

```
Frigate ──ONVIF/FOV──> ptz-bridge ──> backend adapter ──> camera
                         │
                         ├─ FOV translation
                         ├─ MoveStatus emulation
                         ├─ virtual presets
                         └─ calibration
```

Frigate needs no patches and no plugins (it has no plugin system). Point its
`onvif.host` and `onvif.port` at the bridge.

## Backends

| Backend | Used for | Moves | Presets |
|---|---|---|---|
| `onvif` | generic ONVIF, Xiongmai, Fullhan, Tapo, Dahua | continuous / relative / absolute | pass-through |
| `foscam` | Foscam CGI (`CGIProxy.fcgi`) | continuous | real or virtual |
| `fake` | tests | simulated | virtual |

Backends are small classes. Adding a camera protocol means adding one backend,
not touching the ONVIF server.

## Status

Early. The first target is the garage camera: ONVIF `ContinuousMove` only,
`GetNodes` returns an empty node, `SetPreset` returns 400. The bridge advertises
FOV, turns Frigate's relative moves into timed `ContinuousMove` pulses, and
stores a virtual `home` position.

## Quick start

```yaml
# config.yaml
server:
  host: 0.0.0.0

cameras:
  garage:
    port: 8890
    driver: onvif
    url: http://192.168.1.50/onvif/device_service
    ptz_url: http://192.168.1.50/onvif/ptz_service
    profile: PROFILE_000
    auth: none
    capabilities:
      relative: false
      absolute: false
      presets: false
    calibration:
      pan_seconds_per_fov: 1.0
      tilt_seconds_per_fov: 1.0
      pan_units_per_second: 0.25
      tilt_units_per_second: 0.15
```

```bash
uv run ptz-bridge serve -c config.yaml
```

Frigate:

```yaml
cameras:
  garage:
    onvif:
      host: 192.168.1.10   # the bridge host, not the camera
      port: 8890
      autotracking:
        enabled: true
        track: [person, car]
        required_zones: [garage_driveway]
        return_preset: home
```

Run through Docker Compose:

```bash
docker compose -f examples/docker-compose.yaml up -d
```

## Container image

Published to GHCR as `ghcr.io/<owner>/ptz-bridge` on pushes to `main` and on
`v*` tags, for `linux/amd64` and `linux/arm64`. Replace `<owner>` with the
GitHub account or organization that owns the repository.

```bash
docker pull ghcr.io/<owner>/ptz-bridge:latest
```

The first publish may create a private package; set its visibility to public
under the repository's package settings.

## Security

The bridge is LAN-only. It speaks plain HTTP. Do not expose it to the internet.
Put camera credentials in environment variables or Docker secrets, never in the
committed config.

## License

MIT. See [LICENSE](LICENSE).
