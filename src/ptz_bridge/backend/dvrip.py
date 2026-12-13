from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import struct
from contextlib import suppress
from urllib.parse import urlparse

from ..config import CameraConfig
from ..logging import trace
from ..models import Capabilities, Preset, PtzStatus
from ..registry import register
from .base import BackendError, Unsupported

logger = logging.getLogger(__name__)

HEADER = struct.Struct("<BB2xII2xHI")
MAX_REPLY = 1 << 20
MAX_ALIVE_SECONDS = 300.0
REQUEST_TIMEOUT = 10.0
CLOSE_TIMEOUT = 2.0
LOGIN = 1000
KEEPALIVE = 1006
PTZ = 1400


class DvripConnectionLost(BackendError):
    """The Sofia socket died; the client has already dropped it."""


def _code(value: object) -> str:
    """A bounded, single-line rendering of a device return code."""
    text = value if isinstance(value, int) else repr(value)
    text = str(text).replace("\r", " ").replace("\n", " ")
    return text if len(text) <= 24 else f"{text[:21]}..."


def _session_id(reply: dict) -> int:
    value = reply.get("SessionID")
    if not isinstance(value, str):
        raise BackendError(f"DVRIP login returned no session: {_code(value)}")
    try:
        session = int(value, 16)
    except ValueError as error:
        raise BackendError(f"DVRIP login returned a bad session: {_code(value)}") from error
    if not 0 < session <= 0xFFFFFFFF:
        raise BackendError(f"DVRIP login returned a bad session: {_code(value)}")
    return session


def _alive_seconds(reply: dict) -> float:
    try:
        seconds = float(reply.get("AliveInterval", 30))
    except (TypeError, ValueError):
        return 30.0
    if not math.isfinite(seconds):
        return 30.0
    return min(max(5.0, seconds), MAX_ALIVE_SECONDS)


def _reply_length(header: bytes) -> int:
    _, _, _, _, _, length = HEADER.unpack(header)
    if length > MAX_REPLY:
        raise BackendError(
            f"DVRIP reply length {length} exceeds the {MAX_REPLY} cap"
        )
    return length


def _parse_reply(data: bytes) -> dict:
    try:
        reply = json.loads(data)
    except (ValueError, RecursionError) as error:
        raise BackendError(f"DVRIP returned invalid JSON: {error}") from error
    if not isinstance(reply, dict):
        raise BackendError("DVRIP reply was not a JSON object")
    return reply


def sofia_hash(password: str) -> str:
    """Xiongmai's obfuscated MD5 password hash."""
    digest = hashlib.md5(password.encode()).digest()
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    return "".join(
        alphabet[sum(pair) % 62]
        for pair in zip(digest[::2], digest[1::2], strict=True)
    )


