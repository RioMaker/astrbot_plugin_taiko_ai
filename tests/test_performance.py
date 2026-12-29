import hashlib
import itertools
import math

import pytest

from ..chart import Problem, parse
from ..performance import ASSETS, Profile, difficulty, perform, timing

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
    # TaikoLab C# Ability.Strike at level 8, seed 411, 250 ms look-ahead.
    strikes = [t for _, t in timing(Profile(), notes)]
    assert strikes[:4] == pytest.approx(
        [
            -0.00027723606410878435,
            0.40389018552551464,
            0.8043917338015504,
            1.149908579969736,
        ]
    )
    assert strikes[8] is None
    assert strikes == [t for _, t in timing(Profile(), notes)]
    assert strikes != [t for _, t in timing(Profile(seed=999), notes)]


def test_all_levels_and_scoring():
    chart = parse(DEMO)
    result = [perform(chart, Profile(i / 10)).final for i in range(156)]
    assert all(s.total == 54 for s in result)
    assert (
        result[0].miss == 54
        and result[0].points == result[0].rolls == result[0].balloon_hits == 0
    )
    assert (result[80].good, result[80].ok, result[80].miss, result[80].best) == (
        21,
        21,
        12,
        9,
    )
    assert result[155].grade == "全良" and result[155].best == 54
    assert result[155].points == 1_000_000 + 100 * (55 + 29)
    assert all(a.accuracy <= b.accuracy for a, b in itertools.pairwise(result))


@pytest.mark.parametrize(
    ("k", "value"),
    [
        ("seed", "1.5"),
        ("seed", -1),
        ("level", math.nan),
        ("level", 15.6),
        ("level", 1.05),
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
