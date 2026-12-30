"""Local recordings are paired by administrator code or verified chart contents."""

import hashlib
import json
from dataclasses import replace

import pytest

from .. import __main__, library, service
from ..chart import Problem
from ..library import Library, decode_catalog
from ..service import Studio
from ..songbook import SongBook
from .test_library import AUDIO, CATALOG, ROW, TJA, manifest

CHART = (
    b"TITLE:Local Test\nTITLEJA:Local Alias\nSUBTITLE:--Test Artist\n"
    b"WAVE:../private.ogg\nCOURSE:Oni\nLEVEL:9\n"
    + TJA
    + b"\nCOURSE:Edit\nLEVEL:10\n#START\n1122,\n#END"
)


@pytest.fixture
def pair(tmp_path, monkeypatch):
    def forbid(*args, **kwargs):
        pytest.fail("a local chart must not contact a network service")

    monkeypatch.setattr(library, "read_http", forbid)
    folder = tmp_path / "songs"
    folder.mkdir()
    (folder / "L1.tja").write_bytes(CHART)
    (folder / "L1.OGG").write_bytes(AUDIO)
    return folder


@pytest.mark.asyncio
async def test_local_chat_panel_and_offline_play(pair, tmp_path):
    lib = Library(tmp_path)
    song = await lib.choose("Local Test")
    assert await lib.choose("#ｌ１") == await lib.choose("LocalAlias") == song
    assert await lib.search("artist", "local") == [song]
    assert song.public() == {
        "title": "Local Test",
        "subtitle": "Test Artist",
        "code": "L1",
        "courses": {"Oni": 9, "Edit": 10},
    }
    assert await lib.chart(song) == CHART
    assert await lib.soundtrack(song) == pair / "L1.OGG"
    book = SongBook(lib)
    for term in ("本地", "本地 Test", "Local Test", "L1 里"):
        reply = await book.lookup(term)
        assert reply.track is None and "L1  Local Test" in reply.message
        assert "/aiplay L1 " + ("里" if "里" in term else "鬼") in reply.message
    assert "没有匹配" in (await book.lookup("L8")).message
    with pytest.raises(Problem, match="未找到"):
        await lib.choose("L8")
    (pair / "L1.tja").write_bytes(CHART.replace(b"Local Test", b"Other Test"))
    assert not lib.audio(song)
    with pytest.raises(Problem, match="已变更"):
        await lib.chart(song)
    assert (await lib.choose("L1")).title == "Other Test"


@pytest.mark.asyncio
async def test_reject_symlinks_untrusted_names_and_ambiguous_audio(pair, tmp_path):
    lib = Library(tmp_path)
    (tmp_path / "private.ogg").write_bytes(AUDIO)
    (pair / "L2.tja").symlink_to(pair / "L1.tja")
    (pair / "L3.tja").write_bytes(b"invalid")
    (pair / "L0.tja").write_bytes(CHART)
    (pair / "L01.tja").write_bytes(CHART)
    (pair / "O42.tja").write_bytes(CHART)
    (pair / "L1.ogg.mp3").write_bytes(AUDIO)
    (song,) = await lib.search("", "local")
    assert lib.audio(song) == pair / "L1.OGG"
    (pair / "L1.wav").write_bytes(AUDIO)
    assert not lib.audio(song)
    (pair / "L1.wav").unlink()
    (pair / "L1.OGG").unlink()
    assert not lib.audio(song)
    (pair / "L1.ogg").symlink_to(tmp_path / "private.ogg")
    assert not lib.audio(song)
    assert not lib.audio(replace(song, code="../private"))
    with pytest.raises(Problem):
        await lib.chart(replace(song, code="../private"))
    pair.rename(tmp_path / "other")
    pair.symlink_to(tmp_path / "other", target_is_directory=True)
    assert not await lib.search("", "local")
    assert not lib.audio(song)


@pytest.mark.asyncio
async def test_code_priority_multiple_sources_and_pagination(pair, tmp_path):
    (tmp_path / "catalog.json").write_bytes(CATALOG)
    for code in range(2, 10):
        (pair / f"L{code}.tja").write_bytes(CHART)
    (pair / "L10.tja").write_bytes(CHART.replace(b"Local Test", b"O42"))
    lib = Library(tmp_path)
    assert len(await lib.search()) == 12
    assert (await lib.choose("o42")).source == "official"
    assert [s.code for s in await lib.search("", "fanmade")] == ["F42"]
    with pytest.raises(Problem, match="多首"):
        await lib.choose("Local Test")
    assert lib.match_upload(CHART) is None
    book = SongBook(lib)
    assert "下一页 /ai 本地 页=2" in (await book.lookup("本地")).message
    assert "/aiplay L9 鬼" in (await book.lookup("本地 页=2")).message


