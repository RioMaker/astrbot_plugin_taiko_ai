"""A clock-driven, CPU-only OurTaikoPlay-style single-lane presentation."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from functools import cached_property, lru_cache
from io import BytesIO

from PIL import Image, ImageDraw, ImageOps

from . import local_skin, tja_art
from .appearance import normalize
from .chart import COURSES
from .festival import (
    CYAN,
    GOLD,
    INK,
    IVORY,
    RED,
    WHITE,
    Art,
    dancer,
    fireworks,
    flower,
    lantern_stage,
    portrait,
    scenery,
    troupe,
    ui_tile,
)
from .hud import digits, lettering, medal, meter, plate, put, sprite
from .result import ResultBoard
from .single import (
    ARC_SECONDS,
    COMPACT_SECONDS,
    CURVES,
    PLAY,
    ResultSequence,
    arc_kind,
    arc_position,
    centre,
    curve,
    ending_at,
    score_rank,
)
from .stage import H, Timeline, W, circle, fitted, label, paste, star

X, Y = map(round, centre(PLAY["JudgeCircle"]))
EDGE, TOP, _, PANEL_HEIGHT = map(round, PLAY["LaneBackground"])
SOUL_X, SOUL_Y = centre(PLAY["Soul"])
BIG = (3, 4, 6, 9)
MOJI = (
    "ドン",
    "ド",
    "コ",
    "カッ",
    "カ",
    "ドン(大)",
    "カッ(大)",
    "連打",
    "連打(大)",
    "ふうせん",
    "",
    "くすだま",
)
DEFAULT_MOJI = {1: 0, 2: 3, 3: 5, 4: 6, 5: 7, 6: 8, 7: 9, 9: 11}
NOTE_BASES = {1: "red", 2: "blue", 3: "red", 4: "blue", 7: "balloon", 9: "balloon"}


def travel(speed):
    # Chart speeds are 6 * BPM * scroll. At scroll 1, one 4/4 measure
    # crosses exactly the visible distance from right edge to the judge.
    return max(155, min(2600, abs(speed) * (W - X) / (6 * 240)))


def syllables(notes, beat):
    """Choose kana once per chart, independent of scroll speed and frame rate."""
    beats = [beat(n.time) for n in notes]
    groups = {}
    i = 0
    while i < len(notes):
        j = i + 1
        while j < len(notes) and notes[j - 1].tap:
            gap = beats[j] - beats[j - 1]
            # A half-beat pause ends a sixteenth run but connects eighths.
            after_fast = j > i + 1 and beats[j - 1] - beats[j - 2] < 0.499999
            if gap > 0.500001 or (after_fast and gap >= 0.499999):
                break
            j += 1
        don = all(n.kind == 1 for n in notes[i : j - 1])
        length = j - i
        alternate = (
            (length == 3 or length >= 11 and length % 2 == 1)
            and don
            and (notes[j - 1].kind == 1 or not notes[j - 1].tap)
        )
        for k in range(i, j):
            note = notes[k]
            name = DEFAULT_MOJI[note.kind]
            if k + 1 < j or (k > i and beats[k] - beats[k - 1] < 0.249999):
                if note.kind == 1:
                    name = 2 if alternate and (k - i) % 2 else 1
                elif note.kind == 2:
                    name = 4
            groups[id(note)] = name
        i = j
    return groups


def dancer_count(soul, threshold):
    return 5 if soul >= threshold else 4 if soul >= threshold / 2 else 3


@lru_cache(maxsize=24)
def token(kind, open_mouth, angry=False):
    big = kind in BIG
    p = Art(80 if big else 52, 80 if big else 52, 3)
    r = p.size[0] / 2
    base = NOTE_BASES.get(kind, "roll")
    p.image.paste(ui_tile(f"note_{base}", p.image.size))
    for sign in (-1, 1):
        ex = r + sign * r * 0.31
        ey = r - r * 0.1
        if big or angry:
            p.line([(ex + sign * 5, ey - 8), (ex - sign * 3, ey - 2)], INK, 3)
        p.oval(ex, ey, round(r * 0.08), r * 0.11, INK)
        p.oval(
            ex + sign * r * 0.12,
            ey + 0.28 * r,
            r * 0.09,
            r * 0.05,
            "#ecfaff" if base == "blue" else "#ffb177",
        )
    if open_mouth:
        p.oval(r, r * 1.23, r * 0.21, r * 0.19, INK)
        p.oval(r, r * 1.31, r * 0.1, r * 0.055, "#ff886d")
    else:
        p.line(
            [
                (r + r * u, r + r * v)
                for u, v in [(-0.19, 0.14), (-0.08, 0.23), (0.08, 0.23), (0.19, 0.14)]
            ],
            INK,
            2,
        )
    return p.finish()


@lru_cache(maxsize=5)
def drum(press):
    p = Art(86, 99, 3)
    p.oval(43, 56, 41, 41, "#a33827", INK, 3)
    for dx in range(-32, 33, 16):
        p.line([(43 + dx, 64), (43 + dx, 91 - abs(dx) * 0.39)], "#74201f", 2)
    p.oval(43, 45, 41, 40, "#d49254", INK, 2)
    p.oval(43, 40, 41, 39, IVORY, INK, 3)
    p.oval(43, 40, 32, 31, "#fff2cf", "#c88650")
    p.line([(43, 10), (43, 70)], "#d8bd96")
    for j in range(16):
        a = j * math.tau / 16
        p.oval(43 + 35 * math.sin(a), 40 + 34 * math.cos(a), 1.4, 1.4, "#6e4024")
    im = p.finish()
    if press:
        flash_drum(im, 43, 40, press)
    return im


def flash_drum(im, x, y, press):
    start = 90 if press % 2 else -90
    d = ImageDraw.Draw(im)
    if press <= 2:
        d.pieslice((x - 30, y - 29, x + 30, y + 29), start, start + 180, fill=RED)
    else:
        d.arc((x - 37, y - 36, x + 37, y + 36), start, start + 180, CYAN, 7)


def left_panel(take, look, layers):
    p = Art(EDGE, PANEL_HEIGHT)
    if "tja" in layers:
        p.gradient(0, PANEL_HEIGHT, "#e65b35", "#f0a373")
        for x in range(12, EDGE + 50, 24):
            p.poly(
                [(x, 0), (x + 9, 0), (x - 39, PANEL_HEIGHT), (x - 48, PANEL_HEIGHT)],
                "#eb8255",
            )
    else:
        p.gradient(0, 130, "#9e0d16", "#ff9870")
        for y in range(12, 137, 33):
            for x in range(12, 256, 42):
                flower(p, x + 18 * (y // 33 % 2), y, 11, "#bc282b", "#ea644e")
    p.box(-18, -11, 170, 45, "#72101c", 14)
    p.box(244, 0, 3, 130, INK)
    if "cover" in layers:
        p.image.alpha_composite(layers["cover"].resize(p.image.size))
    if "score_cover" in layers:
        p.image.alpha_composite(layers["score_cover"].resize((304, 52)), (0, 12))
    chart = take.chart
    idx = COURSES.index(chart.course)
    tone = ("#d02f29", "#76a134", "#1e8abd", "#ae2973", "#633fb2")[idx]
    tja_badge = tja_art.difficulty(p, layers, chart, 35, 59, 44)
    course = layers.get(("course", idx))
    if not tja_badge and not course and "badge" not in layers:
        p.oval(52, 60, 24, 23, IVORY, INK, 2.8)
        p.oval(52, 60, 21, 20, tone, INK, 1)
        for sign in (-1, 1):
            p.poly(
                [(52 + sign * 24, 62), (52 + sign * 22, 40), (52 + sign * 9, 48)],
                tone,
                INK,
                2,
            )
        p.text(52, 60, ("梅", "竹", "松", "鬼", "里")[idx], 22, WHITE, 2)
    if not tja_badge:
        p.text(106, 58, f"★{chart.stars:g}", 16, IVORY, 2)
    if chart.side or chart.branch:
        p.text(104, 75, chart.side or chart.branch, 10, WHITE, 1, width=72)
    tile = p.finish()
    if not tja_badge and (course or "badge" in layers):
        x, y = centre(PLAY["Difficulty"])
        paste(tile, course or layers["badge"][idx], x, y - TOP)
    nameplate = plate(look, take.profile.level)
    tile.paste(nameplate, (0, 84), nameplate)
    return tile.convert("RGB")


@lru_cache(maxsize=2)
def lane_strip(fever):
    panel = Image.new("RGB", (W - EDGE, 97), "#28272a")
    if fever:
        d = ImageDraw.Draw(panel)
        for i in range(panel.width):
            k = math.sin(i / panel.width * math.pi) ** 2
            d.line(
                (i, 0, i, 96),
                (round(85 + k * 77), round(19 + k * 19), round(28 + k * 35)),
            )
        for y in (0, 96):
            d.line((0, y, panel.width, y), GOLD, 3)
    return panel


def song_title(chart, layers):
    tile = Image.new("RGBA", (450, 80))
    x, y, w, h = PLAY["SongTitle"]
    d = ImageDraw.Draw(tile)
    if "tja_font" in layers:
        title = tja_art.title(layers, chart.title, 425)
        title = title.resize(
            (title.width // 2, title.height // 2), Image.Resampling.LANCZOS
        )
        tile.alpha_composite(
            title, (445 - title.width, round(y + h / 2 - title.height / 2))
        )
    else:
        label(d, 439, y + h / 2, chart.title, 31, WHITE, "rm", 4, width=425)
    label(
        d,
        439,
        centre(PLAY["SongSubtitle"])[1],
        f"{chart.course}   ★{chart.stars:g}",
        18,
        WHITE,
        "rm",
        2,
    )
    box = tile.getbbox()
    return tile.crop(box), (round(x + w) - 439 + box[0], box[1])


def judge_panel(layers):
    if "judge_panel" not in layers or "judge_bar" not in layers:
        return ui_tile("judges", (94, 87))
    # The source sprite has a 24px border. Resize the middle regions only.
    src = layers["judge_panel"].resize((64, 64))
    w, h = (round(v * 2) for v in PLAY["JudgeCounter"][2:])
    canvas = Image.new("RGBA", (w, h))
    src_edges = (0, 24, 40, 64)
    for col in range(3):
        a, b = src_edges[col : col + 2]
        x, right = (0, 24, w - 24, w)[col : col + 2]
        for row in range(3):
            c, d = src_edges[row : row + 2]
            y, bottom = (0, 24, h - 24, h)[row : row + 2]
            section = src.crop((a, c, b, d)).resize((right - x, bottom - y))
            canvas.paste(section, (x, y))
    bar = layers["judge_bar"].resize((68, 26), Image.Resampling.LANCZOS)
    for j in range(5):
        canvas.alpha_composite(bar, (6, 5 + j * 32))
    return canvas.resize((w // 2, h // 2), Image.Resampling.LANCZOS)


def base_frame(layers, *, blank=False):
    im = Image.new("RGB", (W, H), "white" if blank else INK)
    if not blank:
        top, bottom = scenery()
        im.paste(top)
        if "room" in layers and "scene" not in layers:
            bottom = lantern_stage(layers["room"])
        im.paste(bottom, (0, 270))
        for key, y, h in (("header", 0, 138), ("scene", 270, 270)):
            if key in layers:
                paste(im, layers[key], W / 2, y + h / 2)
    paste(im, judge_panel(layers), *centre(PLAY["JudgeCounter"]))
    for j, (word, tint) in enumerate(
        zip(("良率", "良", "可", "不可", "连打数"), (GOLD, GOLD, WHITE, CYAN, GOLD))
    ):
        y = 15 + j * 16
        put(im, 218 if j == 0 else 222, y, word, 12, tint, 1)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 141, W, 269), INK)
    im.paste(lane_strip(False), (EDGE, 144))
    d.rectangle((EDGE, 244, W, 264), "#888789")
    if "lane" in layers:
        paste(im, layers["lane"], *centre(PLAY["LaneBackground"]))
    return im


def rate_tenths(stats):
    # JudgeCounterView starts at 100% and truncates after the tenths digit.
    if not stats.total:
        return 1000
    return (2 * stats.good + stats.ok) * 500 // stats.total


@lru_cache(maxsize=128)
def rate_tile(tenths):
    return draw_rate(tenths, {})


def draw_rate(tenths, layers):
    """Right-align the smaller decimal and percent glyphs on the digits' baseline."""
    whole, fraction = divmod(tenths, 10)
    p = Art(48, 16, 4)
    baseline = 13 * p.s
    x = p.image.width - p.s
    for name, number, px in (("percent", fraction, 10), ("dot", whole, 12)):
        key = f"rate_{name}"
        size = (36 if name == "percent" else 16, 50)
        glyph = (
            layers[key].resize(size, Image.Resampling.LANCZOS)
            if key in layers
            else ui_tile(key, size)
        )
        x -= glyph.width
        p.image.alpha_composite(glyph, (x, baseline - 41))
        value, face = fitted(str(number), px * p.s)
        p.d.text(
            (x, baseline),
            value,
            font=face,
            fill=WHITE,
            anchor="rs",
            stroke_width=p.s,
            stroke_fill=INK,
        )
        x -= round(face.getlength(value))
    return p.finish()


