"""Exercise the guest catalog and local Mac audio with a non-musical OGG pulse."""

import asyncio
import hashlib
import json
import subprocess
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import pytest
import pytest_asyncio
from aiohttp import test_utils, web

from .. import library, service
from ..media import RATE, ffmpeg
from .test_ese_integration import play, probe
from .test_library import CATALOG, SHA, TJA, manifest
from .test_video import make_wave

pytestmark = pytest.mark.asyncio


@pytest.fixture(scope="module")
def pulse(tmp_path_factory):
    wave = tmp_path_factory.mktemp("pulse") / "pulse.wav"
    make_wave(wave)
    return subprocess.check_output(
        [
            ffmpeg(),
            "-v",
            "error",
            "-i",
            str(wave),
            "-c:a",
            "libvorbis",
            "-f",
            "ogg",
            "-",
        ]
    )


@pytest_asyncio.fixture
async def guest(tmp_path, monkeypatch, pulse, request):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    monkeypatch.setattr(service, "cache_root", lambda *_: None)
    monkeypatch.setattr(service, "sys", SimpleNamespace(platform="linux"))
    catalog = json.loads(CATALOG)
    sha = hashlib.sha256(pulse).hexdigest()
    requests = []
    metadata = {"/api/v2/game/sources": catalog}
    for section in catalog["sources"]:
        source = section["id"]
        prefix = library.RESOURCE_DIRS[source]
        row = section["catalog"]["charts"][0]
        row["audioHash"] = sha
        if source == "official":
            row["ownerId"] = "0" * 32
            row["offset"] = 0.25
            del row["audioSize"]
        else:
            row["audioSize"] = len(pulse)
        doc = json.loads(manifest())
        doc["chartId"] = row["id"]
        doc["resources"]["audio"] = {
            "sha256": sha,
            "size": len(pulse),
            "path": f"{prefix}/{sha}.ogg",
            "contentType": "audio/ogg",
        }
        url = f"/api/v2/sources/{source}/charts/{row['id']}"
        metadata[url + "/resources"] = doc
        metadata[url] = dict(row, audioSize=len(pulse), ownerId="b" * 32)

    async def serve(request):
        requests.append((request.method, request.path_qs))
        assert (
            "Authorization" not in request.headers and "Cookie" not in request.headers
        )
        if request.path == f"/mirror/database/{SHA}.tja":
            return web.Response(body=b"x" * len(TJA))
        if request.path == f"/primary/database/{SHA}.tja":
            return web.Response(body=TJA)
        if request.path.endswith(".tja"):
            return web.Response(body=metadata[request.path])
        return web.json_response(metadata[request.path])

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", serve)
    async with test_utils.TestServer(app, host="127.0.0.1") as server:
        monkeypatch.setattr(library, "SITE", str(server.make_url("/api/v2")))
        metadata["/api/v2/distribution/source"] = {
            "baseUrl": str(server.make_url("/mirror/")),
            "canonicalBaseUrl": str(server.make_url("/primary/")),
        }
        config = {"renderer": "内置舞台", "fps": 20}
        config.update(getattr(request, "param", {}))
        studio = service.Studio(tmp_path, config)
        try:
            yield studio, requests, metadata
        finally:
            await studio.close()
        assert all(method == "GET" for method, _ in requests)


@pytest.fixture
def connected(guest, pulse):
    studio, requests, _ = guest
    sha = hashlib.sha256(pulse).hexdigest()
    path = studio.root / "audio" / "objects" / sha[:2] / sha
    path.parent.mkdir(parents=True)
    path.write_bytes(pulse)
    return studio, requests, path


@pytest.fixture
def rendered(monkeypatch):
    tracks = []

    def record(take, output, audio, *args, **kwargs):
        tracks.append((audio.read_bytes() if audio else None, kwargs["matched"]))
        output.touch()

    monkeypatch.setattr(service, "render", record)
    monkeypatch.setattr(service, "ffmpeg", lambda *_: "unused")
    return tracks


