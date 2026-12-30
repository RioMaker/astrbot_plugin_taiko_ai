"""1P result board and moving backdrop, driven by the completed take."""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageOps

from . import tja_art
from .chart import COURSES
from .festival import GOLD, INK, IVORY, RED, WHITE, Art, flower, ui_tile
from .hud import digits, lettering, medal, meter, plate, sprite
from .single import CLOCK, RESULT, SCENE, centre, curve, sample
from .stage import H, W, paste, star

CROWNS = {"通关": "crown_clear", "全连": "crown_fc", "全良": "crown_dfc"}
ROWS = (
    ("良", GOLD),
    ("可", WHITE),
    ("不可", "#64ceff"),
    ("連打数", GOLD),
    ("最大コンボ", "#ff8734"),
)


@lru_cache(maxsize=2)
def sky(clear):
    p = Art(W, H, opaque=True)
    p.gradient(0, H, *(("#ffe153", "#fff6bc") if clear else ("#ffac85", "#ffdfac")))
    tint = "#fff0a5" if clear else "#ffd09b"
    for i, y in enumerate(range(0, H + 50, 38)):
        for x in range(-50 + (i % 2) * 50, W + 60, 100):
            p.poly([(x, y - 38), (x + 50, y), (x, y + 38), (x - 50, y)], None, tint, 6)
            if i % 2:
                flower(p, x, y, 14, tint, "#ffe082" if clear else "#ffbe80")
            else:
                p.poly(
                    [
                        (x - 15, y + 7),
                        (x, y - 10),
                        (x + 15, y + 7),
                        (x + 4, y + 2),
                        (x, y + 8),
                        (x - 4, y + 2),
                    ],
                    tint,
                )
    return p.finish()


@lru_cache(maxsize=2)
def fuji(clear):
    w, h = map(round, RESULT["Fuji"][2:])
    p = Art(w, h)
    p.gradient(0, h, *(("#93ffe6", "#0ca5d3") if clear else ("#ffb7b6", "#ac76ba")))
    mask = Art(w, h)
    mask.poly(
        [
            (0, 380),
            (145, 325),
            (281, 232),
            (385, 122),
            (455, 5),
            (533, 5),
            (598, 103),
            (w, 182),
            (w, 400),
            (0, 400),
        ],
        WHITE,
    )
    p.poly(
        [(124, 400), (345, 263), (479, 33), (402, 233), (234, 400)],
        "#0f9bcc" if clear else "#9c67b4",
    )
    p.poly(
        [(433, 400), (515, 105), (527, 240), (635, 400)],
        "#128ad1" if clear else "#995aa0",
    )
    p.poly(
        [(528, 40), (585, 172), (w, 232), (w, 362)], "#1ca9d4" if clear else "#b170af"
    )
    p.poly(
        [
            (361, 148),
            (455, 5),
            (533, 5),
            (632, 147),
            (546, 76),
            (570, 140),
            (522, 69),
            (503, 118),
            (506, 60),
            (452, 129),
            (469, 76),
            (429, 101),
            (437, 79),
        ],
        WHITE,
    )
    p.image.putalpha(mask.image.getchannel("A"))
    return p.finish()


