"""Public OurTaikoNet wardrobe metadata. Binary assets stay in the player's cache."""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

import aiohttp

from .appearance import PLATE_BASE, SLOTS, Wardrobe, available, plate_styles, read_json
from .chart import Problem, text_line
from .library import SITE, read_http, save

TTL = 300
CACHE_LIMIT = 32 << 20
ERRORS = (
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
    OSError,
    RecursionError,
    aiohttp.ClientError,
    asyncio.TimeoutError,
)
EXTENSIONS = {"paint": ("png",), "puchi": ("png", "otanim")}


def guest_parts(catalog, access):
    """Only items that the upstream public dressing room permits to guests."""
    if catalog["version"] != 1 or not isinstance(access["locked"], list):
        raise ValueError
    locked = set()
    for row in access["locked"]:
        if not isinstance(row["part"], str) or type(row["id"]) is not int:
            raise ValueError
        locked.add((row["part"], row["id"]))
    result = {}
    for kind in SLOTS:
        for row in catalog["items"].get(kind, []):
            number = row["id"]
            if type(number) is not int or not 0 <= number <= 2147483647:
                raise ValueError
            if (kind, number) in locked or (
                not number and kind not in ("head", "body")
            ):
                continue
            info = row["file"]
            sha, size = info["sha256"], info["size"]
            if (
                not re.fullmatch("[0-9a-f]{64}", sha)
                or type(size) is not int
                or not 0 < size <= 8 << 20
                or not any(
                    info["path"] == f"3dchara/items/{sha}.{ext}"
                    for ext in EXTENSIONS.get(kind, ("glb",))
                )
            ):
                continue
            names = row.get("name") or {}
            name = next(
                (
                    text_line(names[locale])
                    for locale in ("zh", "zh-CN", "ja", "en")
                    if isinstance(names.get(locale), str) and names[locale].strip()
                ),
                "",
            )
            if not number:
                name = "基础" + SLOTS[kind]
            result.setdefault(kind, {})[str(number)] = {
                "name": name or f"{SLOTS[kind]} {number}",
                "kind": kind,
                "id": number,
                "sha256": sha,
                "size": size,
                "path": info["path"],
            }
    if not result or sum(map(len, result.values())) > 10000:
        raise ValueError
    return result


def plate_files(data):
    """Resolve only the base composition and the selected preset's layers."""
    styles = plate_styles(data)
    files = data["set"]["files"]
    if (
        not styles
        or not isinstance(data["set"]["layout"], dict)
        or not all(
            isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)
            for v in files.values()
        )
    ):
        raise ValueError
    base = {files[k] for k in PLATE_BASE}
    result = {}
    for item in data["parts"]["presets"]:
        key = ("ai:" if item["kind"] == "ai" else "") + item["name"]
        if key in styles:
            layers = [item["layers"].get(k) for k in ("band", "effect", "icon")]
            result[key] = (styles[key], sorted(base | {files[k] for k in layers if k}))
    return result


async def fetch(url, limit):
    return json.loads(await asyncio.wait_for(read_http(SITE + url, limit), timeout=7))


async def get_parts():
    data, access = await asyncio.gather(
        fetch("/don/catalog", 3 << 20), fetch("/don/items", 1 << 20)
    )
    return {"catalog": data, "access": {"locked": access["locked"]}}


async def get_plates():
    layout, parts = await asyncio.gather(
        fetch("/nameplate/set", 1 << 20), fetch("/title/items", 1 << 20)
    )
    return {"set": layout, "parts": {"presets": parts["presets"]}}


class Catalog:
    """One validated metadata pair per refresh, with a disk-backed offline fallback."""

    def __init__(self, path, fetch_pair, parse):
        self.path, self.fetch_pair, self.parse = path, fetch_pair, parse
        self.data = {}
        self.checked = 0
        self.stale = False
        self.lock = asyncio.Lock()

    async def get(self, refresh=False):
        requested = time.monotonic()
        async with self.lock:
            if self.checked >= requested or (
                not refresh
                and self.checked
                and requested - self.checked < (30 if self.stale else TTL)
            ):
                return self.data, self.stale
            if not refresh and not self.checked and self.path.is_file():
                try:
                    self.data = self.parse(read_json(self.path, 4 << 20))
                    age = time.time() - self.path.stat().st_mtime
                    if 0 <= age < TTL:
                        self.checked = requested - age
                        return self.data, False
                except ERRORS:
                    pass
            try:
                incoming = await self.fetch_pair()
                data = self.parse(incoming)
                blob = json.dumps(
                    incoming, ensure_ascii=False, separators=(",", ":")
                ).encode()
                if len(blob) > 4 << 20:
                    raise ValueError
                await asyncio.to_thread(save, self.path, blob)
                self.data, self.stale = data, False
            except ERRORS:
                self.stale = True
                if not self.data:
                    try:
                        self.data = self.parse(read_json(self.path, 4 << 20))
                    except ERRORS:
                        self.data = {}
            self.checked = time.monotonic()
            return self.data, self.stale