@pytest.mark.parametrize("origin", ["上传配乐", "已连接曲库", "OurTaikoPlay 缓存"])
async def test_chat_aligns_original_ogg_and_retries_bad_mirror(
    connected, pulse, tmp_path, monkeypatch, origin
):
    studio, requests, path = connected
    attachments = []
    if origin == "OurTaikoPlay 缓存":
        monkeypatch.setattr(service.sys, "platform", "darwin")
        monkeypatch.setattr(service.Path, "home", lambda: tmp_path)
        cache = tmp_path / "Applications/OurTaikoPlay.app/cache/fanmade"
        target = cache / path.relative_to(studio.root / "audio")
        target.parent.mkdir(parents=True)
        path = path.rename(target)
        assert (await probe(studio, monkeypatch))["source"] == origin
    elif origin == "上传配乐":
        source = tmp_path / "original.ogg"
        source.write_bytes(pulse)
        attachments.append(
            SimpleNamespace(
                name=source.name, get_file=AsyncMock(return_value=str(source))
            )
        )
    _, job = studio.start("chat", {"song": "O42", "level": 0}, attachments)
    await job.task
    assert not job.error
    assert f"原曲（{origin}）" in job.report
    if origin == "上传配乐":
        assert source.read_bytes() == pulse
    assert path.read_bytes() == pulse
    assert [url for _, url in requests if url.endswith(".tja")] == [
        f"/mirror/database/{SHA}.tja",
        f"/primary/database/{SHA}.tja",
    ]
    assert not list(studio.folder.rglob("*.ogg"))
    pcm = await asyncio.to_thread(
        subprocess.check_output,
        [ffmpeg(), "-v", "error", "-i", str(job.path), "-ac", "1", "-f", "s16le", "-"],
    )
    first_sound = np.flatnonzero(abs(np.frombuffer(pcm, "<i2")) > 1000)[0] / RATE
    # 1.5 s lead, 250 ms catalog offset and 250 ms silence before the pulse.
    assert first_sound == pytest.approx(2.0, abs=0.01)


async def test_fanmade_panel_rechecks_music_at_render(connected, rendered, monkeypatch):
    studio, _, path = connected
    panel = await probe(studio, monkeypatch, "F42")
    assert panel["available"] and panel["source"] == "已连接曲库"
    path.unlink()
    job = await play(studio, "F42", require_music=True)
    assert "原曲已不可用" in job.error and not rendered


@pytest.mark.parametrize("failure", ["missing", "short", "corrupt", "symlink"])
async def test_bad_recording_never_reaches_mixer(connected, rendered, pulse, failure):
    studio, _, path = connected
    if failure == "missing":
        path.unlink()
    elif failure == "short":
        path.write_bytes(pulse[:-1])
    elif failure == "symlink":
        outside = studio.root / "other.ogg"
        path.rename(outside)
        path.symlink_to(outside)
    else:
        path.write_bytes(pulse[:-1] + bytes([pulse[-1] ^ 1]))
    job = await play(studio, "F42")
    assert not job.error and "未匹配原曲" in job.report
    assert rendered == [(None, False)] and not list(studio.folder.rglob("*.ogg"))
    required = await play(studio, "F42", require_music=True)
    assert "原曲已不可用" in required.error and len(rendered) == 1


async def test_plugin_object_volume_needs_no_library_address(
    guest, pulse, rendered, monkeypatch
):
    studio, requests, _ = guest
    sha = hashlib.sha256(pulse).hexdigest()
    obj = studio.root / "audio" / "fanmade" / (sha + ".ogg")
    obj.parent.mkdir(parents=True)
    obj.write_bytes(pulse)
    panel = await probe(studio, monkeypatch, "F42")
    assert panel["available"] and panel["source"] == "已连接曲库"
    assert not (await play(studio, "F42")).error and rendered == [(pulse, True)]
    assert not any(path.startswith("/recordings/") for _, path in requests)


