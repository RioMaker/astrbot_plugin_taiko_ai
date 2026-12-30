"""Fixed-name PNG poses, single note icons and PCM cues for a local theme."""

from __future__ import annotations

import math

from PIL import Image, ImageOps

from .chart import Problem

ACTORS = (
    "idle",
    "don",
    "ka",
    "wink",
    "jump",
    "fever",
    "miss",
    "rest",
    "cheer",
    "clear",
    "sad",
    "perfect",
    *(f"roll{i}" for i in range(1, 9)),
    *(f"friend{i}" for i in range(5)),
)
SOUNDS = (
    "don",
    "ka",
    "balloon",
    "break",
    "full",
    "meter",
    "row",
    "complete",
    "passed",
    "failed",
    "combo50",
    *(f"combo{i * 100}" for i in range(1, 15)),
)
FILES = {
    **{
        f"icon{i}": f"Icons/{i:03}.png" for i in (*range(1, 13), *range(17, 32), 33, 34)
    },
    **{f"actor_{name}": f"Actors/{name}.png" for name in ACTORS},
    **{f"cue_{name}": f"Sounds/{name}.wav" for name in SOUNDS},
}
PICTURES = {
    "crown_clear": (17, (72, 60)),
    "crown_fc": (18, (72, 60)),
    "crown_dfc": (19, (72, 60)),
    "良": (23, (60, 36)),
    "可": (24, (60, 36)),
    "不可": (25, (66, 36)),
    **{("course", i): (26 + i, (48, 44)) for i in range(4)},
    ("word", 0): (30, (30, 17)),
    ("word", 3): (31, (30, 17)),
    "burst": (33, (117, 117)),
    "soul": (34, (52, 52)),
}


def picture(path, size, trim=True):
    try:
        with Image.open(path, formats=["PNG"]) as source:
            if source.width * source.height > 4096**2:
                raise ValueError
            tile = source.convert("RGBA")
            box = tile.getbbox()
            if box is None:
                raise ValueError
            if trim:
                tile = tile.crop(box)
            return ImageOps.contain(tile, size, Image.Resampling.LANCZOS)
    except (OSError, ValueError, OverflowError, Image.DecompressionBombError) as exc:
        raise Problem(f"无法加载本地主题的 {path.name}，请核对 PNG 图片。") from exc


def load(paths, layers, *, blank=False):
    for key, (number, size) in PICTURES.items():
        if path := paths.get(f"icon{number}"):
            layers[key] = picture(path, size)

    roll_tiles = all(f"icon{n}" in paths for n in (20, 21, 22))
    for kind, default, alternate, angry in (
        (1, 1, 2, 3),
        (2, 5, 6, 7),
        (3, 2, 1, 3),
        (4, 6, 5, 7),
        (5, 9, 10, 10),
        (6, 10, 9, 10),
        (7, 11, 12, 12),
    ):
        side = 63 if kind in (3, 4, 6) else 43
        size = (side, side)
        for key, number in (
            (kind, default),
            (("alt", kind), alternate),
            (("angry", kind), angry),
        ):
            if path := paths.get(f"icon{number}"):
                layers[key] = picture(path, size, not (kind in (5, 6) and roll_tiles))
        if kind in (5, 6) and roll_tiles:
            # The cap begins at the end timestamp. The left half of 022 is
            # straight tube. 020 is the closed mouth, 009/010 the open faces.
            head, body, tail = (
                picture(paths[f"icon{n}"], size, False) for n in (20, 21, 22)
            )
            if kind == 5:
                if kind in layers:
                    layers["alt", kind] = layers[kind]
                layers[kind] = head
            else:
                layers.setdefault(kind, head)
                layers["alt", kind] = head
            layers["roll", kind] = (
                body,
                tail.crop((tail.width // 2, 0, tail.width, tail.height)),
            )

    for name in ACTORS:
        # "perfect" is the full-combo text banner, not a character pose.
        if blank and name != "perfect":
            continue
        key = "actor_" + name
        path = paths.get(key)
        if path is None:
            continue
        size = (158, 107)
        if name.startswith("friend"):
            side = (175, 156, 156, 139, 139)[int(name[-1])]
            size = (side, side)
        elif name.startswith("roll"):
            size = (164, 148)
        elif name in ("rest", "cheer", "sad"):
            size = (181, 158)
        elif name == "perfect":
            size = (239, 76)
        # All eight roll cels share one canvas and rotation centre.
        layers[key] = picture(path, size, not name.startswith("roll"))
    if "actor_friend3" in layers:
        layers["actor_friend3"] = ImageOps.mirror(layers["actor_friend3"])
    if "actor_idle" in layers:
        layers.setdefault("player", [layers.get("actor_rest", layers["actor_idle"])])


def dance(tile, kind, beat, fever, cache):
    """Keep a fixed foot contact plane and alternate hops with a landing beat."""
    phase = (beat - (0, 0.08, 0.08, 0.16, 0.16)[kind]) % 4
    u = min(1, (phase % 1) / 0.82)
    power = (1, 0.42, 0.72, 0.38)[int(phase)]
    lift = (36 if fever else 22) * power * (4 * u * (1 - u))
    sway = math.sin(math.pi * phase)
    direction = -1 if kind in (1, 4) else 1
    angle = round((11 if fever else 7) * direction * sway)
    key = ("tilt", kind, angle)
    if key not in cache:
        rotated = tile.rotate(angle, Image.Resampling.BICUBIC, expand=True)
        cache[key] = rotated.crop(rotated.getbbox())
    return cache[key], round(8 * direction * sway), round(lift)


def performer(layers, hit, age, beat, fever, missed, done):
    """Choose a pose from chart time only, including when seeking backwards."""
    if missed:
        name = "miss"
    elif done:
        name = "clear"
    elif hit and not hit.note.tap and age < 0.14:
        name = f"roll{math.floor(beat * 6) % 8 + 1}"
    elif fever:
        name = "jump" if beat % 4 < 0.66 else "fever"
    elif hit and age < 0.16:
        name = "ka" if hit.note.kind in (2, 4) else "don"
    elif 3.6 <= beat % 8 < 4:
        name = "wink"
    else:
        name = "idle"
    return layers.get("actor_" + name, layers["actor_idle"])
