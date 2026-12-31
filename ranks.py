"""TaikoLab 3.6.0 DanRanks.cs presets and recommended roll rates."""

from bisect import bisect_right
from dataclasses import dataclass
from math import floor

MASTER = 15.5
TICKS_PER_LEVEL = 20

# Name, normal and gold levels, then the corresponding hits per second.
_RANKS = (
    ("五级", 1.50, 1.75, 9.0, 9.8),
    ("四级", 2.15, 2.80, 10.0, 10.5),
    ("三级", 3.55, 4.20, 11.1, 12.3),
    ("二级", 4.40, 5.00, 13.2, 14.8),
    ("一级", 5.10, 5.95, 15.0, 16.0),
    ("初段", 6.70, 7.30, 17.0, 18.5),
    ("二段", 7.90, 8.25, 18.8, 19.0),
    ("三段", 8.45, 8.95, 19.2, 19.5),
    ("四段", 9.30, 9.60, 19.8, 20.2),
    ("五段", 9.75, 10.05, 20.5, 21.0),
    ("六段", 10.20, 10.60, 21.5, 22.3),
    ("七段", 10.95, 11.20, 22.5, 23.0),
    ("八段", 11.40, 11.65, 23.3, 23.7),
    ("九段", 11.90, 12.30, 24.0, 24.5),
    ("十段", 12.65, 13.00, 25.0, 25.5),
    ("玄人", 13.20, 13.55, 26.0, 27.0),
    ("名人", 13.80, 14.10, 27.5, 29.0),
    ("超人", 14.30, 14.75, 32.0, 40.0),
    ("达人", 15.00, 15.50, 47.0, 55.0),
)


@dataclass(frozen=True)
class Target:
    tick: int
    name: str
    hz: float


def _targets():
    for name, normal, gold, normal_hz, gold_hz in _RANKS:
        yield Target(round(normal * TICKS_PER_LEVEL), name + "合格", normal_hz)
        gold_name = "金虹达人" if name == "达人" else name + "金合格"
        yield Target(round(gold * TICKS_PER_LEVEL), gold_name, gold_hz)


TARGETS = tuple(_targets())
_TICKS = tuple(t.tick for t in TARGETS)


def _named_levels():
    levels = {"全不可": 0.0, "入门练习": 1 / TICKS_PER_LEVEL}
    for normal, gold in zip(TARGETS[::2], TARGETS[1::2], strict=True):
        name = normal.name.removesuffix("合格")
        levels[name] = levels[normal.name] = normal.tick / TICKS_PER_LEVEL
        # The dashboard calls the last gold target 金虹达人.
        for alias in ("金" + name, name + "金合格", gold.name):
            levels[alias] = gold.tick / TICKS_PER_LEVEL
    return levels


_NAMED_LEVELS = _named_levels()


def rank_level(name: str) -> float | None:
    """Match a complete rank name, leaving song titles untouched."""
    return _NAMED_LEVELS.get(name.replace("達", "达").replace("級", "级"))


def upgrade_level(level: float) -> float:
    """Keep a saved 3.3.1 preset at the same rank. Custom levels stay numeric."""
    old_levels = (0.1, 0.3, 0.5, 0.7, 0.9, *range(1, 14), 15)
    for old, (_, normal, gold, _, _) in zip(old_levels, _RANKS, strict=True):
        if level == old:
            return normal
        if level == round(old + (0.05 if old < 1 else 0.5), 2):
            return gold
    return level


def recommended_hz(level: float) -> float:
    """Interpolate in level units and round half up as in DanRanks.RecommendedHz."""
    left = bisect_right(_TICKS, level * TICKS_PER_LEVEL) - 1
    if left < 0:
        hz = TARGETS[0].hz * level / (_TICKS[0] / TICKS_PER_LEVEL)
    elif left == len(TARGETS) - 1:
        return TARGETS[-1].hz
    else:
        a, b = TARGETS[left : left + 2]
        start = a.tick / TICKS_PER_LEVEL
        t = (level - start) / (b.tick / TICKS_PER_LEVEL - start)
        hz = a.hz + t * (b.hz - a.hz)
    return floor(hz * 10 + 0.5) / 10


def rank_name(level: float) -> str:
    tick = level * TICKS_PER_LEVEL
    if tick < _TICKS[0]:
        return "全不可" if not tick else "入门练习"
    i = bisect_right(_TICKS, tick) - 1
    if tick == _TICKS[i]:
        return TARGETS[i].name
    return f"{TARGETS[i].name}～{TARGETS[i + 1].name}"


def panel_scale():
    """Serve the exact same presets and rounded speeds to the dashboard."""
    return [
        {
            "level": tick / TICKS_PER_LEVEL,
            "name": rank_name(tick / TICKS_PER_LEVEL),
            "preset": tick == 0 or tick in _TICKS,
            "hz": recommended_hz(tick / TICKS_PER_LEVEL),
        }
        for tick in range(_TICKS[-1] + 1)
    ]
