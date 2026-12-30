"""Read optional, admin-mounted OurTaikoPlay assets without a game installation."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

from .chart import Problem
from .stage import W

BUNDLED = Path(__file__).resolve().parent / "assets" / "ourtaiko"

# All names are fixed. Neither chat, the dashboard nor TJA directives can
# select a host path or request a download.
FILES = {
    "atlas": "Art/game/notes/notes_atlas.png",
    "moji": "Art/game/notes/moji.png",
    "badge": "Art/game/lane/lane_difficulty.png",
    "drum": "Art/game/lane/drum.png",
    "target": "Art/game/lane/lane_hit_circle.png",
    "fuji": "Art/result/background/bg_fuji.png",
    "fuji_clear": "Art/result/background/bg_fuji_clear.png",
    "header": "Resources/Stage/header/common_0.otanim",
    "scene": "Resources/Stage/scene/common_0.otanim",
    "footer": "Resources/Stage/footer/common_0.otanim",
    "clear": "Resources/Stage/clear/common_0.otanim",
    "player": "player.png",
    **{f"dancer{i}": f"dancers/{i}.png" for i in range(5)},
    "header_png": "header.png",
    "scene_png": "scene.png",
    "clear_png": "clear.png",
    "footer_png": "footer.png",
    "don": "Audio/don.ogg",
    "ka": "Audio/ka.ogg",
}


@dataclass
class Theme:
    paths: dict[str, Path] = field(default_factory=dict)

    @classmethod
    def read(cls, config):
        custom = str(config.get("theme_dir", "")).strip()
        try:
            if not custom:
                if not BUNDLED.is_dir():
                    return cls()
                return cls._from_folder(BUNDLED)
            return cls._from_folder(Path(custom).expanduser())
        except (OSError, RuntimeError) as exc:
            raise Problem("无法读取轻量主题素材，请检查目录路径和读取权限。") from exc

    @classmethod
    def _from_folder(cls, root):
        if not root.is_absolute() or not root.is_dir():
            raise Problem("请填写轻量主题素材目录的绝对路径，或留空使用内置祭典画面。")
        root = root.resolve()
        if (root / "Assets/OurTaiko").is_dir():
            root = root / "Assets/OurTaiko"
        paths = {}
        for key, name in FILES.items():
            path = root / name
            if not path.is_file():
                continue
            if (
                path.resolve() != path
                or not 0
                < path.stat().st_size
                <= (2 if key in ("don", "ka") else 16) << 20
            ):
                raise Problem(f"请检查主题素材 {name} 的大小与路径。")
            with path.open("rb") as stream:
                head = stream.read(48)
            if head.startswith(b"version https://git-lfs"):
                continue
            magic = {
                ".png": b"\x89PNG\r\n\x1a\n",
                ".otanim": b"OTAN\x01\x00",
                ".ogg": b"OggS",
            }
            if not head.startswith(magic[path.suffix]):
                raise Problem(f"轻量主题素材格式不正确，请检查 {name}。")
            paths[key] = path
        if not paths:
            raise Problem(
                "未找到可用的主题文件。Git LFS 指针不能用作素材，请换用完整素材或留空。"
            )
        if ("don" in paths) != ("ka" in paths):
            raise Problem("轻量主题的鼓声需同时提供 Audio/don.ogg 和 Audio/ka.ogg。")
        return cls(paths)

    @property
    def sound(self):
        return "主题鼓声" if "don" in self.paths else "合成鼓声"

    def load(self, clear):
        """Decode only once per job. Keep only the reduced layers and tiles."""
        layers = {}
        for key, size in (
            ("header", (W, 138)),
            ("scene", (W, 270)),
            ("clear", (W, 270)),
            ("footer", (W, 270)),
            ("player", (170, 142)),
            *(
                (f"dancer{i}", (side, side))
                for i, side in enumerate((224, 206, 192, 171, 171))
            ),
            ("moji", None),
            ("badge", None),
            ("drum", (82, 94)),
            ("target", (64, 64)),
            ("fuji", (478, 334)),
            ("atlas", None),
        ):
            path = self.paths.get("fuji_clear") if key == "fuji" and clear else None
            path = path or self.paths.get(key + "_png") or self.paths.get(key)
            if not path:
                continue
            try:
                if path.suffix == ".otanim":
                    from .otanim import backdrop

                    prefixes = ("clear", "top") if key == "clear" else ("normal", "top")
                    layers[key] = backdrop(path.read_bytes(), size, prefixes)
                    continue
                with Image.open(path, formats=["PNG"]) as source:
                    if source.width * source.height > 4096**2:
                        raise ValueError
                    if key in ("atlas", "moji", "badge"):
                        _sheet(layers, key, source)
                    elif key == "player" or key.startswith("dancer"):
                        # One transparent portrait or eight square poses in one row.
                        frames = 8 if source.width == 8 * source.height else 1
                        width = source.width // frames
                        layers[key] = [
                            ImageOps.contain(
                                source.crop(
                                    (i * width, 0, (i + 1) * width, source.height)
                                ).convert("RGBA"),
                                size,
                                Image.Resampling.LANCZOS,
                            )
                            for i in range(frames)
                        ]
                    else:
                        layers[key] = ImageOps.contain(
                            source.convert("RGBA"), size, Image.Resampling.LANCZOS
                        )
            except (
                OSError,
                ValueError,
                KeyError,
                OverflowError,
                struct.error,
                zlib.error,
                Image.DecompressionBombError,
            ) as exc:
                raise Problem(
                    f"无法加载轻量主题的 {path.name}，请核对素材或清空主题目录设置。"
                ) from exc
        return layers


def _sheet(layers, key, source):
    """Use the source sheet's bottom-left coordinate system, at 1/2 scale."""

    def tile(x, y, w, h):
        top = source.height - y - h
        if top < 0 or x + w > source.width:
            raise ValueError("truncated sprite sheet")
        return (
            source.crop((x, top, x + w, top + h))
            .convert("RGBA")
            .resize((w // 2, h // 2), Image.Resampling.LANCZOS)
        )

    if key == "moji":
        layers[key] = [tile(0, (11 - i) * 48, 256, 48) for i in range(12)]
    elif key == "badge":
        layers[key] = [tile(0, (6 - i) * 96, 132, 96) for i in range(5)]
    else:
        for kind in (1, 2, 3, 4, 5, 6, 7, 9):
            y = (12 - kind) * 192
            layers[kind] = tile(0, y, 192, 192)
            if source.width >= 384 and kind <= 4:
                frame = tile(192, y, 192, 192)
                if frame.getbbox():
                    layers["alt", kind] = frame
