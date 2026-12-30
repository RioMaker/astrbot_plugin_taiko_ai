"""Balloon and party popper sprites for the lightweight lane."""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageChops

from .festival import GOLD, INK, IVORY, WHITE, Art
from .hud import sprite
from .single import curve
from .stage import paste

POP_SECONDS = 0.4
_INFLATION = (0, 2, 3, 4, 5, 6)


@lru_cache(maxsize=4)
def _face(tja, blowing):
    p = Art(44, 44, 4)
    p.oval(22, 22, 21, 21, WHITE if tja else IVORY, INK, 2)
    p.oval(22, 22, 16, 16, "#ff913b")
    for eye in (15, 29):
        if blowing:
            p.line([(eye - 3, 19), (eye + 3, 19)], INK, 2)
            p.oval(eye, 20, 2.4, 1.8, INK)
        else:
            p.oval(eye, 19, 2.5, 2.9, INK)
    p.line([(24, 23), (20, 24), (23, 26), (20, 28), (24, 29)], INK, 1.7)
    return p.finish()


def _orange_face(icon):
    # The local 011/012 icons use a lime drumhead. Shift only that ink to
    # orange, keeping the supplied expressions, rim and edge coverage.
    r, g, b, a = icon.split()
    lime = ImageChops.subtract(g, ImageChops.lighter(r, b))
    if not lime.getbbox():
        return icon
    return Image.merge(
        "RGBA",
        (
            ImageChops.add(r, ImageChops.add(lime, lime)),
            ImageChops.subtract(g, lime),
            b,
            a,
        ),
    )


@lru_cache(maxsize=7)
def _pouch(step):
    """The nozzle stays put while the far end rounds out with each stage."""
    p = Art(160, 136, 3)
    r = (15, 20, 30, 38, 46, 54, 62)[step]
    cx, cy = 55 if not step else 28 + r, 68
    rim, fill = (
        ("#e63824", "#ff6030"),
        ("#ed4115", "#ff7126"),
        ("#f07512", "#ffab1b"),
        ("#ff9915", "#ffcf23"),
        ("#ffbc19", "#ffe835"),
        ("#ffdc24", "#fff480"),
        ("#ffeb5c", "#fffbd4"),
    )[step]
    # Ease the tapered inlet into a rounder profile as it fills.
    u = min(1, step / 4)
    edge = []
    for i in range(17):
        t = i / 16
        a = math.pi * t / 2
        x = 9 + (cx - 9) * ((1 - u) * t + u * (1 - math.cos(a)))
        h = 5 + (r - 5) * ((1 - u) * t**2 * (3 - 2 * t) + u * math.sin(a))
        edge.append((x, -h))
    edge.extend(
        (cx + r * math.cos(i * math.pi / 32), r * math.sin(i * math.pi / 32))
        for i in range(-15, 16)
    )
    edge.extend((x, -h) for x, h in reversed(edge[:17]))
    p.poly([(x, cy + h) for x, h in edge], rim, INK, 2.4)
    p.poly([(cx + (x - cx) * 0.91, cy + h * 0.82 - 0.08 * r) for x, h in edge], fill)
    p.oval(cx + r * 0.34, cy - r * 0.55, r * 0.21, r * 0.16, WHITE)
    p.oval(cx + r * 0.65, cy - r * 0.33, r * 0.065, r * 0.065, IVORY)
    p.box(0, cy - 9, 13, 18, "#ff8c31", 3, INK, 2)
    p.box(3, cy - 6, 7, 2, "#ffd275", 1)
    return p.finish()


@lru_cache(maxsize=2)
def _kusudama(hit):
    p = Art(68, 68, 3)
    p.oval(34, 34, 33, 33, "#ed9225", INK, 2.6)
    p.oval(34, 31, 29, 27, "#ffca23")
    p.oval(34, 27, 25, 21, "#ffe955")
    p.oval(22, 16, 5.5, 3.5, IVORY)
    p.oval(14, 23, 2.6, 2.6, IVORY)
    for top, bottom in ((4, 36), (53 if hit else 47, 64)):
        p.line([(36, top), (36, bottom)], "#fff8af", 2)
        p.line([(34, top), (34, bottom)], INK, 2)
    for side in (-1, 1):
        x = 34 + side * 13
        p.oval(x + side * 4, 38, 4, 2, "#ff9741")
        if hit:
            p.line([(x - 5, 33), (x, 28), (x + 5, 33)], INK, 3)
        else:
            p.oval(x, 30, 4.2, 4.6, INK)
            p.line([(x - side * 3, 29), (x + side * 6, 24)], INK, 2.5)
    if hit:
        p.poly(
            [(23, 39), (34, 41), (45, 39), (42, 48), (38, 52), (30, 52), (26, 48)],
            "#bb3624",
            INK,
            2,
        )
        p.oval(34, 48, 5.5, 2.5, "#ff805a")
    else:
        p.line(
            [(24, 40), (28, 44), (31, 44), (34, 41), (37, 44), (40, 44), (44, 40)],
            INK,
            2.5,
        )
    return p.finish()


