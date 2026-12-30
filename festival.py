"""Original festival illustrations for the direct renderer. No game files required."""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageColor, ImageDraw

from .stage import W, fitted

INK = "#211626"
IVORY = "#fff4d9"
GOLD = "#ffd346"
RED = "#ff5034"
CYAN = "#62dbdf"
WHITE = "#ffffff"


class Art:
    """Draw antialiased small sprites once, in logical screen coordinates."""

    def __init__(self, w, h, scale=2, *, opaque=False):
        self.size = w, h
        self.s = scale
        self.image = Image.new("RGB" if opaque else "RGBA", (w * scale, h * scale))
        self.d = ImageDraw.Draw(self.image)

    def box(self, x, y, w, h, fill, r=0, edge=None, line=1):
        s = self.s
        self.d.rounded_rectangle(
            (x * s, y * s, (x + w) * s, (y + h) * s), r * s, fill, edge, round(line * s)
        )

    def oval(self, x, y, rx, ry, fill, edge=None, line=1):
        s = self.s
        self.d.ellipse(
            ((x - rx) * s, (y - ry) * s, (x + rx) * s, (y + ry) * s),
            fill,
            edge,
            round(line * s),
        )

    def poly(self, coords, fill, edge=None, line=1):
        pts = [(x * self.s, y * self.s) for x, y in coords]
        self.d.polygon(pts, fill)
        if edge:
            self.d.line(pts + pts[:1], edge, round(self.s * line), joint="curve")

    def line(self, coords, fill, line=1):
        self.d.line(
            [(x * self.s, y * self.s) for x, y in coords],
            fill,
            round(self.s * line),
            joint="curve",
        )

    def text(self, x, y, word, size, fill=IVORY, stroke=0, edge=INK, width=None):
        s = self.s
        word, face = fitted(str(word), round(size * s), width * s if width else None)
        self.d.text(
            (x * s, y * s),
            word,
            font=face,
            anchor="mm",
            fill=fill,
            stroke_width=round(s * stroke),
            stroke_fill=edge,
        )

    def gradient(self, y, end, a, b):
        a, b = ImageColor.getrgb(a), ImageColor.getrgb(b)
        for i in range(y * self.s, end * self.s):
            k = (i / self.s - y) / (end - y)
            self.d.line(
                (0, i, self.image.width, i),
                tuple(round(v + (w - v) * k) for v, w in zip(a, b)),
            )

    def finish(self):
        return self.image.resize(self.size, Image.Resampling.LANCZOS)


def flower(p, x, y, r, color, middle):
    for n in range(5):
        a = math.tau * n / 5
        p.oval(
            x + 0.62 * r * math.sin(a),
            y - 0.62 * r * math.cos(a),
            r * 0.44,
            r * 0.44,
            color,
        )
    p.oval(x, y, r * 0.26, r * 0.26, middle)


def cloud(p, x, y, r, fill, line):
    for dx, dy, length in ((0, 0, 6), (-1, 1, 4), (2, 2, 5)):
        p.box(x + dx * r, y + dy * r, length * r, r, fill, r / 2, line)


def mountain(p, x, y, unit, base, shade, snow):
    def shape(points, color):
        p.poly([(x + u * unit, y + v * unit) for u, v in points], color)

    shape([(-110, 68), (-52, 35), (-18, 0), (16, 0), (53, 36), (112, 68)], base)
    shape([(0, 0), (-31, 68), (89, 68), (45, 31), (15, 0)], shade)
    shape([(11, 8), (37, 62), (49, 68), (34, 36)], base)
    shape(
        [
            (-18, 0),
            (16, 0),
            (39, 23),
            (22, 17),
            (23, 25),
            (11, 15),
            (6, 35),
            (0, 17),
            (-13, 26),
            (-11, 15),
            (-31, 28),
            (-25, 15),
            (-42, 25),
        ],
        snow,
    )


def waves(p, y, r, colors):
    for row, (fill, edge) in enumerate(colors):
        for x in range(-r * (row % 2), W + r * 2, r * 2):
            cy = y + row * r * 0.56
            p.oval(x, cy, r, r, fill, edge, 1.6)
            for i in (0.25, 0.5, 0.75):
                p.oval(x, cy, r * i, r * i, None, edge, 1.3)
        p.box(0, cy, W, 18, fill)


