"""Test the plugin's private mailbox with synthetic replies only."""

import asyncio
import hashlib
import os
from dataclasses import replace
from threading import Event

import pytest
from cryptography.fernet import Fernet

from ..ese_link import EseLink, private_write
from ..library import Song

pytestmark = pytest.mark.asyncio
DATA = b"OggS" + b"fixture" * 100
SONG = Song(
    "official",
    "a" * 32,
    "O1",
    "Test",
    "",
    {},
    (),
    hashlib.sha256(DATA).hexdigest(),
    len(DATA),
)


@pytest.fixture
def paired(tmp_path):
    link = EseLink(tmp_path)
    link.box.mkdir(mode=0o700)
    key = Fernet.generate_key()
    private_write(link.box / "key", key)
    private_write(link.box / "online", b"")
    assert link.enabled
    yield link, Fernet(key)
    assert sorted(p.name for p in link.box.iterdir()) == ["key", "online"]


async def request(paired, operation, coroutine):
    link, cipher = paired
    task = asyncio.create_task(coroutine)
    await asyncio.sleep(0)
    (ask,) = link.box.glob("*.ask")
    assert ask.stat().st_mode & 0o777 == 0o600
    token = ask.read_bytes()
    assert SONG.sha.encode() not in token
    header = cipher.decrypt(token)
    assert header == f"ese1 {ask.stem} {operation} {SONG.sha} {SONG.size}".encode()
    return task, ask.with_suffix(".reply"), header + b"\n"


@pytest.mark.parametrize(
    "answer, expected", [(b"yes", True), (b"no", False), (DATA, False)]
)
async def test_probe_only_accepts_availability(paired, tmp_path, answer, expected):
    link, cipher = paired
    task, reply, header = await request(paired, "check", link.available(SONG))
    private_write(reply, cipher.encrypt(header + answer))
    assert await task is expected
    assert not list(tmp_path.rglob("*.ogg"))


async def test_verified_recording_is_private_and_job_scoped(paired, tmp_path):
    link, cipher = paired
    folder = tmp_path / "record-demo"
    folder.mkdir()
    task, reply, header = await request(
        paired, "read", link.fetch(SONG, folder, Event())
    )
    reply.with_suffix(".ack").touch()
    private_write(reply, cipher.encrypt(header + DATA))
    track = await task
    assert track.parent == folder and track.read_bytes() == DATA
    assert track.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "case",
    ["expired", "corrupt", "wrong_id", "wrong_hash", "truncated", "link", "cancel"],
)
async def test_failed_fetch_leaves_no_recording(paired, tmp_path, case):
    link, cipher = paired
    stop = Event()
    task, reply, header = await request(
        paired, "read", link.fetch(SONG, tmp_path, stop)
    )
    reply.with_suffix(".ack").touch()
    if case == "cancel":
        stop.set()
    elif case == "link":
        other = tmp_path / "outside"
        private_write(other, cipher.encrypt(header + DATA))
        reply.symlink_to(other)
    else:
        token = {
            "expired": cipher.encrypt_at_time(header + DATA, current_time=1),
            "corrupt": b"invalid envelope",
            "wrong_id": cipher.encrypt(
                header.replace(reply.stem.encode(), b"0" * 32) + DATA
            ),
            "wrong_hash": cipher.encrypt(header + DATA[:-1] + b"!"),
            "truncated": cipher.encrypt(header + DATA[:-1]),
        }[case]
        private_write(reply, token)
    assert await task is None
    assert not list(tmp_path.rglob("*.ogg"))


async def test_offline_unsafe_and_ineligible_requests_are_skipped(paired, tmp_path):
    link, _ = paired
    async with asyncio.timeout(1):
        assert not await link.available(replace(SONG, source="local"))
        assert not await link.available(replace(SONG, sha="../invalid"))
        for path in (link.box, link.box / "key"):
            original = path.stat().st_mode & 0o777
            path.chmod(original | 0o040)
            assert not link.enabled and not await link.available(SONG)
            path.chmod(original)
        os.utime(link.box / "online", (0, 0))
        assert not link.enabled
        assert await link.fetch(SONG, tmp_path, Event()) is None
