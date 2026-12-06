from __future__ import annotations

import logging

from ptz_bridge.logging import TRACE, configure_logging, trace


def test_trace_level(caplog) -> None:
    logger = logging.getLogger("ptz_bridge.test")
    caplog.set_level(TRACE, logger=logger.name)
    trace(logger, "hello %s", "world")
    assert "hello world" in caplog.text
    assert "TRACE" in caplog.text


def test_configure_logging_accepts_names_and_numbers() -> None:
    configure_logging("debug")
    assert logging.getLogger().level == logging.DEBUG
    configure_logging(logging.WARNING)
    assert logging.getLogger().level == logging.WARNING
