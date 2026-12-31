"""Exercise music selection using local fixtures and metadata-only HTTP stubs."""

import hashlib
import json
import os
from dataclasses import replace
from types import SimpleNamespace

import pytest

from .. import library, service
from ..library import Library, decode_catalog
from ..service import Studio
from .test_library import AUDIO, CATALOG, ROW, TJA, manifest


def recording_manifest(song, **overrides):
    doc = json.loads(manifest())
    doc["resources"]["audio"] = {
        "size": song.size,
        "sha256": song.sha,
        "path": "https://invalid.example/never-read.ogg",
        **overrides,
    }
    return json.dumps(doc).encode()


@pytest.mark.asyncio
async def test_music_root_alias_still_rejects_symlinks_inside(tmp_path):
    target = tmp_path / "library"
    target.mkdir()
    alias = tmp_path / "ESE"
    alias.symlink_to(target, target_is_directory=True)
    lib = Library(tmp_path, audio_dir=str(alias))
    song = decode_catalog(CATALOG)[0]
    track = target / "original.ogg"
    track.write_bytes(AUDIO)
    assert (await lib.soundtrack(song)).samefile(track)
    track.rename(tmp_path / "outside.ogg")
    track.symlink_to(tmp_path / "outside.ogg")
    assert await lib.soundtrack(song) is None


@pytest.mark.asyncio
async def test_local_music_before_game_cache_and_shared_mount(tmp_path, monkeypatch):
    blob = b"OggS" + AUDIO
    sha = hashlib.sha256(blob).hexdigest()
    song = replace(decode_catalog(CATALOG)[0], sha=sha, size=len(blob))
    ese = tmp_path / "ESE"
    cache = tmp_path / "game"
    store = tmp_path / "authorized"
    obj = cache / "objects" / sha[:2] / sha
    pair = tmp_path / "songs" / "L1.OGG"
    audio = tmp_path / "audio" / "renamed.ogg"
    local = ese / "Category" / "Song" / "original.ogg"
    shared = store / (sha + ".ogg")
    for p in (obj, pair, audio, local, shared):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(blob)
    calls = []

    async def fetch(url, limit):
        assert url == f"{library.SITE}/sources/official/charts/{song.uid}/resources"
        calls.append(url)
        return recording_manifest(song)

    monkeypatch.setattr(library, "read_http", fetch)
    monkeypatch.setattr(service, "cache_root", lambda *args: cache)
    studio = Studio(tmp_path, {"audio_dir": str(ese), "ourtaiko_audio_dir": str(store)})
    try:
        for p in (local, audio, pair, obj):
            assert (await studio.soundtrack(song, None))[0] == p
            assert not calls
            p.unlink()
        assert await studio.soundtrack(song, None, local_only=True) == (None, "")
        assert not calls
        assert await studio.soundtrack(song, None) == (shared, "OurTaikoPlay 授权库")
        assert len(calls) == 1
        shared.write_bytes(b"X" * song.size)
        assert await studio.soundtrack(song, None) == (None, "")
    finally:
        await studio.close()


