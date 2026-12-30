from __future__ import annotations

import asyncio
import base64
import json
import uuid
from dataclasses import asdict
from functools import wraps

import astrbot.api.message_components as Comp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star, StarTools
from astrbot.api.web import error_response, file_response, json_response, request

from .appearance import normalize
from .chart import Problem
from .inputs import LIMITS, command, suffix, validate
from .library import save
from .ourtaiko import player_path
from .performance import Profile
from .service import UPLOAD_CACHE, Studio
from .songbook import AXES, SongBook
from .songcard import render_card

NAME = "astrbot_plugin_taiko_ai"
HELP = """太鼓 AI 演奏
/太鼓搜 关键词 [页=2]
/太鼓查 歌名或编号 [难度]，例如 /太鼓查 O1748 里
/太鼓随机 鬼 10
/太鼓演奏 歌名或编号 鬼 段位=8.5 黄条=25 气球=30
/太鼓演奏 示例 段位=15.5
引用 TJA 或含 TJA 和配乐的 ZIP 发送 /太鼓演奏 段位=8
引用 OGG、MP3 等音频点歌时可加 署名=作者·曲名。无配乐时输出纯鼓声。
段位 0–15.5，黄条和气球各 0–60 击/秒。可加 种子=411、分支=M 或 P2。"""
CHUNK = 768 * 1024


def page_api(fn):
    @wraps(fn)
    async def wrapped(self):
        try:
            return await fn(self)
        except Problem as exc:
            return error_response(str(exc))
        except Exception:  # noqa: BLE001
            logger.exception("太鼓演奏面板请求失败")
            return error_response("操作失败，请查看 AstrBot 日志。", status_code=500)

    return wrapped


def owner():
    return "page:" + str(request.username or "")


def files_from(event):
    result = []
    for part in event.get_messages():
        if isinstance(part, Comp.File):
            result.append(part)
        if isinstance(part, Comp.Reply):
            result.extend(x for x in part.chain or [] if isinstance(x, Comp.File))
    return result


def chunk(path, offset):
    with path.open("rb") as stream:
        stream.seek(offset)
        return base64.b64encode(stream.read(CHUNK)).decode("ascii")


