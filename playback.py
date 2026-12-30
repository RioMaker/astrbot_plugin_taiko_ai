"""A clock-driven, CPU-only OurTaikoPlay-style single-lane presentation."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from functools import cached_property, lru_cache
from io import BytesIO

from PIL import Image, ImageDraw

from .appearance import normalize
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
)
from .stage import H, Timeline, W, circle, fitted, label, paste, px_per_second, star

X, Y = 310, 192
EDGE = 247
BIG = (3, 4, 6, 9)
WORDS = {
    1: "ドン",
    2: "カッ",
    3: "ドン(大)",
    4: "カッ(大)",
    5: "连打",
    6: "连打(大)",
    7: "ふうせん",
    9: "くすだま",
}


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
    p = Art(78 if big else 50, 78 if big else 50, 3)
    r = p.size[0] / 2
    shade = (
        RED
        if kind in (1, 3)
        else CYAN
        if kind in (2, 4)
        else "#ff9c52"
        if kind in (7, 9)
        else GOLD
    )
    p.oval(r, r, r - 1, r - 1, IVORY, INK, 2.6)
    p.oval(r, r, r - 6, r - 6, shade, INK, 1)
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
            "#ffb177" if shade != CYAN else "#ecfaff",
        )
    if open_mouth or big:
        p.oval(r, r * 1.23, r * 0.19, r * 0.17, INK)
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
    p.oval(43, 40, 32, 31, "#ffebbf", "#c88650")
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
    p = Art(153, 39)
    p.poly([(1, 19), (10, 2), (151, 2), (142, 36), (10, 36)], WHITE, INK, 2)
    if look["title"]:
        p.poly([(9, 3), (149, 3), (145, 17), (10, 17)], "#ffd969")
        p.text(84, 9, look["title"], 11, INK, width=107)
    p.poly([(1, 19), (11, 2), (25, 2), (34, 19), (25, 36), (11, 36)], "#85efe3", INK, 2)
    p.text(17, 17, "AI", 14, WHITE, 1.4)
    p.text(
        87,
        25 if look["title"] else 17,
        look["name"] or f"AI {level:g}",
        14,
        INK,
        width=102,
    )
    return p.finish()


def left_panel(take, look):
    p = Art(EDGE, 130)
    p.gradient(0, 130, "#bc2229", "#ff9964")
    for y in range(12, 137, 28):
        for x in range(12, 256, 31):
            flower(p, x + 14 * (y // 28 % 2), y, 8, "#e54538", "#f78050")
    p.box(0, 0, 154, 34, "#9f1f2c", 11)
    p.box(12, 47, 130, 28, "#a52763", 14, INK, 2)
    p.text(76, 59, take.chart.label, 16, WHITE, 1.5, width=115)
    p.box(244, 0, 3, 130, INK)
    tile = p.finish()
    nameplate = plate(look, take.profile.level)
    tile.paste(nameplate, (3, 84), nameplate)
    return tile.convert("RGB")


def gauge(im, threshold):
    clear_x = round(369 + 530 * threshold)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((362, 116, 917, 149), 7, INK)
    d.rounded_rectangle((clear_x - 2, 102, 925, 149), 9, INK)
    for j in range(50):
        x = 369 + j * 10.6
        d.rectangle(
            (x, 108 if j >= threshold * 50 else 122, x + 9, 141),
            "#745024" if j >= threshold * 50 else "#5d2023",
        )
    put(im, clear_x + 26, 112, "通关", 11, WHITE, 1)
    circle(d, 919, 121, 23, IVORY, INK, 3)
    put(im, 919, 120, "魂", 22, INK, 0)


def fill_gauge(im, soul, beat, threshold):
    clear_x = round(369 + 530 * threshold)
    d = ImageDraw.Draw(im)
    for j in range(int(50 * soul)):
        x = 369 + j * 10.6
        y = 108 if j >= threshold * 50 else 122
        color = RED if j < threshold * 50 else GOLD
        if soul >= 1:
            rainbow = (
                "#ff5677",
                "#ff9232",
                "#faed5d",
                "#93f177",
                "#54e4f0",
                "#9e98ff",
                "#f183e8",
            )
            color = rainbow[((j + int(beat * 12)) // 4) % len(rainbow)]
        d.rectangle((x, y, x + 9, 141), color)
        d.line((x, y + 1, x + 9, y + 1), IVORY)
    if soul >= threshold:
        circle(d, 919, 121, 21, GOLD, INK, 2)
        put(im, 919, 120, "魂", 23, WHITE)
        put(im, clear_x + 26, 112, "通关", 11, WHITE, 1)


def base_frame(take, layers):
    im = Image.new("RGB", (W, H), INK)
    top, bottom = scenery()
    im.paste(top)
    im.paste(bottom, (0, 270))
    for key, y in (("header", 0), ("scene", 270), ("footer", 270)):
        if key in layers:
            im.paste(layers[key], (0, y), layers[key])
    d = ImageDraw.Draw(im)
    label(d, 934, 30, take.chart.title, 30, WHITE, "rm", 4, width=376)
    label(
        d,
        934,
        68,
        f"{take.chart.course}   ★ {take.chart.stars:g}    /    AI {take.profile.level:g}",
        16,
        IVORY,
        "rm",
        2,
    )
    d.rounded_rectangle((151, 7, 265, 105), 10, "#b13e34", GOLD, 2)
    for j, word in enumerate(("准确率", "良", "可", "不可", "连打")):
        y = 18 + j * 19
        d.rounded_rectangle(
            (155, y - 8, 260, y + 8), 7, "#f78d62" if j % 2 == 0 else "#e5654b"
        )
        put(im, 179, y, word, 13, (GOLD, GOLD, WHITE, CYAN, IVORY)[j], 1)
    gauge(im, take.clear_at)
    d.rectangle((0, 141, W, 269), INK)
    d.rectangle((EDGE, 144, W, 240), "#29272e")
    d.rectangle((EDGE, 244, W, 264), "#858083")
    d.line((EDGE, 244, W, 244), "#bdb6ac")
    if "target" in layers:
        paste(im, layers["target"], X, Y)
    else:
        for radius in (24, 31):
            circle(d, X, Y, radius, None, "#bab4a9", 2)
    return im


def result_frame(take, look, layers):
    p = Art(W, H, opaque=True)
    result_sky(p, layers.get("fuji"))
    s = take.final
    p.box(-8, -6, W + 16, 79, "#fffdf2", 0, "#d88721", 3)
    for side in (76, 884):
        flower(p, side, 35, 20, "#ff8951", GOLD)
        flower(p, side + 33, 47, 9, "#ffd255", RED)
    p.text(480, 33, take.chart.title, 30, WHITE, 3, width=670)
    p.box(26, 100, 512, 374, "#a45936", 24)
    p.box(19, 93, 512, 374, IVORY, 24, INK, 5)
    p.box(32, 289, 486, 166, "#f14c31", 14)
    p.box(36, 107, 234, 89, RED, 14)
    p.box(36, 107, 234, 26, "#c12c22", 10)
    p.text(152, 118, "演 奏 得 分", 15, WHITE)
    p.text(152, 162, f"{s.points:,}", 39, WHITE, 3, width=220)
    p.text(152, 235, s.grade, 43, GOLD, 3, width=210)
    p.text(152, 271, f"准确率   {s.accuracy:.2%}", 15, INK)
    for j, (key, value, color) in enumerate(
        (
            ("良", s.good, GOLD),
            ("可", s.ok, WHITE),
            ("不可", s.miss, CYAN),
            ("连打", s.rolls + s.balloon_hits, IVORY),
            ("最大连击", s.best, IVORY),
        )
    ):
        y = 122 + j * 35
        p.box(281, y - 14, 233, 33, "#f0ded5" if not j % 2 else "#fffaf1", 6)
        p.text(338, y, key, 18, color, 1.7)
        p.text(460, y, value, 22, WHITE, 2)
    p.box(208, 308, 294, 127, "#ffedd5", 19, INK, 3)
    p.text(
        355,
        331,
        f"{take.chart.label}   /   AI {take.profile.level:g}",
        17,
        INK,
        width=268,
    )
    p.line([(223, 349), (484, 349)], "#e39976", 2)
    p.text(
        355, 369, f"黄条 {s.rolls} 击   气球 {s.balloon_hits} 击", 16, INK, width=259
    )
    p.text(355, 404, f"气球击破   {s.popped} / {take.balloons}", 19, WHITE, 2)
    p.box(23, 482, 509, 36, "#301e39", 12)
    p.text(277, 498, take.comment, 14, IVORY, width=485)
    image = p.finish()
    paste(image, plate(look, take.profile.level), 117, 431)
    return image


class Playback(Timeline):
    def __init__(self, take, theme, look=None):
        super().__init__(take)
        look = normalize(look or {})
        chart = take.chart
        self.layers = theme.load(take.final.soul >= take.clear_at)
        self.base = base_frame(take, self.layers)
        self.panel = left_panel(take, look)
        self.look = look
        self.hero = [portrait(look["colors"], i) for i in range(8)]
        self.fever = [t for t, _ in chart.fever]
        self.tempo = [t for t, _ in chart.tempo]
        self.beats = []
        bpm = chart.bpm
        beat = last = 0
        for t, new_bpm in chart.tempo:
            beat += (t - last) * bpm / 60
            self.beats.append(beat)
            bpm, last = new_bpm, t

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
        paste(im, self.hero[int(t * 8) % 8], 116, 350)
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

    def lane(self, im, t, beat, fever, hit, age):
        d = ImageDraw.Draw(im)
        if fever:
            d.rectangle((EDGE, 144, W, 240), "#994121")
            for y in (143, 240):
                d.line((EDGE, y, W, y), GOLD, 3)
            put(im, 408, 94, "GO-GO!", 18, GOLD)
            for r in (31, 24):
                circle(d, X, Y, r, None, "#ffc772", 2)
        start = bisect_left(self.lines, t - 0.45)
        for stamp, speed in self.take.chart.bars[
            start : min(start + 128, bisect_right(self.lines, t + 5))
        ]:
            x = X + (stamp - t) * px_per_second(speed)
            if EDGE < x < W:
                d.line((x, 145, x, 239), "#a89892", 2)
        if hit and age < 0.12 and hit.verdict != "不可":
            circle(
                d, X, Y, 29, CYAN if hit.note.kind in (2, 4) else "#ff7845", IVORY, 2
            )
        prev_x = math.inf
        for note in reversed(self.upcoming(t)):
            if self.done.get(id(note), math.inf) <= t or not note.tap and note.end < t:
                continue
            v = px_per_second(note.speed)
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
            icon = self.layers.get(kind) or token(kind, beat % 1 < 0.28)
            paste(im, icon, x, Y)
            if x + 20 <= prev_x:
                word = WORDS[kind]
                if x + 44 > prev_x:
                    word = word[0]
                put(im, x, 254, word, 14, WHITE, 1)
            prev_x = x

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
        self.lane(im, t, beat, fever, hit, age)
        im.paste(self.panel, (0, 138))
        paste(im, self.hero[step], 76, 73)
        put(im, 78, 154, stats.points, 26, GOLD if fever else WHITE)
        for j, value in enumerate(
            (
                f"{stats.accuracy:.1%}",
                stats.good,
                stats.ok,
                stats.miss,
                stats.rolls + stats.balloon_hits,
            )
        ):
            text = lettering(value, 13, WHITE, 1)
            im.paste(text, (257 - text.width, 18 + 19 * j - text.height // 2), text)
        fill_gauge(im, stats.soul, beat, self.take.clear_at)
        k = bisect_right(self.presses, t)
        press = 0
        if k and t - self.presses[k - 1] < 0.09:
            press = 1 + (k % 2) + 2 * (self.played[k - 1].note.kind in (2, 4))
        if "drum" in self.layers:
            paste(im, self.layers["drum"], 200, 204)
            if press:
                flash_drum(im, 200, 195, press)
        else:
            paste(im, drum(press), 200, 203)
        if stats.combo >= 2:
            put(
                im,
                200,
                188,
                stats.combo,
                24 if stats.combo < 1000 else 17,
                GOLD if stats.combo >= 50 else WHITE,
            )
            put(im, 200, 211, "连击", 12, WHITE, 1)
        if hit and age < 0.33:
            self.feedback(im, hit, age)
        # Each performer has its own phase. A hit's arc ends at the soul seal.
        for kind, cx, offset in ((1, 246, 3), (2, 714, 5), (0, 480, 0)):
            d.ellipse((cx - 56, 490, cx + 56, 499), "#471931")
            paste(im, troupe(kind, (step + offset) % 8), cx, 398)
        if fever or stats.soul >= self.take.clear_at:
            for j in range(18):
                x = 25 + int((j * 217 + t * 20) % 900)
                y = 290 + int((j * 31 + beat * 32) % 194)
                star(d, x, y, 3 + 2 * math.sin(6 * t + j), IVORY if j % 2 else GOLD)
        for last in self.played[max(k - 8, bisect_left(self.presses, t - 0.41)) : k]:
            if not last.note.tap:
                continue
            f = (t - last.time) / 0.41
            if 0.055 < f < 1:
                x = X + (919 - X) * f
                y = Y - 71 * f - 107 * math.sin(f * math.pi)
                circle(d, x, y, 7, RED if last.note.kind in (1, 3) else CYAN, IVORY, 2)
        return im

    def feedback(self, im, hit, age):
        d = ImageDraw.Draw(im)
        color = {"可": WHITE, "不可": "#98cfff", "击破": CYAN}.get(hit.verdict, GOLD)
        if hit.verdict != "不可" and age < 0.18:
            for j in range(22):
                a = math.tau * j / 22 + age
                cs, sn = math.cos(a), math.sin(a)
                r = 27 + age * 112
                end = r + 14 * (1 - age / 0.18)
                d.line((X + r * cs, Y + r * sn, X + end * cs, Y + end * sn), color, 3)
                circle(
                    d, X + (end + 4) * cs, Y + (end + 4) * sn, 2, RED if j % 2 else GOLD
                )
        word = hit.verdict
        if hit.count and word != "击破":
            number = hit.count
            if hit.note.balloon and hit.note.target:
                number = hit.note.target - number
            put(im, X, 102, word, 15, WHITE)
            word = number
        put(
            im,
            X,
            131 - min(0.15, age) * 40,
            word,
            26 if len(str(word)) < 4 else 18,
            color,
            3,
        )


def preview(look, theme, level=8):
    """Render a demo instant, even on hosts with no encoder or display."""
    from .chart import parse
    from .performance import ASSETS, Profile, perform

    demo = perform(
        parse((ASSETS / "demo.tja").read_bytes()), Profile(level), arcade=True
    )
    image = Playback(demo, theme, look).frame(2.07)
    buf = BytesIO()
    image.save(buf, "PNG", compress_level=2)
    return buf.getvalue()
