"""Festival illustrations and bundled OurTaikoPlay UI for the direct renderer."""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageColor, ImageDraw, ImageFilter

from .performance import ASSETS
from .stage import W, fitted, paste

INK = "#211626"
IVORY = "#fff4d9"
GOLD = "#ffd346"
RED = "#ff5034"
CYAN = "#62dbdf"
WHITE = "#ffffff"


@lru_cache(maxsize=32)
def ui_tile(name, size=None):
    """Load the fixed, build-time sprites in assets/open_ui. Callers share read-only tiles."""
    with Image.open(ASSETS / "open_ui" / f"{name}.png", formats=["PNG"]) as source:
        tile = source.convert("RGBA")
    if size and size != tile.size:
        return tile.resize(size, Image.Resampling.LANCZOS)
    return tile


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
    p.gradient(0, 140, "#ff3615", "#ff9127")
    for y in range(-20, 143, 20):
        for x in range(-26, W + 25, 24):
            p.line([(x, y), (x + 12, y + 20), (x + 24, y)], "#de4318", 0.9)
        p.line([(0, y), (W, y)], "#e44118", 0.9)
    # A repeating procession of kites over the hills.
    for x in range(-65, W + 160, 272):
        mountain(p, x, 52, 1.06, "#ff8827", "#e54915", IVORY)
        for dx, dy, r in ((-98, 51, 11), (72, 79, 12), (-46, 89, 8)):
            cloud(p, x + dx, dy, r, "#fff6db", "#ffae34")
        cx = x + 136
        p.line([(cx - 5, 49), (cx - 31, 71), (cx - 48, 65), (cx - 68, 82)], IVORY, 2)
        p.poly(
            [(cx - 15, 16), (cx + 28, 20), (cx + 20, 58), (cx - 21, 53)],
            "#fc6352",
            "#a1311e",
            2,
        )
        p.poly([(cx - 15, 16), (cx + 20, 58), (cx + 28, 20), (cx - 21, 53)], IVORY)
        flower(p, cx + 1, 36, 11, "#ffb330", "#c62212")
        for j in range(3):
            p.oval(cx + 40 + j * 6, 64 - j * 13, 2 + j, 2 + j, IVORY)
    waves(
        p,
        120,
        29,
        [("#ff9c1e", "#ffcb33"), ("#ffac13", "#fff078"), ("#fc7215", "#ffa528")],
    )
    return p.finish()


def lantern(p, x, y, r):
    p.line([(x, y - 29), (x, y)], INK, 1.5)
    tile = ui_tile("lantern", (2 * r * p.s, 3 * r * p.s))
    paste(p.image, tile, x * p.s, y * p.s)