@pytest.mark.asyncio
async def test_manifest_mount_reuses_chart_metadata_and_stays_offline(
    tmp_path, monkeypatch
):
    blob = b"OggS" + AUDIO
    sha = hashlib.sha256(blob).hexdigest()
    song = replace(decode_catalog(CATALOG)[0], sha=sha, size=len(blob))
    mount = tmp_path / "authorized"
    obj = mount / "objects" / sha[:2] / sha
    obj.parent.mkdir(parents=True)
    obj.write_bytes(blob)
    lib = Library(tmp_path, ourtaiko_audio_dir=str(mount))
    calls = []

    async def fetch(url, limit):
        calls.append(url)
        if url.endswith("/distribution/source"):
            return b"{}"
        if url.endswith("/resources"):
            return recording_manifest(song)
        assert url.endswith(".tja")
        return TJA

    monkeypatch.setattr(library, "read_http", fetch)
    assert await lib.shared_audio(song, offline=True) is None
    assert not calls
    assert await lib.chart(song) == TJA
    assert await lib.shared_audio(song) == obj
    info = tmp_path / "charts" / (song.uid + ".json")
    os.utime(info, (1, 1))
    assert await lib.shared_audio(song, offline=True) == obj
    assert len(calls) == 3
    assert await lib.shared_audio(song) == obj and len(calls) == 4
    obj.unlink()
    secret = tmp_path / "outside.ogg"
    secret.write_bytes(blob)
    obj.symlink_to(secret)
    assert await lib.shared_audio(song, offline=True) is None
    assert await Library(tmp_path).shared_audio(song) is None
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_manifest_must_match_catalog_and_never_supplies_a_file_path(
    tmp_path, monkeypatch
):
    song = decode_catalog(CATALOG)[0]
    store = tmp_path / "authorized"
    store.mkdir()
    lib = Library(tmp_path, ourtaiko_audio_dir=str(store))
    (store / (song.sha + ".mp3")).write_bytes(AUDIO)

    async def fetch(url, limit):
        if url == f"{library.SITE}/sources/official/charts/{song.uid}?by=id":
            return json.dumps(ROW).encode()
        assert url.endswith("/resources")
        if response is None:
            raise TimeoutError
        return response

    monkeypatch.setattr(library, "read_http", fetch)
    for response in (
        None,
        b"bad",
        manifest(),
        recording_manifest(song, size=song.size + 1),
        recording_manifest(song, sha256="0" * 64),
        recording_manifest(song).replace(song.uid.encode(), b"d" * 32),
    ):
        assert await lib.shared_audio(song) is None
    response = recording_manifest(song)
    assert await lib.shared_audio(song) == store / (song.sha + ".mp3")
    for bad in (
        replace(song, source="local"),
        replace(song, uid="../uid"),
        replace(song, sha="../other"),
    ):
        assert await lib.shared_audio(bad) is None


@pytest.mark.asyncio
async def test_browser_music_rechecked_before_render_and_manual_override(
    tmp_path, monkeypatch
):
    studio = Studio(tmp_path, {"game_audio": False})
    studio.library.stale = True
    (tmp_path / "catalog.json").write_bytes(CATALOG)
    charts = tmp_path / "charts"
    charts.mkdir()
    (charts / (ROW["id"] + ".json")).write_bytes(manifest())
    (charts / (ROW["id"] + ".tja")).write_bytes(TJA)
    file = studio.folder / "file.ogg"
    file.write_bytes(AUDIO)
    studio.uploads["token"] = ("admin", file)
    calls = []

    def record(take, output, audio, *args, **kwargs):
        calls.append(
            (audio, kwargs["matched"], kwargs["theme"].blank, kwargs["credit"])
        )
        output.touch()

    async def play(**kwargs):
        _, job = studio.start("admin", {"song": "O42", "files": ["token"], **kwargs})
        await job.task
        return job

    monkeypatch.setattr(service, "render", record)
    monkeypatch.setattr(service, "ffmpeg", lambda *args: "unused")
    monkeypatch.setattr(
        library, "read_http", lambda *args: pytest.fail("unexpected network access")
    )
    try:
        job = await play(require_music=True, background="空白")
        assert (
            not job.error
            and "原曲（本机曲库）" in job.report
            and "空白背景" in job.report
        )
        assert calls == [(file, True, True, ROW["title"])]
        file.write_bytes(b"x" * len(AUDIO))
        assert "不符" in (await play(require_music=True)).error
        assert len(calls) == 1
        assert "上传配乐" in (await play()).report
        assert calls[-1] == (file, False, False, "")
    finally:
        await studio.close()


@pytest.mark.asyncio
async def test_panel_discloses_only_the_selected_recording_identity(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    pytest.importorskip("astrbot")
    from .. import main

    (tmp_path / "catalog.json").write_bytes(CATALOG)
    studio = Studio(
        tmp_path, {"game_audio": False, "ourtaiko_audio_dir": str(tmp_path / "shared")}
    )
    panel = SimpleNamespace(studio=studio)
    query = {"code": "O42", "local_library": "1"}
    monkeypatch.setattr(main, "request", SimpleNamespace(query=query))
    monkeypatch.setattr(
        library, "read_http", lambda *args: pytest.fail("unexpected network access")
    )
    try:
        response = json.loads((await main.TaikoAI.accompaniment(panel)).body)
        assert response == {
            "available": False,
            "code": "O42",
            "source": "",
            "shared": True,
            "reference": {"sha256": ROW["audioHash"], "size": ROW["audioSize"]},
        }
        (tmp_path / "audio" / "track.ogg").write_bytes(AUDIO)
        query["refresh"] = "1"
        response = json.loads((await main.TaikoAI.accompaniment(panel)).body)
        assert response == {"available": True, "code": "O42", "source": "已连接曲库"}
    finally:
        await studio.close()
