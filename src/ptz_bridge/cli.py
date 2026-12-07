from __future__ import annotations

import argparse
import asyncio
import logging
import os

from . import __version__, homing
from .config import load_config
from .logging import configure_logging
from .onvif.server import Bridge

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ptz-bridge")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the bridge")
    serve.add_argument("-c", "--config", required=True)
    serve.add_argument(
        "--log-level",
        choices=("critical", "error", "warning", "info", "debug", "trace"),
        help="override the configured log level",
    )

    check = sub.add_parser("check", help="validate and print the config")
    check.add_argument("-c", "--config", required=True)
    check.add_argument(
        "--log-level",
        choices=("critical", "error", "warning", "info", "debug", "trace"),
        help="override the configured log level",
    )

    home = sub.add_parser("home", help="manage the visual homing reference")
    home_sub = home.add_subparsers(dest="home_command", required=True)
    capture = home_sub.add_parser("capture", help="save the current frame as home")
    capture.add_argument("-c", "--config", required=True)
    capture.add_argument("--camera", required=True)
    capture.add_argument("--output", help="path to write instead of the first reference")
    capture.add_argument(
        "--log-level",
        choices=("critical", "error", "warning", "info", "debug", "trace"),
        help="override the configured log level",
    )

    args = parser.parse_args(argv)
    config = load_config(args.config)
    configure_logging(
        args.log_level or os.environ.get("LOG_LEVEL") or config.log_level
    )

    if args.command == "check":
        for camera in config.cameras:
            print(
                f"{camera.name}: driver={camera.driver} port={camera.port} "
                f"zoom={'yes' if camera.capabilities.zoom else 'no'}"
            )
        return

    if args.command == "home":
        camera = next((item for item in config.cameras if item.name == args.camera), None)
        if camera is None:
            parser.error(f"unknown camera {args.camera}")
        if camera.homing is None:
            parser.error(f"camera {args.camera} has no homing config")
        data = asyncio.run(homing.capture(camera.homing))
        target = args.output or camera.homing.references[0]
        homing.save_reference(target, data)
        print(f"saved {len(data)} bytes to {target}")
        return

    logger.info(
        "starting ptz-bridge %s with %d camera(s)",
        __version__,
        len(config.cameras),
    )
    try:
        asyncio.run(Bridge(config).run_forever())
    except KeyboardInterrupt:
        pass
