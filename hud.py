"""Cached 1P counters and medals shared by the lane and result board."""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw

from .festival import GOLD, INK, IVORY, RED, WHITE, Art
from .stage import fitted, paste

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


def sprite(im, tile, x, y, scale=1, alpha=1, stretch=1):
    """Draw from an immutable RGBA tile. Never edit a cached source in place."""
    if alpha <= 0 or scale <= 0:
        return
    if scale != 1 or stretch != 1:
        size = (
            max(1, round(tile.width * scale)),
            max(1, round(tile.height * scale * stretch)),
        )
        tile = tile.resize(size, Image.Resampling.BILINEAR)
    if alpha >= 1:
        paste(im, tile, x, y)
    else:
        mask = tile.getchannel("A").point(lambda a: a * alpha)
        im.paste(tile, (round(x - tile.width / 2), round(y - tile.height / 2)), mask)


def digits(im, sheet, number, x, y, pitch, scale=1, lift=0, alpha=1):
    """The origin is the units digit. Paint all outlines before the score fills."""
    for offset in range(0, len(sheet), 10):
        for i, digit in enumerate(reversed(str(number))):
            tile = sheet[offset + int(digit)]
            sprite(
                im,
                tile,
                x - i * pitch,
                y - lift / 2,
                scale,
                alpha,
                1 + lift / tile.height,
            )


def rank_frame(layers, rank, age):
    """Sweep once after the badge settles, on the same clock in both views."""
    if not rank or age < 0:
        return None
    shine = layers.get(("rank_shine", rank))
    frame = math.floor(age * 20) - 7
    if shine and 0 <= frame < len(shine):
        return shine[frame]
    return layers.get(f"rank{rank}") or medal(rank)


@lru_cache(maxsize=7)
def medal(rank):
    """Hand-drawn score-rank seal, with a separate tier for the chart ceiling."""
    p = Art(104, 104, 3)
    tone = (
        WHITE,
        "#fff9dd",
        "#de9154",
        "#c3e1ef",
        "#ffce31",
        "#ff7ca1",
        "#cf84ff",
        "#ffe95a",
    )[rank]
    p.oval(48, 52, 40, 40, "#7d4750", INK, 3)
    p.oval(48, 49, 40, 40, tone, INK, 3)
    p.oval(48, 49, 33, 33, "#721f37", IVORY, 1.8)
    for i in range(12):
        a = math.tau * i / 12
        p.oval(48 + 36 * math.sin(a), 49 + 36 * math.cos(a), 1.2, 1.2, WHITE)
    p.poly([(13, 78), (6, 93), (47, 87), (90, 93), (84, 77)], tone, INK, 2.5)
    p.line([(14, 85), (47, 81), (83, 85)], IVORY, 2)
    word = "粋" if rank <= 3 else "雅" if rank <= 6 else "極"
    p.text(50, 46, word, 58, WHITE, 5, INK)
    p.text(50, 46, word, 58, tone, 2, WHITE)
    if rank == 7:
        # Interpolate a saturated vertical foil through the glyph mask.
        mask = Art(104, 104, 3)
        mask.text(50, 46, word, 58, WHITE)
        foil = Art(104, 104, 3)
        for i, col in enumerate(RAINBOW[:-1]):
            foil.gradient(22 + 8 * i, 30 + 8 * i, col, RAINBOW[i + 1])
        p.image.paste(foil.image, (0, 0), mask.image.getchannel("A"))
    for x, y, r in ((17, 38, 10), (83, 17, 13), (74, 71, 6)):
        p.poly(
            [
                (
                    x + r * math.cos(j * math.pi / 4) * (1 if j % 2 == 0 else 0.24),
                    y + r * math.sin(j * math.pi / 4) * (1 if j % 2 == 0 else 0.24),
                )
                for j in range(8)
            ],
            WHITE,
            "#ffce53",
            1,
        )
    return p.finish()


@lru_cache(maxsize=32)
def seal(clear, full, step, side):
    p = Art(side, side, 2)
    r = side / 2
    ink = INK if clear else "#3f3446"
    if full:
        for i in range(12):
            a = (i + step / 8) * math.tau / 12
            p.oval(
                r + 0.76 * r * math.sin(a),
                r + 0.76 * r * math.cos(a),
                r * 0.21,
                r * 0.21,
                RAINBOW[i % 9],
            )
    p.oval(r, r, r * 0.71, r * 0.71, WHITE, INK, 2)
    p.oval(r, r, r * 0.59, r * 0.59, RED if clear else ink)
    p.text(r, r - 1, "魂", r * 0.9, WHITE, 1.6, INK)
    return p.finish()


def meter(im, layers, x, y, width, threshold, cells, time, soul_xy, height=16):
    """The lane and score page share 50 cells with a stepped clear section."""
    d = ImageDraw.Draw(im)
    boundary = round(50 * threshold)
    clear_x = round(x + width * threshold)
    full, lit = cells >= 50, cells >= boundary
    extra = round(height * 0.98)
    cx, cy = soul_xy
    d.rounded_rectangle((x - 7, y - height - 5, cx + 20, y + 3), 6, INK)
    d.rounded_rectangle((clear_x - 7, y - height - extra - 5, cx + 20, y + 3), 10, INK)
    for j in range(50):
        x0 = round(x + j * width / 50)
        x1 = round(x + (j + 1) * width / 50) - 2
        top = y - height - (extra if j >= boundary else 0)
        color = "#590508" if j < boundary else "#5a4305"
        if j < cells:
            color = RED if j < boundary else GOLD
            if full:
                color = RAINBOW[((j + int(time / 0.075) * 3) // 3) % len(RAINBOW)]
        d.rectangle((x0, top, x1, y), color)
        if j < cells:
            d.line((x0, top, x1, top), IVORY)
    put(
        im,
        clear_x + 15,
        y - height - extra / 2,
        "クリア",
        10 if height >= 15 else 8,
        WHITE if lit else "#b6a073",
        1,
    )
    image = layers.get("soul" if lit else "soul_dark")
    if image:
        sprite(im, image, cx, cy, 1 if height >= 15 else 0.7)
    else:
        paste(
            im,
            seal(
                lit, full, int(time * 20) % 8 if full else 0, 62 if height >= 15 else 44
            ),
            cx,
            cy,
        )