def header():
    p = Art(W, 140, opaque=True)
    p.gradient(0, 140, "#f13720", "#ff9426")
    for y in range(-26, 143, 23):
        for x in range(-28, W + 28, 52):
            p.line([(x, y), (x + 26, y + 23), (x + 52, y)], "#ed5225")
            p.line([(x, y + 23), (x + 26, y), (x + 52, y + 23)], "#ed5225")
    p.oval(462, 83, 72, 72, "#ffce42", "#ffe7a4", 3)
    for y in (39, 51, 68, 91):
        p.box(389, y, 145, 3, "#ff932b", 1)
    mountain(p, 460, 39, 1.27, "#c34846", "#ad3350", WHITE)
    for x, y, r in (
        (-26, 30, 17),
        (238, 57, 18),
        (501, 29, 13),
        (798, 75, 17),
        (630, 66, 9),
    ):
        cloud(p, x, y, r, "#fff6cb", "#ffab35")
    for x, y, r in (
        (31, 103, 12),
        (180, 17, 8),
        (339, 22, 14),
        (575, 75, 16),
        (749, 31, 10),
        (911, 27, 15),
    ):
        flower(p, x, y, r, "#ffe285", "#ff702c")
    waves(
        p,
        122,
        31,
        [("#ff9d21", "#ffdb63"), ("#ffaf1b", "#ffe45c"), ("#ff8424", "#ffc150")],
    )
    return p.finish()


def lantern(p, x, y, r, fill):
    p.line([(x, y - 29), (x, y)], INK, 1.5)
    p.oval(x, y, r, r * 1.2, fill, "#6d2438", 1.5)
    for j in range(-2, 3):
        w = r * (0.92 - 0.04 * j * j)
        p.line([(x - w, y + r * j * 0.36), (x + w, y + r * j * 0.36)], "#ea6938")
    p.oval(x - r * 0.45, y - r * 0.28, r * 0.17, r * 0.54, "#fff0a7")
    for side in (-1, 1):
        p.box(x - r * 0.56, y + side * r * 1.12 - 2, r * 1.12, 4, INK, 1)


def shop(p, cx, i):
    x = cx - 113
    shade, light, title = (
        ("#ac2740", "#f24239", "りんごあめ"),
        ("#273e79", "#4264b4", "きんぎょ"),
        ("#c63731", "#fd6c31", "たこやき"),
        ("#0a6b82", "#1ca49c", "かきごおり"),
        ("#b02c4c", "#f15669", "わたあめ"),
    )[i]
    p.box(x, 312, 226, 168, "#56223c", 0, "#351c35", 4)
    p.box(x + 15, 325, 195, 127, "#a64336")
    p.box(x + 24, 358, 177, 84, "#ff9850")
    for j in range(9):
        xx = x + 27 + j * 20
        p.box(xx, 353, 15, 86, "#ffcd73" if j % 3 else "#ffb25a")
        p.box(xx, 368, 15, 24, "#fff4b1")
    p.box(x + 21, 396, 179, 4, "#d26338")
    for side in (x + 5, x + 199):
        p.box(side, 347, 21, 120, "#812033", 0, "#4e172c", 2)
        p.box(side + 3, 353, 4, 97, "#cc5136")
    for j in range(5):
        p.box(
            x + j * 45,
            310,
            45,
            54 + (j % 2) * 3,
            shade if j % 2 else light,
            4,
            INK,
            1.5,
        )
    p.box(x + 3, 316, 217, 3, GOLD)
    p.text(cx, 338, title, 24, IVORY, 2, "#651d32" if i % 2 == 0 else "#1b2855")
    for side in (-1, 1):
        flower(p, cx + 92 * side, 341, 9, GOLD, shade)
        lantern(p, cx + side * 76, 385, 12, "#ff5535")
    for j in range(11):
        xx = x + 32 + 16 * j
        if i == 0:
            p.line([(xx, 423), (xx, 443)], "#f8e5b0", 2)
            p.oval(xx, 418 + (j % 3) * 4, 8, 10, "#f2363a", "#892237", 1.3)
            p.oval(xx - 3, 415 + (j % 3) * 4, 2, 3, "#ffdbaf")
        elif i == 3:
            p.oval(xx, 428, 8, 10, "#c6faf1" if j % 2 else "#ffacb7", IVORY, 2)
            p.box(xx - 7, 431, 14, 10, CYAN, 1, "#3c3960")
        else:
            for yy in range(3):
                p.oval(
                    xx + (yy % 2) * 6,
                    437 - yy * 9,
                    8,
                    7,
                    ("#ff7255", "#ffcf4c", "#5dcdb4", "#ffe0c1")[(i + yy + j) % 4],
                    "#992c2e",
                )
    p.box(x, 442, 224, 46, "#f34b2c", 0, INK, 2)
    for j in range(7):
        p.box(x + j * 31 + 10, 450, 15, 35, "#fff0c8")
    p.box(x - 1, 440, 226, 10, "#b52d34", 2, INK, 2)
    p.box(x + 2, 442, 222, 2, "#ffce72")


