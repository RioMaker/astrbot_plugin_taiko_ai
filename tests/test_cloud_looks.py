"""No network, game files, or session credentials required for catalog tests."""

import asyncio
import json
import os
from pathlib import Path

import pytest

from .. import cloud_looks, fitting
from ..appearance import PLATE_BASE, normalize
from ..chart import Problem
from ..cloud_looks import DressingRoom
from ..ourtaiko import player_path
from ..service import Studio


def item(number, hex_digit, suffix="glb"):
    sha = hex_digit * 64
    return {
        "id": number,
        "name": {"zh": "测试", "ja": "テスト"},
        "file": {"size": 5, "sha256": sha, "path": f"3dchara/items/{sha}.{suffix}"},
    }


@pytest.fixture
def guest(monkeypatch):
    files = {name: f"{i:064x}" for i, name in enumerate(sorted(PLATE_BASE), 1)}
    files.update(
        {
            "band/test": "a" * 64,
            "band/unrelated": "b" * 64,
            "composition/dan-clear": "c" * 64,
        }
    )
    urls = {
        "/don/catalog": {
            "version": 1,
            "items": {
                "cos": [item(0, "0"), item(1, "1"), item(2, "2"), item(3, "3", "png")],
                "head": [item(1, "4")],
                "body": [item(0, "5")],
                "puchi": [item(8, "6", "otanim")],
                "paint": [item(7, "7", "png")],
            },
        },
        "/don/items": {
            "locked": [{"part": "cos", "id": 2}],
            "private": "private-value",
        },
        "/nameplate/set": {"version": 1, "files": files, "layout": {}},
        "/title/items": {
            "presets": [{"kind": "ai", "name": "gold", "layers": {"band": "band/test"}}]
        },
    }
    calls = []

    async def request(url, _limit):
        route = url.removeprefix(cloud_looks.SITE)
        calls.append(route)
        return json.dumps(urls[route]).encode()

    monkeypatch.setattr(cloud_looks, "read_http", request)
    return calls, urls


def cache(room, name, size=5):
    obj = room.root / "objects" / name[:2] / name
    obj.parent.mkdir(parents=True, exist_ok=True)
    obj.write_bytes(b"x" * size)
    return obj


@pytest.mark.asyncio
async def test_list_and_save_only_fetch_metadata(tmp_path, guest):
    calls, urls = guest
    room = DressingRoom(tmp_path, {"appearance_cache": str(tmp_path / "unmounted")})
    player = Path("/test/player")
    closet, _ = await asyncio.gather(room.list(player), room.list(player))
    assert sorted(calls) == sorted(urls)
    assert set(closet.files["cos"]) == {"1"}
    public = closet.public(normalize({}))
    assert closet.options["cos", "1"] == {
        "name": "测试",
        "id": "1",
        "cloud": True,
        "cached": False,
    }
    assert "private-value" not in (room.root / "guest.json").read_text()
    for secret in ("sha256", "3dchara", "private-value", str(tmp_path)):
        assert secret not in json.dumps(public)
    for invalid in ("2", "3", "../1", "0"):
        with pytest.raises(Problem, match="装扮不可用"):
            await room.resolve(player, normalize({"parts": {"cos": invalid}}))
    look = normalize({"parts": {"head": "1", "body": "0", "plate": "ai:gold"}})
    actual = await room.resolve(player, look)
    assert {(x["kind"], x["id"]) for x in actual["files"]} == {("head", 1), ("body", 0)}
    # Native NameplateLayers silently draws a black bar without its wood stencil.
    expected = {urls["/nameplate/set"]["files"][key] for key in PLATE_BASE}
    assert set(actual["plateFiles"]) == expected | {"a" * 64}
    assert "band/lumen-title-wood" in PLATE_BASE
    assert not (room.root / "objects").exists()
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_preview_requests_only_selected_body_parts(tmp_path, guest):
    calls, _ = guest
    room = DressingRoom(tmp_path, {})
    player = Path("/test/player")
    base = normalize({"parts": {"plate": "ai:gold"}})
    assert not (await room.resolve(player, base, preview=True))["plate"]
    assert not calls
    look = normalize({"parts": {"puchi": "8", "paint": "7", "plate": "ai:gold"}})
    job = await room.resolve(player, look, preview=True)
    assert {v["kind"] for v in job["files"]} == {"paint", "puchi"}
    assert not job["plate"] and "plateFiles" not in job
    assert sorted(calls) == ["/don/catalog", "/don/items"]
    assert "plate" in look["parts"]
    await DressingRoom(tmp_path, {}).list(player)
    assert len(calls) == 4  # Use the on-disk parts index after a plugin restart.


