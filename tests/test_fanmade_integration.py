"""Use cached fanmade recording metadata with existing music sources, offline."""

import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

from .. import library, service
from .test_ese_integration import play, probe
from .test_library import AUDIO, CATALOG, TJA, manifest

pytestmark = pytest.mark.asyncio
OGG = b"OggS" + AUDIO
REFERENCE = {"sha256": hashlib.sha256(OGG).hexdigest(), "size": len(OGG)}


@pytest_asyncio.fixture
async def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    monkeypatch.setattr(
        library, "read_http", lambda *_: pytest.fail("unexpected network access")
    )
    charts = tmp_path / "charts"
    charts.mkdir()
    catalog = json.loads(CATALOG)
    for section in catalog["sources"]:
        row = section["catalog"]["charts"][0]
        del row["audioHash"], row["audioSize"]
        doc = json.loads(manifest())
        doc["chartId"] = row["id"]
        doc["resources"]["audio"] = {
            **REFERENCE,
            "path": f"fanmade/{REFERENCE['sha256']}.ogg",
            "contentType": "audio/ogg",
        }
        (charts / (row["id"] + ".json")).write_text(json.dumps(doc))
        (charts / (row["id"] + ".tja")).write_bytes(TJA)
    (tmp_path / "catalog.json").write_text(json.dumps(catalog))

    async def fetch(song, folder, stop):
        path = folder / "matched.ogg"
        path.write_bytes(OGG)
        return path

    def record(take, output, audio, *args, **kwargs):
        if audio:
            assert audio.read_bytes() == OGG
        output.touch()

    monkeypatch.setattr(service, "render", record)
    monkeypatch.setattr(service, "ffmpeg", lambda *_: "unused")
    instance = service.Studio(tmp_path, {"game_audio": False})
    instance.library.stale = True
    instance.ese = SimpleNamespace(
        enabled=True,
        available=AsyncMock(return_value=True),
        fetch=AsyncMock(side_effect=fetch),
    )
    try:
        yield instance
    finally:
        await instance.close()


async def test_panel_recovers_browser_reference_before_ese(studio, monkeypatch):
    result = await probe(studio, monkeypatch, "F42", local=True)
    assert not result["available"] and result["shared"]
    assert result["reference"] == REFERENCE
    studio.ese.available.assert_not_awaited()
    assert (await probe(studio, monkeypatch, "F42"))["source"] == service.ESE_SOURCE
    song = studio.ese.available.await_args.args[0]
    assert (
        song.code == "F42" and song.sha == REFERENCE["sha256"] and song.size == len(OGG)
    )
    studio.ese.fetch.assert_not_awaited()


async def test_cached_manifest_enables_paired_ese_on_direct_play(studio):
    job = await play(studio, "F42", require_music=True)
    assert not job.error and f"原曲（{service.ESE_SOURCE}）" in job.report
    studio.ese.fetch.assert_awaited_once()
    song, folder, _ = studio.ese.fetch.await_args.args
    assert (
        song.code == "F42" and song.sha == REFERENCE["sha256"] and song.size == len(OGG)
    )
    assert not folder.exists()


async def test_unmatched_chat_gives_attachment_command(studio):
    studio.ese.enabled = False
    _, job = studio.start("chat", {"song": "F42", "course": "鬼"})
    await job.task
    assert not job.error and "未匹配原曲" in job.report
    assert "引用" in job.report and "/aiplay F42 鬼" in job.report


async def test_uploads_and_import_do_not_contact_paired_library(studio):
    for name, data in (("music.ogg", OGG), ("chart.tja", TJA)):
        path = studio.folder / name
        path.write_bytes(data)
        studio.uploads[name] = ("admin", path)
    manual = await play(studio, "F42", files=["music.ogg"])
    assert "上传配乐" in manual.report
    browser = await play(studio, "F42", files=["music.ogg"], require_music=True)
    assert "原曲（本机曲库）" in browser.report
    imported = await play(studio, "", files=["chart.tja"])
    assert not imported.error and "纯鼓声" in imported.report
    studio.ese.fetch.assert_not_awaited()
    studio.ese.available.assert_not_awaited()


async def test_official_without_identity_never_uses_fanmade_manifest(
    studio, monkeypatch
):
    result = await probe(studio, monkeypatch, "O42", local=True)
    assert not result["available"] and "reference" not in result
    job = await play(studio, "O42")
    assert not job.error and "未匹配原曲" in job.report
    studio.ese.available.assert_not_awaited()
    studio.ese.fetch.assert_not_awaited()
