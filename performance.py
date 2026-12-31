"""Offline adaptation of TaikoLab's Pattern and Ability for parsed TJA events."""

from __future__ import annotations

import json
import math
from bisect import bisect_left
from ctypes import c_int32
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

import numpy as np

from .chart import Chart, Note, Problem, number
from .ranks import MASTER, TICKS_PER_LEVEL, rank_level, rank_name, recommended_hz
from .skill import SkillCurve, challenges

ASSETS = Path(__file__).with_name("assets")


@dataclass(frozen=True)
class Profile:
    level: float = rank_level("八段")
    roll: float = 25
    balloon: float = 30
    seed: int = 411

    @classmethod
    def read(cls, args, defaults=None):
        defaults = defaults or {}
        level = number(
            args.get("level", defaults.get("level", cls.level)), "段位", 0, MASTER
        )
        if not (level * TICKS_PER_LEVEL).is_integer():
            raise Problem("AI 段位请按 0.05 为一档设置，例如 9.75、11.4 或 14.5。")
        recommended = (
            recommended_hz(level) if defaults.get("follow_level", True) else None
        )

        def rate(k, label):
            # Explicit per-song overrides always win, independently for each rate.
            base = (
                defaults.get(k, getattr(cls, k)) if recommended is None else recommended
            )
            x = number(args.get(k, base), label, 0, 60)
            if x != round(x, 1):
                raise Problem(f"{label}请保留一位小数。")
            return x

        seed = number(
            args.get("seed", defaults.get("seed", cls.seed)), "种子", 0, 2147483647
        )
        if not seed.is_integer():
            raise Problem("种子必须是整数。")
        return cls(
            level,
            rate("roll", "黄条秒速"),
            rate("balloon", "气球秒速"),
            int(seed),
        )

    @property
    def route(self):
        if self.level < rank_level("六段"):
            return "N"
        return "E" if self.level < rank_level("玄人") else "M"


class Sequence:
    """The seeded System.Random sequence used by TaikoLab."""

    MOD = 2147483647

    def __init__(self, seed):
        a = [0] * 56
        a[55] = prev = 161803398 - abs(seed)
        value = 1
        for i in range(1, 55):
            a[21 * i % 55] = value
            value, prev = (prev - value) % self.MOD, value
        for _ in range(4):
            for i in range(1, 56):
                # Large seeds can overflow the signed subtraction in System.Random.
                delta = c_int32(a[i] - a[1 + (i + 30) % 55]).value
                a[i] = delta + self.MOD if delta < 0 else delta
        self.a = a
        self.i = 0

    def draw(self):
        i = self.i = self.i % 55 + 1
        self.a[i] = (self.a[i] - self.a[1 + (i + 20) % 55]) % self.MOD
        return self.a[i] * (1 / self.MOD)


@lru_cache(maxsize=1)
def _model():
    m = json.loads((ASSETS / "skill.json").read_bytes())
    layers = [
        (
            np.array(layer["weights"]).reshape(len(layer["bias"]), -1),
            np.array(layer["bias"]),
        )
        for layer in m["layers"]
    ]
    if m["version"] != 1 or [w.shape for w, _ in layers] != [
        (24, 7),
        (12, 24),
        (1, 12),
    ]:
        raise Problem("段位模型格式错误。")
    return np.array(m["mean"]), np.array(m["scale"]), layers


def _pattern_scores(notes):
    """Seven causal inputs per normal note, including intentionally missed ones."""
    previous = -math.inf
    last_blue = False
    short = long = switches = variation = last_gap = 0
    features = []
    for n in notes:
        if not n.tap:
            continue
        dt = max(0, n.time - previous)
        blue = n.kind in (2, 4)
        decay = math.exp(-dt / 0.65)
        short = min(18, 1 + short * decay)
        long = min(64, 1 + long * math.exp(-dt / 2.4))
        switches = decay * (switches + (blue != last_blue))
        gap = min(1, max(0.035, dt))
        variation = decay * (
            variation + min(1, abs(math.log(gap / max(last_gap, 0.035))))
        )
        features.append(
            [
                -math.log(gap),
                math.log(short),
                math.log(long),
                math.log(1 + switches),
                math.log(1 + variation),
                math.log(min(6000, max(90, abs(n.speed))) / 900),
                float(dt < 0.3 and blue != last_blue),
            ]
        )
        previous, last_gap, last_blue = n.time, gap, blue
    if not features:
        return [], []
    mean, scale, layers = _model()
    x = (np.array(features) - mean) / scale
    for w, b in layers:
        x = np.maximum(0, x @ w.T + b)
    return features, np.clip(x[:, 0], 0.5, 15).tolist()


