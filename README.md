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

```text
Frigate ──ONVIF/FOV──> ptz-bridge ──> backend adapter ──> camera
                         │
                         ├─ FOV translation
                         ├─ MoveStatus emulation
                         ├─ virtual presets
                         ├─ calibration
                         └─ optional visual homing
```

Frigate needs no patches and no plugins (it has no plugin system). Point its
`onvif.host` and `onvif.port` at the bridge.

## Backends

| Backend | Used for | Moves | Presets |
| --- | --- | --- | --- |
| `onvif` | ONVIF, Xiongmai, Fullhan, Tapo, Dahua | continuous/relative/absolute | pass-through |
| `foscam` | Foscam CGI (`CGIProxy.fcgi`) | continuous | real or virtual |
| `dvrip` | Xiongmai DVRIP/Sofia on TCP 34567 | start/stop pulses | virtual |
| `hi3510` | HiSilicon hi3510 CGI (`ptzctrl.cgi`) | continuous | home only |
| `fake` | tests | simulated | virtual |

Backends are small classes. Adding a camera protocol means adding one backend,
not touching the ONVIF server.

Some cameras expose a working digital zoom only through their vendor P2P
channel. The `onvif` backend can optionally send GooLink zoom steps while
leaving pan/tilt on ONVIF. See [configuration](docs/configuration.md#goolink-zoom).

## Status

Working: ONVIF façade, FOV translation, `MoveStatus`, virtual presets, ONVIF,
Foscam, DVRIP, and GooLink zoom. Tested against Frigate 0.18 with a Fullhan
garage PTZ, a Foscam R2, and a Xiongmai door camera.

## Quick start

```yaml
# config.yaml
server:
  host: 0.0.0.0
  log_level: info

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
semver tags (`v1.2.3`), for `linux/amd64` and `linux/arm64`. Replace `<owner>`
with the GitHub account or organization that owns the repository.

```bash
docker pull ghcr.io/<owner>/ptz-bridge:latest
```

The first publish may create a private package; set its visibility to public
under the repository's package settings.

## Logging

The bridge logs to stderr with `error`, `warning`, `info`, `debug`, and `trace`
levels. Set `server.log_level`, `--log-level`, or `LOG_LEVEL`:

```bash
LOG_LEVEL=debug ptz-bridge serve -c config.yaml
```

Credentials, WSSE headers, GooLink login frames, and Foscam CGI URLs are never
logged. See [docs/logging.md](docs/logging.md).

## Documentation

- [Configuration reference](docs/configuration.md)
- [Logging](docs/logging.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Backend architecture](docs/architecture.md)
- [Writing a backend](docs/backends.md)

## Security

The bridge is LAN-only. It speaks plain HTTP. Do not expose it to the internet.
Put camera credentials in environment variables or Docker secrets, never in the
committed config. GooLink login frames are credentials too; store them in a
Docker secret. See [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
