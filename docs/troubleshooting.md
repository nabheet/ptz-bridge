# Troubleshooting

## Frigate says the ONVIF connection failed

Check the bridge log at `debug`:

```bash
LOG_LEVEL=debug ptz-bridge serve -c config.yaml
```

Common causes:

- **Authentication**: some ONVIF clients require non-empty username and password
  strings even when the bridge ignores them. Set both in Frigate's `onvif` block.
- **MoveStatus**: the bridge advertises `MoveStatus="true"`; if a client still
  rejects it, check `GetServiceCapabilities` against the camera.
- **FOV support**: Frigate needs `TranslationSpaceFov` and a working `GetStatus`.
  The bridge supplies both, including a zero position for cameras without a
  position readout.

## Autotracking does not move the camera

Frigate autotracking is enabled per camera:

```yaml
onvif:
  autotracking:
    enabled: true
    track: [person, car]
    required_zones: [garage_driveway]
    return_preset: home
```

Then:

1. Set the bridge to `debug` and check that `FOV move` entries arrive when an
   object is in the required zone.
2. If moves arrive but the image does not change, the pulse is too short. Set
   `calibration.min_pulse` to the shortest pulse the camera reacts to
   (0.05–0.1 s usually), or lower `calibration.latency`.
3. If the camera moves the wrong way, set `calibration.invert_pan` or
   `calibration.invert_tilt`. Fix this first: autotracking against an inverted
   axis drives the object further away and keeps commanding the same direction.
4. If the camera overshoots or oscillates, adjust
   `pan_seconds_per_fov` / `tilt_seconds_per_fov`.
5. Cameras without position feedback are open-loop; expect approximate returns
   to `home`.

## Home returns to the wrong view

Cameras without position feedback dead-reckon `home` from the position at
bridge start, so the return point drifts and resets on every restart. Configure
[visual homing](configuration.md#visual-homing):

- `references` must contain frames captured at the view you want back. Add an
  IR frame for night; the best match wins.
- `snapshot_url` must return the live frame, for example
  `http://f:5000/api/garage/latest.jpg`.
- Check the bridge log for `homing start` / `homing iteration` lines at `debug`.
- If the log says `did not reach the reference view`, the camera is too far off,
  the zoom differs from the reference, or the scene changed too much (season,
  lighting). Re-capture the reference or raise `search_reach`.

The reference and the live frame must have the same zoom. Homing does not
change zoom.

## Zoom does not work

- Confirm the camera actually supports zoom. Many cameras advertise ONVIF zoom
  spaces that do nothing.
- For a GooLink camera, set `capabilities.zoom: true`, configure the `goolink`
  block, and mount the login secret.
- Check Frigate's `/api/<camera>/ptz/info`; `zoom` must appear in `features`.
- Use `trace` logging to see individual GooLink zoom steps and pulses.

## Presets or home do not return

- If the camera has real presets, use them (`capabilities.presets: true`).
- Without real presets, the bridge stores virtual presets in `state_path` and
  dead-reckons `home` from moves made in the current session. A bridge restart
  redefines `home` as the current position.

## Virtual presets disappear

Set `state_path` to a persistent location (for example `/state/camera.json`).
Without it, virtual presets live only in memory.
