import hashlib
import itertools
import math

import pytest

from ..chart import Note, Problem, parse
from ..performance import ASSETS, Profile, Sequence, difficulty, perform, timing
from ..ranks import panel_scale, rank_name, upgrade_level
from ..skill import SkillCurve

DEMO = (ASSETS / "demo.tja").read_bytes()


def test_reference_data_and_strikes():
    assert (
        hashlib.sha256((ASSETS / "skill.json").read_bytes()).hexdigest()
        == "e93af0db6d12ea10418f40d9c3ca41ec8e64704f2723725d462a0bfca5ee61a8"
    )
    notes = parse(DEMO).notes
    assert difficulty(notes)[:3] == pytest.approx(
        [9.42789836913847, 10.61705020088026, 9.975742706226546]
    )
    # TaikoLab 3.6.0 Ability.Strike at level 8, seed 411.
    strikes = [t for _, t in timing(Profile(8), notes)]
    assert strikes[:4] == pytest.approx(
        [
            -0.004080674600239196,
            0.3966229959358058,
            0.8470578392246076,
            1.19843288565282,
        ]
    )
    assert strikes[8] == pytest.approx(2.7996255203087634)
    assert [t for _, t in timing(Profile(0.95), notes)][40] is None
    assert next(timing(Profile(14.5), notes))[1] == pytest.approx(
        -0.0005440899466985599
    )
    assert strikes == [t for _, t in timing(Profile(8), notes)]
    assert strikes != [t for _, t in timing(Profile(8, seed=999), notes)]
    rng = Sequence(2147483647)
    assert [rng.draw() for _ in range(3)][-1] == 0.7680226921886312


def test_seventh_dan_sustained_stream_with_different_form():
    # Upstream Ability.Strike on a long alternating run, beyond the 80-note window.
    notes = [Note(i * 0.065, 1 + i % 2, 900, i * 0.065) for i in range(160)]
    for seed, expected in [(411, (30, 47, 83)), (999, (96, 49, 15))]:
        strikes = list(timing(Profile(10.95, seed=seed), notes))
        good = sum(t is not None and abs(t - n.time) <= 0.025 for n, t in strikes)
        miss = sum(t is None for _, t in strikes)
        assert (good, len(strikes) - good - miss, miss) == expected


def test_all_levels_and_scoring():
    chart = parse(DEMO)
    result = [perform(chart, Profile.read({"level": i / 20})).final for i in range(311)]
    assert all(s.total == 54 for s in result)
    assert (
        result[0].miss == 54
        and result[0].points == result[0].rolls == result[0].balloon_hits == 0
    )
    assert (result[2].good, result[2].ok, result[2].miss) == (0, 0, 54)
    assert (result[20].good, result[20].ok, result[20].miss) == (2, 7, 45)
    assert (result[160].good, result[160].ok, result[160].miss) == (33, 20, 1)
    assert (result[228].good, result[228].ok, result[228].miss) == (45, 9, 0)
    assert result[-1].grade == "全良" and result[-1].best == 54
    assert result[-1].points == 1_000_000 + 100 * (121 + 46)
    assert all(a.accuracy <= b.accuracy for a, b in itertools.pairwise(result))


def test_taikolab_presets_and_continuous_scale():
    scale = panel_scale()
    assert [s["level"] for s in scale] == [i / 20 for i in range(311)]
    presets = {s["name"]: s["level"] for s in scale if s["preset"]}
    assert len(presets) == 39 and presets["全不可"] == 0
    ranks = [
        ("五级", 1.5, 1.75),
        ("四级", 2.15, 2.8),
        ("三级", 3.55, 4.2),
        ("二级", 4.4, 5.0),
        ("一级", 5.1, 5.95),
        ("初段", 6.7, 7.3),
        ("二段", 7.9, 8.25),
        ("三段", 8.45, 8.95),
        ("四段", 9.3, 9.6),
        ("五段", 9.75, 10.05),
        ("六段", 10.2, 10.6),
        ("七段", 10.95, 11.2),
        ("八段", 11.4, 11.65),
        ("九段", 11.9, 12.3),
        ("十段", 12.65, 13),
        ("玄人", 13.2, 13.55),
        ("名人", 13.8, 14.1),
        ("超人", 14.3, 14.75),
        ("达人", 15, 15.5),
    ]
    for name, level, gold_level in ranks:
        assert presets[name + "合格"] == level
        gold = "金虹达人" if name == "达人" else name + "金合格"
        assert presets[gold] == gold_level
    assert rank_name(1.45) == "入门练习"
    assert rank_name(14.5) == "超人合格～超人金合格"
    assert [scale[i]["hz"] for i in (0, 1, 19, 20, 160, 280, 290, 300, 310)] == [
        0,
        0.3,
        5.7,
        6,
        18.9,
        28.5,
        35.6,
        47,
        55,
    ]
    curves = [SkillCurve(s["level"]) for s in scale]
    for difficulty_score in (0.5, 9, 12, 15):
        chances = [c.chances(difficulty_score) for c in curves]
        assert chances[0] == (0, 0) and chances[-1] == (1, 1)
        for (good, hit), (next_good, next_hit) in itertools.pairwise(chances):
            assert 0 <= good <= hit <= next_hit <= 1
            assert good <= next_good


