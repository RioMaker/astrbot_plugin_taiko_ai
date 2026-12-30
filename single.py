"""Single-player coordinates, animation sampling and clocks. See assets/open_ui/NOTICE.md."""

from __future__ import annotations

import json
import math
from bisect import bisect_right
from dataclasses import dataclass

from .performance import ASSETS

SCENE = json.loads((ASSETS / "open_ui/single.json").read_bytes())
COMPACT_SECONDS = 4
CLOCK = SCENE["clock"]
PLAY, RESULT, CURVES = (SCENE[k] for k in ("play", "result", "curves"))


def centre(rect):
    x, y, w, h = rect
    return x + w / 2, y + h / 2


def sample(rows, time, field=1):
    """Linear sampler with held end keys. No frame history, including after seeks."""
    i = bisect_right(rows, time, key=lambda row: row[0])
    if i == 0:
        return rows[0][field]
    a = rows[i - 1]
    if i == len(rows):
        return a[field]
    b = rows[i]
    return a[field] + (b[field] - a[field]) * (time - a[0]) / (b[0] - a[0])


def curve(name, time, field=1):
    return sample(CURVES[name], time, field)


def score_rank(points, threshold):
    # ScoreRankUtil.FromScore uses integer comparisons against the chart's own line.
    return sum(points * 100 >= threshold * p for p in SCENE["ranks"])


def ending_at(take, end):
    """The final voice and banner share one chart timestamp, after all hits."""
    last = take.hits[-1].time if take.hits else take.chart.duration
    return max(end - 1.45, max(take.chart.notes[-1].end, last) + 0.15)


def arc_kind(hit):
    """PlayerLane.SpawnArc treats completed balloons and big rolls as big don."""
    if hit.verdict == "不可" or hit.note.kind == 9:
        return None
    if hit.note.tap:
        return hit.note.kind
    if hit.note.balloon:
        return 3 if hit.verdict == "击破" else None
    return 3 if hit.note.kind == 6 else 1


# NoteArcPath's pivot is relative to the top of NoteLane, in 1920-wide units.
ARC_SECONDS = SCENE["arc"]
_PIVOT = SCENE["pivot"][0] / 2, PLAY["LaneBackground"][1] + SCENE["pivot"][1] / 2
_START, _END = centre(PLAY["JudgeCircle"]), centre(PLAY["Soul"])
_RADIUS = (math.dist(_PIVOT, _START) + math.dist(_PIVOT, _END)) / 2
_A, _B = (math.atan2(y - _PIVOT[1], x - _PIVOT[0]) for x, y in (_START, _END))


def arc_position(age):
    a = _A + (_B - _A) * max(0, min(1, age / ARC_SECONDS))
    return _PIVOT[0] + _RADIUS * math.cos(a), _PIVOT[1] + _RADIUS * math.sin(a)


@dataclass(frozen=True)
class ResultSequence:
    """Continuous-time equivalent of Core/ResultSequence.cs, with no skip input."""

    cells: int
    clear: bool
    rank: int
    message_key: str

    @property
    def message(self):
        return SCENE["messages"][self.message_key]

    fade_end = CLOCK["FadeInDelay"] + CLOCK["FadeIn"]
    gauge_at = fade_end + CLOCK["WaitGauge"]
    cell_time = CLOCK["GaugeCell"]

    @classmethod
    def from_take(cls, take):
        stats = take.final
        clear = stats.soul >= take.clear_at if stats.cleared is None else stats.cleared
        key = (
            ("perfect" if stats.soul >= 1 else "success")
            if clear
            else ("near" if stats.soul > 0.3 else "miss")
        )
        return cls(
            min(50, math.floor(stats.soul * 50 + 0.0001)),
            clear,
            score_rank(stats.points, take.kiwami),
            key,
        )

    def gauge(self, now):
        return min(
            self.cells,
            max(0, math.floor((now - self.gauge_at) / self.cell_time + 1e-9)),
        )

    def speed(self, full):
        return 1 if full else self.message_at / 2.45

    def row_at(self, i):
        return (
            self.gauge_at
            + self.cells * self.cell_time
            + CLOCK["WaitScore"]
            + CLOCK["Row"] * i
        )

    @property
    def score_at(self):
        return self.row_at(4) + CLOCK["Score"]

    @property
    def rank_at(self):
        return self.row_at(0) + CLOCK["ScoreToCrown"]

    @property
    def crown_at(self):
        return self.rank_at + (CLOCK["RankDuration"] if self.rank else 0)

    @property
    def message_at(self):
        return self.crown_at + (CLOCK["CrownToAction"] if self.clear else 0)
