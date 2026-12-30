"""No real cloud session or music is used in these tests."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet, InvalidToken

from .. import ese_share as share
from ..ese_link import MAX_BYTES, EseLink, private_write, request_bytes
from .test_library import CATALOG, decode_catalog

DATA = b"OggS" + b"fixture" * 100
DIGEST = hashlib.sha256(DATA).hexdigest()
SONG = replace(decode_catalog(CATALOG)[0], sha=DIGEST, size=len(DATA))
UID = "e" * 32
CFG = {
    "instance": "i-test",
    "container": "astro",
    "region": "cn-test",
    "ipv4": "1.1.1.1",
}


@pytest.fixture
def paired(tmp_path):
    link = EseLink(tmp_path)
    link.box.mkdir(mode=0o700)
    key = Fernet.generate_key()
    private_write(link.box / "key", key)
    (link.box / "online").touch()
    music = tmp_path / "ESE"
    music.mkdir()
    (music / "track.ogg").write_bytes(DATA)
    return link, Fernet(key), share.Library(music)


async def pending(link):
    async with asyncio.timeout(2):
        while True:
            if path := next(link.box.glob("*.ask"), None):
                assert path.stat().st_mode & 0o777 == 0o600
                return path
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
@pytest.mark.parametrize("probe", [True, False])
async def test_exchange(paired, tmp_path, probe):
    link, cipher, lib = paired
    target = tmp_path / "record-demo"
    target.mkdir()
    task = asyncio.create_task(
        link.available(SONG) if probe else link.fetch(SONG, target, Event())
    )
    ask = await pending(link)
    request = ask.read_bytes()
    assert DIGEST.encode() not in request
    reply = share.answer(cipher, lib, ask.stem, request)
    assert DATA not in reply
    if probe:
        assert DATA not in cipher.decrypt(reply)
    ask.with_suffix(".reply").write_bytes(reply)
    result = await task
    if probe:
        assert result is True and not list(target.iterdir())
    else:
        assert result.parent == target and result.read_bytes() == DATA
    assert sorted(p.name for p in link.box.iterdir()) == ["key", "online"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["tampered", "replay", "wrong", "invalid", "symlink", "cancel"]
)
async def test_rejected_reply_or_cancellation(paired, tmp_path, case):
    link, cipher, lib = paired
    stop = Event()
    task = asyncio.create_task(link.fetch(SONG, tmp_path, stop))
    ask = await pending(link)
    payload = cipher.decrypt(ask.read_bytes())
    dest = ask.with_suffix(".reply")
    if case == "cancel":
        stop.set()
    elif case == "tampered":
        dest.write_bytes(b"not a token")
    elif case == "replay":
        dest.write_bytes(
            cipher.encrypt(request_bytes(UID, "read", DIGEST, len(DATA)) + b"\n" + DATA)
        )
    elif case == "wrong":
        dest.write_bytes(cipher.encrypt(payload + b"\n" + b"x" * len(DATA)))
    elif case == "invalid":
        dest.write_bytes(cipher.encrypt(payload + b"\n" + DATA[:-1] + b"!"))
    else:
        other = tmp_path / "other"
        other.write_bytes(share.answer(cipher, lib, ask.stem, ask.read_bytes()))
        dest.symlink_to(other)
    assert await task is None
    assert not list(tmp_path.glob("*.ogg"))
    assert not ask.exists() and not dest.exists()


@pytest.mark.asyncio
async def test_offline_or_unsafe_key_does_not_delay_jobs(paired, tmp_path):
    link, _, _ = paired
    assert link.enabled
    os.utime(link.box / "online", (0, 0))
    assert not link.enabled
    assert not await link.available(SONG)
    (link.box / "online").touch()
    key = link.box / "key"
    key.chmod(0o644)
    assert not link.enabled
    key.chmod(0o600)
    assert not await link.available(replace(SONG, source="local"))
    assert not await link.available(replace(SONG, sha="../bad"))
    key.unlink()
    assert await link.fetch(SONG, tmp_path, Event()) is None
    assert not list(link.box.glob("*.ask"))


def test_no_listing_links_or_other_formats(paired, tmp_path):
    _, _, lib = paired
    private = tmp_path / "outside"
    private.mkdir()
    (private / "track.ogg").write_bytes(DATA)
    track = lib.root / "track.ogg"
    track.unlink()
    sub = lib.root / "album"
    sub.mkdir()
    (sub / "track.ogg").write_bytes(DATA)
    (lib.root / ".hidden.ogg").write_bytes(DATA)
    (lib.root / "wrong.wav").write_bytes(DATA)
    track.symlink_to(private / "track.ogg")
    assert lib.index() == 1
    assert lib.read(DIGEST, len(DATA)) == DATA
    sub.rename(tmp_path / "moved")
    sub.symlink_to(private, target_is_directory=True)
    assert lib.read(DIGEST, len(DATA)) is None
    assert lib.index() == 0


@pytest.mark.parametrize(
    "request_data",
    [
        b"../../../../secret",
        request_bytes(UID, "list", DIGEST, 1),
        request_bytes(UID, "read", "..", 1),
        request_bytes(UID, "read", DIGEST, MAX_BYTES + 1),
        request_bytes("d" * 32, "read", DIGEST, 1),
    ],
)
def test_invalid_requests_never_open_files(paired, request_data):
    _, cipher, _ = paired
    library = Mock()
    with pytest.raises(ValueError):
        share.answer(cipher, library, UID, cipher.encrypt(request_data))
    with pytest.raises(InvalidToken):
        share.answer(cipher, library, UID, b"not paired")
    library.read.assert_not_called()


@pytest.mark.parametrize(
    "instance,addresses",
    [
        ("i-other", ["1.1.1.1"]),
        ("i-test", []),
        ("i-test", ["127.0.0.1"]),
        ("i-test", ["1.1.1.1", "8.8.8.8"]),
        ("i-test", ["8.8.8.8"]),
    ],
)
def test_single_instance_and_address_fail_closed(monkeypatch, instance, addresses):
    item = {"InstanceId": instance, "PublicIpAddress": {"IpAddress": addresses}}
    calls = Mock(return_value=json.dumps({"Instances": {"Instance": [item]}}))
    monkeypatch.setattr(share, "call", calls)
    cloud = share.Cloud(CFG)
    with pytest.raises((ValueError, PermissionError)):
        cloud.serve_once(Mock(), Mock())
    calls.assert_called_once()
    assert calls.call_args.args[0][:3] == ["aliyun", "ecs", "DescribeInstances"]


def test_ip_change_after_lookup_blocks_transfer(paired, monkeypatch):
    _, cipher, lib = paired
    cloud = share.Cloud(CFG)
    job = {
        "uid": UID,
        "box": "/srv/data/plugin_data/astrbot_plugin_taiko_ai/ese-link",
        "token": cipher.encrypt(request_bytes(UID, "read", DIGEST, len(DATA))).decode(),
    }
    cloud.remote = Mock(return_value=job)
    cloud.address = Mock(side_effect=[CFG["ipv4"], CFG["ipv4"], "8.8.8.8"])
    monkeypatch.setattr(share, "call", lambda *a: pytest.fail("unexpected upload"))
    with pytest.raises(PermissionError):
        cloud.serve_once(lib, cipher)
    cloud.remote.assert_called_once_with(share.POLL)


def test_pair_poll_and_cleanup_scripts(tmp_path):
    mount = tmp_path.resolve()
    root = mount / "plugin_data" / "astrbot_plugin_taiko_ai"
    root.mkdir(parents=True)
    link = EseLink(root)

    def run(script, *args):
        p = subprocess.run(
            [sys.executable, "-I", "-c", share.BASE + script, str(mount), *args],
            capture_output=True,
            check=True,
            timeout=4,
        )
        return json.loads(p.stdout)

    cloud = Mock()
    cloud.remote.side_effect = lambda action, *args: run(action, "-", *args)
    secret = share.new_key(cloud)
    key_id = hashlib.sha256(secret.encode()).hexdigest()
    cipher = Fernet(secret.encode())
    with pytest.raises(subprocess.CalledProcessError):
        share.new_key(cloud)
    with pytest.raises(subprocess.CalledProcessError):
        run(share.CHECK + share.POLL, "0" * 64)
    ask = link.box / (UID + ".ask")
    ask.write_bytes(cipher.encrypt(request_bytes(UID, "check", DIGEST, len(DATA))))
    job = run(share.CHECK + share.POLL, key_id)
    assert link.enabled and job["uid"] == UID
    assert Path(job["box"]) == link.box
    assert not run(share.CHECK + share.ACCEPT, key_id, UID, "0" * 64)["accepted"]
    expected = hashlib.sha256(ask.read_bytes()).hexdigest()
    assert run(share.CHECK + share.ACCEPT, key_id, UID, expected)["accepted"]
    assert ask.with_suffix(".ack").is_file()
    token = cipher.encrypt(b"sample")
    run(share.CHECK + share.FINISH, key_id, UID, token.decode())
    assert ask.with_suffix(".reply").read_bytes() == token
    run(share.CHECK + share.UNPAIR, key_id)
    assert not link.enabled and not (link.box / "key").exists()


def test_missing_key_cannot_modify_pairing(monkeypatch):
    monkeypatch.setattr(share, "call", lambda *args: pytest.fail("unpaired access"))
    with pytest.raises(PermissionError):
        share.Cloud(CFG).remote(share.UNPAIR)


def test_cancel_before_encrypted_upload(paired, monkeypatch):
    _, cipher, lib = paired
    cloud = share.Cloud(CFG)
    job = {
        "uid": UID,
        "box": "/srv/data/plugin_data/astrbot_plugin_taiko_ai/ese-link",
        "token": cipher.encrypt(request_bytes(UID, "read", DIGEST, len(DATA))).decode(),
    }
    cloud.remote = Mock(side_effect=[job, {"accepted": False}])
    cloud.address = Mock(return_value=CFG["ipv4"])
    monkeypatch.setattr(share, "call", lambda *a: pytest.fail("unexpected upload"))
    assert not cloud.serve_once(lib, cipher)
