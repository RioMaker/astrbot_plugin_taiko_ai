"""Only render jobs for unmatched online charts may request a paired Mac's audio."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

from .. import library, service
from .test_accompaniment import recording_manifest
from .test_library import AUDIO, CATALOG, ROW, TJA, manifest

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    monkeypatch.setattr(
        library, "read_http", lambda *args: pytest.fail("unexpected network access")
    )
    (tmp_path / "catalog.json").write_bytes(CATALOG)
    charts = tmp_path / "charts"
    charts.mkdir()
    (charts / (ROW["id"] + ".json")).write_bytes(manifest())
    (charts / (ROW["id"] + ".tja")).write_bytes(TJA)

    async def fetch(song, folder, stop):
        audio = folder / "matched.ogg"
        audio.write_bytes(AUDIO)
        return audio

    link = SimpleNamespace(
        enabled=True,
        available=AsyncMock(return_value=True),
        fetch=AsyncMock(side_effect=fetch),
    )

    def make_link(root):
        assert root == tmp_path.resolve()
        return link

    def record(take, output, audio, *args, **kwargs):
        if audio:
            assert audio.read_bytes() == AUDIO
        instance.rendered.append((audio, kwargs["matched"], kwargs["credit"]))
        output.touch()

    monkeypatch.setattr(service, "EseLink", make_link)
    monkeypatch.setattr(service, "render", record)
    monkeypatch.setattr(service, "ffmpeg", lambda *args: "unused")
    instance = service.Studio(tmp_path, {"game_audio": False})
    instance.library.stale = True
    instance.rendered = []
    try:
        yield instance
    finally:
        await instance.close()


async def play(studio, song="O42", **kwargs):
    _, job = studio.start("admin", {"song": song, **kwargs})
    await job.task
    return job


async def probe(studio, monkeypatch, code="O42", local=False):
    pytest.importorskip("astrbot")
    from .. import main

    query = {"code": code, "local_library": "1" if local else "0"}
    monkeypatch.setattr(main, "request", SimpleNamespace(query=query))
    panel = SimpleNamespace(studio=studio)
    return json.loads((await main.TaikoAI.accompaniment(panel)).body)


async def test_panel_checks_browser_first_and_only_probes_ese(studio, monkeypatch):
    song = await studio.library.choose("O42")
    assert await studio.soundtrack(song, None) == (None, "")
    first = await probe(studio, monkeypatch, local=True)
    assert not first["available"] and first["shared"]
    assert first["reference"] == {"sha256": song.sha, "size": song.size}
    studio.ese.available.assert_not_awaited()
    assert await probe(studio, monkeypatch) == {
        "code": "O42",
        "available": True,
        "source": "Mac ESE 曲库",
    }
    studio.ese.available.assert_awaited_once_with(song)
    studio.ese.available.return_value = False
    assert not (await probe(studio, monkeypatch))["available"]
    studio.ese.fetch.assert_not_awaited()


async def test_ese_fetched_once_into_the_active_job_and_removed(studio):
    song = await studio.library.choose("O42")
    job = await play(studio, require_music=True)
    assert not job.error and "原曲（Mac ESE 曲库）" in job.report
    [(audio, matched, credit)] = studio.rendered
    assert matched and credit == song.title
    assert audio.parent.parent == studio.folder and not audio.parent.exists()
    studio.ese.fetch.assert_awaited_once_with(song, audio.parent, job.stop)
    studio.ese.available.assert_not_awaited()


@pytest.mark.parametrize("shared", [False, True])
async def test_server_music_precedes_ese(studio, monkeypatch, shared):
    song = await studio.library.choose("O42")
    if shared:
        studio.library.shared = studio.root / "mount"
        studio.library.shared.mkdir()
        (studio.root / "charts" / (song.uid + ".json")).write_bytes(
            recording_manifest(song)
        )
        path = studio.library.shared / (song.sha + ".ogg")
    else:
        path = studio.root / "audio" / "existing.ogg"
    path.write_bytes(AUDIO)
    response = await probe(studio, monkeypatch)
    assert response["available"] and "ESE" not in response["source"]
    assert not (await play(studio)).error
    assert studio.rendered == [(path, True, song.title)]
    studio.ese.available.assert_not_awaited()
    studio.ese.fetch.assert_not_awaited()


async def test_upload_browser_match_and_imported_cloud_chart_skip_ese(studio):
    for name, data in (("music.ogg", AUDIO), ("chart.tja", TJA)):
        path = studio.folder / name
        path.write_bytes(data)
        studio.uploads[name] = ("admin", path)
    assert "上传配乐" in (await play(studio, files=["music.ogg"])).report
    browser = await play(studio, files=["music.ogg"], require_music=True)
    assert "原曲（本机曲库）" in browser.report
    assert studio.library.match_upload(TJA).code == "O42"
    imported = await play(studio, song="", files=["chart.tja"])
    assert "未匹配原曲" in imported.report
    studio.ese.fetch.assert_not_awaited()
    studio.ese.available.assert_not_awaited()


@pytest.mark.parametrize("code", ["示例", "L1", "O42"])
async def test_demo_local_and_invalid_hash_never_contact_ese(studio, monkeypatch, code):
    if code == "L1":
        studio.library.local.mkdir()
        (studio.library.local / "L1.tja").write_bytes(b"TITLE:Practice\n" + TJA)
    elif code == "O42":
        catalog = CATALOG.replace(ROW["audioHash"].encode(), b"invalid")
        (studio.root / "catalog.json").write_bytes(catalog)
    assert not (await probe(studio, monkeypatch, code))["available"]
    assert not (await play(studio, song=code)).error
    studio.ese.available.assert_not_awaited()
    studio.ese.fetch.assert_not_awaited()


async def test_unpaired_mac_is_not_offered_or_contacted(studio, monkeypatch):
    studio.ese.enabled = False
    assert not (await probe(studio, monkeypatch, local=True))["shared"]
    assert not (await probe(studio, monkeypatch))["available"]
    assert "纯鼓声" in (await play(studio)).report
    studio.ese.available.assert_not_awaited()
    studio.ese.fetch.assert_not_awaited()


async def test_ese_miss_preserves_required_music_and_cancellation(studio):
    studio.ese.fetch.side_effect = None
    studio.ese.fetch.return_value = None
    assert "原曲已不可用" in (await play(studio, require_music=True)).error
    assert "未匹配原曲，纯鼓声" in (await play(studio)).report

    async def cancel(song, folder, stop):
        stop.set()

    studio.ese.fetch.side_effect = cancel
    assert "演奏已取消" in (await play(studio, require_music=True)).error
    assert studio.rendered == [(None, False, "")]
