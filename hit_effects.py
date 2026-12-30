"""Short, chart-clocked flashes at the judgement circle and soul gauge."""

from __future__ import annotations

import math
from functools import lru_cache

from .festival import Art
from .hud import sprite
from .stage import paste


def _glint(p, x, y, size, color):
    p.poly(
        [
            (x + u * size, y + v * size)
            for u, v in (
                (0, -1),
                (0.23, -0.23),
                (0.8, 0),
                (0.23, 0.23),
                (0, 1),
                (-0.23, 0.23),
                (-0.8, 0),
                (-0.23, -0.23),
            )
        ],
        color,
    )


def _radius(big, step):
    # The first frame is already bright, even if sampled at just 20 fps.
    return (62 if big else 53) * (1 - 0.22 * max(0, 1 - step / 4) ** 2)


@lru_cache(maxsize=72)
def _burst(big, silver, custom, step):
    p = Art(144, 144, 3)
    r = _radius(big, step)
    fade = max(0, step - 4) / 8
    alpha = round(255 * (1 - fade))
    if silver:
        rim, ray, light = (113, 185, 255), (195, 233, 255), (255, 255, 255)
    else:
        rim, ray, light = (255, 104, 21), (255, 206, 23), (255, 253, 135)
    # A brief pool of light shines through the spaces in the rays. Mounted
    # themes supply their own complete sun, including the centre and spokes.
    for i in range(1, 12):
        radius = r * (0.91 - i * 0.04)
        p.oval(72, 72, radius, radius, (*ray, round(i * alpha / 33)))
    if not custom:
        core = round(alpha * (1 - fade))
        p.oval(72, 72, r * 0.52, r * 0.52, (*light, core), (*ray, core), 3)
        p.oval(72, 72, r * 0.41, r * 0.41, (*ray, core), (*rim, core), 2)
        for i in range(1, 17):
            radius = r * (0.36 - 0.02 * i)
            color = tuple(round(a + (b - a) * i / 16) for a, b in zip(ray, light))
            p.oval(72, 72, radius, radius, (*color, core))
        start, end = (0.51 + 0.32 * fade) * r, 0.83 * r
        for i in range(32):
            a = math.tau * i / 32

            def point(d, a=a):
                return 72 + d * math.cos(a), 72 + d * math.sin(a)

            # Retract the spokes from the inside as the tips detach.
            for length, width, color in ((1, 4, rim), (0.84, 3, ray), (0.5, 2, light)):
                p.line(
                    (point(start), point(start + (end - start) * length)),
                    (*color, core),
                    width,
                )
            p.oval(*point(end), 2, 2, (*rim, core))
            size = (3.3 if big else 2.9) * (1 - fade * 0.5)
            tip = point(0.94 * r + 6 * fade)
            p.oval(*tip, size, size, (*(rim if i % 2 else ray), alpha))
    if big:
        for i in range(8):
            a = math.tau * (i + 0.5) / 8
            dx, dy = math.cos(a) * (r + 4), math.sin(a) * (r + 4)
            _glint(p, 72 + dx, 72 + dy, 5 - fade * 3, (*light, alpha))
    return p.finish()


@lru_cache(maxsize=48)
def _pulse(big, phase, step):
    """A smaller accent peeks out above and below the active long note."""
    p = Art(108, 108, 3)
    alpha = round(255 * (1 - step / 6))
    r = (35 if big else 29) + step * 1.6
    p.oval(54, 54, r, r, None, (255, 199, 35, alpha), 2)
    for i in range(12):
        a = math.tau * (i + 0.5 * phase) / 12
        x, y = 54 + (r + 6) * math.cos(a), 54 + (r + 6) * math.sin(a)
        if i % 2:
            _glint(p, x, y, 5, (255, 255, 165, alpha))
        else:
            p.oval(x, y, 2.4, 2.4, (255, 149, 34, alpha))
    return p.finish()


def draw_hit(im, layers, x, y, hit, age):
    """Only cache native art. A mounted burst belongs to this playback alone."""
    if not hit or not 0 <= age < 0.2 or hit.verdict == "不可":
        return
    step = int(age * 60)
    big = hit.note.kind in (3, 4, 6, 9)
    if not hit.note.tap:
        if step < 6 and hit.verdict != "击破":
            # A frame can span up to three hits at 60 hits/s and 20 fps.
            paste(im, _pulse(big, hit.count % 4, step), x, y)
        return
    custom = layers.get("burst") if hit.verdict == "良" else None
    paste(im, _burst(big, hit.verdict == "可", custom is not None, step), x, y)
    if custom is not None:
        scale = 2 * _radius(big, step) / max(custom.size)
        sprite(im, custom, x, y, scale, min(1, (12 - step) / 8))


@lru_cache(maxsize=48)
def landing(radius, step):
    """Fine expanding sparks leave the flying note and gauge legible."""
    c = radius + 9
    p = Art(c * 2, c * 2)
    for i in range(12):
        a = math.tau * i / 12 + 0.035 * step
        # The first stars should clear the 40px rim of a big flying note.
        r = max(43, radius * 0.82) if i % 2 else max(38, radius * 0.7)
        x, y = c + r * math.cos(a), c + r * math.sin(a)
        if i % 2:
            _glint(p, x, y, 7 - 0.5 * step, "#fff6a8")
        else:
            size = 4 - 0.23 * step
            p.oval(x, y, size, size, "#ffcf27", "#ff8517", 1.2)
    return p.finish()