class DvripClient:
    """Minimal async Xiongmai DVRIP (Sofia) client for PTZ."""

    def __init__(self, host: str, port: int, username: str, password: str) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.session = 0
        self._number = 0
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()
        self._keepalive: asyncio.Task | None = None
        self._alive_interval = 30.0

    async def connect(self, *, keepalive: bool = True) -> None:
        async with self._lock:
            await self._close_socket()
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT):
                    self._reader, self._writer = await asyncio.open_connection(
                        self.host, self.port
                    )
                    reply = await self._request_locked(
                        LOGIN,
                        {
                            "EncryptType": "MD5",
                            "LoginType": "DVRIP-Web",
                            "PassWord": sofia_hash(self.password),
                            "UserName": self.username,
                        },
                    )
            except BaseException:
                await self._close_socket()
                raise
            if reply.get("Ret") != 100:
                await self._close_socket()
                raise BackendError(f"DVRIP login failed: {_code(reply.get('Ret'))}")
            try:
                session = _session_id(reply)
                interval = _alive_seconds(reply)
            except BackendError:
                await self._close_socket()
                raise
            self.session = session
            self._alive_interval = interval
        logger.info("DVRIP connected to %s:%d", self.host, self.port)
        if keepalive and self._keepalive is None:
            self._keepalive = asyncio.create_task(self._keepalive_loop())

    def _cancel_keepalive(self) -> None:
        task = self._keepalive
        if task is None or task is asyncio.current_task():
            return
        task.cancel()
        self._keepalive = None

    async def _close_socket(self) -> None:
        """Forget the socket so the next call dials again."""
        self._cancel_keepalive()
        writer = self._writer
        self._writer = None
        self._reader = None
        self.session = 0
        if writer is not None:
            writer.close()
            with suppress(Exception):
                async with asyncio.timeout(CLOSE_TIMEOUT):
                    await writer.wait_closed()

    async def close(self) -> None:
        await self._close_socket()

    async def _keepalive_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._alive_interval)
                await self._keepalive_once()
        except asyncio.CancelledError:
            return
        finally:
            if self._keepalive is asyncio.current_task():
                self._keepalive = None

    async def _keepalive_once(self) -> None:
        """One heartbeat; a dead or unusable socket is replaced."""
        trace(logger, "DVRIP keepalive")
        try:
            reply = await self._request(
                KEEPALIVE,
                {"Name": "KeepAlive", "SessionID": f"0x{self.session:08X}"},
            )
            if "Ret" in reply and reply["Ret"] != 100:
                raise BackendError(
                    f"DVRIP keepalive returned {_code(reply['Ret'])}"
                )
        except DvripConnectionLost as error:
            logger.warning(
                "DVRIP keepalive lost the connection (%s); reconnecting", error
            )
            await self._reconnect()
        except BackendError as error:
            # A reply that cannot be used leaves the session unusable too.
            logger.warning("DVRIP keepalive failed (%s); reconnecting", error)
            await self._close_socket()
            await self._reconnect()

    async def _reconnect(self) -> None:
        delay = 1.0
        while True:
            try:
                await self.connect(keepalive=False)
                logger.info("DVRIP reconnected to %s:%d", self.host, self.port)
                return
            except (OSError, BackendError) as error:
                logger.warning(
                    "DVRIP reconnect failed (%s); retrying in %.0fs", error, delay
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2.0, 30.0)

    async def _request(self, message: int, payload: dict) -> dict:
        async with self._lock:
            return await self._request_locked(message, payload)

    async def _request_locked(self, message: int, payload: dict) -> dict:
        if self._reader is None or self._writer is None:
            raise BackendError("DVRIP is not connected")
        if message != LOGIN:
            payload["SessionID"] = f"0x{self.session:08X}"
        body = json.dumps(payload, separators=(",", ":")).encode()
        self._number += 1
        header = HEADER.pack(
            255, 0, self.session, self._number, message, len(body) + 2
        )
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                self._writer.write(header + body + b"\x0a\x00")
                await self._writer.drain()
                reply_header = await self._reader.readexactly(HEADER.size)
                length = _reply_length(reply_header)
                data = await self._reader.readexactly(length)
        except (OSError, asyncio.IncompleteReadError, TimeoutError) as error:
            await self._close_socket()
            raise DvripConnectionLost(f"DVRIP connection lost: {error}") from error
        except BackendError:
            await self._close_socket()
            raise
        if data.endswith(b"\x0a\x00"):
            data = data[:-2]
        return _parse_reply(data)

    async def ptz(
        self, command: str, preset: int, step: int = 3, pattern: str = "Start"
    ) -> None:
        logger.debug(
            "DVRIP PTZ %s preset=%s step=%s pattern=%s",
            command,
            preset,
            step,
            pattern,
        )
        reply = await self._request(
            PTZ,
            {
                "Name": "OPPTZControl",
                "OPPTZControl": {
                    "Command": command,
                    "Parameter": {
                        "AUX": {"Number": 0, "Status": "On"},
                        "Channel": 0,
                        "MenuOpts": "Enter",
                        "Pattern": pattern,
                        "Preset": preset,
                        "Step": step,
                        "Tour": 0,
                    },
                },
            },
        )
        if reply.get("Ret") != 100:
            logger.warning("DVRIP PTZ %s failed: %s", command, _code(reply.get("Ret")))
            raise BackendError(f"DVRIP PTZ failed: {_code(reply.get('Ret'))}")

    async def goto_preset(self, token: str) -> None:
        await self.ptz("GotoPreset", int(token))


