"""TaikoLab 3.3.1 DanRanks.cs calibration for the shared difficulty network."""

from bisect import bisect_right
from dataclasses import dataclass
from math import exp, floor

MASTER = 15.5
TICKS_PER_LEVEL = 20

# Level, normal and gold. Each triple holds conditional precision and hit
# control (log odds at difficulty 12), then the recommended hits per second.
_RANKS = (
    ("五级", 0.1, (0.025, 0.610, 9.0), (0.120, 0.718, 9.8)),
    ("四级", 0.3, (0.138, 1.190, 10.0), (0.163, 1.995, 10.5)),
    ("三级", 0.5, (0.210, 2.020, 11.1), (0.235, 2.559, 12.3)),
    ("二级", 0.7, (0.299, 2.584, 13.2), (0.355, 3.086, 14.8)),
    ("一级", 0.9, (0.453, 3.111, 15.0), (0.508, 3.691, 16.0)),
    ("初段", 1.0, (0.777, 3.739, 17.0), (0.961, 4.500, 18.5)),
    ("二段", 2.0, (1.010, 4.525, 18.8), (1.205, 4.938, 19.0)),
    ("三段", 3.0, (1.223, 4.963, 19.2), (1.411, 5.143, 19.5)),
    ("四段", 4.0, (1.470, 5.168, 19.8), (1.640, 5.514, 20.2)),
    ("五段", 5.0, (1.670, 5.539, 20.5), (1.880, 5.758, 21.0)),
    ("六段", 6.0, (1.905, 5.783, 21.5), (2.199, 6.056, 22.3)),
    ("七段", 7.0, (2.240, 6.081, 22.5), (2.552, 6.468, 23.0)),
    ("八段", 8.0, (2.660, 6.493, 23.3), (3.048, 6.837, 23.7)),
    ("九段", 9.0, (3.338, 6.862, 24.0), (3.830, 7.410, 24.5)),
    ("十段", 10.0, (4.160, 7.460, 25.0), (4.500, 7.790, 25.5)),
    ("玄人", 11.0, (4.585, 7.840, 26.0), (5.110, 8.310, 27.0)),
    ("名人", 12.0, (5.200, 8.360, 27.5), (5.980, 8.870, 29.0)),
    ("超人", 13.0, (6.090, 8.910, 32.0), (7.240, 9.200, 40.0)),
    ("达人", 15.0, (7.300, 9.270, 47.0), (0.000, 0.000, 55.0)),
)


@dataclass(frozen=True)
class Target:
    tick: int
    name: str
    precision: float
    control: float
    hz: float
    timing_scale: float


def _targets():
    for i, (name, level, normal, gold) in enumerate(_RANKS):
        tick = round(level * TICKS_PER_LEVEL)
        # Timing spread is tied to the original 3.2 certificate positions.
        position = 10 + round(140 * i / (len(_RANKS) - 1))
        yield Target(tick, name + "合格", *normal, 1 - position / 155)
        yield Target(
            tick + (1 if level < 1 else TICKS_PER_LEVEL // 2),
            "金虹达人" if name == "达人" else name + "金合格",
            *gold,
            1 - (position + 5) / 155,
        )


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


@dataclass(frozen=True)
class Curve:
    precision: float
    control: float
    scale: float
    floor: float
    hz: float
    timing_scale: float

    def chances(self, difficulty):
        load = difficulty - 12
        hit = self.scale / (1 + exp(0.30 * load - self.control))
        good = hit / (1 + exp(0.19 * load - self.precision))
        return self.floor + good, self.floor + hit


def at_level(level: float) -> Curve:
    tick = level * TICKS_PER_LEVEL
    left = max(0, min(bisect_right(_TICKS, tick) - 1, len(TARGETS) - 2))
    a, b = TARGETS[left : left + 2]
    t = max(0, (tick - a.tick) / (b.tick - a.tick))

    def mix(x, y):
        return x + t * (y - x)

    # Between certificates interpolate log odds. At both ends fade the
    # probabilities themselves to silence or perfect play.
    scale = min(1, tick / _TICKS[0])
    hz = floor(mix(a.hz, b.hz) * scale * 10 + 0.5) / 10
    timing = mix(a.timing_scale, b.timing_scale)
    if b.tick == _TICKS[-1]:
        return Curve(a.precision, a.control, 1 - t, t, hz, timing)
    return Curve(
        mix(a.precision, b.precision), mix(a.control, b.control), scale, 0, hz, timing
    )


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
            "hz": at_level(tick / TICKS_PER_LEVEL).hz,
        }
        for tick in range(_TICKS[-1] + 1)
    ]
