"""A clock-driven, CPU-only OurTaikoPlay-style single-lane presentation."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from functools import cached_property, lru_cache
from io import BytesIO

from PIL import Image, ImageDraw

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
    flower,
    portrait,
    result_sky,
    scenery,
    troupe,
    ui_tile,
)
from .stage import H, Timeline, W, circle, fitted, label, paste, star

X, Y = 310, 193
EDGE = 247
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
CROWNS = {"通关": "crown_clear", "全连": "crown_fc", "全良": "crown_dfc"}
RAINBOW = (
    "#ff5786",
    "#ff8437",
    "#ffcf3d",
    "#fdff64",
    "#81ff8a",
    "#50e9eb",
    "#7aafff",
    "#aa8afc",
    "#f689fa",
)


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


@lru_cache(maxsize=256)
def lettering(word, px, color, stroke=2):
    # The same counters appear hundreds of times. Cache bounded text tiles
    # instead of invoking the font shaper on every frame.
    word, face = fitted(str(word), px)
    box = face.getbbox(word, stroke_width=stroke)
    tile = Image.new("RGBA", (box[2] - box[0] + 2, box[3] - box[1] + 2))
    ImageDraw.Draw(tile).text(
        (1 - box[0], 1 - box[1]),
        word,
        font=face,
        fill=color,
        stroke_width=stroke,
        stroke_fill=INK,
    )
    return tile


def put(im, x, y, word, size, color=WHITE, stroke=2):
    paste(im, lettering(word, size, color, stroke), x, y)


@lru_cache(maxsize=16)
def token(kind, open_mouth):
    big = kind in BIG
    p = Art(80 if big else 52, 80 if big else 52, 3)
    r = p.size[0] / 2
    base = NOTE_BASES.get(kind, "roll")
    p.image.paste(ui_tile(f"note_{base}", p.image.size))
    for sign in (-1, 1):
        ex = r + sign * r * 0.31
        ey = r - r * 0.1
        if big:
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


def plate(look, level):
    p = Art(163, 39)
    p.poly([(1, 19), (10, 2), (161, 2), (150, 36), (10, 36)], WHITE, INK, 2)
    if look["title"]:
        for j in range(144):
            p.line([(16 + j, 3), (12 + j, 17)], RAINBOW[(j // 18 + 4) % 9], 1.4)

        p.text(92, 9, look["title"], 11, INK, 0.6, WHITE, width=110)
    p.poly([(1, 19), (11, 2), (25, 2), (34, 19), (25, 36), (11, 36)], "#85efe3", INK, 2)
    p.text(17, 17, "AI", 14, WHITE, 1.4)
    p.text(
        91,
        25 if look["title"] else 17,
        look["name"] or f"AI {level:g}",
        14,
        INK,
        width=102,
    )
    return p.finish()


def left_panel(take, look, layers):
    p = Art(EDGE, 130)
    p.gradient(0, 130, "#9e0d16", "#ff9870")
    for y in range(12, 137, 33):
        for x in range(12, 256, 42):
            flower(p, x + 18 * (y // 33 % 2), y, 11, "#bc282b", "#ea644e")
    p.box(-18, -11, 170, 45, "#72101c", 14)
    p.box(244, 0, 3, 130, INK)
    chart = take.chart
    idx = COURSES.index(chart.course)
    tone = ("#d02f29", "#76a134", "#1e8abd", "#ae2973", "#633fb2")[idx]
    if "badge" not in layers:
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
    p.text(106, 58, f"★{chart.stars:g}", 16, IVORY, 2)
    if chart.side or chart.branch:
        p.text(104, 75, chart.side or chart.branch, 10, WHITE, 1, width=72)
    tile = p.finish()
    if "badge" in layers:
        paste(tile, layers["badge"][idx], 52, 59)
    nameplate = plate(look, take.profile.level)
    tile.paste(nameplate, (0, 84), nameplate)
    return tile.convert("RGB")


def meter(im, x, y, width, threshold, soul, phase=0, height=16):
    """A common 50-cell scale for the live and final score."""
    d = ImageDraw.Draw(im)
    boundary = round(50 * threshold)
    clear_x = x + round(width * threshold)
    d.rounded_rectangle((x - 6, y - height - 5, x + width + 13, y + 4), 6, INK)
    d.rounded_rectangle((clear_x - 4, y - height - 21, x + width + 13, y + 4), 9, INK)
    for j in range(50):
        low = j < boundary
        x0 = x + round(j * width / 50)
        x1 = x + round((j + 1) * width / 50) - 2
        top = y - height - (0 if low else 16)
        lit = j < int(50 * soul + 1e-7)
        color = "#550606" if low else "#634a05"
        if lit:
            color = RED if low else GOLD
            if soul >= 1:
                color = RAINBOW[((j + phase) // 3) % len(RAINBOW)]
        d.rectangle((x0, top, x1, y), color)
        if lit:
            d.line((x0, top + 1, x1, top + 1), IVORY)
    put(
        im,
        clear_x + 18,
        y - height - 9,
        "通关",
        11,
        WHITE if soul >= threshold else "#b79f71",
        1,
    )


@lru_cache(maxsize=18)
def seal(clear, step):
    p = Art(87, 87)
    for j in range(14):
        a = (j + step / 8) * math.tau / 14
        r = 33 if clear else 28
        p.oval(
            43 + r * math.sin(a),
            43 + r * math.cos(a),
            7,
            7,
            "#ffed49" if clear else "#dc3740",
        )
    p.oval(43, 43, 27, 27, IVORY, INK, 2.5)
    p.oval(43, 43, 22, 22, "#f83715" if clear else "#361b2c")
    p.text(43, 42, "魂", 25, WHITE, 1.5)
    return p.finish()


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


def song_title(chart):
    tile = Image.new("RGBA", (450, 80))
    d = ImageDraw.Draw(tile)
    label(d, 439, 32, chart.title, 31, WHITE, "rm", 4, width=425)
    label(d, 439, 62, f"{chart.course}   ★{chart.stars:g}", 18, WHITE, "rm", 2)
    box = tile.getbbox()
    return tile.crop(box), (500 + box[0], box[1])


def base_frame(layers):
    im = Image.new("RGB", (W, H), INK)
    top, bottom = scenery()
    im.paste(top)
    im.paste(bottom, (0, 270))
    for key, y, h in (("header", 0, 138), ("scene", 270, 270)):
        if key in layers:
            paste(im, layers[key], W / 2, y + h / 2)
    paste(im, ui_tile("judges", (94, 87)), 243, 46.5)
    for j, (word, tint) in enumerate(
        zip(("良率", "良", "可", "不可", "连打数"), (GOLD, GOLD, WHITE, CYAN, GOLD))
    ):
        y = 15 + j * 16
        put(im, 218 if j == 0 else 222, y, word, 12, tint, 1)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 141, W, 269), INK)
    im.paste(lane_strip(False), (EDGE, 144))
    d.rectangle((EDGE, 244, W, 264), "#888789")
    return im


def rate_tenths(stats):
    # JudgeCounterView starts at 100% and truncates after the tenths digit.
    if not stats.total:
        return 1000
    return (2 * stats.good + stats.ok) * 500 // stats.total


@lru_cache(maxsize=128)
def rate_tile(tenths):
    """Right-align the smaller decimal and percent glyphs on the digits' baseline."""
    whole, fraction = divmod(tenths, 10)
    p = Art(48, 16, 4)
    baseline = 13 * p.s
    x = p.image.width - p.s
    for name, number, px in (("percent", fraction, 10), ("dot", whole, 12)):
        glyph = ui_tile(f"rate_{name}", (36 if name == "percent" else 16, 50))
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