class TaikoAI(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.studio = Studio(StarTools.get_data_dir(NAME), config)
        self.songbook = SongBook()
        self.upload_lock = asyncio.Lock()
        self.appearance_lock = asyncio.Lock()
        context.register_web_api(
            f"/{NAME}/appearance",
            self.appearance,
            ["GET", "POST"],
            "读取或保存小咚装扮",
        )
        for action, method, description in (
            ("defaults", "GET", "读取默认演奏参数"),
            ("appearance_preview", "POST", "预览当前小咚装扮"),
            ("search", "GET", "查询 OurTaiko 曲库"),
            ("upload", "POST", "临时上传谱面或配乐"),
            ("play", "POST", "生成演奏视频"),
            ("status", "GET", "查看演奏进度与成绩"),
            ("cancel", "POST", "取消演奏"),
            ("preview", "GET", "分段读取演奏预览"),
            ("download", "GET", "下载演奏视频"),
        ):
            context.register_web_api(
                f"/{NAME}/{action}", getattr(self, action), [method], description
            )

    async def initialize(self):
        self.studio.start_cleanup()

    async def terminate(self):
        await self.studio.close()

    async def _song_reply(self, event, mode):
        fields = event.message_str.strip().split(maxsplit=1)
        args = fields[1] if len(fields) == 2 else ""
        try:
            if mode == "random":
                result = await self.songbook.pick(args)
            else:
                result = await self.songbook.lookup(args, details=mode == "info")
        except Problem as exc:
            return event.plain_result(str(exc))
        if not result.track:
            return event.plain_result(result.message)
        try:
            async with self.songbook.render_lock:
                image = await asyncio.to_thread(
                    render_card, result.track, result.selected
                )
            return event.chain_result(
                [Comp.Image.fromBytes(image), Comp.Plain("\n" + result.message)]
            )
        except (OSError, ValueError, RuntimeError):
            logger.exception("曲目卡绘制失败，改发文字详情")
            track = result.track
            lines = [
                result.message,
                f"BPM {track.bpm} · {track.duration} · {track.category}",
            ]
            values = result.selected.rating.values
            if values:
                lines.append(
                    "  ".join(f"{name} {v:.2f}" for (_, name), v in zip(AXES, values))
                )
            return event.plain_result("\n".join(lines))

    @filter.command("太鼓搜", alias={"太鼓搜歌", "taikosearch"})
    async def cmd_search(self, event: AstrMessageEvent):
        """按歌名或曲号分页搜索官方和自制曲库。"""
        try:
            yield await self._song_reply(event, "search")
        finally:
            event.stop_event()

    @filter.command("太鼓查", alias={"太鼓查歌", "taikoinfo"})
    async def cmd_info(self, event: AstrMessageEvent):
        """查询指定难度的曲目信息卡与五维雷达图，如 /太鼓查 O1748 里。"""
        try:
            yield await self._song_reply(event, "info")
        finally:
            event.stop_event()

    @filter.command("太鼓随机", alias={"taikorandom"})
    async def cmd_random(self, event: AstrMessageEvent):
        """按难度和星级随机抽取曲目，如 /太鼓随机 鬼 10。"""
        try:
            yield await self._song_reply(event, "random")
        finally:
            event.stop_event()

    @filter.command("太鼓演奏", alias={"taikoai", "太鼓AI"})
    async def cmd_play(self, event: AstrMessageEvent):
        """指定曲目或引用谱面生成 AI 演奏视频，发送 /太鼓演奏 查看用法。"""
        try:
            args = command(event.message_str)
            files = files_from(event)
            if args["song"] in ("帮助", "help") or not args["song"] and not files:
                yield event.plain_result(HELP)
                return
            _, job = self.studio.start("chat", args, files)
            yield event.plain_result("已开始准备太鼓演奏，完成后会发送视频和成绩。")
            await asyncio.shield(job.task)
            if job.error:
                raise Problem(job.error)
            report = job.report
            try:
                await event.send(
                    MessageChain([Comp.Video.fromFileSystem(str(job.path))])
                )
            except Exception:  # noqa: BLE001
                data = await asyncio.to_thread(
                    lambda: base64.b64encode(job.path.read_bytes()).decode("ascii")
                )
                try:
                    await event.send(MessageChain([Comp.Video.fromBase64(data)]))
                except Exception:  # noqa: BLE001
                    logger.exception("发送演奏视频失败")
                    report += "\n平台未能接收视频，可在管理面板生成并下载 MP4。"
            yield event.plain_result(report)
        except Problem as exc:
            yield event.plain_result(str(exc))
        except Exception:  # noqa: BLE001
            logger.exception("太鼓演奏请求失败")
            yield event.plain_result("演奏请求失败，请检查配置和日志。")
        finally:
            # AstrBot closes the generator on the first yield after stop_event().
            event.stop_event()

    @page_api
    async def defaults(self):
        cfg = self.studio.config
        warning = ""
        try:
            player_path(cfg, self.studio.root)
        except Problem as exc:
            warning = str(exc)
        return json_response(
            {
                **asdict(Profile.read(cfg)),
                "fps": int(cfg.get("fps", 30)),
                "renderer": cfg.get("renderer", "OurTaikoPlay"),
                "renderer_error": warning,
                "appearance": self.studio.appearance,
            }
        )

    @page_api
    async def appearance(self):
        studio = self.studio
        player = player_path(studio.config, studio.root)
        if not player:
            raise Problem("小咚装扮仅适用于 OurTaikoPlay。")
        if request.method == "POST":
            look = normalize(await request.json())
            await studio.dressing.resolve(player, look)
            async with self.appearance_lock:
                data = json.dumps(look, ensure_ascii=False).encode("utf-8")
                await asyncio.to_thread(save, studio.root / "appearance.json", data)
                studio.appearance = look
            result = {"appearance": look}
        else:
            wardrobe = await studio.dressing.list(
                player, request.query.get("refresh") == "1"
            )
            result = wardrobe.public(studio.appearance)
        return json_response(result, headers={"Cache-Control": "no-store"})

    @page_api
    async def appearance_preview(self):
        studio = self.studio
        player = player_path(studio.config, studio.root)
        look = normalize(await request.json())
        png = await studio.preview_look(player, look)
        return json_response(
            {"data64": base64.b64encode(png).decode("ascii")},
            headers={"Cache-Control": "no-store"},
        )

    @page_api
    async def search(self):
        q = request.query
        matches = await self.studio.library.search(
            q.get("q", ""), q.get("source", "all")
        )
        page = max(1, min(9999, q.get("page", 1, type=int)))
        offset = (page - 1) * 8
        return json_response(
            {
                "total": len(matches),
                "page": page,
                "songs": [s.public() for s in matches[offset : offset + 8]],
                "stale": self.studio.library.stale,
            }
        )

    @page_api
    async def upload(self):
        parts = (await request.files()).getlist("file")
        if len(parts) != 1:
            raise Problem("每次请选择一个文件。")
        upload = parts[0]
        ext = suffix(upload.filename)
        token = uuid.uuid4().hex
        path = self.studio.folder / (token + ext)
        async with self.upload_lock:
            self.studio.prune()
            if len(self.studio.uploads) >= 32:
                raise Problem("临时上传空间已满，请稍后重试。")
            try:
                await upload.save(path, max_bytes=LIMITS[ext])
                validate(path)
                used = sum(p.stat().st_size for _, p in self.studio.uploads.values())
                if used + path.stat().st_size > UPLOAD_CACHE:
                    raise Problem("临时上传已达 128 MiB，请稍后重试。")
                self.studio.uploads[token] = (owner(), path)
            except Problem:
                raise
            except ValueError as exc:
                raise Problem("文件为空或超出上传上限。") from exc
            finally:
                if token not in self.studio.uploads:
                    path.unlink(missing_ok=True)
        return json_response({"token": token})

    @page_api
    async def play(self):
        args = await request.json()
        if not isinstance(args, dict):
            raise Problem("请检查演奏参数。")
        token, _ = self.studio.start(owner(), args)
        return json_response({"id": token})

    @page_api
    async def status(self):
        job = self.studio.lookup(owner(), request.query.get("id"))
        return json_response(
            {
                "progress": job.progress,
                "phase": job.phase,
                "error": job.error,
                "report": job.report,
                "bytes": job.path.stat().st_size if job.report else 0,
            },
            headers={"Cache-Control": "no-store"},
        )

    @page_api
    async def cancel(self):
        args = await request.json()
        if not isinstance(args, dict) or not isinstance(args.get("id"), str):
            raise Problem("任务编号无效。")
        job = self.studio.lookup(owner(), args["id"])
        job.stop.set()
        return json_response({"ok": True})

    def _output(self):
        job = self.studio.lookup(owner(), request.query.get("id"))
        if not job.report or not job.path.is_file():
            raise Problem("视频尚未完成或已过期。")
        return job.path

    @page_api
    async def preview(self):
        path = self._output()
        offset = request.query.get("offset", 0, type=int)
        if not 0 <= offset < path.stat().st_size:
            raise Problem("预览位置无效。")
        payload = await asyncio.to_thread(chunk, path, offset)
        return json_response({"data64": payload}, headers={"Cache-Control": "no-store"})

    @page_api
    async def download(self):
        return file_response(
            self._output(),
            filename="taiko-ai.mp4",
            content_type="video/mp4",
            headers={"Cache-Control": "no-store"},
        )