def shop(p, cx, i):
    x = cx - 113
    shade, light, title = (
        ("#ac2740", "#f24239", "りんごあめ"),
        ("#9f122f", "#d91e29", "きんぎょ"),
        ("#ffad4e", "#ffc46a", "たこやき"),
        ("#8d1627", "#ed3d31", "かきごおり"),
        ("#b02c4c", "#f15669", "わたあめ"),
    )[i]
    p.box(x, 312, 226, 168, "#56223c", 0, "#351c35", 4)
    p.box(x + 15, 325, 195, 127, "#a64336")
    p.box(x + 24, 358, 177, 84, "#dd5231")
    for j in range(9):
        xx = x + 27 + j * 20
        p.box(xx, 353, 15, 86, "#e65724" if j % 3 else "#f58132")
        p.box(xx, 368, 15, 24, "#ffb24f")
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
    p.text(
        cx,
        338,
        title,
        26,
        "#c53616" if i == 2 else IVORY,
        1.4,
        "#fff1be" if i == 2 else "#770d24",
    )
    for j in range(6):
        xx = x + 27 + j * 31
        p.box(xx, 354, 3, 41, "#692339")
        p.box(xx - 3, 381, 9, 5, GOLD)
    p.box(x + 29, 398, 166, 11, "#a7302a", 1, INK)
    for j in range(6):
        xx = x + 37 + j * 27
        p.oval(xx, 394, 9, 5, "#8d3424" if i == 2 else "#b64230", IVORY)
        p.oval(xx + 2, 392, 3, 1, GOLD)
    for side in (-1, 1):
        flower(p, cx + 92 * side, 341, 9, GOLD, shade)
        lantern(p, cx + side * 76, 385, 12)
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
    p.gradient(270, 540, "#701438", "#eb621f")
    for i in range(5):
        shop(p, 32 + i * 224, i)
    p.box(0, 270, W, 19, "#991331")
    p.box(0, 283, W, 11, "#67172a")
    p.box(0, 288, W, 3, "#de4021")
    # Only the narrow band with lanterns needs a bloom buffer.
    light_top = 215
    lights = Art(W, 176)
    for i in range(3):
        x = i * 320

        def cable(dx):
            return 274 + 41 * math.sin(math.pi * dx / 320)

        p.line([(x + j * 8, cable(j * 8)) for j in range(41)], INK, 3)
        for j in range(9):
            dx = 14 + j * 36
            xx, y = x + dx, cable(dx) + 7
            if j in (1, 7):
                lantern(p, xx, y + 8, 14)
            else:
                tone = ("#fff745", "#ff9242", "#7ef5ff", "#ff789f", "#ccff85")[
                    (i + j) % 5
                ]
                p.oval(xx, y, 11, 13, tone, INK, 1.8)
                p.oval(xx - 1, y + 1, 7, 9, IVORY)
                p.oval(xx - 3, y - 2, 4, 5, WHITE)
                lights.oval(xx, y - light_top, 18, 22, tone)
    glow = (
        lights.image.convert("RGBa")
        .filter(ImageFilter.GaussianBlur(22))
        .convert("RGBA")
    )
    p.image.paste(
        glow, (0, light_top * p.s), glow.getchannel("A").point(lambda c: c * 0.75)
    )
    p.box(0, 488, W, 22, "#561323")
    p.line([(0, 491), (W, 491)], "#d55028", 4)
    p.box(0, 508, W, 33, "#fffced")
    for x in range(0, W, 48):
        p.box(x, 508, 24, 34, "#ef381a")
    p.box(0, 505, W, 5, "#34121f")
    return p.image.resize((W, 270), Image.Resampling.LANCZOS, box=(0, 540, 1920, 1080))


@lru_cache(maxsize=1)
def scenery():
    return header(), night_market()


def lantern_stage(room):
    """Keep the hanging lights round, then fit the wave-patterned floor below."""
    top = room.resize((W, 540), Image.Resampling.LANCZOS)
    scene = top.crop((0, 0, W, 270))
    bottom = top.crop((0, 270, W, 540))
    fade = Image.linear_gradient("L").resize((W, 270))
    scene.paste(bottom, (0, 0), fade.point(lambda v: max(0, min(255, (v - 95) * 3))))
    stage = Art(W, 44, opaque=True)
    stage.gradient(0, 25, "#f58636", "#bd2840")
    for x in range(-30, W + 30, 40):
        stage.box(x, 17, 20, 28, IVORY)
        stage.box(x + 20, 17, 20, 28, "#ef3d26")
    for y, h, color in ((0, 3, INK), (3, 3, GOLD), (12, 6, INK)):
        stage.box(0, y, W, h, color)
    scene.paste(stage.finish(), (0, 226))
    return scene


def fireworks(im, beat):
    """Launch each shell on the beat. Sparks decelerate and fall under gravity."""
    draw = ImageDraw.Draw(im)
    for i, (x, y, color) in enumerate(
        ((90, 365, GOLD), (585, 345, CYAN), (850, 360, "#ff9782"), (370, 369, IVORY))
    ):
        age = (beat - i) % 4
        if age > 1.9:
            continue
        radius = 84 * (1 - math.exp(-1.8 * age))
        for j in range(24):
            angle = j * math.pi / 12 + 0.25 * i
            length = radius * (0.74 if j % 2 else 1)
            dx, dy = math.cos(angle) * length, math.sin(angle) * length
            drop = 10 * age**2
            draw.line(
                (x + dx * 0.91, y + dy * 0.91 + drop, x + dx, y + dy + drop),
                color,
                max(1, round(3 - age * 1.3)),
            )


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
    fur = ("#fa8b32", "#f9f0d7", "#b56137", "#fff6ed", "#ccc1a8")[kind]
    for sign in (-1, 1):
        if kind in (2, 4):
            p.oval(x + sign * 35, y - 25, 17, 17, fur, INK, 3)
            p.oval(x + sign * 35, y - 25, 9, 10, "#5e3430")
        elif kind != 3:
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


