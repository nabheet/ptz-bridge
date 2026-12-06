# Security Policy

## Scope

`ptz-bridge` is designed for a trusted local network. It speaks plain HTTP and
does not provide authentication in front of the ONVIF endpoints. Do not expose
it to the internet.

## Reporting a vulnerability

Report security issues privately to the repository owner rather than opening a
public issue. Include:

- affected version or commit
- a description of the issue
- reproduction steps, if safe to share

Do not include camera passwords, login captures, or other credentials in a
report.

## Credentials

- Store camera passwords in environment variables or files, never in committed
  YAML.
- GooLink login frames are credentials and belong in a Docker secret.
- Bridge logs must never contain passwords, WSSE headers, GooLink login frames,
  or Foscam CGI URLs.
