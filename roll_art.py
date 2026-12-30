"""Drumroll note heads, stretchable bodies and fixed-size end caps."""

from functools import lru_cache

from PIL import ImageChops, ImageOps

from .festival import INK, IVORY, Art


@lru_cache(maxsize=2)
def _disc_head(big):
    """A face with a pale inner rim for disc themes with no roll sprites."""
    size = 59 if big else 43
    p = Art(size, size, 4)
    r = size / 2
    p.oval(r, r, r - 0.5, r - 0.5, IVORY, INK, 2)
    p.oval(r, r, 0.76 * r, 0.76 * r, "#ffbf20")
    for sign in (-1, 1):
        x = r + sign * 0.33 * r
        if big:
            p.line([(x + sign * 5, r - 8), (x - sign * 2, r - 4)], INK, 2.5)
        p.oval(x, r * 0.89, 0.105 * r, 0.13 * r, INK)
    if big:
        p.oval(r, 1.25 * r, 0.22 * r, 0.18 * r, INK)
        p.oval(r, 1.31 * r, 0.13 * r, 0.06 * r, "#ff7959")
    else:
        p.line([(r - 5, r + 3), (r, r + 6), (r + 5, r + 3)], INK, 2)
    return p.finish()


@lru_cache(maxsize=8)
def _tube(size):
    """Sample the strip and cap from one shape so their edges meet exactly."""
    p = Art(size * 2, size, 4)
    pad = size * 0.02
    radius = size / 2 - pad
    p.box(pad, pad, size + 2 * radius, 2 * radius, "#ffbf20", radius, INK, size / 22)
    image = p.finish()
    return image.crop((size, 0, size + 1, size)), image.crop(
        (size + size // 2, 0, 2 * size, size)
    )


def _warm(tile, heat):
    """Shift yellow ink toward vermilion, preserving outlines and transparency."""
    if not heat:
        return tile
    red, green, blue, alpha = tile.split()
    yellow = ImageChops.subtract(ImageChops.darker(red, green), blue)
    mask = yellow.point(lambda v: (v - 32) * 2 * heat)
    warm = tile.copy()
    warm.paste("#ff482b", (0, 0, *tile.size), mask)
    warm.putalpha(alpha)
    return warm


def draw_roll(im, layers, kind, x, y, right, icon, count, age):
    """Draw a 5/6 from head centre to tail centre, even with either end offscreen."""
    tja = "tja" in layers
    if tja or icon is None or not icon.getbbox():
        icon = _disc_head(kind == 6)
    strip = None if tja else layers.get(("roll", kind))
    if strip:
        body, tail = strip
    else:
        # A partial atlas can supply a padded face without its matching strip.
        bounds = icon.getbbox()
        body, tail = _tube(bounds[3] - bounds[1] if bounds else icon.height)
    # An idle roll stays gold. Repeated hits build colour and a pause cools it.
    heat = 0.23 * min(1, count / 12) * max(0, min(1, (0.30 - age) / 0.2))
    left, end = max(0, x), min(right, im.width)
    if end > left:
        # A long, fast roll can span thousands of pixels. Stretch only the visible
        # part, and use exact integer origins even when the sprites have odd widths.
        band = _warm(body, heat).resize((end - left, body.height))
        im.paste(band, (left, y - band.height // 2), band)
    if -tail.width < right < im.width:
        cap = _warm(tail, heat)
        im.paste(cap, (right, y - cap.height // 2), cap)
    origin = x - icon.width // 2
    if -icon.width < origin < im.width:
        head = _warm(icon, heat)
        if right - x < icon.width // 2 and body.size == icon.size:
            # Local 020 includes half a straight tube behind its face. On a very
            # short note those square corners would protrude past the round cap.
            alpha = head.getchannel("A")
            head = head.copy()
            head.putalpha(ImageChops.darker(alpha, ImageOps.mirror(alpha)))
        im.paste(head, (origin, y - head.height // 2), head)