def difficulty(notes):
    """Local network output before chart and performance adjustments."""
    return _pattern_scores(notes)[1]


def timing(profile, notes):
    taps = [n for n in notes if n.tap]
    level = profile.level
    if level in (0, MASTER):
        for n in taps:
            yield n, None if level == 0 else n.time
        return
    rng = Sequence(profile.seed)
    form = 1.5 * (rng.draw() + rng.draw() - 1)
    curve = SkillCurve(level, form)
    sent = -math.inf
    features, scores = _pattern_scores(taps)
    for n, challenge in zip(taps, challenges(features, scores), strict=True):
        good, hit = curve.chances(*challenge)
        chance, direction, size = rng.draw(), rng.draw(), rng.draw()
        if chance >= hit or sent + 0.019 > n.time + 0.061:
            yield n, None
            continue
        error = (
            0.011 * size * (1 - curve.strength)
            if chance < good
            else 0.046 + 0.012 * size
        )
        early = n.time - error
        when = early if direction < 0.5 and early >= sent + 0.019 else n.time + error
        sent = max(sent + 0.019, when)
        yield n, sent


@dataclass(frozen=True)
class Hit:
    time: float
    note: Note
    verdict: str
    count: int = 0


@dataclass(frozen=True)
class ArcadeScoring:
    """Local estimate of Shinuchi points and the normal gauge on one fixed route."""

    good: int
    clear_at: float
    gauge: dict[str, float]
    kiwami: int

    @classmethod
    def for_chart(cls, chart, taps):
        rate = {"Easy": 6, "Normal": 7.5, "Hard": 10}.get(chart.course, 15)

        def reserve(micros):
            return math.ceil(9 * math.floor(rate * micros / 1_000_000) / 8)

        rolls = balloons = 0
        for note in chart.notes:
            if note.tap:
                continue
            length = math.floor((note.end - note.time) * 1_000_000 + 1e-5)
            if note.balloon:
                balloons += min(note.target, reserve(length))
            else:
                rolls += length
        base = 1_000_000 - 100 * (reserve(rolls) + balloons)
        good = max(10, 10 * math.ceil(base / (10 * taps))) if taps else 1_000_000
        level = int(chart.stars)
        threshold = (
            {"Easy": 0.6, "Normal": 0.7, "Hard": 0.7}.get(chart.course, 0.8)
            if level
            else 0.8
        )
        fraction = 0.707 if level < 8 else 0.70 if level == 8 else 0.75
        delta = 1 / (max(1, taps) * fraction)
        damage = 0.625 if level < 9 else 2
        changes = {
            key: math.trunc(delta * amount * 1e6) / 1e6
            for key, amount in (("良", 1), ("可", 0.5), ("不可", -damage))
        }
        # Include the reserved long hits after rounding the per-note award.
        kiwami = good * taps + (1_000_000 - base) if taps else 1_000_000
        return cls(good, threshold, changes, kiwami)


