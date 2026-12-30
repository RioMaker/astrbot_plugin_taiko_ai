"""Read optional, admin-mounted OurTaikoPlay assets without a game installation."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

from . import award_art, local_skin, tja_art
from .chart import Problem
from .single import PLAY, RESULT
from .stage import W

BUNDLED = Path(__file__).resolve().parent / "assets" / "ourtaiko"
TJA_PLUGIN = Path(__file__).resolve().parents[1] / "astrbot_plugin_tja_generator"

# Source sheet coordinates are in the 1920 x 1080 design space.
STRIPS = {
    "score": ("game/lane/score_number", 56, 64, 10),
    "combo": ("game/combo/counter", 64, 80, 10),
    "combo_silver": ("game/combo/counter_100", 64, 80, 10),
    "combo_gold": ("game/combo/counter_gold", 64, 80, 10),
    "judge_num": ("result/score/judge_num", 36, 48, 10),
    "score_num": ("result/score/score_num", 64, 82, 20),
    "difficulty": ("result/score/difficulty", 320, 96, 5),
}
PICTURES = {
    "judge_panel": ("game/judge_counter/panel", (64, 64)),
    "judge_bar": ("game/judge_counter/bar", (68, 34)),
    "rate_dot": ("game/judge_counter/rate_dot", (22, 64)),
    "rate_percent": ("game/judge_counter/rate_percent", (46, 64)),
    # Project-drawn assets from OurTaikoPlay. Keep their names separate from
    # the stage, costume and result files so explicit theme layers take priority.
    "room": ("multi/room_bg", (960, 540)),
    **{f"stamp{i}": (f"multi/stamps/{i}", (160, 160)) for i in (0, 1, 2, 3, 5, 9, 12)},
    **{f"rating_{k}": (f"rating/{k}", (160, 160)) for k in ("good", "bad")},
    **{
        f"multi_crown_{k}": (f"multi/crown_{k}", (80, 65))
        for k in ("clear", "fc", "dfc")
    },
    **{
        key: (f"game/hit_effect/judge_{src}", (72, 40))
        for key, src in (("良", "good"), ("可", "ok"), ("不可", "bad"))
    },
    "lane": ("game/lane/lane_background", (711, 132)),
    "cover": ("game/lane/1p_lane_cover", (249, 132)),
    "score_cover": ("game/lane/lane_score_cover", (152, 26)),
    "drum_don": ("game/lane/drum_don", (138, 152)),
    "drum_kat": ("game/lane/drum_kat", (138, 152)),
    "caption": ("game/combo/combo_ja", (80, 20)),
    "caption_gold": ("game/combo/combo_100_ja", (80, 20)),
    "soul": ("game/gauge/tamashii", (44, 44)),
    "soul_dark": ("game/gauge/tamashii_dark", (44, 44)),
    "board": ("result/score/overlay/0", (452, 424)),
    "don_back": ("result/bottom/chara_0/0", (423, 178)),
    "result_header": ("result/background/bg_header", (960, 88)),
    "sky": ("result/background/background_1p", (480, 540)),
    "sky_clear": ("result/background/bg_sky_clear", (480, 540)),
    "score_label": ("result/score/score_shinuchi_ja", (210, 24)),
    **{
        f"rank{i}": (f"game/rank_result_anim/s{72 + 2 * i}", (104, 104))
        for i in range(1, 8)
    },
    **{f"message{i}": (f"result/crown/message/{i}", (260, 170)) for i in range(4)},
    **{
        f"crown_{k}": (f"result/crown/crown_{k}", (84, 84))
        for k in ("clear", "fc", "dfc")
    },
    **{
        f"cloud{suffix}{i}": (f"result/background/bg_cloud_{suffix}{i}", (480, 170))
        for i in range(8)
        for suffix in ("", "clear_")
    },
}

# All names are fixed. Neither chat, the dashboard nor TJA directives can
# select a host path or request a download.
FILES = {
    **local_skin.FILES,
    **{"award_" + key: "Icons/" + name for key, name in award_art.FILES.items()},
    **{
        key: "Art/" + value[0] + ".png" for key, value in {**STRIPS, **PICTURES}.items()
    },
    "inflation": "Art/game/balloon/pop.png",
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
    blank: bool = False
    auto_awards: bool = False

    def set_background(self, value):
        if value not in ("默认", "空白"):
            raise Problem("背景主题可选「默认」或「空白」。")
        self.blank = value == "空白"

    @classmethod
    def read(cls, config, *, data_dir=None):
        custom = str(config.get("theme_dir", "")).strip()
        tja = str(config.get("tja_assets_dir") or "").strip()
        try:
            base = Path(custom).expanduser() if custom else BUNDLED
            # AstrBot replaces the plugin directory on ZIP updates. A local
            # theme in the plugin's own data volume survives that replacement.
            if not custom and data_dir is not None:
                saved = Path(data_dir) / "Taiko-Local"
                if saved.is_dir() and not saved.is_symlink():
                    base = saved
            theme = cls._from_folder(base) if custom or base.is_dir() else cls()
            if tja == "auto":
                source = TJA_PLUGIN / "assets"
                # Automatic discovery never replaces a hand-picked note skin or kit.
                if (
                    not {"atlas", "badge", "target", "difficulty"}.intersection(
                        theme.paths
                    )
                    and not any(key.startswith("icon") for key in theme.paths)
                    and (source / tja_art.FILES["tja_disc"]).is_file()
                ):
                    theme.paths = cls._from_folder(source, tja=True).paths | theme.paths
            elif tja:
                theme.paths.update(
                    cls._from_folder(Path(tja).expanduser(), tja=True).paths
                )
            theme.set_background(config.get("background", "默认"))
            theme.auto_awards = config.get("use_rp_awards", True) is True
            return theme
        except (OSError, RuntimeError) as exc:
            raise Problem("无法读取轻量主题素材，请检查目录路径和读取权限。") from exc

    @classmethod
    def _from_folder(cls, root, *, tja=False):
        if not root.is_absolute() or not root.is_dir():
            raise Problem("请填写轻量主题素材目录的绝对路径，或留空使用内置祭典画面。")
        root = root.resolve()
        if tja:
            if (root / "assets").is_dir():
                root = root / "assets"
        elif (root / "Assets/OurTaiko").is_dir():
            root = root / "Assets/OurTaiko"
        paths = {}
        files = tja_art.FILES if tja else FILES
        for key, name in files.items():
            path = root / name
            if not path.is_file():
                continue
            if (
                path.resolve() != path
                or not 0
                < path.stat().st_size
                <= (2 if path.suffix in (".ogg", ".wav") else 16) << 20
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
                ".wav": b"RIFF",
                ".ttf": b"\x00\x01\x00\x00",
            }
            if not head.startswith(magic[path.suffix]):
                raise Problem(f"轻量主题素材格式不正确，请检查 {name}。")
            paths[key] = path
        if tja:
            if "tja_disc" not in paths:
                raise Problem(
                    "未找到 TJA 音符底图，请指定太鼓谱面生成器或其 assets 目录。"
                )
            if ("don" in paths) != ("ka" in paths):
                raise Problem("TJA 鼓声需同时提供 hit-sounds/don.wav 和 ka.wav。")
            return cls(paths)
        if (
            not paths
            and (root.parent / "Scenes/Play/Play.Single.unity").is_file()
            and (root.parent / "Scenes/Result/Result.Enso.unity").is_file()
        ):
            # A source-only checkout can still use the bundled layout and curves.
            return cls()
        if not paths:
            raise Problem(
                "未找到可用的主题文件。Git LFS 指针不能用作素材，请换用完整素材或留空。"
            )
        if ("don" in paths) != ("ka" in paths):
            raise Problem("轻量主题的鼓声需同时提供 Audio/don.ogg 和 Audio/ka.ogg。")
        if ("cue_don" in paths) != ("cue_ka" in paths):
            raise Problem("本地主题鼓声需同时提供 Sounds/don.wav 和 ka.wav。")
        if "cue_don" in paths:
            paths.update(don=paths["cue_don"], ka=paths["cue_ka"])
        return cls(paths)

    @property
    def title(self):
        """Describe the selected skin without exposing a host path to clients."""
        if "tja_disc" in self.paths:
            return "本地角色 · TJA 音符" if "actor_idle" in self.paths else "TJA 音符"
        if "actor_idle" in self.paths and "icon1" in self.paths:
            return "本地祭典"
        return "自备主题" if self.paths else "内置祭典"

    @property
    def sound(self):
        if "cue_don" in self.paths and self.paths.get("don") == self.paths["cue_don"]:
            return "本地主题鼓声"
        if "don" in self.paths and self.paths["don"].suffix == ".wav":
            return "TJA 咚咔采样"
        return "主题鼓声" if "don" in self.paths else "合成鼓声"

    def load(self, clear):
        """Decode only once per job. Keep only the reduced layers and tiles."""
        layers = {}
        for key, size in (
            *((key, size) for key, (_, size) in PICTURES.items()),
            *((key, None) for key in STRIPS),
            ("inflation", None),
            ("header", tuple(map(round, PLAY["StageUpper"][2:]))),
            ("scene", tuple(map(round, PLAY["StageLower"][2:]))),
            ("clear", (W, 270)),
            ("footer", (W, 270)),
            ("player", (170, 142)),
            *(
                (f"dancer{i}", (side, side))
                for i, side in enumerate((224, 206, 192, 171, 171))
            ),
            ("moji", None),
            ("badge", None),
            ("drum", (138, 152)),
            ("target", (108, 108)),
            ("fuji", (668, 400)),
            ("fuji_clear", tuple(map(round, RESULT["Fuji"][2:]))),
            ("atlas", None),
        ):
            if self.blank and (
                key
                in (
                    "header",
                    "scene",
                    "clear",
                    "footer",
                    "room",
                    "player",
                    "result_header",
                    "don_back",
                )
                or key.startswith(
                    ("sky", "fuji", "cloud", "dancer", "stamp", "rating_")
                )
            ):
                continue
            if "tja_disc" in self.paths and key in ("atlas", "target"):
                continue
            if not clear and (
                key in ("fuji_clear", "sky_clear") or key.startswith("cloudclear_")
            ):
                continue
            path = self.paths.get(key + "_png") or self.paths.get(key)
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
                    if size is None:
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
                    elif key.startswith("cloud"):
                        # Preserve the authored lengths of the eight cloud strips.
                        layers[key] = source.convert("RGBA").resize(
                            (
                                min(size[0], max(1, source.width // 2)),
                                min(size[1], max(1, source.height // 2)),
                            ),
                            Image.Resampling.LANCZOS,
                        )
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
        local_skin.load(self.paths, layers, blank=self.blank)
        award_art.load(self.paths, layers, auto=self.auto_awards)
        if "tja_disc" in self.paths:
            tja_art.load(self.paths, layers)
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

    if key in STRIPS:
        _, w, h, n = STRIPS[key]
        layers[key] = [tile(i * w, 0, w, h) for i in range(n)]
    elif key == "inflation":
        layers[key] = [
            tile(i % 3 * 384, (2 - i // 3) * 360, 384, 360) for i in range(8)
        ]
    elif key == "moji":
        layers[key] = [tile(0, (11 - i) * 48, 256, 48) for i in range(12)]
    elif key == "badge":
        layers[key] = [tile(0, (6 - i) * 96, 132, 96) for i in range(5)]
    else:
        for kind in (1, 2, 3, 4, 5, 6, 7, 9):
            y = (12 - kind) * 192
            layers[kind] = tile(0, y, 192, 192)
            if source.width >= 384 and kind <= 7:
                frame = tile(192, y, 192, 192)
                if frame.getbbox():
                    layers["alt", kind] = frame
            if source.width >= 576 and kind in (1, 2, 5, 7):
                angry = tile(384, y, 192, 192)
                if angry.getbbox():
                    layers["angry", kind] = angry
        for kind, body_x, tail_y, width in ((5, 0, 192, 80), (6, 72, 0, 120)):
            body, tail = tile(body_x, 768, 72, 192), tile(0, tail_y, width, 192)
            if body.getbbox() and tail.getbbox():
                layers["roll", kind] = (body, tail)
        tail = tile(0, 384, 192, 192)
        if tail.getbbox():
            layers["balloon_tail"] = tail
