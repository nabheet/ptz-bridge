from __future__ import annotations

import logging
import os

TRACE = 5
logging.addLevelName(TRACE, "TRACE")

LOG_LEVELS = {
    "critical": logging.CRITICAL,
    "error": logging.ERROR,
    "warning": logging.WARNING,
    "info": logging.INFO,
    "debug": logging.DEBUG,
    "trace": TRACE,
}


def trace(logger: logging.Logger, message: str, *args: object, **kwargs: object) -> None:
    """Log at the custom TRACE level when it is enabled."""
    if logger.isEnabledFor(TRACE):
        logger.log(TRACE, message, *args, **kwargs)


def configure_logging(level: str | int | None = None) -> None:
    """Configure process-wide logging.

    ``level`` may be a name (error/warning/info/debug/trace) or a numeric
    logging level. ``LOG_LEVEL`` is used when no level is passed.
    """
    if isinstance(level, int):
        value = level
    else:
        name = str(level or os.environ.get("LOG_LEVEL") or "INFO").upper()
        value = LOG_LEVELS.get(name.lower(), logging.INFO)
    logging.basicConfig(
        level=value,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        force=True,
    )
    # httpx logs full request URLs, which can contain camera credentials.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
