from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import httpx

from .config import HomingConfig
from .logging import trace

logger = logging.getLogger(__name__)

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - exercised only without the extra
    cv2 = None
    np = None


class HomingError(Exception):
    pass


def available() -> bool:
    return cv2 is not None and np is not None


class Homer:
    """Return a camera to a known view by matching frames against a reference.

    The camera has no position feedback, so "home" is defined by an image
    captured at the desired view. Each iteration measures the translation
    between the live frame and the reference, converts it to FOV units and
    moves. The loop is closed-loop, so a poor calibration only costs extra
    iterations.
    """

    def __init__(self, name: str, config: HomingConfig, mover) -> None:
        self.name = name
        self.config = config
        self.mover = mover
        self._originals: list[np.ndarray] = []
        self._references: list[np.ndarray] | None = None
        self._reference_size: tuple[int, int] | None = None

    def load(self) -> None:
        if cv2 is None:
            raise HomingError("opencv is not installed; install the homing extra")
        if not self.config.references:
            raise HomingError("no reference frames configured")
        for path in self.config.references:
            image = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
            if image is None:
                raise HomingError(f"cannot read reference frame {path}")
            self._originals.append(image)
            logger.info(
                "camera %s homing reference %s (%dx%d)",
                self.name,
                path,
                image.shape[1],
                image.shape[0],
            )

    async def home(self) -> bool:
        if not self._originals:
            self.load()
        assert self._originals

        current = self._prepare(await self._fetch())
        height, width = current.shape[:2]
        references = self._reference_for((width, height))

        dx, dy, score = self._measure(references, current)
        logger.debug(
            "camera %s homing start shift=(%.1f,%.1f) score=%.3f",
            self.name,
            dx,
            dy,
            score,
        )

        if score < self.config.threshold:
            score = await self._sweep(references, score)
            current = self._prepare(await self._fetch())

        for iteration in range(self.config.max_iterations):
            if iteration:
                current = self._prepare(await self._fetch())
            dx, dy, score = self._measure(references, current)
            within = abs(dx) <= self.config.tolerance and abs(dy) <= self.config.tolerance
            logger.debug(
                "camera %s homing iteration %d shift=(%.1f,%.1f) score=%.3f",
                self.name,
                iteration,
                dx,
                dy,
                score,
            )
            if within and score >= self.config.threshold:
                logger.info("camera %s homed (shift %.1f,%.1f)", self.name, dx, dy)
                await self._refresh(score)
                return True
            floor = (
                self.config.marker_threshold
                if self.config.marker
                else self.config.threshold
            )
            if score < floor:
                break
            limit = self.config.max_step
            dx_fov, dy_fov = self.fov_offset(dx, dy, width, height)
            dx_fov = max(-limit, min(limit, dx_fov))
            dy_fov = max(-limit, min(limit, dy_fov))
            await self.mover.move_fov(dx_fov, dy_fov)
            await asyncio.sleep(self.config.settle)

        logger.warning(
            "camera %s did not reach the reference view (shift %.1f,%.1f score %.3f)",
            self.name,
            dx,
            dy,
            score,
        )
        return False

    async def _sweep(self, references: list[np.ndarray], score: float) -> float:
        """Search pan, then tilt, until the reference is recognised."""
        if self.config.search_reach <= 0:
            return score
        score = await self._pan_sweep(references, score)
        if score >= self.config.threshold:
            return score
        return await self._tilt_sweep(references, score)

    async def _pan_sweep(self, references: list[np.ndarray], score: float) -> float:
        step = self.config.search_step
        reach = self.config.search_reach
        offsets: list[float] = []
        value = step
        while value <= reach + 1e-6:
            offsets.extend([value, -value])
            value += step

        applied = 0.0
        best_score = score
        best_offset = 0.0
        for offset in offsets:
            await self.mover.move_fov(offset - applied, 0.0)
            applied = offset
            await asyncio.sleep(self.config.settle)
            frame = self._prepare(await self._fetch())
            _, _, candidate = self._measure(references, frame)
            trace(
                logger,
                "camera %s homing sweep offset=%.2f score=%.3f",
                self.name,
                offset,
                candidate,
            )
            if candidate > best_score:
                best_score = candidate
                best_offset = offset
            if candidate >= self.config.threshold:
                break

        if applied != best_offset:
            await self.mover.move_fov(best_offset - applied, 0.0)
            await asyncio.sleep(self.config.settle)
        logger.debug(
            "camera %s homing pan sweep best offset=%.2f score=%.3f",
            self.name,
            best_offset,
            best_score,
        )
        return best_score

    async def _tilt_sweep(self, references: list[np.ndarray], score: float) -> float:
        step = self.config.search_tilt_step
        reach = self.config.search_tilt_reach
        offsets: list[float] = []
        value = step
        while value <= reach + 1e-6:
            offsets.extend([value, -value])
            value += step

        applied = 0.0
        best_score = score
        best_offset = 0.0
        for offset in offsets:
            await self.mover.move_fov(0.0, offset - applied)
            applied = offset
            await asyncio.sleep(self.config.settle)
            frame = self._prepare(await self._fetch())
            _, _, candidate = self._measure(references, frame)
            trace(
                logger,
                "camera %s homing tilt sweep offset=%.2f score=%.3f",
                self.name,
                offset,
                candidate,
            )
            if candidate > best_score:
                best_score = candidate
                best_offset = offset
            if candidate >= self.config.threshold:
                break

        if applied != best_offset:
            await self.mover.move_fov(0.0, best_offset - applied)
            await asyncio.sleep(self.config.settle)
        logger.debug(
            "camera %s homing tilt sweep best offset=%.2f score=%.3f",
            self.name,
            best_offset,
            best_score,
        )
        return best_score

    async def _refresh(self, score: float) -> None:
        if not self.config.refresh or score < self.config.refresh_score:
            return
        path = self.config.references[0]
        try:
            image = await self._fetch()
            if cv2.imwrite(path, image, [cv2.IMWRITE_JPEG_QUALITY, 92]):
                logger.info("camera %s refreshed homing reference %s", self.name, path)
            else:
                logger.warning("camera %s could not write homing reference %s", self.name, path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("camera %s could not refresh homing reference: %s", self.name, exc)

    async def _fetch(self) -> np.ndarray:
        async with httpx.AsyncClient(timeout=self.config.timeout) as client:
            response = await client.get(self.config.snapshot_url)
            response.raise_for_status()
        data = np.frombuffer(response.content, np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise HomingError(f"camera {self.name}: snapshot is not an image")
        return image

    def _measure(
        self, references: list[np.ndarray], current: np.ndarray
    ) -> tuple[float, float, float]:
        if self.config.marker:
            dx, dy, score = self._marker_measure(current)
            if score >= self.config.marker_threshold:
                return dx, dy, score
        return self._shift(references, current)

    def _marker_measure(self, current: np.ndarray) -> tuple[float, float, float]:
        assert self._originals
        height, width = current.shape[:2]
        reference = cv2.resize(self._originals[0], (width, height))
        x, y, marker_width, marker_height = self.config.marker
        x0 = int(x * width)
        y0 = int(y * height)
        x1 = int((x + marker_width) * width)
        y1 = int((y + marker_height) * height)
        template = self._edges(reference[y0:y1, x0:x1])
        result = cv2.matchTemplate(self._edges(current), template, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(result)
        return (
            float(location[0] - x0),
            float(location[1] - y0),
            float(score),
        )

    def _prepare(self, image: np.ndarray) -> np.ndarray:
        height, width = image.shape[:2]
        # Burned-in timestamps and labels would dominate the correlation.
        image = image.copy()
        top = int(height * self.config.mask_top)
        side = int(width * self.config.mask_width)
        image[:top, :side] = 0
        image[:top, width - side :] = 0
        if self.config.mask_bottom > 0:
            bottom = int(height * self.config.mask_bottom)
            bside = int(width * self.config.mask_bottom_width)
            image[height - bottom :, :bside] = 0
        return image

    def _reference_for(self, size: tuple[int, int]) -> list[np.ndarray]:
        if self._reference_size != size or self._references is None:
            self._reference_size = size
            self._references = [
                self._prepare(cv2.resize(image, size)) for image in self._originals
            ]
        return self._references

    @staticmethod
    def fov_offset(dx: float, dy: float, width: int, height: int) -> tuple[float, float]:
        """Convert an image translation to a FOV move.

        A shift of half the frame is one FOV unit. Positive dx means the scene
        moved right, so the camera pans right; positive dy means the scene moved
        down, so the camera tilts up.
        """
        return 2.0 * dx / width, -2.0 * dy / height

    @staticmethod
    def _edges(image: np.ndarray) -> np.ndarray:
        data = image.astype(np.float32)
        gx = cv2.Sobel(data, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(data, cv2.CV_32F, 0, 1, ksize=3)
        return cv2.magnitude(gx, gy)

    def _shift(
        self, references: list[np.ndarray], current: np.ndarray
    ) -> tuple[float, float, float]:
        best: tuple[float, float, float] | None = None
        for reference in references:
            dx, dy, score = self._correlate(reference, current)
            if best is None or score > best[2]:
                best = (dx, dy, score)
        assert best is not None
        return best

    @staticmethod
    def _correlate(
        reference: np.ndarray, current: np.ndarray
    ) -> tuple[float, float, float]:
        height, width = current.shape[:2]
        window = cv2.createHanningWindow((width, height), cv2.CV_32F)
        (dx, dy), response = cv2.phaseCorrelate(
            Homer._edges(reference), Homer._edges(current), window
        )
        return float(dx), float(dy), float(response)


async def capture(config: HomingConfig) -> bytes:
    """Fetch the current frame from a camera and return the raw image bytes."""
    async with httpx.AsyncClient(timeout=config.timeout) as client:
        response = await client.get(config.snapshot_url)
        response.raise_for_status()
    return response.content


def save_reference(path: str, data: bytes) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
