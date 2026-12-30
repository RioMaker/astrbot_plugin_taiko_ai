"""Chat, dashboard and playback must resolve the same typed aliases."""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from .. import library, songbook
from ..chart import Problem, parse
from ..library import Library, key, search_terms, song_names
from ..songbook import SongBook
from .test_library import ROW, TJA


def test_alias_groups_are_unambiguous():
    table = Path(library.__file__).parent / "assets" / "song_aliases.json"
    groups = json.loads(table.read_text(encoding="utf-8"), object_pairs_hook=list)
    seen = set()
    for title, aliases in groups:
        assert aliases and isinstance(aliases, list)
        names = [title, *aliases]
        for name in names:
            assert isinstance(name, str) and 0 < len(name) <= 128
            normalized = key(name)
            assert normalized and normalized not in seen, name
            assert not re.fullmatch(r"#?[lof]?\d+", normalized)
            seen.add(normalized)
            assert search_terms(name)[0] == title
            assert set(song_names(name)) == {key(n) for n in names}


@pytest.mark.parametrize(
    ("query", "title"),
    [
        ("成佛", "万戈イム－一ノ十"),
        ("北玉", "きたさいたま2000"),
        ("幽玄之亂", "幽玄ノ乱"),
        ("初音未来的消失", "初音ミクの消失"),
        ("六兆年", "六兆年と一夜物語"),
        ("Ｑ b Ｙ", "千本桜"),
        ("ｆｄ", "FREEDOM DiVE↓"),
        ("千本樱小林幸子版", "千本桜 ver.小林幸子"),
        ("狂千本", "［狂］千本桜"),
        ("猫 & 桜", "猫 & 桜"),
    ],
)
def test_search_title(query, title):
    assert search_terms(query)[0] == title


@pytest.mark.asyncio
async def test_search_and_play_by_alias(tmp_path):
    rows = [
        dict(ROW, numberId=1, title="Infinite Rebellion", titleTranslations={}),
        dict(ROW, numberId=2, title="Bird", subtitle="IR"),
        dict(ROW, numberId=3, title="Senbonzakura", titleTranslations={}),
        dict(ROW, numberId=4, title="Other", titleTranslations={"ja": "夜に駆ける"}),
    ]
    fan = [
        dict(ROW, numberId=1, title="[狂] 千本桜", titleTranslations={}),
        dict(ROW, numberId=2, title="向夜晚奔去", titleTranslations={}),
        dict(ROW, numberId=3, title="北埼玉2000特别版", titleTranslations={}),
    ]
    catalog = {
        "sources": [
            {"id": "official", "catalog": {"charts": rows}},
            {"id": "fanmade", "catalog": {"charts": fan}},
        ]
    }
    (tmp_path / "catalog.json").write_text(json.dumps(catalog))
    lib = Library(tmp_path)
    assert [s.code for s in await lib.search("i r")] == ["O1"]
    assert [s.code for s in await lib.search("QBY")] == ["O3", "F1"]
    assert [s.code for s in await lib.search("千本樱", "fanmade")] == ["F1"]
    assert (await lib.choose("ＱＢＹ")).code == "O3"
    assert (await lib.choose("千本櫻")).title == "Senbonzakura"
    assert (await lib.choose("f1")).code == "F1"
    assert (await lib.choose("北埼玉")).code == "F3"
    with pytest.raises(Problem, match="多首") as exc:
        await lib.choose("夜奔")
    assert "O4" in str(exc.value) and "F2" in str(exc.value)


@pytest.mark.asyncio
async def test_local_titles_and_aliases_work_offline(tmp_path, monkeypatch):
    async def offline(*args, **kwargs):
        pytest.fail("local title or alias must resolve without a network request")

    monkeypatch.setattr(library, "read_http", offline)
    monkeypatch.setattr(songbook, "read_http", offline)
    lib = Library(tmp_path)
    lib.local.mkdir()
    titles = (
        "TITLE:My Song\nTITLEJA:幽玄ノ乱\nTITLEZH:自定中文名\nTITLEZH_TW:自訂繁體名\n"
    )
    (lib.local / "L1.tja").write_bytes(titles.encode() + TJA)
    other = "TITLECN:本地测试\nTITLEEN:Local Test\n".encode() + TJA
    (lib.local / "L2.tja").write_bytes(other)
    assert parse(other).title == "本地测试"
    for query in ("幽玄", "幽玄之乱", "ＹＸＺＬ", "自定中文名", "自訂繁體名"):
        assert (await lib.choose(query)).title == "My Song"
        assert "L1  My Song" in (await SongBook(lib).lookup(query)).message
    assert "L1  My Song" in (await SongBook(lib).lookup("本地 幽玄")).message
    assert (await lib.choose("LocalTest")).title == "本地测试"


@pytest.mark.asyncio
async def test_chat_pagination_exact_priority_and_fallback(monkeypatch):
    calls = []

    async def get(url, limit, *, missing_ok):
        assert not missing_ok
        parsed = urlsplit(url)
        params = parse_qs(parsed.query)
        source = parsed.path.split("/")[-2]
        q = params["q"][0]
        calls.append((source, q, params["page"][0]))
        titles = {
            ("official", "千本桜"): ["千本桜 ver.小林幸子", "Senbonzakura"],
            ("official", "復活連打"): ["Revival Drumroll"],
            ("fanmade", "复活连打"): ["复活连打"],
        }.get((source, q), [])
        items = [
            dict(ROW, numberId=i, title=t, titleTranslations={})
            for i, t in enumerate(titles, 1)
        ]
        return json.dumps(
            {"items": items, "total": 12 if len(items) == 2 else len(items)}
        ).encode()

    monkeypatch.setattr(songbook, "read_http", get)
    book = SongBook()
    page = await book.lookup("曲名=QBY 页=2", details=False)
    assert page.message.index("O2  ") < page.message.index("O1  ")
    assert "下一页 /ai 曲名=QBY 页=3" in page.message
    assert calls == [("official", "千本桜", "2"), ("fanmade", "千本桜", "2")]
    matches = await book.lookup("复活连打", details=False)
    assert (
        "O1  Revival Drumroll" in matches.message and "F1  复活连打" in matches.message
    )
    assert calls[-1] == ("fanmade", "复活连打", "1")
