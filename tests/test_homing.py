from __future__ import annotations

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from ptz_bridge.config import HomingConfig  # noqa: E402
from ptz_bridge.homing import Homer, HomingError  # noqa: E402


class FakeMover:
    def __init__(self) -> None:
        self.moves: list[tuple[float, float]] = []

    async def move_fov(self, dx: float, dy: float) -> None:
        self.moves.append((dx, dy))


def make_image(seed: int = 0, size: tuple[int, int] = (480, 960)) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = (rng.random(size) * 255).astype(np.uint8)
    return cv2.GaussianBlur(image, (15, 15), 0)


def make_homer(tmp_path, reference: np.ndarray) -> Homer:
    path = tmp_path / "reference.png"
    cv2.imwrite(str(path), reference)
    config = HomingConfig(references=[str(path)], snapshot_url="http://example.invalid")
    homer = Homer("test", config, FakeMover())
    homer.load()
    return homer


def test_shift_is_measured(tmp_path) -> None:
    reference = make_image()
    homer = make_homer(tmp_path, reference)
    shifted = cv2.warpAffine(
        reference,
        np.float32([[1, 0, 24], [0, 1, -12]]),
        (reference.shape[1], reference.shape[0]),
        borderMode=cv2.BORDER_REPLICATE,
    )

    dx, dy, score = homer._shift(
        homer._reference_for((960, 480)),
        homer._prepare(shifted),
    )

    assert dx == pytest.approx(24, abs=1.0)
    assert dy == pytest.approx(-12, abs=1.0)
    assert score > 0.5


def test_fov_offset_signs() -> None:
    assert Homer.fov_offset(480, 0, 960, 480) == pytest.approx((1.0, 0.0))
    assert Homer.fov_offset(0, -240, 960, 480) == pytest.approx((0.0, 1.0))
    assert Homer.fov_offset(-480, 240, 960, 480) == pytest.approx((-1.0, -1.0))


def test_reference_missing_raises(tmp_path) -> None:
    config = HomingConfig(
        references=[str(tmp_path / "missing.png")],
        snapshot_url="http://example.invalid",
    )
    homer = Homer("test", config, FakeMover())

    with pytest.raises(HomingError):
        homer.load()


def shift_image(image: np.ndarray, dx: int, dy: int) -> np.ndarray:
    return cv2.warpAffine(
        image,
        np.float32([[1, 0, dx], [0, 1, dy]]),
        (image.shape[1], image.shape[0]),
        borderMode=cv2.BORDER_REPLICATE,
    )


@pytest.mark.asyncio
async def test_home_moves_toward_reference(tmp_path) -> None:
    reference = make_image(seed=3)
    path = tmp_path / "reference.png"
    cv2.imwrite(str(path), reference)
    config = HomingConfig(
        references=[str(path)],
        snapshot_url="http://example.invalid",
        settle=0.0,
        threshold=0.3,
        tolerance=4.0,
    )
    mover = FakeMover()

    class FakeHomer(Homer):
        def __init__(self, frames):
            super().__init__("test", config, mover)
            self.frames = frames
            self.load()

        async def _fetch(self):
            return self.frames.pop(0)

    homer = FakeHomer([shift_image(reference, 96, 0), reference.copy()])

    assert await homer.home() is True
    assert mover.moves[0] == pytest.approx((0.2, 0.0), abs=1e-3)


def test_best_reference_is_used(tmp_path) -> None:
    reference = make_image(seed=5)
    other = make_image(seed=9)
    first = tmp_path / "one.png"
    second = tmp_path / "two.png"
    cv2.imwrite(str(first), other)
    cv2.imwrite(str(second), reference)
    config = HomingConfig(
        references=[str(first), str(second)],
        snapshot_url="http://example.invalid",
    )
    homer = Homer("test", config, FakeMover())
    homer.load()

    shifted = shift_image(reference, 48, 0)
    dx, dy, score = homer._shift(
        homer._reference_for((960, 480)),
        homer._prepare(shifted),
    )

    assert dx == pytest.approx(48, abs=1.0)
    assert score > 0.5


def test_marker_measures_shift(tmp_path) -> None:
    reference = make_image(seed=7)
    path = tmp_path / "reference.png"
    cv2.imwrite(str(path), reference)
    config = HomingConfig(
        references=[str(path)],
        snapshot_url="http://example.invalid",
        marker=[0.55, 0.35, 0.12, 0.12],
    )
    homer = Homer("test", config, FakeMover())
    homer.load()

    shifted = shift_image(reference, 36, -18)
    dx, dy, score = homer._measure(
        homer._reference_for((960, 480)),
        homer._prepare(shifted),
    )

    assert dx == pytest.approx(36, abs=1.0)
    assert dy == pytest.approx(-18, abs=1.0)
    assert score > 0.5


@pytest.mark.asyncio
async def test_refresh_writes_reference(tmp_path, monkeypatch) -> None:
    reference = make_image(seed=11)
    path = tmp_path / "reference.jpg"
    cv2.imwrite(str(path), reference)
    config = HomingConfig(
        references=[str(path)],
        snapshot_url="http://example.invalid",
        refresh_score=0.5,
    )
    homer = Homer("test", config, FakeMover())
    homer.load()

    calls = []
    monkeypatch.setattr(
        "ptz_bridge.homing.cv2.imwrite", lambda p, img, *a: calls.append(p) or True
    )

    async def fake_fetch():
        return make_image(seed=12)

    monkeypatch.setattr(homer, "_fetch", fake_fetch)

    await homer._refresh(0.9)
    assert calls == [str(path)]

    calls.clear()
    await homer._refresh(0.2)
    assert calls == []
