"""Resolve full OGG identities via OurTaiko metadata, using local test pulses only."""

import asyncio
import hashlib
import json
import subprocess
from dataclasses import replace

import numpy as np
import pytest

from .. import library, service
from ..media import RATE, ffmpeg
from ..service import Studio
from .test_library import CATALOG, TJA, manifest
from .test_video import make_wave


def catalog_and_manifest(root, blob):
    sha = hashlib.sha256(blob).hexdigest()
    catalog = json.loads(CATALOG)
    row = catalog["sources"][1]["catalog"]["charts"][0]
    del row["audioHash"], row["audioSize"]
    (root / "catalog.json").write_text(json.dumps(catalog))
    doc = json.loads(manifest())
    doc["chartId"] = row["id"]
    doc["resources"]["audio"] = {
        "sha256": sha,
        "size": len(blob),
        "path": "fanmade/" + sha + ".ogg",
        "contentType": "audio/ogg",
    }
    return doc


@pytest.mark.asyncio
async def test_fanmade_manifest_to_mp4_without_address(tmp_path, monkeypatch):
    wave = tmp_path / "pulse.wav"
    make_wave(wave)
    exe = await asyncio.to_thread(ffmpeg)
    blob = await asyncio.to_thread(
        subprocess.check_output,
        [exe, "-v", "error", "-i", str(wave), "-c:a", "libvorbis", "-f", "ogg", "-"],
    )
    doc = catalog_and_manifest(tmp_path, blob)
    calls = []

    async def serve(url, limit):
        calls.append(url)
        if url.endswith("/distribution/source"):
            return b"{}"
        if url == f"{library.SITE}/sources/fanmade/charts/{doc['chartId']}?by=id":
            return json.dumps(
                {"id": doc["chartId"], "audioHash": doc["resources"]["audio"]["sha256"]}
            ).encode()
        if url == f"{library.SITE}/sources/fanmade/charts/{doc['chartId']}/resources":
            return json.dumps(doc).encode()
        assert url == library.CDN + doc["resources"]["tja"]["path"]
        return TJA

    monkeypatch.setattr(library, "read_http", serve)
    studio = Studio(tmp_path, {"game_audio": False, "renderer": "内置舞台", "fps": 20})
    try:
        song = await studio.library.choose("F42")
        assert not calls and not song.has_recording
        cached = tmp_path / "audio" / doc["resources"]["audio"]["path"]
        cached.parent.mkdir()
        cached.write_bytes(blob)
        _, job = studio.start(
            "chat", {"song": "F42", "level": 0, "require_music": True}
        )
        await job.task
        assert not job.error and "原曲（已连接曲库）" in job.report
        assert len(calls) == 4 and cached.read_bytes() == blob
        pcm = await asyncio.to_thread(
            subprocess.check_output,
            [exe, "-v", "error", "-i", str(job.path), "-ac", "1", "-f", "s16le", "-"],
        )
        samples = np.frombuffer(pcm, "<i2")
        # The test pulse comes 250 ms after the first bar with no AI hits.
        assert np.flatnonzero(abs(samples) > 1000)[0] / RATE == pytest.approx(
            1.75, abs=0.01
        )
    finally:
        await studio.close()


@pytest.mark.asyncio
async def test_manifest_rejects_preview_wrong_track_and_bad_ogg(tmp_path, monkeypatch):
    doc = catalog_and_manifest(tmp_path, b"OggS1234")
    lib = library.Library(tmp_path)
    song = await lib.choose("F42")
    path = tmp_path / "charts" / (song.uid + ".json")
    path.parent.mkdir()
    monkeypatch.setattr(
        library, "read_http", lambda *_: pytest.fail("unexpected request")
    )
    audio = doc["resources"].pop("audio")
    doc["resources"]["preview"] = audio
    for override in (
        None,
        {"path": "https://invalid.example/" + audio["path"]},
        {"path": "../" + audio["path"]},
        {"path": "other.ogg"},
        {"contentType": "audio/mpeg"},
        {"size": library.MAX_AUDIO + 1},
        {"size": True},
        {"sha256": "bad"},
    ):
        if override:
            doc["resources"]["audio"] = dict(audio, **override)
        path.write_text(json.dumps(doc))
        assert await lib.with_recording(song, offline=True) == song
    doc["resources"]["audio"] = audio
    path.write_text(json.dumps(dict(doc, chartId="a" * 32)))
    assert await lib.with_recording(song, offline=True) == song
    path.write_text(json.dumps(doc))
    known = replace(song, sha="0" * 64, size=12)
    assert await lib.with_recording(known, offline=True) == known
    assert (await lib.with_recording(song)).sha == audio["sha256"]


@pytest.mark.asyncio
@pytest.mark.parametrize("layout", ["fanmade", "objects", "flat"])
async def test_new_audio_immediately_available_during_index_ttl(tmp_path, layout):
    data = b"OggS" + b"test"
    sha = hashlib.sha256(data).hexdigest()
    root = tmp_path / "audio"
    root.mkdir()
    lib = library.Library(tmp_path, str(tmp_path / "primary"))
    song = replace(library.decode_catalog(CATALOG)[1], sha=sha, size=len(data))
    assert await lib.soundtrack(song) is None
    path = {
        "fanmade": root / "fanmade" / (sha + ".ogg"),
        "objects": root / "objects" / sha[:2] / sha,
        "flat": root / (sha + ".ogg"),
    }[layout]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * len(data))
    assert await lib.soundtrack(song) is None
    path.write_bytes(data)
    assert await lib.soundtrack(song) == path
    path.unlink()
    outside = tmp_path / "other.ogg"
    outside.write_bytes(data)
    path.symlink_to(outside)
    assert await lib.soundtrack(song) is None


@pytest.mark.asyncio
async def test_multiple_player_caches_and_opt_out(tmp_path, monkeypatch):
    data = b"OggS" + b"test"
    sha = hashlib.sha256(data).hexdigest()
    song = replace(library.decode_catalog(CATALOG)[1], sha=sha, size=len(data))
    first = tmp_path / "capture" / "cache" / "fanmade"
    second = tmp_path / "Applications/OurTaikoPlay.app/cache/fanmade"
    path = second / "objects" / sha[:2] / sha
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    monkeypatch.setattr(service, "cache_root", lambda *_: first)
    monkeypatch.setattr(service.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(service.sys, "platform", "darwin")
    studio = Studio(tmp_path, {})
    try:
        assert await studio.soundtrack(song, None) == (path, "OurTaikoPlay 缓存")
        studio.config["game_audio"] = False
        assert await studio.soundtrack(song, None) == (None, "")
    finally:
        await studio.close()
