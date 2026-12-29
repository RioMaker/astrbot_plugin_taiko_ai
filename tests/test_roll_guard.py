import pytest

from ..chart import parse
from ..ourtaiko import request
from ..performance import Profile, perform


def play(kind, tail, course="Oni", target=100, **rates):
    data = (
        f"BPM:240\nCOURSE:{course}\nBALLOON:{target}\n"
        f"#START\n{kind}00000000000008{tail},\n#END"
    ).encode()
    return perform(parse(data), Profile(15.5, **rates))


@pytest.mark.parametrize("kind", [5, 6, 7, 9])
@pytest.mark.parametrize("tail", [1, 2, 3, 4])
def test_guard_only_same_colour(kind, tail):
    take = play(kind, tail)
    red = tail in (1, 3)
    expected = (21 if red else 22) if kind in (5, 6) else (25 if red else 26)
    assert take.final.rolls + take.final.balloon_hits == expected
    # The mixer and the game recording must see the same list of strikes.
    sent = request(take, 1.5, 30, 95)["milliseconds"]
    assert len(sent) == expected + 1
    assert sent == pytest.approx([h.time * 1000 for h in take.hits])
    assert (sent[-1] - sent[-2] > 109) == red


@pytest.mark.parametrize("course", ["Easy", "Normal", "Hard", "Oni", "Edit"])
def test_course_specific_window(course):
    take = play(5, 1, course, roll=23.5)
    assert take.final.rolls == (19 if course in ("Easy", "Normal") else 20)


def test_balloon_target_and_long_only_chart():
    assert play(7, 1, target=25).final.popped == 1
    assert play(7, 1, target=26).final.popped == 0
    assert play(7, 2, target=26).final.popped == 1
    for kind in (5, 6, 7, 9):
        take = play(kind, 0, roll=20, balloon=40)
        assert take.final.rolls == (18 if kind in (5, 6) else 0)
        assert take.final.balloon_hits == (35 if kind in (7, 9) else 0)
        assert take.final.grade == "连打练习"


@pytest.mark.parametrize(("markers", "end"), [("90909080,", 1.5), ("9090,9098,", 3.5)])
def test_repeated_kusudama_markers_share_one_balloon(markers, end):
    chart = parse(
        f"BPM:120\nBALLOON:3,7,11\n#START\n{markers}7080,9080,\n#END".encode()
    )
    assert [(n.kind, n.target) for n in chart.notes] == [(9, 3), (7, 7), (9, 11)]
    assert chart.notes[0].end == pytest.approx(end)
    assert parse(chart.replay.encode()).notes == chart.notes
    take = perform(chart, Profile(15.5))
    assert take.balloons == take.final.popped == 3
    assert take.final.balloon_hits == 21
    assert request(take, 1.5, 30, 320)["notes"] == 3
