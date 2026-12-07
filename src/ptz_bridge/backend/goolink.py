from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..logging import trace
from .base import BackendError

logger = logging.getLogger(__name__)

KEEPALIVE = bytes.fromhex("0000000c000000003100040000000000")
ZOOM_IN = bytes.fromhex(
    "000000200000000033001800000000000106100001000000000000000000000000000000"
)
ZOOM_OUT = bytes.fromhex(
    "000000200000000033001800000000000105100001000000000000000000000000000000"
)
ZOOM_STOP = bytes.fromhex(
    "000000200000000033001800000000000100100004000000000000000000000000000000"
)


class GoolinkClient:
    """Neye3C / GooLink local zoom control.

    The camera's ONVIF zoom is a stub, but its GooLink control channel on TCP
    30000 accepts discrete zoom steps.  A stored login frame gets us a session;
    repeated steps then behave like a held zoom button.
    """

    def __init__(
        self,
        host: str,
        port: int,
        login_file: str,
        step_interval: float = 0.25,
    ) -> None:
        self.host = host
        self.port = port
        self.login_file = login_file
        self.step_interval = max(0.05, step_interval)
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._keepalive: asyncio.Task | None = None
        self._drain: asyncio.Task | None = None
        self._zoom_task: asyncio.Task | None = None

    async def _ensure_connected(self) -> None:
        if (
            self._writer is not None
            and not self._writer.is_closing()
            and self._reader is not None
            and not self._reader.at_eof()
        ):
            return
        await self.close()
        try:
            login = Path(self.login_file).read_bytes()
        except OSError as error:
            raise BackendError(f"cannot read GooLink login: {error}") from error
        reader, writer = await asyncio.open_connection(self.host, self.port)
        writer.write(login)
        await writer.drain()
        try:
            reply = await asyncio.wait_for(reader.read(1024), timeout=5)
        except TimeoutError as error:
            writer.close()
            raise BackendError("GooLink login timed out") from error
        if len(reply) < 16:
            writer.close()
            logger.warning("GooLink login failed at %s:%d", self.host, self.port)
            raise BackendError("GooLink login failed")
        self._reader = reader
        self._writer = writer
        logger.info("GooLink connected to %s:%d", self.host, self.port)
        self._keepalive = asyncio.create_task(self._keepalive_loop())
        self._drain = asyncio.create_task(self._drain_loop())

    async def _keepalive_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(5)
                if self._writer is not None:
                    trace(logger, "GooLink keepalive")
                    self._writer.write(KEEPALIVE)
                    await self._writer.drain()
        except (asyncio.CancelledError, OSError):
            return

    async def _drain_loop(self) -> None:
        try:
            while True:
                data = await self._reader.read(4096)
                if not data:
                    break
        except (asyncio.CancelledError, OSError):
            return

    async def start_zoom(self, direction: float) -> None:
        logger.debug("GooLink zoom %s", "in" if direction > 0 else "out")
        await self._ensure_connected()
        if self._zoom_task is not None:
            self._zoom_task.cancel()
        self._zoom_task = asyncio.create_task(self._zoom_loop(direction))

    async def _zoom_loop(self, direction: float) -> None:
        command = ZOOM_IN if direction > 0 else ZOOM_OUT
        try:
            while True:
                if self._writer is None:
                    await self._ensure_connected()
                trace(logger, "GooLink zoom step")
                self._writer.write(command)
                await self._writer.drain()
                await asyncio.sleep(self.step_interval)
        except (asyncio.CancelledError, OSError):
            return

    async def stop_zoom(self) -> None:
        if self._zoom_task is not None:
            logger.debug("GooLink zoom stop")
            self._zoom_task.cancel()
            self._zoom_task = None
        if self._writer is not None:
            try:
                self._writer.write(ZOOM_STOP)
                await self._writer.drain()
            except OSError:
                pass

    async def close(self) -> None:
        await self.stop_zoom()
        for task in (self._keepalive, self._drain):
            if task is not None:
                task.cancel()
        self._keepalive = self._drain = None
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except OSError:
                pass
        self._reader = self._writer = None