@dataclass
class Stats:
    good: int = 0
    ok: int = 0
    miss: int = 0
    combo: int = 0
    best: int = 0
    rolls: int = 0
    balloon_hits: int = 0
    popped: int = 0
    points: int = 0
    soul: float = 0
    cleared: bool | None = None

    @property
    def total(self):
        return self.good + self.ok + self.miss

    @property
    def accuracy(self):
        return (self.good + 0.5 * self.ok) / self.total if self.total else 0

    @property
    def grade(self):
        if not self.total:
            return "连打练习"
        if self.good == self.total:
            return "全良"
        if not self.miss:
            return "全连"
        clear = self.soul >= 0.8 if self.cleared is None else self.cleared
        return "通关" if clear else "未通关"

    def update(self, hit, taps, rules=None):
        if hit.note.tap:
            self.good += hit.verdict == "良"
            self.ok += hit.verdict == "可"
            self.miss += hit.verdict == "不可"
            self.combo = self.combo + 1 if hit.verdict != "不可" else 0
            self.best = max(self.best, self.combo)
            if rules:
                self.soul = max(
                    0, min(1, round(self.soul + rules.gauge[hit.verdict], 7))
                )
                self.cleared = self.soul >= rules.clear_at
            else:
                self.soul = max(
                    0, min(1, (self.good + 0.5 * self.ok - self.miss) * 1.25 / taps)
                )
        elif hit.note.balloon:
            self.balloon_hits += 1
            self.popped += hit.verdict == "击破"
        else:
            self.rolls += 1
        if rules:
            regular = self.good * rules.good + self.ok * (rules.good // 20 * 10)
        else:
            regular = round(1_000_000 * (self.good + 0.5 * self.ok) / max(1, taps))
        self.points = regular + 100 * (self.rolls + self.balloon_hits)


@dataclass
class Take:
    chart: Chart
    profile: Profile
    hits: list[Hit]
    states: list[Stats]
    balloons: int
    comment: str
    game_score: Stats | None = None
    clear_at: float = 0.8
    kiwami: int = 1_000_000

    @property
    def final(self):
        return self.game_score or self.states[-1]

    def describe(self):
        s = self.final
        return (
            f"{self.chart.title} · {self.chart.label} · AI {self.profile.level:g}"
            f"（{rank_name(self.profile.level)}）\n"
            f"{s.grade}  {s.points:,} 分  准确率 {s.accuracy:.2%}\n"
            f"良 {s.good}  可 {s.ok}  不可 {s.miss}  最大连击 {s.best}\n"
            f"黄条 {s.rolls} 击  气球 {s.balloon_hits} 击  击破 {s.popped}/{self.balloons}\n{self.comment}"
        )


def perform(chart: Chart, profile: Profile, *, arcade=False) -> Take:
    hits = []
    red_times = []
    taps = balloons = 0
    # OurTaikoPlay resolves a skipped note only when its Bad window expires.
    # In a dense passage the next strike can still extend the current combo.
    bad_window = 0.125125 if chart.course in ("Easy", "Normal") else 0.108441665649414
    for note, when in timing(profile, chart.notes):
        taps += 1
        if note.kind in (1, 3):
            red_times.append(note.time)
        if when is None:
            hits.append(Hit(note.time + (bad_window if arcade else 0), note, "不可"))
        else:
            hits.append(
                Hit(when, note, "良" if abs(when - note.time) <= 0.025 else "可")
            )
    # OurTaikoPlay judges a pending same-colour tap before a long note. All
    # long hits here use the drum centre, so only a red tap can claim one.
    # Round each course's Bad window up to the next millisecond.
    guard = math.ceil(bad_window * 1000) / 1000
    for n in chart.notes:
        if n.tap:
            continue
        balloons += n.balloon
        rate = profile.balloon if n.balloon else profile.roll
        if not profile.level or not rate:
            continue
        stop = n.end
        next_red = bisect_left(red_times, n.time)
        if next_red < len(red_times):
            stop = min(stop, red_times[next_red] - guard)
        for i in range(math.ceil((n.end - n.time) * rate)):
            at = n.time + 0.011 + i / rate
            if at >= stop:
                break
            pop = n.balloon and i + 1 == n.target
            hits.append(
                Hit(at, n, "击破" if pop else "气球" if n.balloon else "连打", i + 1)
            )
            if pop:
                break
    hits.sort(key=lambda h: h.time)
    rules = ArcadeScoring.for_chart(chart, taps) if arcade else None
    states = [Stats()]
    for hit in hits:
        step = replace(states[-1])
        step.update(hit, taps, rules)
        states.append(step)
    mistakes = (h.note.time for h in hits if h.verdict == "不可")
    comment = critique(profile, states[-1], balloons, mistakes)
    return Take(
        chart,
        profile,
        hits,
        states,
        balloons,
        comment,
        clear_at=rules.clear_at if rules else 0.8,
        kiwami=rules.kiwami if rules else 1_000_000,
    )


def critique(profile, s, balloons, mistakes):
    taps = s.total
    if not profile.level:
        comment = "0 级全程停手，普通音符均为不可。"
    elif not taps:
        comment = "本谱只有长音，按连打数和气球击破数评价。"
    elif s.good == s.total:
        comment = f"{taps} 个音符全部判良，整段保持精准。"
    elif not s.miss:
        comment = f"全程未断连，将 {s.ok} 个可提升为良即可全良。"
    else:
        bins = {}
        for t in mistakes:
            key = int(t // 5) * 5
            bins[key] = bins.get(key, 0) + 1
        if bins:
            worst = max(bins, key=bins.get)
            comment = (
                f"谱面第 {worst}–{worst + 5} 秒失误最多，共 {bins[worst]} 个不可。"
            )
        else:
            comment = f"共 {s.miss} 个不可，最长保持 {s.best} 连击。"
    if s.popped < balloons and profile.level:
        comment += f"还有 {balloons - s.popped} 个气球未击破。"
    return comment