def night_market():
    p = Art(W, 540, opaque=True)
    p.gradient(270, 540, "#271f55", "#fb6145")
    for i in range(5):
        shop(p, 32 + i * 224, i)
    p.box(0, 270, 960, 13, "#3e1733")
    p.box(0, 274, W, 4, "#ff9f45")
    for i in range(3):
        x = i * 320
        p.line(
            [(x + j * 8, 274 + 22 * math.sin(math.pi * j / 40)) for j in range(41)],
            INK,
            3,
        )
        for j in range(8):
            xx = x + 20 + j * 40
            y = 277 + 22 * math.sin(math.pi * (j + 0.5) / 8)
            if j in (1, 6):
                lantern(p, xx, y + 8, 14, "#ff4532")
            else:
                p.oval(
                    xx, y, 10, 10, ("#ff9551", "#ffb74b", "#ff8352", "#ac94e8")[j % 4]
                )
                p.oval(xx, y, 7, 7, "#fff9b5")
                p.oval(xx - 2, y - 1, 4, 4, WHITE)
    p.box(0, 488, W, 22, "#672039")
    p.line([(0, 490), (960, 490)], "#ffa166", 3)
    p.box(0, 507, W, 33, IVORY)
    for x in range(0, W, 48):
        p.box(x, 507, 24, 34, "#ff482a")
    p.box(0, 505, W, 5, "#42172e")
    return p.image.resize((W, 270), Image.Resampling.LANCZOS, box=(0, 540, 1920, 1080))


@lru_cache(maxsize=1)
def scenery():
    return header(), night_market()


def fan(p, x, y, k, fill):
    edge = []
    for j in range(9):
        a = -math.pi / 2 + k + (j - 4) * 0.27
        edge.append((x + 35 * math.cos(a), y + 35 * math.sin(a)))
    p.poly([(x, y)] + edge, fill, INK, 2)
    for dx, dy in edge[::2]:
        p.line([(x, y), (dx, dy)], "#ffbb62", 1)
    p.line(edge, IVORY, 2)
    flower(p, x + 21 * math.sin(k), y - 21 * math.cos(k), 8, "#ffe9bd", fill)


def face(p, x, y, kind, blink, accent, cream):
    fur = ("#fa8b32", "#f9f0d7", "#b56137")[kind]
    for sign in (-1, 1):
        if kind == 2:
            p.oval(x + sign * 35, y - 25, 17, 17, fur, INK, 3)
            p.oval(x + sign * 35, y - 25, 9, 10, "#5e3430")
        else:
            p.poly(
                [
                    (x + sign * u, y + v)
                    for u, v in [(11, -26), (40, -49), (44, -45), (46, -7)]
                ],
                INK if kind == 1 and sign < 0 else fur,
                INK,
                3,
            )
            p.poly(
                [(x + sign * u, y + v) for u, v in [(22, -25), (37, -40), (39, -16)]],
                "#e65b50",
            )
    p.oval(x, y, 50, 39, fur, INK, 3)
    p.oval(x, y + 17, 33, 19, cream)
    for sign in (-1, 1):
        if kind == 0:
            p.poly(
                [
                    (x + sign * u, y + v)
                    for u, v in [(0, 16), (47, 1), (42, 16), (28, 28), (6, 30)]
                ],
                cream,
            )
        if kind == 1 and sign > 0:
            p.oval(x + 24, y - 7, 17, 22, "#ff963f")
        if kind == 2:
            p.oval(x + sign * 23, y + 1, 17, 15, "#522432")
        ex = x + sign * 20
        color = WHITE if kind == 2 else INK
        if blink:
            p.line([(ex - 6, y + 4), (ex, y - 2), (ex + 6, y + 4)], color, 3)
        else:
            p.oval(ex, y + 1, 4.5, 6.5, color)
            p.oval(ex - 1, y - 2, 1.5, 1.5, WHITE if kind != 2 else INK)
        p.oval(x + sign * 32, y + 12, 7, 4, "#ff7965")
        if kind == 1:
            for j in (-1, 1):
                p.line(
                    [(x + sign * 38, y + 9 + j * 3), (x + sign * 52, y + 10 + j * 6)],
                    INK,
                    1.6,
                )
    p.poly([(x - 5, y + 6), (x + 5, y + 6), (x, y + 11)], INK, INK, 1.4)
    p.oval(x, y + 18, 8, 9, INK)
    p.oval(x, y + 21, 5, 4, "#ff6956")
    p.box(x - 44, y - 29, 88, 11, cream, 5, INK, 2)
    p.box(x - 42, y - 25, 84, 3, accent, 1)
    p.oval(x, y - 24, 11, 11, accent, INK, 2)
    flower(p, x, y - 24, 6, cream, accent)


