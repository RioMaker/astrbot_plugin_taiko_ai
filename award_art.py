"""Load the local score-rank animation and its three companion crowns."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from .chart import Problem
from .local_skin import picture

FILES = {
    "ranks": "ScoreRank.png",
    "crown_clear": "yinguan.png",
    "crown_fc": "jinguan.png",
    "crown_dfc": "hongguan.png",
}
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
RP_FOLDERS = ("astrbot_plugin_rp_taikover", "astrbot_plugin_rp_taikover-master")


def _rank_png(path):
    # The original sheet has a broken optional ICC profile. Omit only this
    # metadata chunk, without altering pixels or relaxing Pillow's global checks.
    data = path.read_bytes()
    pos = 8
    while pos + 12 <= len(data):
        end = pos + 12 + int.from_bytes(data[pos : pos + 4], "big")
        tag = data[pos + 4 : pos + 8]
        if tag == b"IDAT":
            break
        if tag == b"iCCP":
            data = data[:pos] + data[end:]
            break
        pos = end
    return BytesIO(data)


def _ranks(path, existing):
    try:
        with Image.open(_rank_png(path), formats=["PNG"]) as source:
            if source.size != (568, 868):
                raise ValueError
            sheet = source.convert("RGBA")
    except (OSError, ValueError, OverflowError, Image.DecompressionBombError) as exc:
        raise Problem("请检查 ScoreRank.png，应为 568 × 868 的 PNG 图集。") from exc

    layers = {}
    for rank in range(1, 8):
        # A hand-picked medal must keep its own appearance during the sweep.
        if f"rank{rank}" in existing:
            continue
        # Keep the base frame's crop for the whole sweep so the badge stays put.
        y = (rank - 1) * 124
        row = sheet.crop((0, y, 568, y + 124))
        box = row.crop((0, 0, 142, 124)).getbbox()
        if not box:
            continue
        left, top, right, bottom = box
        base = ImageOps.contain(row.crop(box), (88, 82), Image.Resampling.LANCZOS)
        layers[f"rank{rank}"] = base
        frames = []
        for offset in (142, 284, 426):
            frame = row.crop((left + offset, top, right + offset, bottom))
            if not frame.getbbox():
                break
            shine = frame.resize(base.size, Image.Resampling.LANCZOS)
            frames.append(Image.blend(base, shine, 0.65))
        # White has only a resting frame. Incomplete rows stay static too.
        if len(frames) == 3:
            layers["rank_shine", rank] = frames
    return layers


def _read(key, path, existing=()):
    if key == "ranks":
        return _ranks(path, existing)
    return {key: picture(path, (84, 76))}


def load(paths, layers, *, auto):
    """Explicit Icons take priority. A missing optional plugin is harmless."""
    for key, name in FILES.items():
        if path := paths.get("award_" + key):
            layers.update(_read(key, path))
            continue
        if not auto or key in layers or "multi_" + key in layers:
            continue
        for folder in RP_FOLDERS:
            path = PLUGIN_ROOT / folder / "resource" / "image" / name
            try:
                if (
                    not path.is_file()
                    or path.resolve() != path
                    or not 0 < path.stat().st_size <= 2 << 20
                ):
                    continue
                art = _read(key, path, layers)
            except (OSError, RuntimeError, Problem):
                continue
            layers.update(art)
            break
