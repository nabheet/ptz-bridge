# Logging

`ptz-bridge` uses Python's standard `logging` module. All bridge logs go to
stderr, which Docker and systemd capture normally.

## Levels

| Level | Use |
| --- | --- |
| `error` | the bridge cannot continue |
| `warning` | a camera or operation failed, but the process continues |
| `info` | startup, listening ports, connections |
| `debug` | ONVIF operations, move vectors, zoom start/stop |
| `trace` | individual pulses, keepalives, and status polls |

`trace` is a custom level below `debug`.

## Configure

In `config.yaml`:

```yaml
server:
  log_level: info
```

Per run:

```bash
ptz-bridge serve -c config.yaml --log-level debug
```

Or with the environment:

```bash
LOG_LEVEL=trace ptz-bridge serve -c config.yaml
```

Precedence: `--log-level`, then `LOG_LEVEL`, then `server.log_level`, then
`info`.

## What is logged

- camera name, driver, listening host/port
- ONVIF operation names and HTTP status codes
- move vectors, zoom direction, pulse durations, home returns
- backend connection and login success/failure
- preset save, recall, and removal
- SOAP faults and backend errors

## What is never logged

- camera passwords, HTTP basic/digest credentials, or WSSE headers
- GooLink login frames
- Foscam CGI query strings (they contain `pwd=`)
- full camera configuration objects

Log at `debug` when diagnosing Frigate interaction, and `trace` when tuning
pulse timing or checking whether a small move was skipped.
