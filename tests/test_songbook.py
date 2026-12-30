"""Public search and card generation without the game, music or a live site."""

import asyncio
import base64
import io
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from .. import songbook
from ..chart import Problem
from ..songbook import SongBook, Track
from ..songcard import render_card

METRICS = {
    "stamina": 7.15,
    "handspeed": 3.58,
    "burst": 1.19,
    "rhythm": 2.19,
    "complex": 6.95,
}
RATING = dict(METRICS, mainConstant=5.347, route="unbranched")
ROW = {
    "numberId": 1748,
    "title": "Senbonzakura",
    "titleTranslations": {"zh": "千本樱"},
    "subtitle": "--Artist",
    "duration": 180.85,
    "categoryIds": ["vocaloid"],
    "bpm": 154,
    "difficulties": [
        {"course": "Oni", "level": 7},
        {"course": "Edit", "level": 8, "constants": [RATING]},
    ],
}


def reply(**data):
    return json.dumps(data).encode()


@pytest.fixture
def site(monkeypatch):
    calls = []

    async def get(url, limit, *, missing_ok):
        path = urlsplit(url)
        assert path.hostname == "net.ourtaiko.org"
        calls.append((path.path, parse_qs(path.query)))
        assert limit <= 1 << 20
        if path.path.endswith("/charts"):
            assert not missing_ok
            if "fanmade" in path.path:
                return reply(items=[], total=0)
            return reply(
                items=[dict(ROW, difficulties=[{"course": "Edit", "level": 8}])],
                total=1,
            )
        assert missing_ok
        if path.path.endswith("/official/charts/1748"):
            return reply(**ROW)
        if path.path.endswith("/charts/748"):
            return reply(
                **dict(
                    ROW,
                    numberId=748,
                    titleTranslations={},
                    title="Other" if "official" in path.path else "Fan Track",
                )
            )
        return None

    monkeypatch.setattr(songbook, "read_http", get)
    return calls


@pytest.mark.asyncio
async def test_detail_cache_and_codes(site):
    book = SongBook()
    r, s = await asyncio.gather(book.lookup("O1748 里"), book.lookup("#ｏ１７４８"))
    assert len(site) == 1 and site[0][0].endswith("/official/charts/1748")
    assert r.selected.course == "Edit" and s.selected.course == "Oni"
    assert r.track.subtitle == "Artist" and r.track.duration == "03:01"
    assert r.selected.rating.values == tuple(METRICS.values())
    assert "5.35" in r.message and "/aiplay O1748 里" in r.message
    assert r.track.url == "https://net.ourtaiko.org/official/charts/1748"
    assert (await book.lookup("F748")).track.url.endswith("fanmade/charts/748")
    missing = await book.lookup("F900")
    assert not missing.track and "没有找到" in missing.message
    with pytest.raises(Problem, match="没有这个难度"):
        await book.lookup("O1748 困难")


@pytest.mark.asyncio
async def test_overlapping_numbers(site):
    r = await SongBook().lookup("748")
    assert "O748  Other" in r.message and "F748  Fan Track" in r.message
    assert not r.track and len(site) == 2


@pytest.mark.asyncio
async def test_name_lookup_is_paginated_then_fetches_detail(site):
    book = SongBook()
    listing = await book.lookup("曲名=2000 页=2", details=False)
    assert not listing.track and len(site) == 2
    assert site[0][1] == {"q": ["2000"], "page": ["2"], "pageSize": ["5"]}
    result = await book.lookup("猫 & 桜 里")
    assert site[2][1]["q"] == ["猫 & 桜"]
    assert len(site) == 5 and result.selected.rating.values == tuple(METRICS.values())
    assert (await book.lookup("1748")).track.code == "O1748"
    assert not any("resources" in path or "catalog" in path for path, _ in site)


@pytest.mark.asyncio
async def test_random_uses_filtered_pages(site):
    r = await SongBook().pick("里 8")
    assert r.track.code == "O1748" and r.selected.level == 8
    for _, params in site[:2]:
        assert params == {
            "page": ["1"],
            "pageSize": ["1"],
            "course": ["Edit"],
            "level": ["8"],
        }