@lru_cache(maxsize=1)
def _glint():
    p = Art(20, 24)
    p.poly(
        [(10, 1), (12, 9), (19, 12), (12, 15), (10, 23), (8, 15), (1, 12), (8, 9)],
        WHITE,
        GOLD,
        1.4,
    )
    return p.finish()


@lru_cache(maxsize=48)
def _pop(frame, native_flash):
    """A short flash followed by a shower of paper strips on the song clock."""
    p = Art(180, 108)
    u = frame / 24
    if frame < 10 and not native_flash:
        for scale, fill in ((1, "#fd5624"), (0.87, GOLD), (0.65, "#fffbdc")):
            rays = []
            for i in range(24):
                a = i * math.pi / 12 + 0.1
                radius = (45 if i % 2 else 26) * scale * (1 + u * 0.5)
                rays.append(
                    (90 + 1.32 * radius * math.cos(a), 54 + radius * math.sin(a))
                )
            p.poly(rays, fill)
        p.image.putalpha(
            p.image.getchannel("A").point(lambda a: a * min(1, (10 - frame) / 6))
        )
    for i in range(24):
        angle = math.tau * (i + 0.4) / 24
        distance = 0.25 + (1 - (1 - u) ** 2) * (0.55 + 0.1 * (i % 3))
        x = 90 + 83 * math.cos(angle) * distance
        y = 54 + 42 * math.sin(angle) * distance - 45 * u + 55 * u**2
        spin = angle + u * (5 + i % 5)
        dx, dy = 4 * math.cos(spin), 4 * math.sin(spin)
        color = ("#ff6348", "#ffe64a", "#72f5ee", "#ff99bd", IVORY)[i % 5]
        p.line([(x - dx, y - dy), (x + dx, y + dy)], color, 3)
    return p.finish()


def draw_balloon(im, layers, kind, x, y, icon, count, target, age, popped):
    """Draw one head and its attached pouch, or just the impact after a pop."""
    tja = "tja" in layers
    if tja or (icon is not None and not icon.getbbox()):
        icon = None
    sheet = layers.get("inflation") if kind == 7 and not tja else None
    if popped:
        if age >= POP_SECONDS:
            return
        native_flash = bool(sheet and sheet[7].getbbox())
        if native_flash:
            sprite(im, sheet[7], x + 109, y - 6, alpha=curve("pop", age))
        phase = age / POP_SECONDS
        offset = 0 if kind == 9 else 109 if native_flash else 100
        sprite(
            im,
            _pop(int(phase * 24), native_flash),
            x + offset,
            y,
            alpha=min(1, (1 - phase) * 2),
        )
        return

    # Atlas tiles retain their transparent padding. Its two 96px cells join
    # edge-to-edge, with the face centre 9px right of the first cell centre.
    atlas = icon is not None and icon.width == 96
    if kind == 9:
        pulse = max(0, 1 - age / 0.1) if count else 0
        phase = math.sin(count * math.tau / 8)
        scale = (0.9 if tja else 1) + pulse * (0.08 + 0.07 * phase)
        body = icon if atlas else _kusudama(pulse > 0)
        sprite(im, body, x, y, scale, stretch=1 - 0.13 * pulse * phase)
        if pulse:
            for side in (-1, 1):
                sprite(
                    im,
                    _glint(),
                    x + side * 36,
                    y + side * (18 + 8 * phase),
                    0.78 + side * 0.25 * phase,
                    pulse,
                )
        return

    # Zero marks an unlimited balloon. Its first strike starts inflation,
    # but there is no final stage or pop to anticipate.
    step = min(5, count * 6 // target) if target else 0
    body = sheet[_INFLATION[step]] if count and sheet else None
    if body is not None and (bounds := body.getbbox()):
        if atlas:
            paste(im, body, x + 109, y - 6)
        else:
            # A local head can override just the atlas face. Its mouthpiece
            # ends at +30, so join the first visible column to that edge.
            im.paste(body, (x + 28 - bounds[0], y - 6 - body.height // 2), body)
            nozzle = _pouch(0).crop((0, 20, 13, 116))
            im.paste(nozzle, (x + 17, y - 48), nozzle)
    elif not count and atlas and "balloon_tail" in layers:
        paste(im, layers["balloon_tail"], x + 87, y)
    else:
        pouch = _pouch(step + 1 if count else 0)
        sprite(im, pouch, x + 97, y, stretch=1 + 0.035 * max(0, 1 - age / 0.10))
    if atlas:
        paste(im, icon, x - 9, y)
    else:
        face = _orange_face(icon) if icon else _face(tja, bool(count))
        im.paste(face, (x - face.width // 2, y - face.height // 2), face)
