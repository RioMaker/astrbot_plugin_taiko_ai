"""Shared long-note visuals for the two offline lanes."""

import math
from functools import lru_cache

from .balloon_art import POP_SECONDS, draw_balloon
from .festival import INK, IVORY, WHITE, Art
from .hud import lettering, sprite
from .roll_art import draw_roll
from .single import curve


def draw_long_note(im, layers, note, x, y, right, icon, hit, t):
    count, age = (hit.count, t - hit.time) if hit else (0, math.inf)
    if note.balloon:
        draw_balloon(im, layers, note.kind, x, y, icon, count, note.target, age, False)
    else:
        draw_roll(im, layers, note.kind, x, y, right, icon, count, age)


def draw_pop(im, layers, x, y, hit, t):
    # Draw behind incoming notes so the confetti never obscures the next strike.
    if hit and hit.verdict == "击破" and t - hit.time < POP_SECONDS:
        draw_balloon(
            im,
            layers,
            hit.note.kind,
            x,
            y,
            None,
            hit.count,
            hit.note.target,
            t - hit.time,
            True,
        )


@lru_cache(maxsize=1)
def _fan():
    """Pleated gold paper, with a wooden hub below the hit count."""
    p = Art(128, 76, 3)
    pivot = (64, 71)

    def point(radius, i):
        a = math.radians(-62 + i * 124 / 12)
        return 64 + radius * math.sin(a), 71 - radius * math.cos(a)

    def leaf(radius):
        return [pivot] + [point(radius, i / 4) for i in range(49)]

    p.poly(leaf(68), "#bc6430", INK, 3)
    for i in range(12):
        p.poly(
            [pivot] + [point(67, i + k / 4) for k in range(5)],
            "#ffbd16" if i % 2 else "#ffe248",
        )
    p.line(leaf(68)[1:], INK, 2.6)
    p.poly(leaf(24), "#af4624", "#602221", 1.4)
    for i in range(0, 13, 2):
        p.line([pivot, point(23, i)], "#ffbb51", 1.4)
    for i in (0, 12):
        p.line([pivot, point(68, i)], INK, 5)
        p.line([pivot, point(68, i)], "#ce7438", 2.4)
    p.text(64, 51, "連打!!", 13, IVORY, 1.6)
    p.oval(64, 67, 2.8, 2.8, "#ffcf44", INK, 1)
    return p.finish()


@lru_cache(maxsize=1)
def _countdown():
    p = Art(104, 76, 3)
    p.oval(52, 32, 50, 31, "#fff4cd", INK, 2.6)
    p.oval(52, 30, 46, 26, "#fffef3")
    p.poly([(31, 55), (21, 73), (45, 58)], "#fff4cd")
    p.line([(29, 58), (21, 73), (44, 61)], INK, 2.5)
    return p.finish()


def counter(im, hit, t):
    """Keep a steady fan or speech bubble while the digits bounce on each hit."""
    age = t - hit.time
    note = hit.note
    if note.balloon:
        alpha = curve("pop", age) if hit.verdict == "击破" else float(t < note.end)
        number = max(0, note.target - hit.count) if note.target else "∞"
    else:
        alpha = curve("roll", age)
        number = hit.count
    if alpha <= 0:
        return
    sprite(im, _countdown() if note.balloon else _fan(), 354, 83, alpha=alpha)
    tile = lettering(number, 35 if note.balloon else 32, WHITE, 3)
    lift = curve("stretch", age) / 3
    sprite(
        im,
        tile,
        354,
        (77 if note.balloon else 73) - lift / 2,
        scale=min(1, 78 / tile.width),
        alpha=alpha,
        stretch=1 + lift / tile.height,
    )
