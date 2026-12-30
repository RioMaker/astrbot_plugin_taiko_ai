"""Validate native looks and discover the read-only local wardrobe."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .chart import Problem

COLORS = ["#68BFC0", "#F94728", "#F9F0E1"]
SLOTS = {
    "cos": "套装",
    "head": "头部",
    "body": "身体",
    "puchi": "伙伴",
    "paint": "脸妆",
    "background": "背景",
}
# NameplateLayers.Make uses the neutral band as a stencil even when
# the selected style has a different band. Capture players have no dan.
PLATE_BASE = {
    "composition/plates",
    "composition/blank",
    "composition/badges",
    "band/lumen-title-wood",
}
PLATES = {"wood": "木纹", "gold": "金色", "purple": "紫色", "rainbow": "彩虹"}


def plain(value, label, limit):
    if (
        not isinstance(value, str)
        or len(value) > limit
        or any(ch in "<>" or not ch.isprintable() for ch in value)
    ):
        raise Problem(f"{label}限 {limit} 字，请用不含尖括号和换行的纯文本。")
    return value.strip()


def normalize(obj):
    if not isinstance(obj, dict) or obj.keys() - {"colors", "name", "title", "parts"}:
        raise Problem("请检查装扮参数。")
    colors = obj.get("colors", COLORS)
    if (
        not isinstance(colors, list)
        or len(colors) != 3
        or not all(
            isinstance(c, str) and re.fullmatch("#[0-9A-Fa-f]{6}", c) for c in colors
        )
    ):
        raise Problem("请设置三种有效的六位颜色。")
    parts = obj.get("parts", {})
    if (
        not isinstance(parts, dict)
        or parts.keys() - SLOTS.keys() - {"plate"}
        or not all(isinstance(v, str) and len(v) <= 68 for v in parts.values())
    ):
        raise Problem("请从装扮目录中选择。")
    parts = {k: v for k, v in parts.items() if v}
    if ("head" in parts) != ("body" in parts) or "cos" in parts and "head" in parts:
        raise Problem("头部与身体需要配套，不能和套装同时使用。")
    return {
        "name": plain(obj.get("name", ""), "名称", 12),
        "title": plain(obj.get("title", "TaikoLab"), "称号", 20),
        "colors": [c.upper() for c in colors],
        "parts": parts,
    }


def cache_root(config, player):
    # Read only the original application's public cosmetic manifests. Never
    # inspect account.dat, player.json, scores or the user's authentication.
    custom = str(config.get("appearance_cache", "")).strip()
    if custom:
        root = Path(custom).expanduser()
        if not root.is_absolute() or not root.is_dir():
            raise Problem("请检查装扮缓存目录，应为本机 cache/fanmade 的绝对路径。")
        return root.resolve()
    if player and player.parent.name == "MacOS":
        data = (player.parent.parent / "Resources/Data/data.unity3d").resolve()
        if len(data.parents) > 3 and data.parents[3].name == "OurTaikoPlay.app":
            return data.parents[3] / "cache/fanmade"
    return None


def read_json(path, limit):
    if path.is_symlink() or not path.is_file():
        return {}
    if path.stat().st_size > limit:
        raise ValueError
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise TypeError
    return data


def current(root):
    try:
        return normalize(read_json(root / "appearance.json", 8192))
    except (ValueError, TypeError, OSError, RecursionError):
        return normalize({})


def available(root, digest, size=None):
    if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
        return False
    file = root / "objects" / digest[:2] / digest
    if not file.is_file() or file.resolve() != file:
        return False
    length = file.stat().st_size
    return 0 < length <= 64 << 20 and (size is None or length == size)


def plate_styles(data, root=None):
    if not data or data["set"]["version"] != 1:
        return {}
    hashes = data["set"]["files"]
    if not isinstance(hashes, dict) or len(hashes) > 4096:
        raise ValueError
    valid = {
        key for key, value in hashes.items() if (root is None or available(root, value))
    }
    if "composition/plates" not in valid or (PLATE_BASE & hashes.keys()) - valid:
        return {}
    result = {}
    for entry in data["parts"]["presets"]:
        name, kind, layers = entry["name"], entry["kind"], entry["layers"]
        if kind not in ("ai", "player") or not re.fullmatch(
            "[a-z0-9][a-z0-9_.-]{0,63}", name
        ):
            continue
        if not layers.get("band") or any(
            layers.get(k) and layers[k] not in valid for k in ("band", "effect", "icon")
        ):
            continue
        label = PLATES.get(name, name)
        if kind == "ai":
            result["ai:" + name] = "AI · " + label
        else:
            result[name] = label
    return result


def plates(root):
    return plate_styles(read_json(root / "nameplate-set.json", 2 << 20), root)


def outfits(root):
    result = {}
    # Only the assets of locally available looks. Do not expose account keys.
    for entry in read_json(root / "don-looks.json", 4 << 20).values():
        for file in entry.get("files", []):
            kind, number = file["kind"], file["id"]
            size, digest = file["size"], file["sha256"]
            if (
                kind not in SLOTS
                or type(number) is not int
                or not 0 <= number <= 2147483647
                or (not number and kind not in {"head", "body"})
                or type(size) is not int
                or not available(root, digest, size)
            ):
                continue
            result.setdefault(kind, {})[str(number)] = {
                "kind": kind,
                "id": number,
                "size": size,
                "sha256": digest,
            }
    if not ("head" in result and "body" in result):
        result.pop("head", None)
        result.pop("body", None)
    return result


class Wardrobe:
    def __init__(self, config, player):
        self.root = cache_root(config, player)
        self.plates = {}
        self.files = {}
        self.warnings = []
        self.options = {}
        if self.root:
            for field, load, label in (
                ("plates", plates, "称号"),
                ("files", outfits, "装扮"),
            ):
                try:
                    setattr(self, field, load(self.root))
                except (
                    ValueError,
                    KeyError,
                    OSError,
                    TypeError,
                    AttributeError,
                    RecursionError,
                ):
                    self.warnings.append(f"{label}缓存读取失败。")

    def public(self, look):
        groups = []
        if self.plates:
            groups.append(
                {
                    "key": "plate",
                    "label": "称号样式",
                    "options": [
                        {"id": "", "name": "默认文字"},
                        *(
                            self.options.get(("plate", key), {"id": key, "name": text})
                            for key, text in self.plates.items()
                        ),
                    ],
                }
            )
        for key, label in SLOTS.items():
            if key in self.files:
                groups.append(
                    {
                        "key": key,
                        "label": label,
                        "options": [
                            {"id": "", "name": "默认"},
                            *(
                                self.options.get(
                                    (key, i), {"id": i, "name": f"{label} {i}"}
                                )
                                for i in sorted(self.files[key], key=int)
                            ),
                        ],
                    }
                )
        hints = list(self.warnings)
        if not self.files:
            hints.append("当前可调基础款三色。")
        if not self.plates:
            hints.append("未找到称号样式，可自定义文字。")
        try:
            self.resolve(look)
        except Problem:
            hints.insert(0, "保存的装扮已缺失，请重新选择后保存。")
        return {"appearance": look, "groups": groups, "hint": "".join(hints)}

    def resolve(self, look):
        parts = look["parts"]
        plate = parts.get("plate", "")
        if plate and plate not in self.plates:
            raise Problem("称号样式不可用，请重新读取装扮或使用默认文字。")
        try:
            files = [self.files[k][v] for k, v in parts.items() if k != "plate"]
        except KeyError:
            raise Problem("装扮不可用，请重新读取或恢复默认。") from None
        return {
            "name": look["name"],
            "title": look["title"],
            "colors": look["colors"],
            "plate": plate,
            "cacheRoot": str(self.root) if parts else "",
            "files": files,
        }


def for_player(config, player, look):
    if look == normalize({}):
        return None  # Older recorders can still run unmodified jobs.
    if not player:
        raise Problem("自定义装扮需要 OurTaikoPlay 录制程序。")
    return Wardrobe(config, player).resolve(look)
