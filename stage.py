"""Original festival stage. Each frame is evaluated on the same clock as the audio."""

from __future__ import annotations

import math
import os
import random
from bisect import bisect_left, bisect_right
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .performance import ASSETS, Take

W, H = 960, 540
X, Y = 228, 231
INK = "#101936"
PAPER = "#fff5d9"
GOLD = "#ffcf56"
RED = "#ff644c"
BLUE = "#51dcf1"
MINT = "#70f1da"
FONT = ASSETS / "TaikoAICompact.ttf"
GLYPHS = frozenset((ASSETS / "glyphs.txt").read_text("utf-8"))


@lru_cache(maxsize=48)
def font(size, extended=False):
    if extended:
        for candidate in (
            os.environ.get("TAIKO_AI_FONT"),
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyhbd.ttc",
        ):
            if (
                candidate
                and Path(candidate).is_absolute()
                and Path(candidate).is_file()
            ):
                try:
                    return ImageFont.truetype(str(candidate), size)
                except OSError:
                    continue
    return ImageFont.truetype(str(FONT), size)


def fitted(value, size, width=None, fallback=None):
    extended = any(ord(c) >= 127 and c not in GLYPHS for c in value)
    face = font(size, extended)
    if extended and fallback and face.path == str(FONT):
        value = fallback
    if width and face.getlength(value) > width:
        while value and face.getlength(value + "…") > width:
            value = value[:-1]
        value += "…"
    return value, face


def label(d, x, y, value, size, fill=PAPER, anchor="mm", stroke=0, width=None):
    value, face = fitted(str(value), size, width)
    d.text(
        (x, y),
        value,
        font=face,
        anchor=anchor,
        fill=fill,
        stroke_width=stroke,
        stroke_fill=INK,
    )


def circle(d, x, y, r, color, line=None, w=1):
    d.ellipse((x - r, y - r, x + r, y + r), fill=color, outline=line, width=w)


def star(d, x, y, r, color):
    d.polygon(
        [
            (
                x + r * math.cos(i * math.pi / 4) * (1 if i % 2 == 0 else 0.32),
                y + r * math.sin(i * math.pi / 4) * (1 if i % 2 == 0 else 0.32),
            )
            for i in range(8)
        ],
        fill=color,
    )


def paste(im, sprite, x, y):
    im.paste(
        sprite, (round(x - sprite.width / 2), round(y - sprite.height / 2)), sprite
    )