async def test_old_library_url_is_ignored(guest, rendered, monkeypatch):
    base, requests, _ = guest
    old_url = library.SITE.removesuffix("/api/v2") + "/recordings"
    studio = service.Studio(base.root / "old", {"ourtaiko_audio_dir": old_url})
    try:
        assert studio.library.shared is None
        assert (await probe(studio, monkeypatch, "F42"))["needs_audio"]
        assert not (await play(studio, "F42")).error
        assert rendered == [(None, False)]
        assert not any(path.startswith("/recordings/") for _, path in requests)
    finally:
        await studio.close()


@pytest.mark.parametrize(
    "guest",
    [{}, {"local_audio_fallback": False}],
    indirect=True,
    ids=["default", "previous-config"],
)
async def test_default_uses_paired_mac(guest, rendered, pulse, monkeypatch):
    studio, _, _ = guest

    async def fetch(song, folder, stop):
        assert song.sha == hashlib.sha256(pulse).hexdigest()
        assert song.size == len(pulse)
        path = folder / "matched.ogg"
        path.write_bytes(pulse)
        return path

    studio.ese = SimpleNamespace(
        enabled=True,
        available=AsyncMock(return_value=True),
        fetch=AsyncMock(side_effect=fetch),
    )
    for code in ("O42", "F42"):
        panel = await probe(studio, monkeypatch, code)
        assert panel["available"] and panel["source"] == service.ESE_SOURCE
        studio.ese.fetch.assert_not_awaited()
        job = await play(studio, code, require_music=True)
        assert not job.error and f"原曲（{service.ESE_SOURCE}）" in job.report
        studio.ese.fetch.assert_awaited_once()
        song, folder, _ = studio.ese.fetch.await_args.args
        assert song.code == code and not folder.exists()
        studio.ese.fetch.reset_mock()
    assert rendered == [(pulse, True), (pulse, True)]


async def test_panel_matches_exact_recording_and_preserves_overrides(
    guest, rendered, pulse, monkeypatch
):
    studio, _, _ = guest
    first = await probe(studio, monkeypatch, "F42", local=True)
    assert not first["shared"] and first["reference"]["size"] == len(pulse)
    other = pulse[:-1] + bytes([pulse[-1] ^ 1])
    for name, data in (("music.ogg", pulse), ("other.ogg", other), ("chart.tja", TJA)):
        path = studio.folder / name
        path.write_bytes(data)
        studio.uploads[name] = ("admin", path)
    assert "原曲（上传配乐）" in (await play(studio, "F42", files=["music.ogg"])).report
    assert "上传配乐" in (await play(studio, "F42", files=["other.ogg"])).report
    assert "纯鼓声" in (await play(studio, "", files=["chart.tja"])).report
    assert rendered == [(pulse, True), (other, False), (None, False)]


async def test_old_manifest_refresh_and_offline_import(
    guest, rendered, pulse, monkeypatch
):
    studio, _, _ = guest
    studio.config["game_audio"] = False
    song = await studio.library.choose("O42")
    charts = studio.root / "charts"
    charts.mkdir()
    old = json.loads(manifest())
    old["resources"]["audio"]["sha256"] = "0" * 64
    (charts / (song.uid + ".json")).write_text(json.dumps(old))
    (charts / (song.uid + ".tja")).write_bytes(TJA)
    data, current = await studio.library.playable(song)
    assert data == TJA and current.size == len(pulse)
    monkeypatch.setattr(library, "read_http", lambda *_: pytest.fail("offline import"))
    local = studio.root / "audio" / current.ogg_path
    local.parent.mkdir()
    local.write_bytes(pulse)
    chart = studio.folder / "upload.tja"
    chart.write_bytes(TJA)
    studio.uploads["chart"] = ("admin", chart)
    assert not (await play(studio, "", files=["chart"], require_music=True)).error
    assert rendered == [(pulse, True)]