@pytest.mark.asyncio
async def test_cached_upload_exact_identity_only(pair, tmp_path):
    lib = Library(tmp_path)
    assert lib.match_upload(CHART).code == "L1"
    assert not lib.match_upload(CHART + b"\n")
    (tmp_path / "catalog.json").write_bytes(CATALOG)
    charts = tmp_path / "charts"
    charts.mkdir()
    meta = charts / (ROW["id"] + ".json")
    meta.write_bytes(manifest())
    assert lib.match_upload(TJA).code == "O42"
    assert lib.match_upload(TJA.replace(b"1020", b"2020")) is None
    conflict = json.loads(manifest())
    conflict["resources"]["audio"]["sha256"] = "0" * 64
    meta.write_text(json.dumps(conflict))
    assert lib.match_upload(TJA) is None
    meta.write_bytes(manifest())
    data = json.loads(CATALOG)
    data["sources"][1]["catalog"]["charts"][0]["audioHash"] = "1" * 64
    (tmp_path / "catalog.json").write_text(json.dumps(data))
    (charts / ("f" * 32 + ".json")).write_text(
        manifest().decode().replace(ROW["id"], "f" * 32)
    )
    assert lib.match_upload(TJA) is None


@pytest.mark.asyncio
async def test_playlist_upload_precedence_and_missing_audio(
    pair, tmp_path, monkeypatch
):
    used = []

    def capture(take, output, audio, *args, **kwargs):
        used.append((audio, kwargs["matched"], kwargs["credit"]))
        output.touch()

    monkeypatch.setattr(service, "render", capture)
    st = Studio(tmp_path, {"renderer": "内置舞台"})
    try:

        async def play(**args):
            _, job = st.start("user", args)
            await job.task
            return job

        for filename, data in (("chart.tja", CHART), ("manual.wav", AUDIO)):
            item = st.folder / filename
            item.write_bytes(data)
            st.uploads[filename] = ("user", item)
        for args in ({"song": "L1"}, {"files": ["chart.tja"]}):
            job = await play(**args, require_music=True)
            assert not job.error and "原曲（本地谱包）" in job.report
            assert used[-1] == (pair / "L1.OGG", True, "Test Artist · Local Test")
        for args in (
            {"song": "Local Test", "files": ["manual.wav"]},
            {"files": ["chart.tja", "manual.wav"]},
        ):
            job = await play(**args, credit="Replacement")
            assert not job.error and "上传配乐" in job.report
            assert used[-1] == (st.folder / "manual.wav", False, "Replacement")
        (pair / "L1.OGG").unlink()
        assert "原曲已不可用" in (await play(song="L1", require_music=True)).error
        assert "未匹配原曲" in (await play(song="L1")).report
        assert used[-1][:2] == (None, False)
    finally:
        await st.close()


@pytest.mark.asyncio
async def test_connected_object_source_and_hash_validation(tmp_path):
    st = Studio(tmp_path, {"game_audio": False})
    try:
        data = b"OggS" + AUDIO
        sha = hashlib.sha256(data).hexdigest()
        song = replace(decode_catalog(CATALOG)[0], sha=sha, size=len(data))
        obj = tmp_path / "audio" / "objects" / sha[:2] / sha
        obj.parent.mkdir(parents=True)
        obj.write_bytes(data)
        assert await st.soundtrack(song, None) == (obj, "已连接曲库")
        obj.write_bytes(b"OggS" + b"-" * len(AUDIO))
        assert await st.soundtrack(song, None) == (None, "")
    finally:
        await st.close()


def test_cli_only_uses_one_sibling_literal_stem(pair, tmp_path, monkeypatch):
    paths = []

    def render(take, output, audio, **kwargs):
        paths.append((audio, kwargs["matched"]))
        return 1

    monkeypatch.setattr(__main__, "render", render)
    chart = pair / "[demo].tja"
    chart.write_bytes(CHART)
    audio = chart.with_suffix(".ogg")
    other = pair / "d.ogg"
    other.write_bytes(AUDIO)
    audio.write_bytes(AUDIO)
    args = [str(chart), "-o", str(tmp_path / "out.mp4")]
    __main__.main(args)
    __main__.main([*args, "--no-audio"])
    __main__.main([*args, "--audio", str(other)])
    chart.with_suffix(".mp3").write_bytes(AUDIO)
    __main__.main(args)
    assert paths == [(audio, True), (None, False), (other, True), (None, False)]