def landscape():
    scale = 2
    im = Image.new("RGB", (W * scale, H * scale))
    d = ImageDraw.Draw(im)
    rng = random.Random(121)
    for i in range(H * scale):
        v = min(1, i / (scale * 161))
        d.line(
            (0, i, W * scale, i),
            fill=tuple(
                round(a + (b - a) * v) for a, b in zip((19, 30, 74), (230, 95, 99))
            ),
        )
    for _ in range(72):
        star(d, rng.randrange(1920), rng.randrange(240), rng.randrange(2, 8), "#ffdda1")
    circle(d, 960, 229, 163, "#fa9671")
    circle(d, 960, 229, 147, "#ffce79")
    circle(d, 960, 229, 129, "#fff1b1")
    for i in range(16):
        x, y = rng.randrange(1850), rng.randrange(115, 263)
        for dx, dy, w in ((0, 0, 145), (48, -11, 62), (-49, 9, 84)):
            d.rounded_rectangle((x + dx, y + dy, x + dx + w, y + dy + 8), 4, "#ffb287")
    for x in (805, 997, 1042, 1109):
        y = rng.randrange(90, 160)
        d.line(
            [(x - 17, y - 10), (x, y), (x + 7, y - 7), (x + 19, y - 9)], "#563f68", 4
        )
    for height, color in ((125, "#734369"), (171, "#403366"), (198, "#252650")):
        points = [(x, height + rng.randrange(0, 74)) for x in range(0, 2050, 102)]
        d.polygon(points + [(2048, 440), (0, 440)], color)
    for x, y in ((800, 172), (1170, 198), (604, 188)):
        for h in (0, 38):
            d.polygon(
                [
                    (x - 85, y + h - 8),
                    (x - 45, y + h),
                    (x + 45, y + h),
                    (x + 85, y + h - 8),
                    (x + 65, y + h + 12),
                    (x - 65, y + h + 12),
                ],
                "#212448",
            )
            d.rectangle((x - 45, y + h + 8, x + 45, y + h + 48), "#272247")
            for j in range(-3, 4):
                d.rectangle(
                    (x + j * 12 - 3, y + h + 17, x + j * 12 + 3, y + h + 28), "#ff9e65"
                )
        d.line((x, y - 48, x, y + 20), INK, 5)
    # A second band of festival lights between the lane and the foreground sea.
    d.rectangle((0, 604, 1920, 1080), "#142247")
    for i in range(240):
        v = i / 240
        d.line(
            (0, 606 + i, 1920, 606 + i),
            fill=(int(22 + 38 * v), int(33 + 36 * v), int(72 + 45 * v)),
        )
    for _ in range(150):
        x, y = rng.randrange(1920), rng.randrange(725, 972)
        d.rectangle(
            (x, y, x + rng.randint(7, 57), y + rng.randrange(2, 6)),
            rng.choice(["#547296", "#586193", "#9d6684"]),
        )
    for offset in (0, 960):
        d.arc((offset - 190, 344, offset + 1150, 716), 0, 180, INK, 6)
        for j in range(1, 10):
            x = offset + j * 96
            y = 530 + 185 * math.sqrt(1 - ((j * 96 - 480) / 670) ** 2)
            d.line((x, y - 4, x, y + 22), INK, 4)
            d.rounded_rectangle(
                (x - 19, y + 9, x + 19, y + 62),
                16,
                fill=("#ff8559" if j % 2 else "#ffcf76"),
                outline=INK,
                width=4,
            )
            for dy in (23, 35, 47):
                d.line((x - 16, y + dy, x + 16, y + dy), "#bf5748", 2)
            d.rectangle((x - 11, y + 57, x + 11, y + 64), INK)
    for row, (cy, fill, line) in enumerate(
        (
            (957, "#276285", "#488aa0"),
            (1008, "#183d68", "#34708d"),
            (1062, "#0f284c", "#26517a"),
        )
    ):
        for x in range(-100 + row % 2 * 74, 2110, 148):
            circle(d, x, cy, 74, fill)
            for r in (18, 35, 52, 70):
                d.arc((x - r, cy - r, x + r, cy + r), 180, 360, line, 4)
        d.rectangle((0, cy, 1920, cy + 18), fill)
    return im.resize((W, H), Image.Resampling.LANCZOS)


@lru_cache(maxsize=4)
def disk(kind):
    size = 62 if kind in (3, 4) else 46
    im = Image.new("RGBA", (192, 192))
    d = ImageDraw.Draw(im)
    color = RED if kind in (1, 3) else BLUE
    circle(d, 96, 96, 93, PAPER, "#080f2a", 10)
    circle(d, 96, 96, 75, color, INK, 5)
    d.arc((32, 32, 160, 160), 200, 300, "#ffffffa0", 6)
    if kind in (1, 3):
        circle(d, 96, 96, 31, INK)
        circle(d, 96, 96, 15, PAPER)
    else:
        d.polygon(((96, 53), (139, 96), (96, 139), (53, 96)), INK)
        d.polygon(((96, 76), (116, 96), (96, 116), (76, 96)), PAPER)
    return im.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=2)