@lru_cache(maxsize=16)
def cloud(index, clear):
    w, h = (
        (296, 68),
        (480, 112),
        (420, 156),
        (412, 156),
        (400, 128),
        (424, 104),
        (308, 116),
        (300, 120),
    )[index]
    p = Art(w, h)
    if clear and index in (1, 2, 4, 6):
        p.gradient(0, h, "#fffdf4", "#6ff1ff")
        p.gradient(h // 2, h, "#6ff1ff", "#cb9bff")
        edge = "#ffce4b"
    else:
        p.box(0, 0, w, h, "#fffbe3")
        edge = "#f8bd49"
    mask = Art(w, h)
    # Stagger the solid bars around a narrow waist. A two-pixel outline
    # separates neighbouring clouds moving at different speeds.
    bars = ((0.2, 0, 0.8, 0.41), (0.47, 0.3, 0.24, 0.42), (0, 0.56, 0.91, 0.44))
    for x, y, width, height in bars:
        mask.box(x * w, y * h, width * w, height * h, WHITE, h * height / 2)
    if clear and index in (1, 2, 4, 6):
        pattern = Art(w, h)
        for x in range(0, w, 34):
            for y in range(9, h, 34):
                flower(pattern, x, y, 15, (255, 255, 255, 45), (255, 255, 255, 20))
        p.image.alpha_composite(pattern.image)
    p.image.putalpha(mask.image.getchannel("A"))
    top = p.finish()
    out = Image.new("RGBA", top.size)
    for x, y in ((-2, 0), (2, 0), (0, -2), (0, 2)):
        out.paste(edge, (x, y, x + w, y + h), top.getchannel("A"))
    out.alpha_composite(top)
    return out


def clouds(layers, clear):
    for index, y, scale, mirror, track in SCENE["clouds"]:
        key = ("cloudclear_" if clear else "cloud") + str(index)
        tile = (
            layers.get(key) or layers.get("cloud" + str(index)) or cloud(index, clear)
        )
        if scale != 1:
            tile = tile.resize(
                (round(tile.width * scale), round(tile.height * scale)),
                Image.Resampling.LANCZOS,
            )
        if mirror:
            tile = ImageOps.mirror(tile)
        yield tile, y, mirror, track


class Backdrop:
    def __init__(self, layers, clear):
        image = layers.get("sky_clear" if clear else "sky")
        if image:
            self.base = Image.new("RGB", (W, H), IVORY)
            pair = (ImageOps.mirror(image), image)
            for i, half in enumerate(pair if clear else reversed(pair)):
                paste(self.base, half, 240 + i * 480, 270)
        else:
            self.base = sky(clear)
        self.bands = list(clouds(layers, clear))
        self.fuji = (
            (layers.get("fuji_clear") if clear else None)
            or layers.get("fuji")
            or fuji(clear)
        )

    def draw(self, t, since):
        im = self.base.copy()
        x, y, w, h = RESULT["Fuji"]
        image = self.fuji
        if since >= 0:
            y = curve("bg_fuji", since * 60) / 2
            factor = curve("bg_fuji", since * 60, 2)
            image = image.resize(
                (image.width, max(1, round(image.height * factor))),
                Image.Resampling.BILINEAR,
            )
            h *= factor
        paste(im, image, x + w / 2, y + h / 2)
        frame = t * 60 % 720
        for tile, top, mirror, track in self.bands:
            left = sample(track, frame) / 2 - (tile.width if mirror else 0)
            if left < W and left + tile.width > 0:
                sprite(
                    im,
                    tile,
                    left + tile.width / 2,
                    top + tile.height / 2,
                    alpha=sample(track, frame, 2),
                )
        return im


def panel(take, look, layers, *, blank=False):
    p = Art(W, H)

    def layer(key, rect):
        if key in layers:
            x, y = centre(rect)
            tile = layers[key]
            tile = tile.resize(
                (tile.width * p.s, tile.height * p.s), Image.Resampling.BILINEAR
            )
            p.image.alpha_composite(
                tile,
                (round(x * p.s - tile.width / 2), round(y * p.s - tile.height / 2)),
            )
            return True
        return False

    if not blank and not layer("result_header", (0, 0, W, 88)):
        p.box(0, 0, W, 85, "#e5b43d")
        p.box(0, 0, W, 82, "#fffdfa")
        if "tja" in layers:
            for i, kind in enumerate((1, 1, 2)):
                icon = layers[kind].resize((48, 48), Image.Resampling.LANCZOS)
                for x in (24 + i * 25, W - 24 - i * 25):
                    p.image.alpha_composite(icon, (x * p.s - 24, 42 * p.s - 24))
        else:
            for x in (30, 924):
                flower(p, x, 50, 17, "#ff9965", GOLD)
                flower(p, x + 19, 26, 8, GOLD, WHITE)
    if "tja_font" in layers:
        title = tja_art.title(layers, take.chart.title, 774)
        tx, ty = centre(RESULT["SongTitle"])
        p.image.alpha_composite(
            title,
            (round(tx * p.s - title.width / 2), round(ty * p.s - title.height / 2)),
        )
    else:
        p.text(
            *centre(RESULT["SongTitle"]), take.chart.title, 31, WHITE, 3.2, width=774
        )
    idx = COURSES.index(take.chart.course)
    if "tja_" + take.chart.course.lower() in layers:
        p.box(20, 87, 120, 44, "#eb8255", 11, INK, 4)
        tja_art.difficulty(p, layers, take.chart, 42, 102, 26)
    elif "difficulty" not in layers:
        color = ("#d02f29", "#76a134", "#1e8abd", "#ae2973", "#633fb2")[idx]
        p.box(20, 89, 120, 39, color, 11, INK, 4)
        p.text(80, 103, take.chart.label, 16, WHITE, 1.8, width=102)
    else:
        tile = layers["difficulty"][idx]
        p.image.alpha_composite(tile.resize((320, 96)), (7, 156))
    if not layer("board", RESULT["Board"]):
        p.box(23, 129, 444, 365, (92, 42, 15, 106), 29)
        p.box(20, 116, 442, 374, WHITE, 28, INK, 5)
        p.box(30, 132, 422, 178, "#fff0eb")
        p.box(37, 142, 212, 65, "#fb4c2b", 12)
        p.box(37, 142, 212, 16, "#d7350b", 8)
        p.box(37, 152, 212, 6, "#d7350b")
        for j in range(5):
            _, y = centre(RESULT[f"Judge{j}_0"])
            p.box(258, y - 15.5, 186, 31, "#e1d8d6" if not j % 2 else "#fffafa", 4)
    if not blank and not layer("don_back", RESULT["DonBack"]):
        p.box(30, 303, 422, 177, RED, 18)
        p.box(30, 303, 422, 30, RED)
        for i in range(6):
            for j in range(3):
                x, y = 64 + i * 70, 332 + j * 57
                p.poly([(x, y - 28), (x + 32, y + 22), (x - 32, y + 22)], "#ed4028")
                flower(p, x, y + 4, 10, "#ff5b40", "#ed4028")
    if not layer("score_label", RESULT["ScoreLabel"]):
        p.text(*centre(RESULT["ScoreLabel"]), "スコア", 14, WHITE, 0.4, WHITE)
    for j, (word, tint) in enumerate(ROWS):
        _, y = centre(RESULT[f"Judge{j}_0"])
        p.text(265 + len(word) * 9, y - 1, word, 18, tint, 2.2)
    p.image.alpha_composite(
        plate(look, take.profile.level).resize((326, 78)), (42, 931)
    )
    return p.finish()


def bubble(seq, stats, layers, *, blank=False):
    p = Art(260, 170)
    idx = ("miss", "near", "success", "perfect").index(seq.message_key)
    tile = layers.get(f"message{idx}")
    if tile:
        p.image.paste(tile.resize(p.image.size))
    else:
        if not blank:
            p.poly([(7, 111), (54, 96), (53, 128)], WHITE, INK, 4)
        colors = ("#ff9abb", "#ffe49b") if seq.clear else ("#89c6ff", "#d7feff")
        for extra, tone in ((6, INK), (2, WHITE), (0, None)):
            fill = Art(260, 170)
            fill.oval(141, 84, 97 + extra, 61 + extra, WHITE)
            for j in range(10):
                a = j * math.tau / 10
                fill.oval(
                    141 + 84 * math.cos(a),
                    84 + 48 * math.sin(a),
                    26 + extra,
                    23 + extra,
                    WHITE,
                )
            if tone:
                p.image.paste(tone, (0, 0, 520, 340), fill.image.getchannel("A"))
            else:
                inside = Art(260, 170)
                inside.gradient(0, 170, *colors)
                pattern = Art(260, 170)
                for y in range(18, 172, 29):
                    for x in range(22, 260, 29):
                        flower(
                            pattern, x, y, 12, (255, 255, 255, 48), (255, 255, 255, 32)
                        )
                inside.image.alpha_composite(pattern.image)
                p.image.paste(inside.image, (0, 0), fill.image.getchannel("A"))
    p.text(140, 77, seq.message, 24, WHITE, 2.8, width=182)
    p.text(
        140, 105, f"{stats.grade}  {stats.accuracy:.2%}", 15, INK, 0.9, WHITE, width=166
    )
    return p.finish()


class ResultBoard:
    def __init__(self, take, look, layers, hero, sequence, full, *, blank=False):
        self.seq = sequence
        self.speed = sequence.speed(full)
        self.take = take
        self.layers = layers
        self.hero = () if blank else hero
        self.reaction = None
        if not blank:
            self.reaction = layers.get("actor_cheer" if sequence.clear else "actor_sad")
        if not blank and "player" not in layers and "stamp0" in layers:
            stamp = layers.get("rating_good" if sequence.clear else "rating_bad")
            if stamp is not None:
                self.reaction = stamp.resize((144, 144), Image.Resampling.LANCZOS)
        self.normal = None if blank else Backdrop(layers, False)
        self.success = Backdrop(layers, True) if self.seq.clear and not blank else None
        self.base = (
            self.normal.base if self.normal else Image.new("RGB", (W, H), "white")
        )
        self.panel = panel(take, look, layers, blank=blank)
        stats = take.final
        self.values = (
            stats.good,
            stats.ok,
            stats.miss,
            stats.rolls + stats.balloon_hits,
            stats.best,
        )
        self.message = bubble(self.seq, stats, layers, blank=blank)
        self.message_xy = (230, 388) if blank else centre(RESULT["Message"])
        self.rank_frames = SCENE["medals"][int(sequence.rank == 7)]
        self.rank = (
            (layers.get(f"rank{sequence.rank}") or medal(sequence.rank))
            if sequence.rank
            else None
        )
        key = CROWNS.get(stats.grade)
        self.crown = (
            (layers.get(key) or layers.get("multi_" + key) or ui_tile(key, (72, 60)))
            if sequence.clear and key
            else None
        )

    def counter(self, im, key, value, x, y, pitch, age):
        if age < 0:
            return
        score = key == "score_num"
        scale = curve("digit_score" if score else "digit_judge", 25 + age * 60)
        if key in self.layers:
            digits(im, self.layers[key], value, x, y, pitch, scale)
            return
        text = str(value)
        # Keep the digit centres still while each number lands, even at the
        # maximum 1.4x pop. Only the glyphs scale, never the whole line.
        if score and len(text) > 7:
            pitch = 138 / (len(text) - 1)
        for i, ch in enumerate(reversed(text)):
            tile = lettering(ch, 37 if score else 22, WHITE, 3 if score else 2)
            sprite(im, tile, x - i * pitch, y, scale)

    def frame(self, t):
        seq = self.seq
        now = t * self.speed
        since = t - seq.message_at / self.speed
        clear = curve("bg_success", 5 + 60 * since) if self.success else 0
        if clear < 1:
            im = self.normal.draw(t, -1) if self.normal else self.base.copy()
        if clear > 0:
            success = self.success.draw(t, since)
            im = success if clear >= 1 else Image.blend(im, success, clear)
        d = ImageDraw.Draw(im)
        if self.normal:
            for j in range(12):
                size = math.sin(t * 4.7 + j * 2.8)
                if size > 0:
                    star(d, 480 + j * 119 % 483, 103 + j * 83 % 390, 13 * size, WHITE)
        im.paste(self.panel, (0, 0), self.panel)
        if self.reaction is not None and since >= 0:
            bounce = 13 * math.sin(math.pi * min(1, since / 0.42))
            paste(im, self.reaction, 119, 390 - bounce + 2 * math.sin(7 * since))
        elif self.hero:
            dy = 3 * math.sin(t * 6) if "actor_idle" in self.layers else 0
            paste(im, self.hero[int(t * 8) % len(self.hero)], 119, 394 + dy)
        if now >= seq.fade_end:
            x, y, _, h = RESULT["Bar"]
            meter(
                im,
                self.layers,
                round(x),
                round(y + h),
                367.5,
                self.take.clear_at,
                seq.gauge(now),
                t,
                centre(RESULT["Soul"]),
                round(h),
            )
        for j, value in enumerate(self.values):
            x, y = centre(RESULT[f"Judge{j}_0"])
            self.counter(
                im,
                "judge_num",
                value,
                x,
                y,
                x - centre(RESULT["Judge0_1"])[0],
                t - seq.row_at(j) / self.speed,
            )
        x, y = centre(RESULT["ScoreFill0"])
        self.counter(
            im,
            "score_num",
            self.take.final.points,
            x,
            y,
            x - centre(RESULT["ScoreFill1"])[0],
            t - seq.score_at / self.speed,
        )
        for tile, x, y, at, track in (
            (
                self.rank,
                99 if seq.rank == 7 else 90.55,
                253 if seq.rank == 7 else 250.35,
                seq.rank_at,
                "rank",
            ),
            (self.crown, *centre(RESULT["Crown"]), seq.crown_at, "crown"),
            (self.message, *self.message_xy, seq.message_at, "msg"),
        ):
            age = t - at / self.speed
            if tile is None or age < 0:
                continue
            if track == "rank":
                frames = self.rank_frames
                for dx, dy, scale, opacity in frames[
                    min(int(age * 60), len(frames) - 1)
                ]:
                    sprite(im, tile, x + dx, y + dy, scale, opacity)
            else:
                frame = (35 if track == "msg" else 5) + 60 * age
                sprite(im, tile, x, y, curve(track, frame), curve(track, frame, 2))
            if 0.21 < age < 1.25:
                for j in range(6):
                    a = math.tau * j / 6 + 0.35
                    dist = 0.46 + 0.14 * age
                    star(
                        d,
                        x + tile.width * dist * math.cos(a),
                        y + tile.height * dist * math.sin(a),
                        max(0, 7 * math.sin(11 * age + j * 2)),
                        WHITE,
                    )
        if self.normal is None:
            # The 1P card occupies the left half of the stage. With no actors or
            # backdrop, centre it as a unit below the full-width song title.
            top = 76
            im.paste(im.crop((0, top, W // 2, H)), (W // 4, top))
            im.paste(WHITE, (0, top, W // 4, H))
        if now < seq.fade_end:
            im = Image.blend(
                self.base,
                im,
                max(0, (now - CLOCK["FadeInDelay"]) / CLOCK["FadeIn"]),
            )
        return im