class CombinedWardrobe(Wardrobe):
    """The browser only sees ids and labels. All paths come from the trusted client."""

    def __init__(self, config, player):
        try:
            super().__init__(config, player)
        except Problem:
            # An optional read-only mount can disappear independently of the
            # online service. Only fall back to public items in that case.
            super().__init__({}, None)
            self.warnings.append("本机游戏缓存路径不可用。")

    def merge(self, root, costumes, styles, selected=None):
        self.online = root
        self.remote_plates = {}
        items, stale = costumes
        count = 0
        for kind, rows in items.items():
            for key, row in rows.items():
                if selected is not None and selected.get(kind) != key:
                    continue
                sha, size = row["sha256"], row["size"]
                local = self.files.get(kind, {}).get(key)
                saved = available(root, sha, size)
                if not local and self.root and available(self.root, sha, size):
                    local = {k: row[k] for k in ("kind", "id", "sha256", "size")}
                if stale and not (local or saved):
                    continue
                if not local:
                    local = {k: v for k, v in row.items() if k != "name"}
                self.files.setdefault(kind, {})[key] = local
                self.options[kind, key] = {
                    "id": key,
                    "name": row["name"],
                    "cloud": True,
                    "cached": saved or "path" not in local,
                }
                count += 1
        if not ("head" in self.files and "body" in self.files):
            self.files.pop("head", None)
            self.files.pop("body", None)
        if stale:
            self.warnings.append("云端装扮目录暂不可用，当前只列出本机可用项。")
        elif count:
            self.warnings.append(f"云端 {count} 件，选中试穿时按需加载。")
        presets, unavailable = styles
        for key, (label, hashes) in presets.items():
            if key in self.plates or (
                selected is not None and selected.get("plate") != key
            ):
                continue
            cached = all(available(root, h) for h in hashes)
            if unavailable and not cached:
                continue
            self.plates[key] = label
            self.remote_plates[key] = hashes
            self.options["plate", key] = {
                "id": key,
                "name": label,
                "cloud": True,
                "cached": cached,
            }
        return self

    def resolve(self, look):
        job = super().resolve(look)
        job["cacheRoot"] = str(self.root) if self.root else ""
        job["onlineRoot"] = str(self.online)
        if job["plate"] in self.remote_plates:
            job["plateFiles"] = self.remote_plates[job["plate"]]
        return job


class DressingRoom:
    def __init__(self, root, config):
        self.root = Path(root) / "wardrobe"
        self.config = config
        self.parts = Catalog(
            self.root / "guest.json",
            get_parts,
            lambda data: guest_parts(data["catalog"], data["access"]),
        )
        self.plates = Catalog(self.root / "nameplate-set.json", get_plates, plate_files)

    async def list(self, player, refresh=False, *, selected=None):
        if not self.config.get("appearance_cloud", True):
            return await asyncio.to_thread(Wardrobe, self.config, player)

        async def catalog(source, needed):
            return await source.get(refresh) if needed else ({}, False)

        local, parts, styles = await asyncio.gather(
            asyncio.to_thread(CombinedWardrobe, self.config, player),
            catalog(self.parts, selected is None or selected.keys() & SLOTS.keys()),
            catalog(self.plates, selected is None or "plate" in selected),
        )
        return await asyncio.to_thread(local.merge, self.root, parts, styles, selected)

    async def resolve(self, player, look, *, preview=False):
        if not player:
            raise Problem("小咚装扮需要 OurTaikoPlay 录制程序。")
        # Preview the body only. A title style does not download its art until
        # the nameplate is actually drawn during play.
        if preview:
            look = {
                **look,
                "parts": {k: v for k, v in look["parts"].items() if k != "plate"},
            }
        if not look["parts"]:
            return Wardrobe({}, None).resolve(look)
        return (await self.list(player, selected=look["parts"])).resolve(look)

    def trim(self):
        """Only touch files in this plugin's own player cache, never the installed game."""
        used = 0
        base = self.root / "objects"
        files = []
        for p in base.glob("??/*"):
            if (
                p.is_file()
                and p.resolve() == p
                and re.fullmatch("[a-f0-9]{64}", p.name)
                and p.parent.name == p.name[:2]
            ):
                stat = p.stat()
                files.append((stat.st_mtime_ns, p, stat.st_size))
        for _, p, size in sorted(files, reverse=True):
            if used + size > CACHE_LIMIT:
                p.unlink(missing_ok=True)
            else:
                used += size