def fox(blink=False):
    """A red fox with a knotted festival headband."""
    im = Image.new("RGBA", (480, 392))
    d = ImageDraw.Draw(im)
    for sign in (-1, 1):

        def poly(points, color, sign=sign):
            d.polygon([(240 + sign * x, y) for x, y in points], color)

        poly([(32, 132), (171, 4), (191, 9), (191, 178), (229, 241), (152, 267)], INK)
        poly([(40, 136), (173, 22), (178, 180), (210, 233), (139, 260)], "#f7763d")
        poly([(95, 127), (161, 52), (164, 164)], "#9c3342")
    d.rounded_rectangle((62, 95, 418, 370), 124, fill="#ff914a", outline=INK, width=12)
    d.polygon(
        [
            (67, 212),
            (186, 248),
            (240, 276),
            (294, 248),
            (413, 212),
            (393, 297),
            (342, 351),
            (240, 378),
            (138, 351),
            (87, 297),
        ],
        PAPER,
    )
    d.arc((62, 86, 418, 384), -3, 183, INK, 12)
    d.rounded_rectangle((65, 108, 415, 158), 22, PAPER, INK, 8)
    d.rounded_rectangle((70, 129, 410, 142), 4, RED)
    circle(d, 240, 133, 42, RED, INK, 8)
    star(d, 240, 133, 27, PAPER)
    for x in (160, 320):
        if blink:
            d.arc((x - 28, 201, x + 28, 249), 185, 355, INK, 12)
        else:
            circle(d, x, 222, 19, INK)
            circle(d, x - 4, 216, 5, "white")
        d.ellipse((x - 26, 266, x + 26, 286), "#ff8c78")
    d.polygon(((213, 255), (267, 255), (240, 281)), INK)
    for x in (217, 263):
        d.arc((x - 24, 241, x + 24, 301), 0, 180, INK, 8)
    return im.resize((121, 99), Image.Resampling.LANCZOS)


def drum(im, x, y, active):
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x - 54, y - 4, x + 54, y + 40), 18, RED, INK, 4)
    for dx in (-41, -22, 0, 22, 41):
        d.line((x + dx, y + 18, x + dx, y + 36), INK, 4)
        circle(d, x + dx, y + 25, 3, GOLD)
    d.ellipse((x - 55, y - 23, x + 55, y + 18), GOLD if active else PAPER, INK, 4)
    d.ellipse((x - 43, y - 17, x + 43, y + 12), None, "#cc8056", 2)


def player(im, t, age, index, note):
    d = ImageDraw.Draw(im)
    lift = max(0, 1 - age / 0.13)
    blue = note and note.kind in (2, 4)
    big = note and note.kind in (3, 4)
    # Sleeves rotate about the shoulders and the sticks swing around the wrists.
    hands = []
    for sign in (-1, 1):
        stroke = lift if big or (index % 2 == 0) == (sign == 1) else 0
        x = 480 + sign * (79 - round(5 * stroke))
        y = 420 + round(15 * stroke)
        angle = 0.1 + 1.48 * stroke
        length = 32 if blue else 51
        dest = (x - sign * length * math.sin(angle), y - 51 * math.cos(angle))
        for color, w in ((INK, 31), ("#536fbc", 23)):
            d.line(
                [(480 + sign * 31, 430), (480 + sign * 62, 440), (x, y)],
                color,
                w,
                joint="curve",
            )
        hands.append((x, y, dest))
    paste(
        im,
        fox(lift > 0.5 or t % 3.2 < 0.075),
        480,
        389 + round(7 * lift + 2 * math.sin(t * 8)),
    )
    drum(im, 480, 440, lift > 0.4)
    for x, y, dest in hands:
        for color, w in ((INK, 12), ("#ffcb7e", 6)):
            d.line((x, y, *dest), color, w)
            circle(d, *dest, w / 2, color)
        circle(d, x, y, 11, PAPER, INK, 3)
    if age < 0.15:
        for j in range(5):
            r = 28 + age * 140
            theta = math.pi * (1.1 + j * 0.2)
            star(
                d,
                480 + 52 * math.cos(theta),
                438 + r * math.sin(theta),
                5 - age * 25,
                BLUE if blue else GOLD,
            )


def fireworks(d, t, side):
    for shift, color in ((0, GOLD), (0.28, MINT)):
        phase = (t + shift + side * 0.34) % 1.55
        if phase > 0.94:
            continue
        radius = 52 * (1 - math.exp(-phase * 3.4))
        for i in range(12):
            a = i * math.pi / 6
            x = 480 + side * 154 + math.cos(a) * radius
            y = 394 + math.sin(a) * radius + phase**2 * 27
            star(d, x, y, 4 * (1 - phase) + 1, color)


