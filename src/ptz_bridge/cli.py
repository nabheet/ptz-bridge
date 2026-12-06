from __future__ import annotations

import argparse
import asyncio

from .config import load_config
from .onvif.server import Bridge


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ptz-bridge")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the bridge")
    serve.add_argument("-c", "--config", required=True)

    check = sub.add_parser("check", help="validate and print the config")
    check.add_argument("-c", "--config", required=True)

    args = parser.parse_args(argv)
    if args.command == "check":
        config = load_config(args.config)
        for camera in config.cameras:
            print(f"{camera.name}: {camera.driver} port={camera.port} url={camera.url}")
        return

    config = load_config(args.config)
    try:
        asyncio.run(Bridge(config).run_forever())
    except KeyboardInterrupt:
        pass