class DvripBackend:
    capabilities = Capabilities(
        relative=False, absolute=False, presets=False, zoom=False, position=False
    )

    def __init__(self, client: DvripClient, step: int = 3) -> None:
        self.client = client
        self.step = step
        self._direction: str | None = None
        self._moving = False

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        try:
            if self._direction is not None:
                # Shutting down mid-move must not leave the motor running.
                try:
                    await asyncio.wait_for(
                        self._send(
                            self._direction,
                            preset=-1,
                            step=self.step,
                            pattern="SetBegin",
                        ),
                        timeout=5.0,
                    )
                    self._direction = None
                except (TimeoutError, BackendError, OSError) as error:
                    logger.warning(
                        "DVRIP could not release the camera before closing: %s",
                        error,
                    )
        finally:
            await self.client.close()

    async def _ensure_connected(self) -> None:
        if self.client.session == 0:
            try:
                await self.client.connect()
            except OSError as error:
                raise BackendError(f"DVRIP connect failed: {error}") from error

    async def get_status(self) -> PtzStatus:
        return PtzStatus(moving=self._moving)

    async def _send(
        self, command: str, preset: int, step: int = 3, pattern: str = "Start"
    ) -> None:
        """Send one PTZ command, redialing once if the socket died."""
        await self._ensure_connected()
        try:
            await self.client.ptz(command, preset=preset, step=step, pattern=pattern)
        except DvripConnectionLost as error:
            logger.warning("DVRIP lost the connection (%s); retrying %s", error, command)
            try:
                await self.client.connect()
            except OSError as dial_error:
                raise BackendError(
                    f"DVRIP redial failed: {dial_error}"
                ) from dial_error
            await self.client.ptz(
                command, preset=preset, step=step, pattern=pattern
            )

    async def continuous_move(self, vx: float, vy: float) -> None:
        command = _direction(vx, vy)
        if command is None:
            await self.stop()
            return
        await self._send(command, preset=65535, step=self.step)
        self._direction = command
        self._moving = True

    async def stop(self) -> None:
        if self._direction is None:
            return
        # This firmware ignores a "Stop" pattern, and it ignores a release sent
        # with "Start"; "SetBegin" with preset -1 is what stops the motor. The
        # start stays on "Start", which is the pattern proven to move it.
        await self._send(
            self._direction, preset=-1, step=self.step, pattern="SetBegin"
        )
        self._direction = None
        self._moving = False

    async def relative_move(self, dx: float, dy: float) -> None:
        raise Unsupported("DVRIP has no relative move")

    async def absolute_move(self, x: float, y: float) -> None:
        raise Unsupported("DVRIP has no absolute move")

    async def get_presets(self) -> list[Preset]:
        return []

    async def set_preset(self, name: str) -> str:
        raise Unsupported("DVRIP presets are not managed by the bridge")

    async def goto_preset(self, token: str) -> None:
        await self._send("GotoPreset", preset=int(token))

    async def remove_preset(self, token: str) -> None:
        raise Unsupported("DVRIP presets are not managed by the bridge")


def _direction(vx: float, vy: float) -> str | None:
    if vx > 0.01 and vy > 0.01:
        return "DirectionRightUp"
    if vx < -0.01 and vy > 0.01:
        return "DirectionLeftUp"
    if vx > 0.01 and vy < -0.01:
        return "DirectionRightDown"
    if vx < -0.01 and vy < -0.01:
        return "DirectionLeftDown"
    if vx > 0.01:
        return "DirectionRight"
    if vx < -0.01:
        return "DirectionLeft"
    if vy > 0.01:
        return "DirectionUp"
    if vy < -0.01:
        return "DirectionDown"
    return None


def _address(url: str) -> tuple[str, int]:
    if "://" not in url:
        url = f"dvrip://{url}"
    parsed = urlparse(url)
    if not parsed.hostname:
        raise ValueError(f"invalid DVRIP url: {url}")
    return parsed.hostname, parsed.port or 34567


@register("dvrip")
def build_dvrip(camera: CameraConfig) -> DvripBackend:
    if not camera.username or not camera.password:
        raise ValueError(f"{camera.name}: dvrip requires username and password")
    host, port = _address(camera.url)
    client = DvripClient(host, port, camera.username, camera.password)
    return DvripBackend(client)