def result_frame(take, look, layers):
    p = Art(W, H, opaque=True)
    result_sky(p, layers.get("fuji"))
    s = take.final
    p.box(-8, -6, W + 16, 89, "#fffdf7", 0, "#ffd873", 3)
    for x in (70, 890):
        flower(p, x, 43, 17, "#fd8254", GOLD)
        flower(p, x + 28, 53, 8, "#ffa533", RED)
    p.text(480, 39, take.chart.title, 32, WHITE, 3, width=705)
    p.box(27, 126, 442, 373, "#c48240", 25)
    p.box(20, 115, 442, 376, WHITE, 26, INK, 5)
    p.box(22, 91, 122, 34, "#ac247a", 10, INK, 4)
    p.text(82, 104, take.chart.label, 15, WHITE, 1.5, width=108)
    p.box(30, 285, 421, 195, "#fb492c", 19)
    for y in range(315, 472, 50):
        for x in range(55, 450, 50):
            flower(p, x, y, 20, "#f24024", "#ff6338")
    p.box(30, 134, 421, 169, "#fff0eb")
    p.box(38, 142, 213, 66, RED, 11)
    p.box(38, 142, 213, 20, "#d73611", 8)
    p.text(144, 150, "演奏得分", 14, WHITE)
    p.text(144, 181, s.points, 36, WHITE, 3, width=196)
    if s.grade in CROWNS:
        p.text(102, 242, s.grade, 40, GOLD, 3)
        paste(p.image, ui_tile(CROWNS[s.grade]), 208 * p.s, 242 * p.s)
    else:
        p.text(144, 242, s.grade, 40, GOLD, 3, width=192)
    p.text(143, 283, f"准确率   {s.accuracy:.2%}", 14, INK)
    for j, (key, value, tint) in enumerate(
        (
            ("良", s.good, GOLD),
            ("可", s.ok, WHITE),
            ("不可", s.miss, CYAN),
            ("连打数", s.rolls + s.balloon_hits, GOLD),
            ("最大连击", s.best, "#ff964a"),
        )
    ):
        y = 158 + j * 31
        p.box(258, y - 15, 186, 31, "#e1d8d6" if not j % 2 else "#fffafa", 4)
        p.text(305, y, key, 17, tint, 1.8)
        p.text(397, y, value, 21, WHITE, 2, width=81)
    paste(p.image, ui_tile("bubble"), 310 * p.s, 393 * p.s)
    p.text(
        322,
        354,
        {
            "全良": "全良达成！",
            "全连": "全连达成！",
            "通关": "通关成功！",
            "未通关": "再接再厉！",
        }.get(s.grade, s.grade),
        23,
        WHITE,
        2.2,
        width=190,
    )
    p.text(
        322, 387, f"黄条 {s.rolls} 击   气球 {s.balloon_hits} 击", 14, INK, width=208
    )
    p.text(322, 416, f"气球击破   {s.popped} / {take.balloons}", 18, WHITE, 2)
    p.text(322, 440, f"AI {take.profile.level:g}", 14, INK)
    p.box(18, 506, 535, 26, "#322039", 13)
    p.text(285, 517, take.comment, 14, IVORY, width=515)
    image = p.finish()
    meter(image, 43, 132, 381, take.clear_at, s.soul, height=13)
    paste(
        image,
        seal(s.soul >= take.clear_at, 0).resize((57, 57), Image.Resampling.LANCZOS),
        431,
        118,
    )
    paste(image, plate(look, take.profile.level), 106, 481)
    return image