def banner(im, take):
    d = ImageDraw.Draw(im)
    c = take.chart
    label(d, 30, 37, c.title, 28, anchor="lm", stroke=3, width=576)
    label(
        d,
        31,
        75,
        f"{c.label}    /    AI {take.profile.level:g}    /    BPM {c.bpm:g}",
        16,
        anchor="lm",
        stroke=2,
        width=520,
    )
    label(d, 929, 27, "演 奏 得 分", 14, anchor="rm", stroke=2)
    label(d, 32, 138, "魂 量 表", 17, anchor="lm", stroke=2)
    d.rounded_rectangle((124, 126, 886, 149), 11, INK, PAPER, 2)
    label(d, 730, 111, "通关", 12, GOLD, stroke=2)
    d.line((730, 121, 730, 153), PAPER, 3)
    circle(d, 910, 137, 25, INK, GOLD, 3)
    label(d, 910, 135, "魂", 25, GOLD)
    d.rectangle((0, 164, W, 314), INK)
    d.rectangle((0, 168, W, 171), GOLD)
    d.rectangle((0, 293, W, 310), "#263251")
    d.rectangle((0, 312, W, 315), GOLD)
    d.rectangle((150, 175, W, 290), "#272a40")
    for j in range(160, 985, 45):
        d.line((j, 175, j - 48, 290), "#2c3047", 7)
    d.line((146, Y, W, Y), "#46455b", 2)
    for radius, col, thickness in (
        (36, "#f8efda", 3),
        (28, "#b0bdcc", 2),
        (6, "#dbd3bd", 2),
    ):
        circle(d, X, Y, radius, None, col, thickness)
    for x, headings in ((141, ("良", "可", "不可")), (813, ("黄条", "气球击破"))):
        d.rounded_rectangle((x - 119, 390, x + 119, 466), 20, INK, "#7686a5", 2)
        for i, name in enumerate(headings):
            cx = x + (i - (len(headings) - 1) / 2) * (222 / len(headings))
            label(
                d,
                cx,
                409,
                name,
                15,
                {"良": GOLD, "可": BLUE, "不可": "#ffa09c"}.get(name, PAPER),
            )
    d.rounded_rectangle((24, 498, 935, 506), 4, INK)
    label(
        d,
        29,
        519,
        f"黄条 {take.profile.roll:g}  /  气球 {take.profile.balloon:g} 击每秒",
        12,
        anchor="lm",
    )
    label(
        d, 929, 519, f"TAIKO   /   AI      +      {take.profile.seed}", 12, anchor="rm"
    )


def clock(sec):
    sec = max(0, int(sec))
    return f"{sec // 60}:{sec % 60:02}"


def summary(scene, take):
    im = scene.copy()
    d = ImageDraw.Draw(im)
    s = take.final
    d.rounded_rectangle((74, 45, 886, 490), 32, INK, GOLD, 4)
    d.rounded_rectangle((85, 56, 875, 479), 24, None, "#754869", 2)
    label(d, 480, 90, take.chart.title, 26, width=706)
    label(
        d,
        480,
        127,
        f"{take.chart.label}     /     AI {take.profile.level:g}     /     种子 {take.profile.seed}",
        16,
        BLUE,
    )
    d.line((130, 150, 830, 150), "#3b4562", 2)
    paste(im, fox(s.miss == 0), 202, 211)
    label(d, 356, 204, s.grade, 38, GOLD)
    label(d, 626, 202, f"{s.points:,}", 52, PAPER)
    label(d, 626, 246, "演 奏 得 分", 14, GOLD)
    for i, (name, value, color) in enumerate(
        (
            ("良", s.good, GOLD),
            ("可", s.ok, BLUE),
            ("不可", s.miss, "#ff9483"),
            ("最大连击", s.best, PAPER),
        )
    ):
        x = 213 + 178 * i
        d.rounded_rectangle((x - 78, 277, x + 78, 356), 14, "#232f52")
        label(d, x, 296, name, 16, color)
        label(d, x, 331, value, 28, PAPER)
    label(
        d,
        480,
        387,
        f"准确率 {s.accuracy:.2%}     黄条 {s.rolls} 击     气球 {s.balloon_hits} 击     击破 {s.popped}/{take.balloons}",
        19,
        MINT,
    )
    label(d, 480, 435, take.comment, 16, width=724)
    for x in (111, 849):
        for y in (90, 440):
            star(d, x, y, 10, GOLD)
    return im