def dancer(kind, step, colors=None, small=False):
    """Eight poses per two beats. The paws and fans pivot with the sleeves."""
    p = Art(214, 202, 2)
    coat, accent, cream = (
        colors
        or (
            ("#ec4932", "#047f89", IVORY),
            ("#198888", "#fc5142", IVORY),
            ("#37549e", "#ec5038", IVORY),
        )[kind]
    )
    a = math.tau * step / 8
    sway = math.sin(a)
    x, y = 107 + round(8 * sway), 112 + round(6 * math.cos(2 * a))
    for sign in (-1, 1):
        lift = max(0, sign * sway)
        xx = 107 + sign * (16 + lift * 14)
        p.line([(x + sign * 12, y + 43), (xx, 187 - lift * 12)], INK, 16)
        p.oval(xx, 188 - lift * 12, 14, 8, IVORY, INK, 3)
        p.line([(xx - 9, 190 - lift * 12), (xx + 9, 190 - lift * 12)], accent, 2)
        px = x + sign * (58 + 8 * math.cos(a))
        py = y + sign * sway * 33
        for color, width in ((INK, 25), (coat, 19)):
            p.line(
                [(x + sign * 17, y + 18), (x + sign * 43, y + 24), (px, py)],
                color,
                width,
            )
        if not small:
            fan(p, px, py, sign * 0.54, accent if sign == 1 else "#ed3a3b")
        p.oval(px, py, 11, 10, cream, INK, 2.5)
    p.poly(
        [
            (x - 22, y + 4),
            (x + 22, y + 4),
            (x + 36, y + 57),
            (x + 5, y + 62),
            (x, y + 56),
            (x - 5, y + 62),
            (x - 36, y + 57),
        ],
        coat,
        INK,
        3,
    )
    p.poly([(x - 17, y + 12), (x + 17, y + 12), (x, y + 51)], IVORY, INK, 2)
    p.box(x - 27, y + 39, 54, 12, INK, 3)
    p.box(x - 25, y + 43, 50, 4, GOLD, 1)
    face(p, x, y - 21, kind, step in (2, 6), accent, cream)
    return p.finish()


@lru_cache(maxsize=24)
def troupe(kind, step):
    return dancer(kind, step)


def portrait(colors, step):
    sprite = dancer(0, step, colors, True).crop((18, 32, 196, 200))
    return sprite.resize((132, 124), Image.Resampling.LANCZOS)


def result_sky(p, fuji):
    p.gradient(0, 540, "#ffdf58", "#fff4bc")
    for y in range(0, 550, 48):
        for x in range(0, 1000, 48):
            p.poly(
                [(x, y - 24), (x + 24, y), (x, y + 24), (x - 24, y)], None, "#ffed9d", 3
            )
            flower(p, x, y, 10, "#ffed9d", "#ffdc67")
    p.oval(766, 246, 118, 118, "#ff8052", IVORY, 6)
    for x, y, r in ((542, 162, 16), (825, 121, 21), (864, 279, 13)):
        cloud(p, x, y, r, IVORY, "#ffbb51")
    if fuji is None:
        mountain(p, 771, 213, 4.2, "#39c4c4", "#1982b5", WHITE)
    waves(
        p,
        476,
        49,
        [
            ("#32bece", "#81ece4"),
            ("#2776ba", "#77dcef"),
            ("#274795", "#548cd2"),
            ("#193867", "#3671be"),
        ],
    )
    if fuji is not None:
        scaled = fuji.resize(
            (fuji.width * p.s, fuji.height * p.s), Image.Resampling.BILINEAR
        )
        p.image.paste(
            scaled,
            (760 * p.s - scaled.width // 2, 326 * p.s - scaled.height // 2),
            scaled,
        )
