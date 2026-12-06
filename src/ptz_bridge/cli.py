from __future__ import annotations

import argparse
import asyncio
import logging
import os

from . import __version__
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

    logger.info(
        "starting ptz-bridge %s with %d camera(s)",
        __version__,
        len(config.cameras),
    )
    try:
        asyncio.run(Bridge(config).run_forever())
    except KeyboardInterrupt:
        pass