@pytest.mark.asyncio
async def test_partial_failure_and_corrupt_detail(monkeypatch):
    async def get(url, *args, **kwargs):
        if "fanmade" in url:
            raise Problem("unavailable")
        return reply(**ROW)

    monkeypatch.setattr(songbook, "read_http", get)
    r = await SongBook().lookup("1748")
    assert not r.track and "自制曲库暂不可用" in r.message and "O1748" in r.message
    with pytest.raises(Problem, match="暂时无法"):
        await SongBook().lookup("O700")


@pytest.mark.asyncio
async def test_reject_invalid_queries(site):
    for text in ("", "   ", "a" * 129, "Test 页=0", "曲名="):
        with pytest.raises(Problem):
            await SongBook().lookup(text)
    for text in ("里 15", "鬼 10 2", "abc"):
        with pytest.raises(Problem):
            await SongBook().pick(text)
    assert site == []


def test_single_route_metrics_and_incomplete_data():
    song = Track.parse(
        "fanmade",
        dict(
            ROW,
            difficulties=[
                {
                    "course": "Oni",
                    "level": 9,
                    "constants": [
                        dict(RATING, route="normal", mainConstant=2, burst=9),
                        dict(RATING, route="master", mainConstant=11, burst=0),
                    ],
                }
            ],
        ),
    )
    d = song.select()
    assert d.rating.route == "达人" and d.rating.values[2] == 0
    assert "分支=M" in song.caption(d)
    partial = Track.parse(
        "official",
        dict(
            ROW,
            difficulties=[
                {
                    "course": "Edit",
                    "level": 8,
                    "constants": [dict(RATING, complex=None)],
                }
            ],
        ),
    )
    assert partial.select().rating.values is None
    assert render_card(partial, partial.select()).startswith(b"\x89PNG")


def test_card_has_source_and_is_not_written_to_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    song = Track.parse("official", ROW)
    png = render_card(song, song.select("Edit"))
    with Image.open(io.BytesIO(png)) as im:
        assert im.size == (1000, 1272) and im.info["Source"] == song.url
        im.verify()
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_astrbot_lookup_messages(tmp_path, monkeypatch, site):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    pytest.importorskip("astrbot")
    from astrbot.api.platform import (
        AstrBotMessage,
        MessageMember,
        MessageType,
        PlatformMetadata,
    )
    from astrbot.core.pipeline.context_utils import call_handler

    from ..main import AstrMessageEvent, Comp, TaikoAI

    plugin = object.__new__(TaikoAI)
    plugin.songbook = SongBook()
    plugin.studio = SimpleNamespace(config={})
    for handler, text, has_image in (
        (plugin.cmd_search, "太鼓搜 千本樱", False),
        (plugin.cmd_info, "太鼓查 O1748 里", True),
        (plugin.cmd_random, "太鼓随机 里 8", True),
    ):
        msg = AstrBotMessage()
        msg.type = MessageType.GROUP_MESSAGE
        msg.sender = MessageMember("1234", "Tester")
        msg.message_id = "1"
        msg.message = [Comp.Plain(text)]
        event = AstrMessageEvent(
            text, msg, PlatformMetadata("aiocqhttp", "test", "test"), "local"
        )
        event.role = "admin"
        replies = []
        async for _ in call_handler(event, handler):
            if event.get_result() and event.get_result().chain:
                replies.append(event.get_result().chain)
                event.clear_result()
        assert len(replies) == 1
        chain = replies[0]
        if has_image:
            assert isinstance(chain[0], Comp.Image)
            assert base64.b64decode(chain[0].file.removeprefix("base64://")).startswith(
                b"\x89PNG"
            )
            assert "https://net.ourtaiko.org/official/charts/1748" in chain[1].text
        else:
            assert "/ai O1748" in chain[0].text