def px_per_second(speed):
    return max(155, min(2600, abs(speed) * 0.5))


class Timeline:
    """Sorted indexes shared by both direct renderers."""

    def __init__(self, take: Take):
        self.take = take
        self.times = [h.time for h in take.hits]
        self.done = {
            id(h.note): h.time
            for h in take.hits
            if h.verdict not in ("不可", "连打", "气球")
        }
        self.played = [h for h in take.hits if h.verdict != "不可"]
        self.presses = [h.time for h in self.played]
        self.notes = [n.time for n in take.chart.notes]
        self.lines = [t for t, _ in take.chart.bars]
        self.long = [n for n in take.chart.notes if not n.tap]
        self.starts = [n.time for n in self.long]
        self.long_hits = [h for h in take.hits if h.count]
        self.long_times = [h.time for h in self.long_hits]
        self.end = take.chart.duration + 0.65

    def upcoming(self, t):
        c = self.take.chart
        # Keep a tail until it has passed behind either renderer's left cover,
        # including at the slowest scroll speed. Its head may be much older.
        cutoff = t - 0.95
        a = bisect_left(self.notes, cutoff)
        visible = c.notes[a : min(a + 192, bisect_right(self.notes, t + 5))]
        p = bisect_left(self.starts, cutoff)
        if p and self.long[p - 1].end >= cutoff:
            visible = [self.long[p - 1], *visible]
        return visible

    def last_long_hit(self, t):
        i = bisect_right(self.long_times, t)
        return self.long_hits[i - 1] if i else None

    def lane_notes(self, t, judge, edge, speed):
        """Visible heads, tail centres and each long note's own last strike."""
        # The inflated pouch can otherwise cover the first note after a
        # balloon that is about to time out. Paint it behind the approaching row.
        hit = self.last_long_hit(t)
        inflated = None
        if hit and hit.verdict == "气球" and t < hit.note.end:
            inflated = hit.note
            yield inflated, judge, judge, hit
        for note in reversed(self.upcoming(t)):
            if note is inflated or self.done.get(id(note), math.inf) <= t:
                continue
            v = speed(note.speed)
            x = round(judge + (note.time - t) * v)
            if x > W + 48:
                continue
            if note.tap:
                if x >= edge - 48:
                    yield note, x, x, None
                continue
            if note.balloon:
                if t < note.end:
                    x = max(judge, x)
                    yield note, x, x, None
                continue
            right = round(judge + (note.end - t) * v)
            if right < edge - 60:
                continue
            # A new roll can start while the previous cap is still on screen.
            hit = self.last_long_hit(min(t, note.end))
            yield note, x, right, hit if hit and hit.note is note else None


