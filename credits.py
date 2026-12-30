"""Compact video credits. Only explicit public attribution fields enter the MP4."""

from __future__ import annotations

import re

from PIL import Image, ImageDraw

from .chart import text_line
from .single import SCENE
from .stage import fitted


def audio_tags(data: bytes):
    """Read only the first audio stream and container fields exported by FFmpeg."""
    fields = {}
    # A backslash in ffmetadata escapes reserved symbols and continued lines.
    lines = re.sub(r"(?<!\\)((?:\\\\)*)\\\n", r"\1 ", data.decode("utf-8", "replace"))
    for line in lines.splitlines():
        if line.startswith("["):
            break
        key, _, value = line.partition("=")
        key = key.lower()
        if key in ("artist", "album_artist", "composer", "title"):
            clean = text_line(re.sub(r"\\([\\#;=])", r"\1", value))
            if clean and not re.search(r"(?:^[/~]|:\\|://|\.\./)", clean):
                fields.setdefault(key, clean)
    artist = (
        fields.get("artist") or fields.get("album_artist") or fields.get("composer")
    )
    return " · ".join(s for s in (artist, fields.get("title")) if s)


def stamp(
    folder,
    size,
    native,
    music="",
    matched=False,
    *,
    original_audio=True,
    online=False,
    theme=None,
):
    """Rasterize once. The encoder blends this small transparent layer on every frame."""
    width, height = size
    px = max(10, round(height / 60))
    line = (
        "画面 OurTaikoPlay / YataiDON · 鼓声 太鼓 AI"
        if native
        else "画面与鼓声  太鼓 AI 演奏"
    )
    if native and original_audio:
        line = (
            "画面与音效 OurTaikoPlay · 装扮 OurTaikoNet"
            if online
            else "画面与音效 OurTaikoPlay / YataiDON"
        )
    if theme:
        line = "画面 OurTaikoPlay · 太鼓 AI"
        if "actor_idle" in theme.paths:
            line = "本地主题 · 太鼓 AI 演奏"
        if "tja_disc" in theme.paths:
            line = "OurTaikoPlay · TJA · 太鼓 AI"
    lines = [line]
    fallback = "音乐  本地曲库" if matched else "音乐  用户上传"
    if music:
        lines.append("音乐  " + music)
    image = Image.new("RGBA", (width // 4, (px + 5) * len(lines) + 2))
    draw = ImageDraw.Draw(image)
    for index, value in enumerate(lines):
        text, face = fitted(value, px, image.width - 6, fallback if index else None)
        draw.text(
            (image.width - 3, (px + 5) * index + (px + 5) // 2),
            text,
            anchor="rm",
            font=face,
            fill=(255, 255, 255, 174),
            stroke_width=1,
            stroke_fill=(0, 0, 0, 115),
        )
    path = folder / "credits.png"
    image.save(path)
    if theme:
        lines.append(
            f"UI: OurTaikoPlay (OurTaiko) {SCENE['revision'][:8]} · GPL-3.0 · {theme.sound}"
        )
        if "actor_idle" in theme.paths or "icon1" in theme.paths:
            lines.append("本地主题素材")
        elif "stamp0" in theme.paths and "player" not in theme.paths:
            lines.append("OurTaikoPlay · Multi / Rating · GPL-3.0")
        elif theme.paths and "tja_disc" not in theme.paths:
            lines.append("主题素材 OurTaikoPlay / YataiDON")
        if "tja_disc" in theme.paths:
            lines.append("TJA · astrbot_plugin_tja_generator (Rio)")
    if native:
        lines.append("舞台来源 OurTaikoPlay · YataiDON (Yono / Yonokid) · PyTaikoGreen")
    return path, " | ".join(lines)