def dancer(kind, step, stamp=None):
    """The paws and fans pivot with the sleeves. A stamp can supply the face."""
    p = Art(214, 202, 2)
    coat, accent, cream = (
        ("#ec4932", "#047f89", IVORY),
        ("#198888", "#fc5142", IVORY),
        ("#37549e", "#ec5038", IVORY),
        ("#83265e", "#ffa539", IVORY),
        ("#126767", "#f2aa2b", IVORY),
    )[kind]
    a = math.tau * step / 24
    sway = math.sin(a)
    x, y = 107 + round(12 * sway), 99 + round(8 * math.cos(2 * a))
    for sign in (-1, 1):
        lift = max(0, sign * sway)
        xx = 107 + sign * (16 + lift * 14)
        p.line([(x + sign * 12, y + 43), (xx, 187 - lift * 24)], INK, 16)
        p.oval(xx, 188 - lift * 24, 14, 8, IVORY, INK, 3)
        p.line([(xx - 9, 190 - lift * 24), (xx + 9, 190 - lift * 24)], accent, 2)
        px = x + sign * (58 + 8 * math.cos(a))
        py = y + sign * sway * 33
        for color, width in ((INK, 25), (coat, 19)):
            p.line(
                [(x + sign * 17, y + 18), (x + sign * 43, y + 24), (px, py)],
                color,
                width,
            )
        if kind in (1, 3) or sign == (-1 if kind == 0 else 1):
            fan(
                p, px, py, sign * 0.58 + sway * 0.45, accent if sign == 1 else "#ed3a3b"
            )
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
    if stamp is not None:
        head = stamp.rotate(10 * sway, resample=Image.Resampling.BICUBIC, expand=True)
        side = round(head.width * 0.8 * p.s)
        head = head.resize((side, side), Image.Resampling.LANCZOS)
        p.image.alpha_composite(head, (x * p.s - side // 2, (y - 28) * p.s - side // 2))
    elif kind == 3:
        for sign in [-1, 1]:
            p.oval(x + sign * 24, y - 66, 11, 23, cream, INK, 3)
            p.oval(x + sign * 24, y - 66, 5, 14, "#f69686")
    if stamp is None:
        face(p, x, y - 24, kind, step in (5, 6, 17, 18), accent, cream)
    return p.finish()


@lru_cache(maxsize=120)
def troupe(kind, step):
    side = (224, 206, 192, 171, 171)[kind]
    return dancer(kind, step).resize((side, side), Image.Resampling.LANCZOS)


def portrait(colors, step, stamp=None):
    """The drummer moves the mallets independently of the backing dancers."""
    p = Art(175, 145, 2)
    coat, accent, cream = colors
    a = step * math.tau / 8
    x = 83 + round(math.sin(a) * 5)
    y = 58 + round(4 * math.cos(a * 2))
    for side in (-1, 1):
        p.oval(x + side * 23, 128, 15, 10, cream, INK, 3)
    p.box(x - 31, y + 20, 62, 51, coat, 14, INK, 3)
    p.poly([(x - 19, y + 21), (x + 18, y + 21), (x, y + 60)], cream, INK, 2)
    if stamp is None:
        face(p, x, y, 0, step in (1, 5), accent, cream)
    else:
        side = 105 * p.s
        head = stamp.resize((side, side), Image.Resampling.LANCZOS)
        p.image.alpha_composite(head, (x * p.s - side // 2, y * p.s - side // 2))
    # Barrel, hoops and tacks.
    p.box(x - 41, 105, 82, 35, "#a83620", 14, INK, 3)
    for i in range(-3, 4):
        p.line([(x + i * 10, 110), (x + i * 10, 137)], "#ed852c", 2)
    p.oval(x, 110, 42, 14, cream, INK, 3)
    p.oval(x, 110, 36, 10, "#ffe1aa", "#bd6236")
    for side in (-1, 1):
        lift = (1 + side * math.sin(a)) / 2
        px, py = x + side * 55, 106 - lift * 28
        tx, ty = x + side * (14 + 56 * lift), 108 - 80 * lift
        arm = (x + side * 27, 102) if stamp is None else (x + side * 37, y + 28)
        p.line([arm, (px, py)], INK, 21)
        p.line([arm, (px, py)], coat, 15)
        p.line([(px, py), (tx, ty)], INK, 10)
        p.line([(px, py), (tx, ty)], "#ffd792", 5)
        p.oval(tx, ty, 5, 6, IVORY, INK, 2)
        p.oval(px, py, 10, 10, cream, INK, 2.7)
    return p.finish()