class Stage(Timeline):
    def __init__(self, take: Take):
        super().__init__(take)
        self.scene = landscape()
        self.result = summary(self.scene, take)
        self.play = self.scene.copy()
        banner(self.play, take)

    def frame(self, t):
        if t >= self.end:
            return self.result
        im = self.play.copy()
        d = ImageDraw.Draw(im)
        take = self.take
        c = take.chart
        i = bisect_right(self.times, t)
        s = take.states[i]
        h = take.hits[i - 1] if i else None
        age = t - h.time if h else 99
        k = bisect_right(self.presses, t)
        last = t - self.presses[k - 1] if k else 99
        label(d, 930, 63, f"{s.points:,}", 43, GOLD, "rm", 3)
        for j in range(round(50 * s.soul)):
            x = 131 + j * 15
            d.rectangle((x, 131, x + 12, 144), RED if j < 40 else GOLD)
        if s.soul >= 0.8:
            circle(d, 910, 137, 24, GOLD, INK, 2)
            label(d, 910, 135, "魂", 25, INK)
        for stamp, speed in c.bars[
            bisect_left(self.lines, t - 0.45) : bisect_right(self.lines, t + 5)
        ][:128]:
            x = X + (stamp - t) * px_per_second(speed)
            if 145 < x < W:
                d.line((x, 177, x, 289), "#828098", 2)
        active_note = self.played[k - 1].note if k else None
        if last < 0.13:
            circle(d, X, Y, 36 + last * 108, None, GOLD, 3)
            circle(
                d,
                X,
                Y,
                30,
                BLUE
                if active_note.kind in (2, 4)
                else "#ff974c"
                if last < 0.06
                else "#bb675b",
            )
        # Import after the low-level drawing helpers in this module are ready.
        from .long_notes import draw_long_note, draw_pop

        draw_pop(im, {}, X, Y, self.last_long_hit(t), t)
        for n, x, right, strike in self.lane_notes(t, X, 145, px_per_second):
            if n.tap:
                paste(im, disk(n.kind), x, Y)
                continue
            draw_long_note(im, {}, n, x, Y, right, None, strike, t)
            if n.balloon:
                remaining = n.target - (strike.count if strike else 0)
                label(d, x, 273, remaining if n.target else "∞", 14, PAPER, stroke=2)
        d.rectangle((0, 175, 144, 310), "#be3946")
        for j in range(-60, 145, 24):
            d.line(
                (
                    max(j, 0),
                    175 + max(0, -j) * 2,
                    min(144, j + 66),
                    min(307, 175 + (144 - j) * 2),
                ),
                "#da4c4d",
                6,
            )
        d.line((145, 173, 145, 311), PAPER, 3)
        circle(d, 72, 241, 61, INK, PAPER, 4)
        circle(d, 72, 241, 51, None, RED if last < 0.11 else "#553445", 4)
        label(
            d,
            72,
            229,
            s.combo,
            32 if s.combo < 1000 else 26,
            GOLD if s.combo >= 50 else PAPER,
        )
        label(d, 72, 264, "连 击", 15)
        if age < 0.38:
            color = {"可": BLUE, "不可": "#ff928e", "击破": MINT}.get(h.verdict, GOLD)
            word = h.verdict
            if h.count:
                word += f" {h.count}"
            label(d, X, 192 - min(age, 0.22) * 50, word, 24, color, stroke=3)
            if h.verdict != "不可" and age < 0.21:
                for j in range(8):
                    angle = j * math.pi / 4 + 0.25
                    r = 33 + age * 165
                    star(
                        d,
                        X + math.cos(angle) * r,
                        Y + math.sin(angle) * r,
                        6 - age * 18,
                        color,
                    )
        if h and h.note.gogo and t < c.duration:
            d.rectangle((149, 293, W, 309), "#893758")
            label(d, 222, 300, "G O   G O", 14, GOLD, stroke=1)
            for side in (-1, 1):
                fireworks(d, t, side)
        for x, value in (
            (67, s.good),
            (141, s.ok),
            (215, s.miss),
            (757, s.rolls),
            (869, f"{s.popped}/{take.balloons}"),
        ):
            label(d, x, 440, value, 23 if len(str(value)) <= 5 else 16)
        for j in range(16):
            cx = (169 * j + 20 * math.sin(t * 1.8 + j)) % W
            cy = 323 + (j * 63 + t * (15 + j % 7)) % 157
            if cy < 382 or 270 < cx < 685:
                star(d, cx, cy, 3 + j % 3, [GOLD, RED, MINT][j % 3])
        player(im, t, last, k, active_note)
        frac = max(0, min(1, t / max(c.duration, 0.1)))
        d.rounded_rectangle((24, 498, 30 + 905 * frac, 506), 4, MINT)
        circle(d, 29 + 905 * frac, 502, 5, PAPER)
        label(d, 480, 518, f"{clock(t)}   /   {clock(c.duration)}", 14)
        return im