@pytest.mark.asyncio
async def test_offline_refresh_only_shows_available_objects(
    tmp_path, guest, monkeypatch
):
    room = DressingRoom(tmp_path, {})
    await room.list(None)
    cache(room, "1" * 64)
    cache(room, "4" * 64)  # No matching body

    async def offline(*_):
        raise OSError("offline")

    monkeypatch.setattr(cloud_looks, "read_http", offline)
    closet = await DressingRoom(tmp_path, {}).list(None, refresh=True)
    assert list(closet.files) == ["cos"] and not closet.plates
    assert closet.options["cos", "1"]["cached"]
    assert "暂不可用" in closet.public(normalize({}))["hint"]
    assert closet.resolve(normalize({"parts": {"cos": "1"}}))["onlineRoot"] == str(
        room.root
    )


@pytest.mark.asyncio
async def test_invalid_permissions_and_paths_fail_closed(tmp_path, guest):
    _, urls = guest
    urls["/don/items"] = {}
    room = DressingRoom(tmp_path, {})
    assert not (await room.list(None)).files
    urls["/don/items"] = {"locked": []}
    urls["/don/catalog"]["items"]["cos"][1]["file"]["path"] = "../file"
    urls["/don/catalog"]["items"]["cos"][2]["file"]["size"] = 1 << 26
    assert "cos" not in (await room.list(None, refresh=True)).files


@pytest.mark.asyncio
async def test_local_only_and_busy_studio(tmp_path, guest):
    calls, _ = guest
    studio = Studio(tmp_path, {"appearance_cloud": False})
    assert not (await studio.dressing.list(None, True)).files
    studio.active = object()
    with pytest.raises(Problem, match="生成视频"):
        await studio.preview_look(None, normalize({}))
    studio.active = None
    await studio.close()
    assert not calls


def test_trim_only_own_cache(tmp_path, monkeypatch):
    room = DressingRoom(tmp_path, {})
    monkeypatch.setattr(cloud_looks, "CACHE_LIMIT", 10)
    files = [cache(room, str(i) * 64) for i in range(3)]
    for i, f in enumerate(files, 1):
        os.utime(f, (i, i))
    other = cache(room, "other")
    outside = tmp_path / "unrelated"
    outside.write_text("keep")
    link = files[0].parent / ("00" + "a" * 62)
    link.symlink_to(outside)
    room.trim()
    assert not files[0].exists() and all(p.exists() for p in files[1:])
    assert link.is_symlink() and other.is_file() and outside.read_text() == "keep"


@pytest.mark.skipif(
    not os.getenv("OURTAIKO_PLAYER"), reason="Local Unity player required"
)
@pytest.mark.asyncio
async def test_native_preview_reuses_and_releases_player(tmp_path, monkeypatch):
    from io import BytesIO

    from PIL import Image

    monkeypatch.setattr(fitting, "IDLE", 0.7)
    studio = Studio(tmp_path, {})
    player = player_path(
        {
            "renderer": "OurTaikoPlay 录制",
            "ourtaiko_player": os.environ["OURTAIKO_PLAYER"],
        },
        tmp_path,
    )
    try:
        first = await studio.preview_look(player, normalize({}))
        proc = studio.fitting.process
        second = await studio.preview_look(
            player, normalize({"colors": ["#5AB330"] * 3})
        )
        assert studio.fitting.process is proc and first != second
        with Image.open(BytesIO(second)) as im:
            assert im.size == (384, 384) and im.mode == "RGBA"
            assert im.getchannel("A").getextrema() == (0, 255)
        await asyncio.wait_for(proc.wait(), 4)
        await studio.fitting.close()
        assert not list(studio.folder.glob("record-fit-*"))
    finally:
        await studio.close()
