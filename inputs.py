"""Files are named by the plugin. User filenames are only used for their suffix."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import shutil
import zipfile
import zlib
from pathlib import Path

import aiohttp
from yarl import URL

from .chart import ALIASES, MAX_TJA, Problem
from .library import AUDIO, MAX_AUDIO
from .ranks import rank_level

LIMITS = {
    ".tja": MAX_TJA,
    ".zip": MAX_TJA + MAX_AUDIO,
    **dict.fromkeys(AUDIO, MAX_AUDIO),
}
KEYS = {
    "段位": "level",
    "ai": "level",
    "等级": "level",
    "水平": "level",
    "实力": "level",
    "level": "level",
    "黄条": "roll",
    "连打": "roll",
    "黄条秒速": "roll",
    "气球秒速": "balloon",
    "roll": "roll",
    "气球": "balloon",
    "balloon": "balloon",
    "难度": "course",
    "course": "course",
    "种子": "seed",
    "seed": "seed",
    "轨道": "side",
    "分支": "route",
    "署名": "credit",
    "主题": "background",
    "背景": "background",
}


def split_command(raw):
    fields = raw.strip().split(maxsplit=1)
    if not fields:
        return "", ""
    return fields[0].lstrip("/").casefold(), fields[1] if len(fields) == 2 else ""


def command(raw, *, has_chart=False):
    tokens = raw.strip().split()[1:]
    args = {}
    title = []
    for token in tokens:
        if token.upper() in ("P1", "P2"):
            args["side"] = token.upper()
        elif re.match(r"^\w+[=＝]", token):
            name, value = re.split("[＝=]", token, 1)
            if name.lower() not in KEYS or not value:
                raise Problem(f"无法识别参数 {name[:20]}，请发送 /ai help。")
            args[KEYS[name.lower()]] = value
        else:
            title.append(token)
    # Only a trailing difficulty is a selector. Keep numbers and words like
    # "Easy" inside a multi-word title intact.
    if title and not title[-1].isdecimal() and title[-1].casefold() in ALIASES:
        args.setdefault("course", title.pop())
    # An explicit level= keeps a leading number or rank in the song title.
    # A lone rank can be the title itself unless a chart was attached.
    if "level" in args:
        if (level := rank_level(args["level"])) is not None:
            args["level"] = f"{level:g}"
    elif title and title[0] == tokens[0]:
        first = title[0].replace("．", ".")
        if (len(title) > 1 or has_chart) and (level := rank_level(first)) is not None:
            args["level"] = f"{level:g}"
            title.pop(0)
        elif (len(title) > 1 or "." in first) and re.fullmatch(
            r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", first
        ):
            args["level"] = first
            title.pop(0)
    args.setdefault("course", "Oni")
    args["song"] = " ".join(title)
    return args


def suffix(name):
    ext = Path(name or "").suffix.lower()
    if ext not in LIMITS:
        raise Problem("请使用 TJA、ZIP 或 OGG、WAV、MP3、FLAC、M4A、AAC、Opus 音频。")
    return ext


def validate(path):
    ext = suffix(path.name)
    if not path.is_file() or not 0 < path.stat().st_size <= LIMITS[ext]:
        raise Problem(f"文件为空或过大，{ext} 上限为 {LIMITS[ext] // 1024**2} MiB。")
    return ext


def unpack(path, folder):
    try:
        with zipfile.ZipFile(path) as z:
            if len(z.infolist()) > 64:
                raise Problem("ZIP 中的文件过多，请只保留谱面和配乐。")
            files = []
            for info in z.infolist():
                name = info.filename.replace("\\", "/")
                if (
                    info.is_dir()
                    or name.startswith("__MACOSX/")
                    or Path(name).name.startswith(".")
                ):
                    continue
                ext = Path(name).suffix.lower()
                if ext not in (*AUDIO, ".tja"):
                    continue
                if (
                    ".." in name.split("/")
                    or name.startswith("/")
                    or info.flag_bits & 1
                ):
                    raise Problem("不接受加密 ZIP 或不安全的文件名。")
                if not 0 < info.file_size <= LIMITS[ext] or len(files) >= 2:
                    raise Problem(
                        "ZIP 应包含一份 TJA（≤4 MiB）和至多一份配乐（≤64 MiB）。"
                    )
                dest = folder / f"bundle-{len(files)}{ext}"
                with z.open(info) as src, dest.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 65536)
                validate(dest)
                files.append(dest)
            if not any(p.suffix == ".tja" for p in files):
                raise Problem("ZIP 内缺少 TJA。")
            return files
    except Problem:
        raise
    except (
        zipfile.BadZipFile,
        RuntimeError,
        OSError,
        ValueError,
        zlib.error,
        EOFError,
    ) as exc:
        raise Problem("请使用未加密的标准 ZIP 谱包。") from exc


def prepare(files, folder):
    if len(files) > 2:
        raise Problem("最多同时提交一份谱面和一份音频。")
    chart = audio = None
    for p in files:
        items = unpack(p, folder) if validate(p) == ".zip" else [p]
        for file in items:
            if file.suffix.lower() == ".tja":
                if chart:
                    raise Problem("只可选择一份谱面。")
                chart = file.read_bytes()
            elif not audio:
                audio = file
            else:
                raise Problem("只可选择一份配乐。")
    return chart, audio


class PublicResolver(aiohttp.ThreadedResolver):
    async def resolve(self, *args, **kwargs):
        addresses = await super().resolve(*args, **kwargs)
        if not addresses or any(
            not ipaddress.ip_address(row["host"]).is_global for row in addresses
        ):
            raise Problem("附件地址无法从公网访问，请通过管理面板上传。")
        return addresses


async def get_attachment(component, folder, index):
    ext = suffix(component.name)
    path = folder / f"attachment-{index}{ext}"
    try:
        location = await component.get_file(allow_return_url=True)
        if location.startswith(("https://", "http://")):
            url = URL(location)
            if url.user or url.password or not url.host:
                raise Problem("附件地址异常。")
            try:
                address = ipaddress.ip_address(url.host)
            except ValueError:
                address = None
            if address and not address.is_global:
                raise Problem("附件链接是内部地址，请通过管理面板上传。")
            connector = aiohttp.TCPConnector(resolver=PublicResolver())
            async with (
                aiohttp.ClientSession(
                    connector=connector, timeout=aiohttp.ClientTimeout(total=75)
                ) as session,
                session.get(url, allow_redirects=False) as res,
            ):
                if res.status != 200:
                    raise Problem("附件链接已失效，请重新发送。")
                with path.open("wb") as f:
                    async for data in res.content.iter_chunked(65536):
                        if f.tell() + len(data) > LIMITS[ext]:
                            raise Problem(
                                "附件过大，请使用 4 MiB 以内的谱面和 64 MiB 以内的配乐。"
                            )
                        f.write(data)
        else:
            local = Path(location)
            if (
                not local.is_absolute()
                or not local.is_file()
                or local.stat().st_size > LIMITS[ext]
            ):
                raise Problem("无法读取聊天附件，请重新上传或使用管理面板。")
            # Do not change or remove the adapter's file.
            await asyncio.to_thread(shutil.copyfile, local, path)
        validate(path)
        return path
    except Problem:
        raise
    except (aiohttp.ClientError, TimeoutError, OSError, ValueError, TypeError) as exc:
        raise Problem("附件读取失败，请重新发送文件。") from exc
