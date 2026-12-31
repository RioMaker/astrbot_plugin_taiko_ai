"""Chat routing, permissions and weighted selection over the two Oni courses."""

import base64
import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from .. import songbook
from ..chart import Problem, course_name, parse
from ..inputs import command
from ..library import Library, decode_catalog
from ..performance import Profile
from ..ranks import TARGETS, TICKS_PER_LEVEL
from ..songbook import Result, SongBook, random_filter
from .test_library import CATALOG


@pytest.mark.parametrize(
    ("course", "names", "limit"),
    [
        ("Easy", ("梅", "简单"), 5),
        ("Normal", ("竹", "一般", "普通"), 7),
        ("Hard", ("松", "困难"), 8),
        ("Oni", ("鬼", "表", "表魔王"), 10),
        ("Edit", ("里", "裏", "里魔王"), 10),
    ],
)
def test_difficulty_aliases_and_boundaries(course, names, limit):
    for name in names:
        assert course_name(command(f"/aiplay O123 {name}")["course"]) == course
        for n in range(1, limit + 1):
            assert random_filter(f"{name}{n}") == ((course,), n)
            assert random_filter(f"{name} {n}") == ((course,), n)
        for n in (-1, 0, limit + 1):
            with pytest.raises(Problem, match=f"参数超限.*1–{limit}"):
                random_filter(f"{name}{n}")


def test_bare_stars_and_explicit_oni():
    for raw in ("10", "１０", "魔王10", "魔王 ★10", "10星"):
        assert random_filter(raw) == (("Oni", "Edit"), 10)
    assert random_filter("") == (("Oni", "Edit"), None)
    assert random_filter("鬼") == (("Oni",), None)
    assert random_filter("松　８") == (("Hard",), 8)
    for raw in ("0", "-1", "11", "魔王11"):
        with pytest.raises(Problem, match="参数超限"):
            random_filter(raw)
    for raw in ("8 9", "松8.5", "鬼8里9", "不存在3"):
        with pytest.raises(Problem):
            random_filter(raw)


def test_explicit_play_default_wont_fall_through_to_edit():
    assert command("/aiplay Easy Come Easy Go")["song"] == "Easy Come Easy Go"
    args = command("/aiplay Test Song 2")
    assert args["song"] == "Test Song 2" and args["course"] == "Oni"
    tja = b"COURSE:Edit\n#START\n1,\n#END"
    with pytest.raises(Problem, match="可选 里"):
        parse(tja, args["course"])
    args = command("/aiplay O1748 里 段位=10")
    assert parse(tja, args["course"]).course == "Edit"
    assert args["level"] == "10"


@pytest.mark.parametrize(
    "text,level,song,course",
    [
        ("14.5 千本樱", "14.5", "千本樱", "Oni"),
        ("超人 千本樱", "14.3", "千本樱", "Oni"),
        ("金超人　千本樱 里", "14.75", "千本樱", "里"),
        ("金虹达人 1748", "15.5", "1748", "Oni"),
        ("金虹達人 O1748 鬼", "15.5", "O1748", "鬼"),
        ("金五级 Test Song 2", "1.75", "Test Song 2", "Oni"),
        ("初段 14 里", "6.7", "14", "里"),
        ("全不可 示例", "0", "示例", "Oni"),
        ("超人 里", None, "超人", "里"),
        ("超人气 星球", None, "超人气 星球", "Oni"),
        ("我的 超人", None, "我的 超人", "Oni"),
        ("超人 主题曲 段位=金超人", "14.75", "超人 主题曲", "Oni"),
        ("曲名 实力＝金虹达人", "15.5", "曲名", "Oni"),
        ("0.95 Test Song 2 松", "0.95", "Test Song 2", "松"),
        ("13 42 里", "13", "42", "里"),
        ("0 示例", "0", "示例", "Oni"),
        ("15.5", "15.5", "", "Oni"),
        ("14", None, "14", "Oni"),
        ("14 里 黄条=18", None, "14", "里"),
        ("1748 鬼", None, "1748", "鬼"),
        ("42 段位=0.15", "0.15", "42", "Oni"),
        ("10 Years Later ai=8", "8", "10 Years Later", "Oni"),
        ("2000系列", None, "2000系列", "Oni"),
    ],
)
def test_optional_strength_before_song(text, level, song, course):
    args = command("/aiplay " + text)
    assert (args.get("level"), args["song"], args["course"]) == (level, song, course)