@pytest.mark.parametrize("changed_again", [False, True])
async def test_stale_catalog_rechecks_detail_and_manifest_once(guest, changed_again):
    studio, requests, metadata = guest
    song = await studio.library.choose("O42")
    stale = replace(song, sha="e" * 64, offset=0.5)
    url = f"/api/v2/sources/official/charts/{song.uid}"
    if changed_again:
        metadata[url]["audioHash"] = "f" * 64
        with pytest.raises(library.Problem, match="版本不一致"):
            await studio.library.playable(stale)
        assert not any(path.endswith(".tja") for _, path in requests)
    else:
        data, resolved = await studio.library.playable(stale)
        assert (
            data == TJA and resolved.sha == song.sha and resolved.offset == song.offset
        )
    pair = [url + "?by=id", url + "/resources"]
    assert [path for _, path in requests if path.startswith(url)] == pair * (
        2 if changed_again else 1
    )


async def test_playback_rechecks_current_offset_and_reuses_verified_tja(guest):
    studio, requests, metadata = guest
    song = await studio.library.choose("O42")
    url = f"/api/v2/sources/official/charts/{song.uid}"
    await studio.library.playable(song)
    requests.clear()
    metadata[url]["offset"] = -0.75
    data, latest = await studio.library.playable(song)
    assert data == TJA and latest.offset == -0.75
    assert (await studio.library.choose("O42")).offset == -0.75
    assert requests == [("GET", url + "?by=id"), ("GET", url + "/resources")]
    metadata[url]["id"] = "a" * 32
    with pytest.raises(library.Problem, match="不符"):
        await studio.library.playable(song)


async def test_playback_refreshes_tja_even_when_recording_is_unchanged(guest, rendered):
    studio, requests, metadata = guest
    song = await studio.library.choose("O42")
    await studio.library.playable(song)
    requests.clear()
    url = f"/api/v2/sources/official/charts/{song.uid}"
    replacement = TJA.replace(b"1020", b"2020")
    sha = hashlib.sha256(replacement).hexdigest()
    path = f"database/{sha}.tja"
    metadata[url]["title"] = "Updated title"
    metadata[url + "/resources"]["resources"]["tja"].update(sha256=sha, path=path)
    metadata["/mirror/" + path] = replacement
    job = await play(studio, "O42")
    assert not job.error and "Updated title" in job.report
    assert (await studio.library.choose("Updated title")).code == "O42"
    assert [p for _, p in requests if p.endswith(".tja")] == ["/mirror/" + path]
    assert (studio.root / "charts" / (song.uid + ".tja")).read_bytes() == replacement


async def test_guest_offline_rechecks_cached_file(guest, monkeypatch):
    studio, _, _ = guest
    song = await studio.library.choose("O42")
    await studio.library.playable(song)

    async def unavailable(url, limit):
        assert url.endswith("?by=id")
        raise TimeoutError

    monkeypatch.setattr(library, "read_http", unavailable)
    assert (await studio.library.playable(song))[0] == TJA
    (studio.root / "charts" / (song.uid + ".tja")).write_bytes(b"x" * len(TJA))
    with pytest.raises(library.Problem, match="未能取得"):
        await studio.library.playable(song)


@pytest.mark.parametrize(
    "root",
    [
        "https://example.org",
        "http://127.0.0.1/",
        "https://a@b/",
        "https://example.org/?q=/",
        "https://example.org/#/",
        "/relative/",
    ],
)
async def test_reject_invalid_distribution_roots(tmp_path, monkeypatch, root):
    async def bad_source(url, limit):
        assert url == library.SITE + "/distribution/source"
        return json.dumps({"baseUrl": root}).encode()

    monkeypatch.setattr(library, "read_http", bad_source)
    assert await library.Library(tmp_path).distribution() == (library.CDN,)
