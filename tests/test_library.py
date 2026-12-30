import hashlib
import json
import os
import time
import zipfile
from dataclasses import replace

import pytest

from .. import library
from ..chart import Problem
from ..inputs import command, prepare
from ..library import Library, decode_catalog, resource
from ..service import Studio

TJA = b"BPM:150\n#START\n1020,\n#END"
SHA = hashlib.sha256(TJA).hexdigest()
AUDIO = b"local-library-fixture"
ROW = {
    "id": "c" * 32,
    "numberId": 42,
    "title": "Test Track",
    "titleTranslations": {"zh": "测试曲目"},
    "audioHash": hashlib.sha256(AUDIO).hexdigest(),
    "audioSize": len(AUDIO),
    "difficulties": [{"course": "Oni", "level": 5}],
}
CATALOG = json.dumps(
    {
        "sources": [
            {"id": source, "catalog": {"charts": [dict(ROW, id=x * 32)]}}
            for source, x in (("official", "c"), ("fanmade", "f"))
        ]
    }
).encode()


def manifest(path=None):
    return json.dumps(
        {
            "chartId": ROW["id"],
            "resources": {
                "tja": {
                    "size": len(TJA),
                    "sha256": SHA,
                    "path": path or f"database/{SHA}.tja",
                },
                "audio": {"path": "ignored.ogg"},
            },
        }
    ).encode()


@pytest.mark.asyncio
async def test_guest_chart_only_and_local_matching(monkeypatch, tmp_path):
    calls = []

    async def fetch(url, limit):
        calls.append(url)
        if url.endswith("catalog"):
            return CATALOG
        if url.endswith("resources"):
            return manifest()
        assert url == f"https://distrib.ourtaiko.org/database/{SHA}.tja"
        return TJA

    monkeypatch.setattr(library, "read_http", fetch)
    lib = Library(tmp_path)
    assert len(await lib.search("测试")) == 2
    assert (await lib.search("TESTTRACK", "fanmade"))[0].code == "F42"
    with pytest.raises(Problem, match="多首"):
        await lib.choose("Test Track")
    song = await lib.choose("o42")
    assert await lib.chart(song) == TJA
    assert await lib.chart(song) == TJA and len(calls) == 3
    cache = tmp_path / "charts" / (song.uid + ".tja")
    cache.write_bytes(b"x" * len(TJA))
    assert await lib.chart(song) == TJA and len(calls) == 5
    (tmp_path / "audio").mkdir()
    mp3 = tmp_path / "audio" / "audio.mp3"
    mp3.write_bytes(AUDIO)
    assert lib.audio(song) == mp3
    assert lib.audio(replace(song, sha="0" * 64)) is None
    mp3.write_bytes(b"a" * len(AUDIO))
    assert lib.audio(song) is None


@pytest.mark.asyncio
async def test_offline_fallback_and_integrity(monkeypatch, tmp_path):
    def offline(url, limit):
        raise TimeoutError

    monkeypatch.setattr(library, "read_http", offline)
    with pytest.raises(Problem, match="曲库"):
        await Library(tmp_path).catalog()
    path = tmp_path / "catalog.json"
    path.write_bytes(CATALOG)
    os.utime(path, (1, 1))
    lib = Library(tmp_path)
    assert len(await lib.catalog()) == 2 and lib.stale

    async def corrupt(url, limit):
        return manifest() if url.endswith("resources") else b"x" * len(TJA)

    monkeypatch.setattr(library, "read_http", corrupt)
    with pytest.raises(Problem, match="校验"):
        await lib.chart(lib.songs[0])
    assert not (tmp_path / "charts").exists()


@pytest.mark.parametrize(
    "path",
    [
        "../bad.tja",
        "https://example.com/foo",
        "database/" + SHA + ".ogg",
        "other/" + ("a" * 64) + ".tja",
    ],
)
def test_reject_bad_resource(path):
    with pytest.raises(Problem):
        resource(decode_catalog(CATALOG)[0], manifest(path))


def test_zip_import(tmp_path):
    path = tmp_path / "pair.ZIP"
    with zipfile.ZipFile(path, "w") as f:
        f.writestr("song/test.tja", TJA)
        f.writestr("song/配乐.OGG", AUDIO)
    chart, music = prepare([path], tmp_path)
    assert chart == TJA and music.read_bytes() == AUDIO
    with zipfile.ZipFile(path, "w") as f:
        f.writestr("../escape.tja", TJA)
    with pytest.raises(Problem):
        prepare([path], tmp_path)
    with zipfile.ZipFile(path, "w") as f:
        f.writestr("one.tja", TJA)
        f.writestr("two.tja", TJA)
    with pytest.raises(Problem):
        prepare([path], tmp_path)


def test_command():
    assert command("/太鼓演奏 Test Song 里 段位=9.5 黄条=10 气球=60 P2 种子=8") == {
        "song": "Test Song",
        "course": "里",
        "level": "9.5",
        "roll": "10",
        "balloon": "60",
        "side": "P2",
        "seed": "8",
    }
    with pytest.raises(Problem):
        command("/太鼓演奏 等级别=0")


@pytest.mark.asyncio
async def test_concurrency_and_expiry(tmp_path):
    st = Studio(tmp_path, {})
    file = st.folder / "upload.tja"
    file.write_bytes(TJA)
    st.uploads["test"] = ("alice", file)
    with pytest.raises(Problem):
        st.start("bob", {"files": ["test"]})
    key, job = st.start("alice", {"files": ["test"]})
    with pytest.raises(Problem):
        st.lookup("bob", key)
    with pytest.raises(Problem):
        st.start("bob", {"song": "示例"})
    job.stop.set()
    await job.task
    assert "取消" in job.error and st.active is None
    job.created = time.time() - 3600
    os.utime(file, (1, 1))
    st.prune()
    assert not st.uploads and not st.jobs and not file.exists()
    await st.close()


def test_cache_limits(tmp_path, monkeypatch):
    from .. import service

    monkeypatch.setattr(service, "VIDEO_CACHE", 10)
    monkeypatch.setattr(library, "CHART_CACHE", 12)
    studio = Studio(tmp_path, {})
    base = tmp_path / "charts"
    base.mkdir()
    for n in range(3):
        key = f"{n:032x}"
        video = studio.folder / (key + ".mp4")
        video.write_bytes(b"12345")
        chart = base / (key + ".tja")
        chart.write_bytes(b"1234")
        chart.with_suffix(".json").write_bytes(b"{}")
        for p in (video, chart):
            stamp = time.time() - 10 + n
            os.utime(p, (stamp, stamp))
        studio.jobs[key] = service.Job("test", video, report="done")
    library.trim_charts(base)
    assert len(list(base.iterdir())) == 4
    assert not (base / ("0" * 32 + ".json")).exists()
    studio.prune()
    assert len(studio.jobs) == 2 and "0" * 32 not in studio.jobs
    assert sum(p.stat().st_size for p in studio.folder.glob("*.mp4")) == 10
    assert command("/太鼓演奏 示例 署名=测试·练习")["credit"] == "测试·练习"
