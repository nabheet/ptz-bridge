from __future__ import annotations

import asyncio
import logging
import math

from .backend.base import Backend, Unsupported
from .config import CalibrationConfig
from .logging import trace
from .models import PtzStatus

logger = logging.getLogger(__name__)


class Mover:
    """Turns Frigate's FOV moves into camera-specific motion.

    One move at a time. A new move cancels the previous one and stops the
    camera before starting.
    """

    def __init__(self, backend: Backend, calibration: CalibrationConfig) -> None:
        self.backend = backend
        self.calibration = calibration
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._moving = False
        self._home: tuple[float, float] | None = None
        self._pan_seconds = 0.0
        self._tilt_seconds = 0.0
        self.zoom_position = 0.0

    @property
    def moving(self) -> bool:
        return self._moving

    async def continuous(self, vx: float, vy: float, timeout: float | None = None) -> None:
        scale = self.calibration.continuous_scale
        vx, vy = self._orient(vx * scale, vy * scale)
        if self.calibration.manual_seconds > 0:
            limit = self.calibration.manual_seconds
            timeout = limit if timeout is None else min(timeout, limit)
        logger.debug("continuous move vx=%.3f vy=%.3f timeout=%s", vx, vy, timeout)
        await self._cancel()
        self._moving = True
        await self.backend.continuous_move(vx, vy)
        if timeout is not None and timeout > 0:
            self._task = asyncio.create_task(self._stop_after(timeout))

    async def stop(self) -> None:
        await self._cancel()

    async def move_fov(self, dx: float, dy: float) -> None:
        """Move by FOV units. 1.0 means half a frame."""
        if math.isclose(dx, 0.0, abs_tol=1e-6) and math.isclose(dy, 0.0, abs_tol=1e-6):
            return
        logger.debug("FOV move dx=%.4f dy=%.4f", dx, dy)
        async with self._lock:
            if abs(dx) > 1e-6:
                await self._pulse(
                    math.copysign(1.0, dx),
                    0.0,
                    abs(dx) * self.calibration.pan_seconds_per_fov,
                )
            if abs(dy) > 1e-6:
                await self._pulse(
                    0.0,
                    math.copysign(1.0, dy),
                    abs(dy) * self.calibration.tilt_seconds_per_fov,
                )
            self._pan_seconds += dx * self.calibration.pan_seconds_per_fov
            self._tilt_seconds += dy * self.calibration.tilt_seconds_per_fov

    async def relative_zoom(self, dz: float) -> None:
        """Zoom by a fraction of the full range (-1 to 1)."""
        if math.isclose(dz, 0.0, abs_tol=1e-6):
            return
        method = getattr(self.backend, "continuous_zoom", None)
        if method is None:
            raise Unsupported("backend does not support zoom")
        seconds = abs(dz) * self.calibration.zoom_seconds_per_range
        logger.debug("relative zoom dz=%.4f seconds=%.2f", dz, seconds)
        async with self._lock:
            await method(math.copysign(1.0, dz))
            try:
                await asyncio.sleep(seconds)
            finally:
                await self.backend.stop()
            self.zoom_position = min(1.0, max(0.0, self.zoom_position + dz))

    async def reset_zoom(self) -> None:
        """Return to the widest zoom before homing."""
        method = getattr(self.backend, "continuous_zoom", None)
        if method is None:
            self.zoom_position = 0.0
            return
        logger.debug("resetting zoom from %.2f", self.zoom_position)
        async with self._lock:
            await method(-1.0)
            try:
                await asyncio.sleep(self.calibration.zoom_seconds_per_range)
            finally:
                await self.backend.stop()
            self.zoom_position = 0.0

    async def move_generic(self, dx: float, dy: float) -> None:
        """Move by generic ONVIF units (-1..1)."""
        if math.isclose(dx, 0.0, abs_tol=1e-6) and math.isclose(dy, 0.0, abs_tol=1e-6):
            return
        logger.debug("generic move dx=%.4f dy=%.4f", dx, dy)
        async with self._lock:
            if abs(dx) > 1e-6:
                await self._pulse(
                    math.copysign(1.0, dx),
                    0.0,
                    abs(dx) / max(self.calibration.pan_units_per_second, 1e-6),
                )
            if abs(dy) > 1e-6:
                await self._pulse(
                    0.0,
                    math.copysign(1.0, dy),
                    abs(dy) / max(self.calibration.tilt_units_per_second, 1e-6),
                )
            self._pan_seconds += dx / max(self.calibration.pan_units_per_second, 1e-6)
            self._tilt_seconds += dy / max(self.calibration.tilt_units_per_second, 1e-6)

    async def move_home(self) -> None:
        """Return to where the camera was when this session started.

        Used for cameras with no position readout: every move is tracked as
        time spent moving, and home is the position at the first command.
        """
        if self._home is None:
            status = await self.backend.get_status()
            if status.pan is not None and status.tilt is not None:
                self._home = (status.pan, status.tilt)
            else:
                self._home = (0.0, 0.0)
        dx = -self._pan_seconds * self.calibration.pan_units_per_second
        dy = -self._tilt_seconds * self.calibration.tilt_units_per_second
        logger.debug("returning home dx=%.4f dy=%.4f", dx, dy)
        await self.move_generic(dx, dy)

    async def move_to(self, target: PtzStatus) -> None:
        if self.backend.capabilities.absolute:
            if target.pan is None or target.tilt is None:
                raise Unsupported("preset has no position")
            logger.debug("absolute move to %.3f,%.3f", target.pan, target.tilt)
            await self.backend.absolute_move(target.pan, target.tilt)
            return
        current = await self.backend.get_status()
        if current.pan is None or current.tilt is None:
            raise Unsupported("camera does not report a position")
        if target.pan is None or target.tilt is None:
            raise Unsupported("preset has no position")
        await self.move_generic(target.pan - current.pan, target.tilt - current.tilt)

    def _orient(self, vx: float, vy: float) -> tuple[float, float]:
        if self.calibration.invert_pan:
            vx = -vx
        if self.calibration.invert_tilt:
            vy = -vy
        return vx, vy

    async def _pulse(self, vx: float, vy: float, seconds: float) -> None:
        if seconds <= 0.01:
            trace(logger, "skip pulse vx=%.3f vy=%.3f seconds=%.3f", vx, vy, seconds)
            return
        seconds = max(0.0, seconds - self.calibration.latency)
        if self.calibration.min_pulse > 0.0:
            seconds = max(seconds, self.calibration.min_pulse)
        if seconds <= 0.01:
            trace(logger, "skip pulse vx=%.3f vy=%.3f seconds=%.3f", vx, vy, seconds)
            return
        vx, vy = self._orient(vx, vy)
        trace(logger, "pulse vx=%.3f vy=%.3f seconds=%.3f", vx, vy, seconds)
        await self._cancel()
        self._moving = True
        await self.backend.continuous_move(vx, vy)
        try:
            await asyncio.sleep(seconds)
        finally:
            await self.backend.stop()
            self._moving = False

    async def _cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None
        try:
            await self.backend.stop()
        finally:
            self._moving = False

    async def _stop_after(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        self._task = None
        try:
            await self.backend.stop()
        finally:
            self._moving = False
