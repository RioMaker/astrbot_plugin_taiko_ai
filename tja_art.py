"""Use the local TJA generator's preview art without importing the plugin.

The disc, colours, inside marks and dimensions follow astrbot_plugin_tja_generator
0.22.4 video.py. Artwork, the full font and PCM samples stay in that plugin.
"""

from __future__ import annotations

import math

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .chart import Problem

FILES = {
    "tja_disc": "ourtaiko-play/disc.png",
    "tja_oni": "difficulty/oni.png",
    "tja_edit": "difficulty/edit.png",
    "tja_font": "resource-han-rounded/ResourceHanRoundedCN-Heavy.ttf",
    "don": "hit-sounds/don.wav",
    "ka": "hit-sounds/ka.wav",
}


def _notes(disc):
    mask = disc.getchannel("A")
    layers = {}
    for kind, tint in enumerate(("#ec7859", "#68c9d0"), 1):
        face = ImageChops.multiply(
            disc.convert("RGB"), Image.new("RGB", disc.size, tint)
        )
        face.putalpha(mask)
        icon = Image.new("RGBA", disc.size, "#fff8eb")
        icon.putalpha(mask)
        icon.alpha_composite(face.resize((116, 116), Image.Resampling.LANCZOS), (6, 6))
        d = ImageDraw.Draw(icon)
        if kind == 1:
            d.ellipse((54, 54, 74, 74), fill="#fff4dc")
        else:
            d.polygon(((64, 50), (78, 64), (64, 78), (50, 64)), fill="#effcff")
        for index, size in ((kind, 43), (kind + 2, 59)):
            layers[index] = icon.resize((size, size), Image.Resampling.LANCZOS)
    ring = Image.new("RGBA", (68, 68))
    for r, color, width in ((31, "#4d4e53", 2), (24, "#6b6b70", 3)):
        ImageDraw.Draw(ring).ellipse(
            (34 - r, 34 - r, 34 + r, 34 + r), outline=color, width=width
        )
    layers["target"] = ring
    return layers


def load(paths, layers):
    """Only called when the local TJA preview is selected."""
    path = paths["tja_disc"]
    try:
        with Image.open(path, formats=["PNG"]) as source:
            if source.size != (128, 128):
                raise Problem("TJA 音符底图 disc.png 应为 128 × 128。")
            layers.update(_notes(source.convert("RGBA")))
        layers["tja"] = True
        for key in ("tja_oni", "tja_edit"):
            if key not in paths:
                continue
            path = paths[key]
            with Image.open(path, formats=["PNG"]) as source:
                if source.width * source.height > 4096**2:
                    raise ValueError
                badge = source.convert("RGBA")
            bounds = (
                badge.getchannel("A").point(lambda a: 255 if a >= 48 else 0).getbbox()
            )
            if not bounds:
                raise ValueError
            layers[key] = badge.crop(bounds)
        if "tja_font" in paths:
            path = paths["tja_font"]
            layers["tja_font"] = ImageFont.truetype(str(path), 62)
    except Problem:
        raise
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise Problem(
            f"无法读取 TJA 预览素材 {path.name}，请检查本机的太鼓谱面生成器。"
        ) from exc


def title(layers, text, width):
    """A 2x title shared by the live lane and the results page."""
    face = layers["tja_font"]
    text = text[:96]
    if face.getlength(text) > 2 * width:
        while text and face.getlength(text + "…") > 2 * width:
            text = text[:-1]
        text += "…"
    w = math.ceil(face.getlength(text)) + 24
    tile = Image.new("RGBA", (w, 96))
    ImageDraw.Draw(tile).text(
        (w / 2, 48),
        text,
        font=face,
        fill="#fffdf6",
        stroke_width=8,
        stroke_fill="#262026",
        anchor="mm",
    )
    return tile


def difficulty(p, layers, chart, x, y, size):
    """The TJA course icon and five-point star, fitted to the single-player HUD."""
    badge = layers.get("tja_" + chart.course.lower())
    if badge is None:
        return False
    half = size / 2
    p.box(x - half, y - half, size, size, "#fff5e5", size / 6, "#703829", 2)
    tile = badge.copy()
    tile.thumbnail(((size - 7) * p.s, (size - 7) * p.s), Image.Resampling.LANCZOS)
    p.image.alpha_composite(
        tile, (round(x * p.s - tile.width / 2), round(y * p.s - tile.height / 2))
    )
    cx = x + half + 16
    star = []
    for i in range(10):
        angle = math.pi * i / 5 - math.pi / 2
        radius = (0.26 if i % 2 == 0 else 0.13) * size
        star.append((cx + radius * math.cos(angle), y + radius * math.sin(angle)))
    p.poly(star, "#ffcd55", "#783d30", 1.6)
    p.text(
        cx + 34,
        y,
        f"x {chart.stars:g}",
        min(19, size * 0.52),
        "#fff8ee",
        1.6,
        "#713929",
        width=44,
    )
    return True


def roll(draw, x, y, tail, note):
    r = 28 if note.kind == 6 else 20
    draw.rounded_rectangle(
        (x - r, y - r, tail + r, y + r),
        r,
        fill="#ff9168" if note.balloon else "#ffcd55",
        outline="#ffffff",
        width=3,
    )
    for dx in (-6, 6):
        draw.ellipse((x + dx - 2, y - 4, x + dx + 2, y + 1), fill="#382419")
