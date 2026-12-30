"""Render a shareable, offline PNG from one chart's public metadata."""

from __future__ import annotations

import io
import math
import os
from functools import lru_cache
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

from .chart import COURSES, LABELS, STAR_LIMITS
from .songbook import AXES, Difficulty, Track
from .stage import FONT, GLYPHS

NAVY = "#142942"
PAPER = "#FFF9ED"
MUTED = "#626C79"
RULE = "#E3DCCA"
ACCENT = "#8034AF"
COLOURS = dict(zip(COURSES, ("#16815E", "#246BAE", "#B45A13", "#D93835", ACCENT)))
S = 2
W, H = 1000, 1272


@lru_cache(maxsize=64)
def _font(size, latin):
    candidates = [
        (os.getenv("TAIKO_AI_FONT"), 0),
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
        ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
        (Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts/msyhbd.ttc", 0),
        (FONT, 0),
    ]
    if latin:
        candidates[:0] = [
            ("/System/Library/Fonts/Avenir Next.ttc", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
        ]
    for path, index in candidates:
        if path and Path(path).is_file():
            try:
                return ImageFont.truetype(str(path), size * S, index=index)
            except OSError:
                continue
    raise OSError("没有可用的曲目卡字体")


def _box(x, y, w, h):
    return (x * S, y * S, (x + w) * S, (y + h) * S)


def _xy(points):
    return [(round(x * S), round(y * S)) for x, y in points]


class Card:
    def __init__(self):
        self.im = Image.new("RGB", (W * S, H * S), PAPER)
        self.draw = ImageDraw.Draw(self.im)

    def text(self, x, y, value, size, fill=NAVY, anchor="lm", width=None):
        value = str(value)
        font = _font(size, value.isascii())
        if width and font.getlength(value) > width * S:
            fitted = max(
                round(size * 0.70), int(size * width * S / font.getlength(value))
            )
            font = _font(fitted, value.isascii())
            if font.getlength(value) > width * S:
                while value and font.getlength(value + "…") > width * S:
                    value = value[:-1]
                value += "…"
        self.draw.text((x * S, y * S), value, fill=fill, anchor=anchor, font=font)

    def disk(self, x, y, r, fill):
        self.draw.ellipse(_box(x - r, y - r, 2 * r, 2 * r), fill=fill)

    def path(self, pts, colour, width=2):
        self.draw.line(_xy(pts), colour, width=width * S, joint="curve")

    def flower(self, x, y, r, a):
        for i in range(5):
            t = a + i * math.tau / 5

            def point(u, v, t=t):
                return (
                    x + r * (u * math.cos(t) - v * math.sin(t)),
                    y + r * (u * math.sin(t) + v * math.cos(t)),
                )

            self.draw.polygon(
                _xy(
                    [
                        point(u, v)
                        for u, v in [
                            (0, 0),
                            (0.47, -0.32),
                            (0.75, -0.33),
                            (0.92, -0.24),
                            (1, -0.1),
                            (0.81, 0),
                            (1, 0.1),
                            (0.92, 0.24),
                            (0.75, 0.33),
                            (0.47, 0.32),
                        ]
                    ]
                ),
                "#FFCAD1" if i % 2 else "#FFE1D9",
            )
            self.path([point(0, 0), point(0.52, 0)], "#E46C75", 2)
            self.disk(*point(0.49, 0), r * 0.061, "#E46C75")
        self.disk(x, y, r * 0.17, "#FFC94D")

    def title(self, name):
        # Wrap long names at a space when possible, then fit each line.
        if _font(55, name.isascii()).getlength(name) <= 525 * S:
            self.text(53, 151, name, 78, PAPER, width=525)
            return
        face = _font(44, name.isascii())
        end = len(name)
        while end > 1 and face.getlength(name[:end]) > 525 * S:
            end -= 1
        split = name.rfind(" ", end // 2, end + 1)
        if split <= 0:
            split = end
        self.text(53, 128, name[:split], 44, PAPER, width=525)
        self.text(53, 181, name[split:].lstrip(), 44, PAPER, width=525)

    def banner(self, label, code):
        d = self.draw
        d.rectangle(_box(0, 0, W, 298), NAVY)
        for y in range(0, 320, 34):
            for x in range(-60 + (y // 34 % 2) * 60, 1080, 120):
                self.disk(x, y + 56, 60, NAVY)
                for r in (59, 47, 35, 23, 11):
                    d.arc(
                        _box(x - r, y + 56 - r, r * 2, r * 2),
                        180,
                        360,
                        "#1C3754",
                        width=2 * S,
                    )
        self.disk(825, 174, 131, "#F15342")
        self.disk(825, 174, 118, "#FA634A")
        for x, y, w in (
            (613, 132, 107),
            (647, 145, 124),
            (927, 209, 106),
            (894, 222, 119),
            (627, 256, 108),
        ):
            d.rounded_rectangle(_box(x, y, w, 7), 4 * S, "#FDD58C")
        d.polygon(
            _xy(
                [
                    (540, 302),
                    (695, 234),
                    (783, 160),
                    (818, 160),
                    (899, 231),
                    (1055, 302),
                ]
            ),
            "#396989",
        )
        d.polygon(
            _xy([(642, 302), (775, 202), (733, 269), (817, 183), (779, 302)]), "#275170"
        )
        d.polygon(
            _xy(
                [
                    (707, 225),
                    (783, 160),
                    (818, 160),
                    (895, 229),
                    (828, 197),
                    (839, 219),
                    (801, 197),
                    (770, 230),
                    (776, 201),
                    (736, 222),
                    (752, 203),
                ]
            ),
            "#FFF4DD",
        )
        self.path([(1009, 4), (966, 56), (916, 66), (848, 104)], "#0D2037", 10)
        self.path([(963, 56), (956, 114), (940, 147)], "#0D2037", 6)
        for x, y, r, t in [
            (975, 28, 55, 0.2),
            (926, 63, 34, 0.3),
            (873, 96, 23, 0.9),
            (956, 130, 32, -0.2),
            (679, 72, 16, 0.2),
            (586, 200, 11, 0.4),
        ]:
            self.flower(x, y, r, t)
        for x, y in [(744, 72), (904, 159), (620, 110), (832, 49), (596, 255)]:
            d.polygon(
                _xy([(x, y), (x + 8, y - 12), (x + 16, y - 12), (x + 11, y - 4)]),
                "#FFB7C2",
            )
        d.rectangle(_box(0, 294, W, 12), "#F76549")
        d.rectangle(_box(0, 306, W, H - 306), PAPER)
        d.rounded_rectangle(_box(54, 39, 158, 46), 23 * S, "#FFCF78")
        self.text(133, 61, label, 26, NAVY, "mm")
        self.text(233, 61, code, 33, "#FFDA91", width=332)

    def header(self, song):
        self.banner(song.origin, song.code)

        def supported(value):
            # Headless servers may have only the small bundled font. The
            # accompanying text always includes the complete localized title.
            return _font(30, False).path != str(FONT) or all(
                ord(c) < 127 or c in GLYPHS for c in value
            )

        title = next(
            (v for v in (song.title, song.original) if v and supported(v)), song.code
        )
        self.title(title)
        subtitle = next(
            (
                v
                for v in (song.subtitle, song.maker, song.original)
                if v and v != title and supported(v)
            ),
            "",
        )
        self.text(57, 235, subtitle, 30, "#F7DEC8", width=512)

    def details(self, song, chosen):
        for x, label, value in [
            (180, "BPM", song.bpm),
            (475, "时长", song.duration),
            (794, "分类", song.category),
        ]:
            self.text(x, 347, label, 24, MUTED, "mm")
            self.text(x, 390, value, 40, NAVY, "mm", width=295)
        for x in (329, 620):
            self.path([(x, 341), (x, 408)], RULE)
        for i, key in enumerate(COURSES):
            x = 46 + i * 184
            c = COLOURS[key]
            selected = key == chosen.course
            difficulty = (
                chosen
                if selected
                else next((k for k in song.difficulties if k.course == key), None)
            )
            pill = c if selected else "#F2ECDF"
            self.draw.rounded_rectangle(_box(x, 443, 171, 109), 20 * S, pill)
            self.text(x + 86, 474, LABELS[key], 25, PAPER if selected else c, "mm")
            self.text(
                x + 86,
                518,
                ("★ " + str(difficulty.level)) if difficulty else "—",
                33,
                "white" if selected else NAVY,
                "mm",
            )
            if selected:
                self.draw.polygon(
                    _xy([(x + 72, 551), (x + 100, 551), (x + 86, 564)]), c
                )

    def radar(self, chosen):
        rating = chosen.rating
        colour = COLOURS[chosen.course]
        self.draw.rounded_rectangle(_box(50, 601, 8, 35), 4 * S, colour)
        self.text(78, 616, "五维雷达", 34)
        tag = (
            chosen.label
            + "谱"
            + (" · " + rating.route + "分支" if rating.route else "")
        )
        self.text(238, 619, tag, 25, colour, width=333)
        self.text(774, 620, "主定数", 26, MUTED, "rm")
        self.text(
            947,
            613,
            "—" if rating.constant is None else f"{rating.constant:.2f}",
            53,
            colour,
            "rm",
            width=164,
        )
        if not rating.values:
            self.text(500, 860, "此难度暂无完整五维数据", 34, MUTED, "mm")
            return
        step = max(2, math.ceil(max(rating.values) / 5))
        values = rating.values

        def point(i, ratio):
            angle = i * math.tau / 5
            return (
                500 + ratio * 180 * math.sin(angle),
                890 - ratio * 180 * math.cos(angle),
            )

        for k in range(5, 0, -1):
            ring = [point(i, k / 5) for i in range(5)]
            self.draw.polygon(_xy(ring), "#F3EFE8" if k % 2 else "#FFFCF5")
            self.path(ring + [ring[0]], "#D6D3CB")
        for i in range(5):
            self.path([point(i, 0), point(i, 1)], "#D6D3CB")
        points = [point(i, v / (step * 5)) for i, v in enumerate(values)]
        ImageDraw.Draw(self.im, "RGBA").polygon(_xy(points), colour + "46")
        self.path(points + [points[0]], colour, 5)
        for x, y in points:
            self.disk(x, y, 9, colour)
            self.disk(x, y, 4, "white")
        for i, (x, y) in enumerate(
            [(500, 674), (760, 803), (670, 1043), (330, 1043), (240, 803)]
        ):
            if i == 0:
                self.text(485, y, AXES[i][1], 27, NAVY, "rm")
                self.text(501, y, format(values[i], ".2f"), 33, colour)
            else:
                self.text(x, y, AXES[i][1], 27, NAVY, "mm")
                self.text(
                    x, y + 38, format(values[i], ".2f"), 33, colour, "mm", width=153
                )
        self.text(500, 1080, f"每格 {step} 分", 21, MUTED, "mm")

    def finish(self, song):
        self.draw.rectangle(_box(0, 1120, W, 152), NAVY)
        self.text(50, 1167, "OurTaikoNET", 32, "#FFDA91", width=220)
        self.text(283, 1168, "·  原谱详情", 23, PAPER)
        self.text(50, 1221, song.url, 26, PAPER, width=751)
        out = self.im.resize((W, H), Image.Resampling.LANCZOS)
        qr = qrcode.QRCode(
            box_size=3, border=4, error_correction=qrcode.constants.ERROR_CORRECT_M
        )
        qr.add_data(song.url)
        code = qr.make_image(fill_color=NAVY, back_color="white").convert("RGB")
        out.paste(code, (955 - code.width, 1196 - code.height // 2))
        info = PngImagePlugin.PngInfo()
        info.add_text("Source", song.url)
        data = io.BytesIO()
        out.save(data, "PNG", pnginfo=info)
        return data.getvalue()


def render_card(song: Track, chosen: Difficulty) -> bytes:
    card = Card()
    card.header(song)
    card.details(song, chosen)
    card.radar(chosen)
    return card.finish(song)


@lru_cache(maxsize=1)
def render_help() -> bytes:
    """A single reusable guide. Help never needs a network or game connection."""
    card = Card()
    card.banner("指令帮助", "/ai help")
    card.title("太鼓 AI 演奏")
    card.text(57, 235, "点歌自动匹配原曲  ·  /ai 本地  ·  /aiplay L1", 30, "#F7DEC8")
    for y, colour, label, syntax, example in (
        (
            371,
            COLOURS["Normal"],
            "查歌",
            "/ai 曲名、中文名、别名或编号",
            "/ai 千本樱     /ai QBY     /ai O1748 里",
        ),
        (
            537,
            COLOURS["Oni"],
            "演奏",
            "/aiplay [AI 段位] 曲名或编号 [难度]",
            "/aiplay 超人 千本樱     /aiplay 14.5 O1748 里 主题=空白",
        ),
        (
            703,
            COLOURS["Edit"],
            "随机",
            "/airandom [难度] [星级]",
            "/airandom 10     /ai random 松8",
        ),
    ):
        card.draw.rounded_rectangle(_box(51, y - 25, 110, 52), 16 * S, colour)
        card.text(106, y, label, 28, "white", "mm")
        card.text(194, y, syntax, 39, NAVY, width=735)
        card.text(195, y + 62, example, 31, colour, width=736)
        if label != "随机":
            card.path([(53, y + 109), (947, y + 109)], RULE)
    card.text(
        54,
        835,
        "AI 段位 0–15.5。演奏默认表鬼，随机只写星级时从表鬼和里谱中抽一首。",
        28,
        MUTED,
        width=893,
    )
    for i, (course, label, example) in enumerate(
        zip(
            COURSES,
            ("梅 · 简单", "竹 · 一般", "松 · 困难", "鬼 · 表谱", "里 · 里谱"),
            ("梅1", "竹3", "松8", "鬼8", "里9"),
        )
    ):
        x = 50 + 183 * i
        card.draw.rounded_rectangle(_box(x, 895, 167, 171), 19 * S, "#F2ECDF")
        card.text(x + 84, 931, label, 26, COLOURS[course], "mm", width=155)
        card.text(x + 84, 982, f"★ 1–{STAR_LIMITS[course]}", 32, NAVY, "mm")
        card.text(x + 84, 1034, example, 26, COLOURS[course], "mm")
    card.draw.rectangle(_box(0, 1112, W, H - 1112), NAVY)
    card.text(53, 1166, "曲库与五维数据  ·  OurTaikoNET", 31, "#FFDA91", width=898)
    card.text(
        53, 1221, "感谢 OurTaikoPlay、TaikoLab 和各位谱师的支持", 27, PAPER, width=898
    )
    out = card.im.resize((W, H), Image.Resampling.LANCZOS)
    data = io.BytesIO()
    out.save(data, "PNG")
    return data.getvalue()