def test_rank_aliases_match_all_normal_and_gold_profiles():
    for normal, gold in zip(TARGETS[::2], TARGETS[1::2], strict=True):
        name = normal.name.removesuffix("合格")
        for alias, target in (
            (name, normal),
            (normal.name, normal),
            ("金" + name, gold),
            (name + "金合格", gold),
            (gold.name, gold),
        ):
            numeric = command(f"/aiplay {target.tick / TICKS_PER_LEVEL:g} 示例")
            assert command(f"/aiplay {alias} 示例") == numeric
            assert command(f"/aiplay 示例 段位={alias}") == numeric
            assert Profile.read(numeric).roll == target.hz


def test_rank_with_attachment_and_manual_options():
    args = command("/aiplay 金超人 里 P2 气球=0 种子=42", has_chart=True)
    assert args["song"] == "" and args["course"] == "里" and args["side"] == "P2"
    assert Profile.read(args) == Profile(14.75, 40, 0, 42)
    assert command("/aiplay 金超人")["song"] == "金超人"


def test_strength_and_other_play_options():
    args = command("/太鼓演奏 14.5 O1748 里 P2 气球=0 种子=42")
    assert args["song"] == "O1748" and args["side"] == "P2"
    assert Profile.read(args) == Profile(14.5, 35.6, 0, 42)
    assert Profile.read(command("/aiplay ０．１５　示例")).level == 0.15
    for value in ("15.55", "-1", "14.51"):
        with pytest.raises(Problem, match="段位"):
            Profile.read(command(f"/aiplay {value} 千本樱"))