def test_upgrade_presets_and_branch_cutoffs():
    assert upgrade_level(0.15) == 1.75
    assert upgrade_level(5) == 9.75
    assert upgrade_level(9.5) == 12.3
    assert upgrade_level(14.5) == 14.5
    assert Profile.read({}) == Profile(11.4, 23.3, 23.3, 411)
    assert [Profile(x).route for x in (10.15, 10.2, 13, 13.2)] == ["N", "E", "E", "M"]


def test_per_song_rates_override_linked_or_fixed_defaults():
    cfg = {"level": 8, "roll": 25, "balloon": 30, "seed": 42, "follow_level": True}
    assert Profile.read({"level": 14.5}, cfg) == Profile(14.5, 35.6, 35.6, 42)
    assert Profile.read({"level": 0.95, "roll": 0}, cfg) == Profile(0.95, 0, 5.7, 42)
    assert Profile.read({}, cfg) == Profile(8, 18.9, 18.9, 42)
    cfg["follow_level"] = False
    assert Profile.read({"level": 14.5, "balloon": 60}, cfg) == Profile(
        14.5, 25, 60, 42
    )
    assert Profile.read({}, cfg) == Profile(8, 25, 30, 42)


@pytest.mark.parametrize(
    ("k", "value"),
    [
        ("seed", "1.5"),
        ("seed", -1),
        ("level", math.nan),
        ("level", 15.6),
        ("level", 1.06),
        ("level", -0.05),
        ("roll", 25.05),
        ("roll", 61),
        ("balloon", math.inf),
        ("roll", -1),
    ],
)
def test_bounds(k, value):
    with pytest.raises(Problem):
        Profile.read({k: value})


def test_independent_long_rates_and_stop_after_pop():
    c = parse(b"BPM:120\nBALLOON:4,999\n#START\n5080,6080,7080,9080,\n#END")
    s = perform(c, Profile(8, 0, 60))
    assert s.final.rolls == 0 and s.final.popped == 1 and s.final.balloon_hits == 64
    assert s.final.grade == "连打练习"
    t = perform(c, Profile(8, 60, 0))
    assert t.final.balloon_hits == 0 and t.final.rolls == 120
    assert t.hits[0].time == pytest.approx(0.011)
    assert not perform(c, Profile(0, 60, 60)).hits


def test_time_map_route_and_side():
    data = """TITLE:テスト
BPM:120
OFFSET:-0.8
COURSE:Easy
LEVEL:1
#START
2,
#END
COURSE:3
LEVEL:9
#START P1
#MEASURE 3/4
#SCROLL 1.5
10
#BPMCHANGE 240
#DELAY 0.125
20,
#BRANCHSTART p,50,80
#N
1,
#E
2,
#M
3004,
#BRANCHEND
#END
#START P2
#GOGOSTART
4,
#END""".encode("cp932")
    c = parse(data)
    assert c.title == "テスト" and c.offset == -0.8
    assert c.label == "鬼 ★9 P1 达人谱面"
    assert [n.kind for n in c.notes] == [1, 2, 3, 4]
    assert [n.time for n in c.notes] == pytest.approx([0, 0.875, 1.25, 1.8125])
    assert [n.speed for n in c.notes] == [1080, 2160, 2160, 2160]
    assert parse(data, route="N").notes[-1].kind == 1
    assert parse(data, side="P2").notes[0].gogo
    assert parse(data, "简单").stars == 1
    with pytest.raises(Problem, match="可选"):
        parse(data, "里")


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"#START\n1,",
        b"#START\n0,\n#END",
        b"BPM:0\n#START\n1,\n#END",
        b"#START\n#MEASURE 3/0\n1,\n#END",
        b"#START\n#DELAY NaN\n1,\n#END",
        b"#START\n#NEXTSONG x\n1,\n#END",
        b"#START\n#SCROLL inf\n1,\n#END",
        b"#START\n1," + b"," * 301 + b"\n#END",
    ],
)
def test_bad_charts(data):
    with pytest.raises(Problem):
        parse(data)