@lru_cache(maxsize=8)
def flames(step):
    """A short loop behind the judge ring. All animation uses the chart clock."""
    image = Image.new("RGBA", (128, 120))
    d = ImageDraw.Draw(image)
    circle(d, 64, 76, 40, "#ff7c15", "#f1390f", 3)
    for index in range(-3, 4):
        phase = math.tau * (step + index * 3) / 8
        height = 51 - abs(index) * 4 + round(7 * math.sin(phase))
        fire = ui_tile("fire").resize((32, height), Image.Resampling.LANCZOS)
        x = 48 + 15 * index + round(2 * math.cos(phase))
        image.alpha_composite(fire, (x, 60 + 3 * index**2 - height))
    circle(d, 64, 76, 34, (0, 0, 0, 0), "#ffde39", 3)
    return image


@lru_cache(maxsize=16)
def combo_tile(combo):
    p = Art(200, 54)
    p.image.paste(ui_tile("combo", p.image.size))
    p.text(100, 22, f"{combo} コンボ!", 23 if combo < 1000 else 20, WHITE, 2)
    return p.finish()


class Playback(Timeline):
    def __init__(self, take, theme, look=None, *, full_result=False):
        super().__init__(take)
        look = normalize(look or {})
        chart = take.chart
        self.layers = theme.load(take.final.soul >= take.clear_at)
        self.blank = theme.blank
        self.base = base_frame(self.layers, blank=self.blank)
        self.title, self.title_location = song_title(take.chart, self.layers)
        self.credit = None
        self.panel = left_panel(take, look, self.layers)
        self.look = look
        self.hero = self.layers.get("player") or [
            portrait(look["colors"], i, self.layers.get("stamp0")) for i in range(8)
        ]
        # Bind each cache to this job. Mounted theme images must never leak
        # across users and should be released with their video.
        self.poses = {}
        self.rates = {}
        self.sequence = ResultSequence.from_take(take)
        self.full_result = full_result
        self.result_seconds = (
            math.ceil(self.sequence.message_at + 2) if full_result else COMPACT_SECONDS
        )
        self.misses = [h.time for h in take.hits if h.verdict == "不可"]
        self.flying = {k: self.layers.get(k) or token(k, k in BIG) for k in range(1, 5)}
        self.arcs = [(h.time, kind) for h in self.played if (kind := arc_kind(h))]
        self.arc_times = [t for t, _ in self.arcs]
        self.taps = [h for h in take.hits if h.note.tap]
        self.tap_times = [h.time for h in self.taps]
        self.long_hits = [h for h in take.hits if h.count]
        self.long_times = [h.time for h in self.long_hits]
        self.ranks = []
        self.tiers = []
        self.actors = [self.layers.get(f"dancer{i}") for i in range(5)]
        self.entries = {3: [], 4: []}
        self.milestones = []
        self.fever = [t for t, _ in chart.fever]
        self.tempo = [t for t, _ in chart.tempo]
        self.beats = []
        bpm = chart.bpm
        beat = last = 0
        for t, new_bpm in chart.tempo:
            beat += (t - last) * bpm / 60
            self.beats.append(beat)
            bpm, last = new_bpm, t
        self.words = syllables(chart.notes, self.beat)
        prev = 3
        rank = 0
        tier = (math.inf,) * 3
        for i, hit in enumerate(take.hits, 1):
            state = take.states[i]
            combo = state.combo
            new_rank = score_rank(state.points, take.kiwami)
            if new_rank != rank:
                self.ranks.append((hit.time, new_rank))
                rank = new_rank
            if hit.note.tap:
                if not combo:
                    tier = (math.inf,) * 3
                elif combo in (10, 50, 100):
                    start = math.ceil(self.beat(hit.note.time) - 1e-7)
                    slot = (10, 50, 100).index(combo)
                    tier = (*tier[:slot], start, *tier[slot + 1 :])
                self.tiers.append(tier)
            if combo != take.states[i - 1].combo and (
                combo == 50 or (combo > 0 and combo % 100 == 0)
            ):
                self.milestones.append((hit.time, combo))
            count = dancer_count(state.soul, take.clear_at)
            for slot in range(prev, count):
                self.entries[slot].append(hit.time)
            prev = count

    @cached_property
    def board(self):
        return ResultBoard(
            self.take,
            self.look,
            self.layers,
            self.hero,
            self.sequence,
            self.full_result,
            blank=self.blank,
        )

    def dancer_pose(self, kind, beat, step, offset):
        poses = self.actors[kind]
        if poses:
            return poses[step % len(poses)]
        stamp = self.layers.get(f"stamp{(2, 1, 12, 3, 9)[kind]}")
        if stamp is None:
            return troupe(kind, (math.floor(beat * 12) + offset * 3) % 24)
        frame = (math.floor(beat * 24) + offset * 6) % 48
        key = kind, frame
        if key not in self.poses:
            side = (224, 206, 192, 171, 171)[kind]
            self.poses[key] = ImageOps.contain(
                dancer(kind, frame / 2, stamp), (side, side), Image.Resampling.LANCZOS
            )
        return self.poses[key]

    @cached_property
    def result(self):
        return self.outro(self.result_seconds)

    def beat(self, t):
        idx = bisect_right(self.tempo, t) - 1
        if idx < 0:
            return t * self.take.chart.bpm / 60
        start, bpm = self.take.chart.tempo[idx]
        return self.beats[idx] + (t - start) * bpm / 60

    def outro(self, t):
        im = self.board.frame(t)
        if self.credit:
            mark, xy = self.credit
            im.paste(mark, xy, mark)
        return im

    def expression(self, t, beat):
        # Core/NoteExpression changes tier on the next whole chart beat.
        i = bisect_right(self.tap_times, t)
        if i:
            for tier in (3, 2, 1):
                start = self.tiers[i - 1][tier - 1]
                if beat + 1e-7 >= start:
                    opened = (
                        math.floor((beat - start + 1e-7) * (2 if tier == 1 else 4)) % 2
                        == 0
                    )
                    return ("angry" if tier == 3 else "open") if opened else "closed"
        return "rest"

    def lane(self, im, t, beat, fever_age, hit, age):
        d = ImageDraw.Draw(im)
        fever = fever_age is not None
        if fever:
            im.paste(lane_strip(True), (EDGE, 144))
            sprite(
                im,
                flames(int(fever_age * 16) % 8),
                X,
                Y - 16,
                curve("fire", fever_age) / CURVES["fire"][-1][1],
            )

        if "target" in self.layers:
            paste(im, self.layers["target"], X, Y)
        else:
            for r in (25, 31):
                circle(d, X, Y, r, None, "#ffc772" if fever else "#bcb4b8", 2)
        start = bisect_left(self.lines, t - 0.45)
        for stamp, speed in self.take.chart.bars[
            start : min(start + 128, bisect_right(self.lines, t + 5))
        ]:
            x = X + (stamp - t) * travel(speed)
            if EDGE < x < W:
                d.line((x, 145, x, 239), "#a89892", 2)
        if hit and age < 0.2 and hit.note.tap and hit.verdict != "不可":
            if hit.verdict == "良" and "burst" in self.layers:
                sprite(
                    im,
                    self.layers["burst"],
                    X,
                    Y,
                    0.78 + age * 2,
                    min(1, (0.2 - age) * 8),
                )
            else:
                paste(im, burst(hit.verdict == "可", min(7, int(age * 40))), X, Y)
        expression = self.expression(t, beat)
        prev_x = math.inf
        for note in reversed(self.upcoming(t)):
            if self.done.get(id(note), math.inf) <= t or not note.tap and note.end < t:
                continue
            v = travel(note.speed)
            x = round(X + (note.time - t) * v)
            if not note.tap:
                x = max(X, x)
            if x > W + 48 or x < EDGE - 48:
                continue
            kind = note.kind
            if not note.tap:
                right = min(W + 50, round(X + (note.end - t) * v))
                if note.balloon and "tja" not in self.layers:
                    right = x + 22
                strip = self.layers.get(("roll", kind))
                if "tja" in self.layers:
                    tja_art.roll(d, x, Y, right, note)
                elif strip:
                    body, tail = strip
                    if right > x:
                        length = right - x
                        paste(im, body.resize((length, body.height)), x + length / 2, Y)
                    paste(im, tail, right + tail.width / 2, Y)
                elif note.balloon and "balloon_tail" in self.layers:
                    if t < note.time:
                        paste(im, self.layers["balloon_tail"], x + 87, Y)
                    x -= 9
                else:
                    r = 30 if kind in BIG else 19
                    d.rounded_rectangle(
                        (x - r, Y - r, right + r, Y + r),
                        r,
                        "#ff8e52" if note.balloon else "#ffcc32",
                        INK,
                        3,
                    )
                    d.line((x, Y - r + 5, right, Y - r + 5), IVORY, 2)
                if not note.balloon:
                    d.line((x, 254, right, 254), INK, 4)
            if note.tap or "tja" not in self.layers:
                opened = expression in ("open", "angry") or (
                    kind in BIG and expression == "rest"
                )
                alt = opened != (kind in BIG)
                icon = (
                    self.layers.get(("angry", kind)) if expression == "angry" else None
                )
                if alt:
                    icon = icon or self.layers.get(("alt", kind))
                icon = (
                    icon
                    or self.layers.get(kind)
                    or token(kind, opened, expression == "angry")
                )
                paste(im, icon, x, Y)
            word = self.words[id(note)]
            if x + 20 <= prev_x:
                if "moji" in self.layers:
                    paste(im, self.layers["moji"][word], x, 254)
                elif ("word", word) in self.layers:
                    paste(im, self.layers["word", word], x, 254)
                else:
                    put(im, x, 254, MOJI[word], 15, WHITE, 2)
            prev_x = x

    def dancers(self, im, t, beat, step, soul, fever):
        clear = soul >= self.take.clear_at
        if clear and "clear" in self.layers:
            paste(im, self.layers["clear"], W / 2, 405)
        elif (fever or clear) and "room" in self.layers and "scene" not in self.layers:
            fireworks(im, beat)
        d = ImageDraw.Draw(im)
        count = dancer_count(soul, self.take.clear_at)
        for kind in reversed(range(count)):
            x = (480, 294, 666, 112, 848)[kind]
            offset = (0, 1, 7, 4, 2)[kind]
            jump = 0
            if self.entries.get(kind):
                entries = self.entries[kind]
                since = t - entries[bisect_right(entries, t) - 1]
                if since < 0.35:
                    jump = round(37 * math.sin(math.pi * since / 0.35))
            friend = self.layers.get(f"actor_friend{kind}")
            floor = 508
            if friend and not self.actors[kind]:
                sprite, dx, lift = local_skin.dance(
                    friend, kind, beat, fever, self.poses
                )
                x += dx
                jump = max(jump, lift)
                floor = 499
            else:
                sprite = self.dancer_pose(kind, beat, step, offset)
            radius = 48 - jump // 3
            d.ellipse((x - radius, 493, x + radius, 503), "#481025")
            paste(im, sprite, x, floor - sprite.height / 2 - jump)
        if fever or clear:
            for j in range(18):
                x = 25 + int((j * 217 + t * 20) % 900)
                y = 290 + int((j * 31 + beat * 32) % 194)
                star(d, x, y, 3 + 2 * math.sin(6 * t + j), IVORY if j % 2 else GOLD)
        if "footer" in self.layers:
            paste(im, self.layers["footer"], W / 2, 405)

    def drummer(self, t, beat, step, k, fever, missed):
        if "player" in self.layers:
            return self.hero[step % len(self.hero)]
        age = t - self.presses[k - 1] if k else math.inf
        if "stamp0" not in self.layers:
            pose = (
                ((2 if k % 2 else 6) + int(age / 0.05)) % 8
                if age < 0.10
                else (0 if step < 4 else 4)
            )
            return self.hero[pose]
        reaction = "stamp0"
        if missed and "stamp5" in self.layers:
            reaction = "stamp5"
        elif fever and "stamp9" in self.layers:
            reaction = "stamp9"
        # Only a real input lowers the mallet. Its rebound takes six frames
        # at 60 fps, then both hands keep time just above the drum.
        if age < 0.1:
            lift = 12 - round(age * 120)
            phase = lift if k % 2 else 24 + lift
        else:
            phase = round(2 * math.sin(math.tau * beat)) % 48
        key = reaction, phase
        if key not in self.poses:
            self.poses[key] = portrait(
                self.look["colors"], phase / 6, self.layers[reaction]
            )
        return self.poses[key]

    def frame(self, t):
        # The caller, not chart.duration, switches to the results. A verified
        # accompaniment may still be playing after the last bar.
        im = self.base.copy()
        i = bisect_right(self.times, t)
        stats = self.take.states[i]
        hit = self.take.hits[i - 1] if i else None
        age = t - hit.time if hit else math.inf
        beat = self.beat(t)
        step = math.floor(beat * 4) % 8
        g = bisect_right(self.fever, t)
        fever = g and self.take.chart.fever[g - 1][1]
        if not self.blank:
            self.dancers(im, t, beat, step, stats.soul, fever)
        self.lane(im, t, beat, t - self.fever[g - 1] if fever else None, hit, age)
        im.paste(self.panel, (0, TOP))
        k = bisect_right(self.presses, t)
        last_miss = bisect_right(self.misses, t)
        missed = last_miss > 0 and t - self.misses[last_miss - 1] < 0.32
        if "actor_idle" in self.layers:
            actor = local_skin.performer(
                self.layers,
                hit,
                age,
                beat,
                fever,
                missed,
                t >= ending_at(self.take, self.end) and self.sequence.clear,
            )
            hop = 8 * abs(math.sin(math.pi * beat))
            paste(im, actor, 108, 71 - hop)
        else:
            paste(im, self.drummer(t, beat, step, k, fever, missed), 108, 68)
        self.score(im, t, i, stats, age)
        rate = rate_tenths(stats)
        if rate not in self.rates:
            self.rates[rate] = (
                draw_rate(rate, self.layers)
                if "rate_dot" in self.layers or "rate_percent" in self.layers
                else rate_tile(rate)
            )
        paste(im, self.rates[rate], 262, 15)
        for j, value in enumerate(
            (stats.good, stats.ok, stats.miss, stats.rolls + stats.balloon_hits), 1
        ):
            text = lettering(value, 11, WHITE, 1)
            im.paste(text, (284 - text.width, 15 + 16 * j - text.height // 2), text)
        x, y, _, height = PLAY["Fill"]
        meter(
            im,
            self.layers,
            round(x),
            round(y + height),
            50 * PLAY["CellFade"][2],
            self.take.clear_at,
            math.floor(stats.soul * 50 + 1e-7),
            t,
            (SOUL_X, SOUL_Y),
            round(height),
        )
        self.combo(im, t, k, stats.combo)
        self.flights(im, t)
        # Keep the title and notifications above the flying notes.
        im.paste(self.title, self.title_location, self.title)
        self.announce(im, t)
        self.feedback(im, t)
        self.ending(im, t)
        if self.credit:
            mark, xy = self.credit
            im.paste(mark, xy, mark)
        return im

    def ending(self, im, t):
        # Do not cover an active note or announce a clear before the music tail.
        start = ending_at(self.take, self.end)
        if t < start or self.end <= start:
            return
        frame = (t - start) / (self.end - start) * 87
        stats = self.take.final
        word = {"全良": "全良达成！", "全连": "全连达成！", "通关": "通关成功！"}.get(
            stats.grade, "演奏结束"
        )
        if not self.sequence.clear:
            word = "演奏结束" if not stats.total else "未通关"
        x, y = centre(PLAY["LaneClip"])
        if (
            stats.grade == "全良"
            and self.sequence.clear
            and "actor_perfect" in self.layers
        ):
            sprite(
                im,
                self.layers["actor_perfect"],
                x,
                y - curve("hop", frame) / 2,
                alpha=curve("hop", frame, 2),
            )
            word = ""
        for i, char in enumerate(word):
            f = frame - 3 * i
            if f < 0:
                continue
            offset = curve("hop", f) / 2
            opacity = curve("hop", f, 2)
            color = (
                ("#ffe14e", "#ff9b47", "#f96e8f", "#83f3ff", "#e599ff")[i]
                if self.sequence.clear
                else "#b9dbff"
            )
            cx = x + 55 * (i - (len(word) - 1) / 2)
            sprite(im, lettering(char, 52, WHITE, 6), cx, y - offset, alpha=opacity)
            sprite(im, lettering(char, 52, color, 2), cx, y - offset, alpha=opacity)
        if self.sequence.clear:
            for sign in (-1, 1):
                star(
                    ImageDraw.Draw(im),
                    x + 172 * sign,
                    y,
                    11 + 6 * math.sin(frame / 6),
                    GOLD,
                )

    def announce(self, im, t):
        index = bisect_right(self.milestones, (t, math.inf)) - 1
        if index < 0:
            return
        start, combo = self.milestones[index]
        age = t - start
        sprite(im, combo_tile(combo), 401, 30, alpha=curve("combo", age))

    def score(self, im, t, i, stats, age):
        _, y = centre(PLAY["ScoreCounter/Cover"])
        lift = curve("stretch", age) / 2
        if "score" in self.layers:
            digits(im, self.layers["score"], stats.points, 126.5, y, 15, lift=lift)
        else:
            tile = lettering(
                stats.points, 26 if stats.points < 1_000_000 else 24, WHITE, 3
            )
            sprite(
                im,
                tile,
                135 - tile.width / 2,
                y - lift / 2,
                stretch=1 + lift / tile.height,
            )
        # The source pools one row per award. Use a single readable row at
        # half resolution, keeping the preceding amount until the next fades in.
        visible = None
        for j in range(
            i - 1, bisect_left(self.times, t - CURVES["add_alpha"][-1][0]) - 1, -1
        ):
            delta = self.take.states[j + 1].points - self.take.states[j].points
            if delta:
                elapsed = t - self.times[j]
                alpha = curve("add_alpha", elapsed)
                if not visible or alpha > visible[0]:
                    visible = alpha, elapsed, delta
                if alpha >= 1:
                    break
        if visible:
            alpha, elapsed, delta = visible
            dx, dy = curve("add_x", elapsed) / 2, curve("add_y", elapsed) / 2
            if "score" in self.layers:
                digits(
                    im, self.layers["score"], delta, 126.5 + dx, y + dy, 15, alpha=alpha
                )
            else:
                tile = lettering(delta, 21, "#ff943a", 2)
                sprite(im, tile, 134 - tile.width / 2 + dx, y + dy, alpha=alpha)
        r = bisect_right(self.ranks, (t, math.inf))
        if r:
            stamp, rank = self.ranks[r - 1]
            elapsed = t - stamp
            alpha = curve("rank_alpha", elapsed)
            if alpha > 0:
                x, y = centre(PLAY["ScoreCounter/PlayScoreRank"])
                badge = self.layers.get(f"rank{rank}") or medal(rank)
                # Keep the crest clear of the larger bundled drummer.
                sprite(im, badge, x - 45, y - curve("rank_y", elapsed) / 2, 0.60, alpha)

    def combo(self, im, t, k, count):
        age = t - self.presses[k - 1] if k else math.inf
        press = 0
        if age < 0.12:
            press = 1 + (k % 2) + 2 * (self.played[k - 1].note.kind in (2, 4))
        x, y = centre(PLAY["Drum"])
        squeeze = curve("squeeze", age)
        if "drum" in self.layers:
            sprite(im, self.layers["drum"], x, y, squeeze)
            if press:
                flash = self.layers.get("drum_don" if press <= 2 else "drum_kat")
                if flash:
                    sprite(
                        im,
                        flash if press % 2 else ImageOps.mirror(flash),
                        x,
                        y,
                        squeeze,
                    )
                else:
                    flash_drum(im, x, y - 9, press)
        else:
            sprite(im, drum(press), x, y - 2, squeeze)
        if count < 10:
            return
        idx = bisect_right(self.tap_times, t)
        lift = curve("stretch", t - self.tap_times[idx - 1]) / 2 if idx else 0
        tier = 2 if count >= 100 else 1 if count >= 50 else 0
        sheet = self.layers.get(("combo", "combo_silver", "combo_gold")[tier])
        x, y = centre(PLAY["Combo/Digits"])
        if sheet:
            pitch = min(26, 81 / (len(str(count)) - 1))
            digits(
                im,
                sheet,
                count,
                x + (len(str(count)) - 1) * pitch / 2,
                y,
                pitch,
                lift=lift,
            )
        else:
            size = 30 if count < 100 else 27 if count < 1000 else 20
            tile = lettering(count, size, (WHITE, "#ccecff", GOLD)[tier], 3)
            sprite(im, tile, x, y - lift / 2, stretch=1 + lift / tile.height)
        caption = self.layers.get("caption_gold" if tier == 2 else "caption")
        paste(
            im,
            caption or lettering("コンボ", 13, WHITE, 1),
            *centre(PLAY["Combo/Caption"]),
        )
        if tier == 2:
            d = ImageDraw.Draw(im)
            star(d, 168, 180 + 7 * math.sin(t * 12), 5, WHITE)
            star(d, 232, 180 - 7 * math.sin(t * 12), 4, GOLD)

    def flights(self, im, t):
        first = bisect_right(self.arc_times, t - ARC_SECONDS)
        last = bisect_right(self.arc_times, t)
        for start, kind in self.arcs[first:last]:
            paste(im, self.flying[kind], *arc_position(t - start))
        if first:
            start, kind = self.arcs[first - 1]
            age = t - start - ARC_SECONDS
            alpha = curve("burst_alpha", age)
            if alpha > 0:
                ring = landing(
                    round(curve("burst_size", age) / 4), min(7, int(age * 20))
                )
                sprite(im, ring, SOUL_X, SOUL_Y, alpha=alpha)
                sprite(im, self.flying[kind], SOUL_X, SOUL_Y, alpha=alpha)

    def feedback(self, im, t):
        i = bisect_right(self.long_times, t)
        if i:
            hit = self.long_hits[i - 1]
            age = t - hit.time
            if hit.note.balloon:
                popped = hit.verdict == "击破"
                opacity = curve("pop", age) if popped else float(t < hit.note.end)
                if opacity:
                    step = (
                        7
                        if popped
                        else (0, 2, 3, 4, 5, 6)[
                            min(5, hit.count * 6 // max(1, hit.note.target))
                        ]
                    )
                    body = (
                        self.layers["inflation"][step]
                        if "inflation" in self.layers
                        else balloon(step)
                    )
                    sprite(im, body, 418, 187, alpha=opacity)
                    counter(
                        im,
                        351,
                        88,
                        hit.verdict,
                        max(0, hit.note.target - hit.count),
                        age,
                        opacity,
                    )
            else:
                # The drumroll counter has its own hold and fade. Dismiss it
                # when another long note or the next regular strike takes over.
                if bisect_right(self.tap_times, hit.time) == bisect_right(
                    self.tap_times, t
                ):
                    counter(
                        im, 351, 88, hit.verdict, hit.count, age, curve("roll", age)
                    )
        i = bisect_right(self.tap_times, t)
        if not i:
            return
        hit = self.taps[i - 1]
        age = t - hit.time
        if age >= 0.45:
            return
        if hit.verdict != "不可":
            offset = hit.time - hit.note.time
            color = "#ff4b41" if offset > 0 else "#379bff" if offset < 0 else WHITE
            ms = (
                ("-" if offset < 0 else "+")
                + str(math.floor(abs(offset) * 1000 + 0.5))
                + "ms"
            )
            sprite(
                im,
                lettering(ms, 17, color, 2),
                *centre(PLAY["TimingFeedback"]),
                alpha=min(1, (0.45 - age) / 0.12),
            )
        word = hit.verdict
        color = {"可": WHITE, "不可": "#79bdff"}.get(word, GOLD)
        tile = self.layers.get(word) or lettering(
            word, 31 if len(word) == 1 else 24, color, 3
        )
        sprite(
            im,
            tile,
            *centre(PLAY["Judgment"]),
            alpha=curve("judge_alpha", age),
            stretch=curve("judge_scale", age),
        )


def counter(im, x, y, word, number, age, alpha):
    if alpha <= 0:
        return
    sprite(im, ui_tile("roll", (96, 58)), x, y, alpha=alpha)
    sprite(im, lettering(word, 15, WHITE, 2), x, y - 14, alpha=alpha)
    sprite(
        im,
        lettering(number, 22, RED, 2),
        x,
        y + 10,
        alpha=alpha,
        stretch=1 + curve("stretch", age) / 70,
    )


@lru_cache(maxsize=8)
def balloon(step):
    p = Art(166, 132)
    if step == 7:
        for i in range(12):
            a = math.tau * i / 12
            p.line(
                [
                    (82 + radius * math.cos(a), 66 + radius * math.sin(a))
                    for radius in (36, 59)
                ],
                GOLD if i % 2 else RED,
                6,
            )
    else:
        r = 21 + step * 5
        p.line([(10, 74), (28, 82), (82 - r + 5, 67)], INK, 5)
        p.oval(84, 64, r, r + 4, "#ff713b", INK, 3)
        p.oval(84 - r * 0.4, 64 - r * 0.52, r * 0.18, r * 0.12, IVORY)
        p.oval(84, 66, 0.88 * r, 0.9 * r, None, "#ffb348", 2)
    return p.finish()


@lru_cache(maxsize=32)
def landing(radius, step):
    p = Art(2 * radius + 18, 2 * radius + 18)
    for j in range(12):
        a = math.tau * (j + step * 0.035) / 12
        r = radius * 0.8
        p.oval(
            radius + 9 + r * math.cos(a),
            radius + 9 + r * math.sin(a),
            radius * 0.185,
            radius * 0.185,
            (GOLD, "#ff9632", "#f83938")[min(2, step // 2)],
        )
    return p.finish()


@lru_cache(maxsize=16)
def burst(ok, step):
    """Cache the short judge flash, including a bright centre and fading rim."""
    p = Art(132, 132)
    scale = 0.86 + 0.14 * math.sin(step * math.pi / 7)
    alpha = 255 - max(0, step - 3) * 48
    for j in range(32):
        a = math.tau * (j + step * 0.032) / 32

        def point(r, a=a):
            return 66 + math.cos(a) * r * scale, 66 + math.sin(a) * r * scale

        for r1, r2, width, tone in (
            (25, 57, 4, (255, 111, 15)),
            (25, 48, 3, (255, 198, 30)),
            (26, 35, 2, (255, 250, 145)),
        ):
            p.line(
                [point(r1), point(r2)],
                (240, 248, 255, alpha) if ok else (*tone, alpha),
                width,
            )
        p.oval(
            *point(59), 3.7, 3.7, (162, 220, 255, alpha) if ok else (255, 56, 29, alpha)
        )
    return p.finish()


def preview(look, theme, level=8):
    """Render a demo instant, even on hosts with no encoder or display."""
    from .chart import parse
    from .performance import ASSETS, Profile, perform

    demo = perform(
        parse((ASSETS / "demo.tja").read_bytes()),
        Profile.read({"level": level}),
        arcade=True,
    )
    image = Playback(demo, theme, look).frame(2.07)
    buf = BytesIO()
    image.save(buf, "PNG", compress_level=2)
    return buf.getvalue()
