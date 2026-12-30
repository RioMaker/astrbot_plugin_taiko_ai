"""One-song requests to an explicitly paired ESE library. No listening ports."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
import uuid
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

LOG = logging.getLogger(__name__)
# Only encrypted envelopes cross the file transfer service. A reply belongs to
# exactly one request, including its operation, random ID and catalog identity.
LIFETIME = 120
MAX_BYTES = 64 * 1024**2


def request_bytes(request_id, operation, digest, size):
    return f"ese1 {request_id} {operation} {digest} {size}".encode("ascii")


def private_write(path, data):
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
    ) as f:
        f.write(data)


def read_reply(cipher, path, request, song, folder):
    limit = 512 + (4 * song.size // 3 if folder else 0)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        return None
    with path.open("rb") as f:
        token = f.read(limit + 1)
    if len(token) > limit:
        return None
    reply = cipher.decrypt(token, ttl=LIFETIME)
    header = request + b"\n"
    if not reply.startswith(header):
        return None
    payload = reply[len(header) :]
    if folder is None:
        return payload == b"yes"
    if (
        len(payload) != song.size
        or not payload.startswith(b"OggS")
        or hashlib.sha256(payload).hexdigest() != song.sha
    ):
        return None
    track = folder / (song.sha + ".ogg")
    private_write(track, payload)
    return track


class EseLink:
    def __init__(self, root: Path):
        self.box = root / "ese-link"

    @property
    def enabled(self):
        try:
            key = self.box / "key"
            ready = self.box / "online"
            return (
                self.box.is_dir()
                and not self.box.is_symlink()
                and not self.box.stat().st_mode & 0o077
                and key.is_file()
                and not key.is_symlink()
                and key.stat().st_size == 44
                and not key.stat().st_mode & 0o077
                and ready.is_file()
                and not ready.is_symlink()
                and 0 <= time.time() - ready.stat().st_mtime < 12
            )
        except OSError:
            return False

    async def available(self, song):
        return bool(await self._exchange(song))

    async def fetch(self, song, folder, stop):
        return await self._exchange(song, folder, stop)

    async def _exchange(self, song, folder=None, stop=None):
        if not song.has_recording or not self.enabled or (stop and stop.is_set()):
            return None
        uid = uuid.uuid4().hex
        op = "read" if folder else "check"
        request = request_bytes(uid, op, song.sha, song.size)
        tmp, ask, reply = (self.box / (uid + ext) for ext in (".tmp", ".ask", ".reply"))
        ack = self.box / (uid + ".ack")
        try:
            cipher = Fernet((self.box / "key").read_bytes())
            private_write(tmp, cipher.encrypt(request))
            tmp.replace(ask)
            started = time.monotonic()
            deadline = started + 8
            while time.monotonic() < deadline:
                if stop and stop.is_set():
                    return None
                if reply.exists():
                    return await asyncio.to_thread(
                        read_reply, cipher, reply, request, song, folder
                    )
                if folder and ack.is_file():
                    deadline = started + 45
                await asyncio.sleep(0.15)
        except (OSError, ValueError, InvalidToken):
            LOG.warning("ESE 连接或配乐校验失败，已跳过该音源")
        finally:
            for path in (tmp, ask, reply, ack):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    LOG.warning("无法清理 ESE 临时请求")
        return None