class Playback(Timeline):
    def __init__(self, take, theme, look=None):
        super().__init__(take)
        look = normalize(look or {})
        chart = take.chart
        self.layers = theme.load(take.final.soul >= take.clear_at)
        self.base = base_frame(self.layers)
        self.title, self.title_location = song_title(take.chart)
        self.credit = None
        self.panel = left_panel(take, look, self.layers)
        self.look = look
        self.hero = self.layers.get("player") or [
            portrait(look["colors"], i) for i in range(8)
        ]
        self.flying = {
            k: (self.layers.get(k) or token(k, True)).resize(
                (40, 40) if k in BIG else (34, 34), Image.Resampling.LANCZOS
            )
            for k in range(1, 5)
        }
        self.actors = [self.layers.get(f"dancer{i}") for i in range(5)]
        self.entries = {3: [], 4: []}
        self.milestones = []
        prev = 3
        for i, hit in enumerate(take.hits, 1):
            state = take.states[i]
            combo = state.combo
            if combo != take.states[i - 1].combo and (
                combo == 50 or (combo > 0 and combo % 100 == 0)
            ):
                self.milestones.append((hit.time, combo))
            count = dancer_count(state.soul, take.clear_at)
            for slot in range(prev, count):
                self.entries[slot].append(hit.time)
            prev = count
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

    @cached_property
    def result(self):
        return result_frame(self.take, self.look, self.layers)

    def beat(self, t):
        idx = bisect_right(self.tempo, t) - 1
        if idx < 0:
            return t * self.take.chart.bpm / 60
        start, bpm = self.take.chart.tempo[idx]
        return self.beats[idx] + (t - start) * bpm / 60

    def outro(self, t):
        im = self.result.copy()
        d = ImageDraw.Draw(im)
        paste(im, self.hero[int(t * 8) % len(self.hero)], 116, 386)
        for j in range(25):
            x = 553 + ((j * 101 + int(16 * math.sin(j + t * 4))) % 396)
            y = 82 + (j * 83 + t * 67) % 387
            if j % 3 == 0:
                star(d, x, y, 6 + 3 * math.sin(t * 5 + j), WHITE)
            else:
                d.line(
                    (x, y, x + 5 * math.sin(j + t * 5), y + 7),
                    (RED, CYAN, IVORY, GOLD)[j % 4],
                    3,
                )
        return im

    def lane(self, im, t, beat, fever_age, hit, age):
        d = ImageDraw.Draw(im)
        fever = fever_age is not None
        if fever:
            im.paste(lane_strip(True), (EDGE, 144))
            paste(im, flames(int(fever_age * 16) % 8), X, Y - 16)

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
        if hit and age < 0.2 and hit.verdict != "不可":
            paste(im, burst(hit.verdict == "可", min(7, int(age * 40))), X, Y)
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
                if note.balloon:
                    right = x + 22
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
            alt = beat % 1 < 0.35
            icon = self.layers.get(("alt", kind)) if alt else None
            icon = icon or self.layers.get(kind) or token(kind, alt)
            paste(im, icon, x, Y)
            word = self.words[id(note)]
            if x + 20 <= prev_x:
                if "moji" in self.layers:
                    paste(im, self.layers["moji"][word], x, 254)
                else:
                    put(im, x, 254, MOJI[word], 15, WHITE, 2)
            prev_x = x

    def dancers(self, im, t, beat, step, soul, fever):
        clear = soul >= self.take.clear_at
        if clear and "clear" in self.layers:
            paste(im, self.layers["clear"], W / 2, 405)
        d = ImageDraw.Draw(im)
        count = dancer_count(soul, self.take.clear_at)
        for kind in reversed(range(count)):
            x = (480, 294, 666, 112, 848)[kind]
            offset = (0, 1, 7, 4, 2)[kind]
            poses = self.actors[kind]
            sprite = (
                poses[step % len(poses)] if poses else troupe(kind, (step + offset) % 8)
            )
            jump = 0
            if self.entries.get(kind):
                entries = self.entries[kind]
                since = t - entries[bisect_right(entries, t) - 1]
                if since < 0.35:
                    jump = round(37 * math.sin(math.pi * since / 0.35))
            d.ellipse((x - 48, 493, x + 48, 503), "#481025")
            paste(im, sprite, x, 508 - sprite.height / 2 - jump)
        if fever or clear:
            for j in range(18):
                x = 25 + int((j * 217 + t * 20) % 900)
                y = 290 + int((j * 31 + beat * 32) % 194)
                star(d, x, y, 3 + 2 * math.sin(6 * t + j), IVORY if j % 2 else GOLD)
        if "footer" in self.layers:
            paste(im, self.layers["footer"], W / 2, 405)

    def frame(self, t):
        # The caller, not chart.duration, switches to the results. A verified
        # accompaniment may still be playing after the last bar.
        im = self.base.copy()
        d = ImageDraw.Draw(im)
        i = bisect_right(self.times, t)
        stats = self.take.states[i]
        hit = self.take.hits[i - 1] if i else None
        age = t - hit.time if hit else math.inf
        beat = self.beat(t)
        step = math.floor(beat * 4) % 8
        g = bisect_right(self.fever, t)
        fever = g and self.take.chart.fever[g - 1][1]
        self.dancers(im, t, beat, step, stats.soul, fever)
        self.lane(im, t, beat, t - self.fever[g - 1] if fever else None, hit, age)
        im.paste(self.panel, (0, 138))
        k = bisect_right(self.presses, t)
        pose = step
        if "player" not in self.layers:
            # Let only actual inputs bring the mallet down. In a rest the fox
            # keeps time with both sticks raised, even at level zero.
            age_played = t - self.presses[k - 1] if k else math.inf
            pose = (
                ((2 if k % 2 else 6) + int(age_played / 0.05)) % 8
                if age_played < 0.10
                else (0 if step < 4 else 4)
            )
        paste(im, self.hero[pose % len(self.hero)], 108, 68)
        put(im, 77, 155, stats.points, 26 if stats.points < 1_000_000 else 24, WHITE, 3)
        if i and age < 0.45:
            delta = stats.points - self.take.states[i - 1].points
            if delta:
                put(im, 86, 126 - 55 * age, delta, 21, "#ff832d", 2)
            if hit.note.tap and hit.verdict != "不可":
                ms = round(1000 * (hit.time - hit.note.time))
                color = "#ff6464" if ms > 0 else "#69e5ff" if ms < 0 else WHITE
                put(im, 199, 121, f"{ms:+d}ms", 17, color, 2)
        paste(im, rate_tile(rate_tenths(stats)), 262, 15)
        for j, value in enumerate(
            (stats.good, stats.ok, stats.miss, stats.rolls + stats.balloon_hits), 1
        ):
            text = lettering(value, 11, WHITE, 1)
            im.paste(text, (284 - text.width, 15 + 16 * j - text.height // 2), text)
        meter(im, 369, 141, 509, self.take.clear_at, stats.soul, int(beat * 12))
        paste(im, seal(stats.soul >= self.take.clear_at, step), 916, 121)
        press = 0
        if k and t - self.presses[k - 1] < 0.09:
            press = 1 + (k % 2) + 2 * (self.played[k - 1].note.kind in (2, 4))
        if "drum" in self.layers:
            paste(im, self.layers["drum"], 200, 204)
            if press:
                flash_drum(im, 200, 195, press)
        else:
            paste(im, drum(press), 200, 203)
        if stats.combo >= 10:
            font_size = 29 if stats.combo < 100 else 26 if stats.combo < 1000 else 20
            tone = (
                GOLD
                if stats.combo >= 100
                else "#ccecff"
                if stats.combo >= 50
                else WHITE
            )
            put(
                im, 200, 186, stats.combo, font_size + (2 if age < 0.06 else 0), tone, 3
            )
            put(im, 200, 211, "コンボ", 13, WHITE, 1)
            if stats.combo >= 100:
                star(d, 168, 180 + 7 * math.sin(t * 12), 5, WHITE)
                star(d, 232, 180 - 7 * math.sin(t * 12), 4, GOLD)
        for last in self.played[max(k - 8, bisect_left(self.presses, t - 0.41)) : k]:
            if not last.note.tap:
                continue
            f = max(0, (t - last.time - 0.048) / 0.362)
            if 0 <= f < 1:
                x = X + (919 - X) * f
                y = Y - 71 * f - 126 * math.sin(f * math.pi)
                paste(im, self.flying[last.note.kind], x, y)
        # Keep the title and notifications above the flying notes.
        im.paste(self.title, self.title_location, self.title)
        self.announce(im, t)
        if hit and age < 0.33:
            self.feedback(im, hit, age)
        if self.credit:
            mark, xy = self.credit
            im.paste(mark, xy, mark)
        return im

    def announce(self, im, t):
        index = bisect_right(self.milestones, (t, math.inf)) - 1
        if index < 0:
            return
        start, combo = self.milestones[index]
        age = t - start
        # ComboAnnounceView fades for 100 ms on either side of the hold.
        opacity = min(1, 10 * age, 10 * (5 / 3 + 0.1 - age))
        if opacity <= 0:
            return
        tile = combo_tile(combo)
        if opacity < 1:
            tile = tile.copy()
            tile.putalpha(tile.getchannel("A").point(lambda a: a * opacity))
        paste(im, tile, 401, 30)

    def feedback(self, im, hit, age):
        color = {"可": WHITE, "不可": "#79bdff", "击破": CYAN}.get(hit.verdict, GOLD)
        word = hit.verdict
        if hit.count and word != "击破":
            number = (
                hit.note.target - hit.count
                if hit.note.balloon and hit.note.target
                else hit.count
            )
            paste(im, ui_tile("roll", (96, 58)), 351, 88)
            put(im, 351, 74, word, 15, WHITE, 2)
            put(im, 351, 98, number, 22, RED, 2)
            return
        put(
            im,
            X,
            132 - min(0.13, age) * 63,
            word,
            31 if len(word) == 1 else 24,
            color,
            3,
        )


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