@pytest.mark.asyncio
async def test_play_number_resolution(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    songs = decode_catalog(CATALOG)
    monkeypatch.setattr(lib, "catalog", AsyncMock(return_value=songs))
    with pytest.raises(Problem, match="多首"):
        await lib.choose("42")
    assert (await lib.choose("f42")).source == "fanmade"
    songs.pop()
    assert (await lib.choose("42")).code == "O42"


@pytest.mark.asyncio
async def test_draw_every_bucket_and_resolve_matching_course(monkeypatch):
    # Both charts of each song are 10 stars. The winning bucket must carry
    # its course all the way into the card and the next play command.
    calls = []

    async def get(url, limit, *, missing_ok):
        parsed = urlsplit(url)
        q = parse_qs(parsed.query)
        song = {
            "title": "Test",
            "numberId": 42,
            "difficulties": [{"course": c, "level": 10} for c in ("Oni", "Edit")],
        }
        if parsed.path.endswith("/charts"):
            calls.append((parsed.path, q))
            assert q["level"] == ["10"]
            return json.dumps({"items": [song], "total": 1}).encode()
        return json.dumps(song).encode()

    monkeypatch.setattr(songbook, "read_http", get)
    book = SongBook()
    for index, (code, course, label) in enumerate(
        [
            ("O42", "Oni", "鬼"),
            ("F42", "Oni", "鬼"),
            ("O42", "Edit", "里"),
            ("F42", "Edit", "里"),
        ]
    ):
        draw = Mock(return_value=index)
        monkeypatch.setattr(songbook.random, "randrange", draw)
        result = await book.pick("10")
        draw.assert_called_once_with(4)
        assert (result.track.code, result.selected.course) == (code, course)
        assert f"/aiplay {code} {label}" in result.message
    assert len(calls) == 4


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    pytest.importorskip("astrbot")
    from astrbot.api.platform import (
        AstrBotMessage,
        MessageMember,
        MessageType,
        PlatformMetadata,
    )
    from astrbot.core.pipeline.context_utils import call_handler
    from astrbot.core.star.star_handler import star_handlers_registry

    from ..main import AstrMessageEvent, Comp, TaikoAI

    plugin = object.__new__(TaikoAI)
    plugin.studio = SimpleNamespace(
        config={}, start=Mock(side_effect=Problem("已送到演奏端"))
    )
    plugin.songbook = SongBook()
    plugin.songbook.lookup = AsyncMock(return_value=Result("查歌"))
    plugin.songbook.pick = AsyncMock(return_value=Result("随机"))
    handlers = [
        m for m in star_handlers_registry if m.handler_module_path == TaikoAI.__module__
    ]

    async def invoke(text, admin=False):
        msg = AstrBotMessage()
        msg.type = MessageType.GROUP_MESSAGE
        msg.sender = MessageMember("123", "Tester")
        msg.message_id = "local"
        msg.message = [Comp.Plain(text)]
        event = AstrMessageEvent(
            text.removeprefix("/"),
            msg,
            PlatformMetadata("aiocqhttp", "test", "test"),
            "local",
        )
        event.is_at_or_wake_command = True
        event.role = "admin" if admin else "member"
        matches = [
            m for m in handlers if all(f.filter(event, {}) for f in m.event_filters)
        ]
        assert len(matches) == 1, (text, matches)
        replies = []
        async for _ in call_handler(event, getattr(plugin, matches[0].handler_name)):
            if event.get_result() and event.get_result().chain:
                replies.extend(event.get_result().chain)
                event.clear_result()
        assert event.is_stopped()
        return replies

    return plugin, invoke


@pytest.mark.asyncio
async def test_admin_gate_applies_before_every_chat_action(chat):
    plugin, invoke = chat
    for command_text in (
        "/ai 千本樱",
        "/ai help",
        "/ai random 10",
        "/airandom 松8",
        "/ai play O1748",
        "/aiplay 14.5 千本樱",
        "/aiplay O1748 里",
        "/太鼓演奏 示例",
        "/太鼓搜 关键词",
        "/太鼓查 O1748",
        "/太鼓随机 鬼 8",
        "/taikoai 示例",
        "/taikoinfo O1748",
        "/taikorandom 10",
        "/taikosearch song",
    ):
        result = await invoke(command_text)
        assert "仅限 AstrBot 管理员" in result[0].text
    plugin.songbook.pick.assert_not_awaited()
    plugin.songbook.lookup.assert_not_awaited()
    plugin.studio.start.assert_not_called()
    plugin.studio.config["admin_only"] = False
    assert (await invoke("/ai 千本樱"))[0].text == "查歌"
    plugin.songbook.lookup.assert_awaited_once_with("千本樱", details=False)
    assert (await invoke("/aiplay O1748"))[0].text == "已送到演奏端"
    plugin.studio.config["admin_only"] = True
    assert "仅限" in (await invoke("/airandom 10"))[0].text


@pytest.mark.asyncio
async def test_new_commands_through_astrbot_filters(chat):
    plugin, invoke = chat
    for cmd in ("/airandom 10", "/ai random 10", "/ai   RANDOM　10"):
        assert (await invoke(cmd, True))[0].text == "随机"
        plugin.songbook.pick.assert_awaited_with("10")
    for cmd in ("/airandom", "/ai random"):
        assert (await invoke(cmd, True))[0].text == "随机"
        plugin.songbook.pick.assert_awaited_with("")
    await invoke("/ai O1748 里", True)
    plugin.songbook.lookup.assert_awaited_with("O1748 里", details=True)
    for cmd, course in (
        ("/aiplay 千本樱", "Oni"),
        ("/ai play 千本樱 里", "Edit"),
        ("/aiplay 千本樱 松", "Hard"),
    ):
        await invoke(cmd, True)
        args = plugin.studio.start.call_args.args[1]
        assert args["song"] == "千本樱" and course_name(args["course"]) == course
    for cmd in ("/aiplay", "/ai play", "/太鼓演奏", "/taikoai"):
        await invoke(f"{cmd} 14.5 O1748 里", True)
        plugin.studio.start.assert_called_with(
            "chat", {"song": "O1748", "course": "里", "level": "14.5"}, []
        )
        await invoke(f"{cmd} 金超人 千本樱", True)
        plugin.studio.start.assert_called_with(
            "chat", {"song": "千本樱", "course": "Oni", "level": "14.75"}, []
        )
    plugin.songbook = SongBook()
    for cmd in ("/ai random 竹8", "/airandom 竹0"):
        assert "参数超限" in (await invoke(cmd, True))[0].text
    result = await invoke("/ai help", True)
    assert len(result) == 1
    with Image.open(
        io.BytesIO(base64.b64decode(result[0].file.removeprefix("base64://")))
    ) as png:
        assert png.size == (1000, 1272)
        png.verify()
