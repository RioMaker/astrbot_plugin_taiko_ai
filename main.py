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
from .inputs import LIMITS, command, split_command, suffix, validate
from .library import save
from .media import format_elapsed
from .ourtaiko import LIGHT, player_path
from .performance import Profile
from .ranks import panel_scale, upgrade_level
from .service import ESE_SOURCE, PRACTICE, UPLOAD_CACHE, Studio
from .songbook import AXES, SongBook, is_number
from .songcard import render_card, render_help

NAME = "astrbot_plugin_taiko_ai"
DEFAULT_PLAY_START_MESSAGE = "已开始准备太鼓演奏，完成后会发送视频和成绩。"
HELP = """太鼓 AI 演奏
/ai 千本樱    /ai QBY    /ai O1748 里
/aiplay 超人 千本樱    /aiplay 14.5 O1748 里
/ai 本地    /aiplay L1    点歌自动匹配原曲
/aiplay 示例 主题=空白    轻量模式使用白底
/airandom 10    /ai random 松8
曲名前可写段位名（如超人、金超人、金虹达人）或数值（0～15.5，步长 0.05）。省略时使用默认段位。
演奏默认表鬼。随机只写星级时，从表鬼和里谱中抽一首。
梅（简单）1–5，竹（一般）1–7，松（困难）1–8，鬼与里 1–10。
曲库与五维数据来自 OurTaikoNET，感谢 OurTaikoPlay、TaikoLab 和各位谱师。"""
CHUNK = 768 * 1024


def chat_access(fn):
    """Gate every chat alias before resolving a chart, opening an attachment or starting work."""

    @wraps(fn)
    async def checked(self, event):
        try:
            if (
                self.studio.config.get("admin_only", True) is not False
                and not event.is_admin()
            ):
                yield event.plain_result("太鼓 AI 演奏目前仅限 AstrBot 管理员使用。")
                return
            async for reply in fn(self, event):
                yield reply
        finally:
            # AstrBot closes the generator at the first yield after stop_event().
            event.stop_event()

    return checked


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
        # Persist the marker together with the value: some new levels also
        # name a different old preset (e.g. 5.0 is now 二级金合格).
        if config.get("rank_scale_migrated") is False:
            config["level"] = upgrade_level(config["level"])
            config["rank_scale_migrated"] = True
            if isinstance(config, AstrBotConfig):
                config.save_config()
        self.studio = Studio(StarTools.get_data_dir(NAME), config)
        self.songbook = SongBook(self.studio.library)
        self.upload_lock = asyncio.Lock()
        self.appearance_lock = asyncio.Lock()
        context.register_web_api(
            f"/{NAME}/appearance",
            self.appearance,
            ["GET", "POST"],
            "读取或保存演奏装扮",
        )
        for action, method, description in (
            ("defaults", "GET", "读取默认演奏参数"),
            ("appearance_preview", "POST", "预览演奏主题与装扮"),
            ("search", "GET", "查询本地与 OurTaiko 曲库"),
            ("accompaniment", "GET", "核对选中曲目的原曲"),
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

    async def _help_reply(self, event):
        try:
            async with self.songbook.render_lock:
                image = await asyncio.to_thread(render_help)
            return event.chain_result([Comp.Image.fromBytes(image)])
        except (OSError, ValueError, RuntimeError):
            logger.exception("帮助图绘制失败，改发文字用法")
            return event.plain_result(HELP)

    async def _song_reply(self, event, mode, args):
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

    @filter.command("ai", alias={"AI", "太鼓搜", "太鼓搜歌", "taikosearch"})
    @chat_access
    async def cmd_search(self, event: AstrMessageEvent):
        """查歌可用曲名、简称或中文名，查卡用 /ai O1748 里，查看 /ai help。"""
        name, args = split_command(event.message_str)
        if name == "ai":
            verb, rest = split_command(args)
            if not args or args.casefold() in ("help", "帮助"):
                yield await self._help_reply(event)
                return
            if verb in ("random", "随机"):
                yield await self._song_reply(event, "random", rest)
                return
            if verb == "play":
                async for reply in self._play(event, "aiplay " + rest):
                    yield reply
                return
            if verb in ("info", "详情"):
                yield await self._song_reply(event, "info", rest)
                return
            if is_number(verb):
                yield await self._song_reply(event, "info", args)
                return
        yield await self._song_reply(event, "search", args)

    @filter.command("太鼓查", alias={"太鼓查歌", "taikoinfo"})
    @chat_access
    async def cmd_info(self, event: AstrMessageEvent):
        """按曲名或曲号查询五维雷达图。"""
        yield await self._song_reply(event, "info", split_command(event.message_str)[1])

    @filter.command(
        "airandom", alias={"AIRANDOM", "aiRandom", "太鼓随机", "taikorandom"}
    )
    @chat_access
    async def cmd_random(self, event: AstrMessageEvent):
        """随机表里魔王用 /airandom 10，指定难度用 /ai random 松8。"""
        yield await self._song_reply(
            event, "random", split_command(event.message_str)[1]
        )

    @filter.command(
        "aiplay", alias={"AIPLAY", "aiPlay", "太鼓演奏", "taikoai", "太鼓AI"}
    )
    @chat_access
    async def cmd_play(self, event: AstrMessageEvent):
        """输入 /aiplay [段位名或数值] 曲名或编号 [难度]，默认表鬼。"""
        async for reply in self._play(event, event.message_str):
            yield reply

    async def _play(self, event, message):
        try:
            files = files_from(event)
            has_chart = any(
                (f.name or "").lower().endswith((".tja", ".zip")) for f in files
            )
            args = command(message, has_chart=has_chart)
            if (
                args["song"].casefold() in ("帮助", "help")
                or not args["song"]
                and not files
            ):
                yield await self._help_reply(event)
                return
            _, job = self.studio.start("chat", args, files)
            start_message = self.studio.config.get(
                "play_start_message", DEFAULT_PLAY_START_MESSAGE
            )
            if isinstance(start_message, str) and start_message.strip():
                yield event.plain_result(start_message)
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

    @page_api
    async def defaults(self):
        cfg = self.studio.config
        warning = ""
        sound = "合成鼓声"
        theme_name = ""
        fps = 30
        try:
            fps = self.studio.fps()
            if player_path(cfg, self.studio.root):
                sound = "OurTaikoPlay 原版击打音效"
            elif theme := await self.studio.theme():
                sound = theme.sound
                theme_name = theme.title
        except Problem as exc:
            warning = str(exc)
        return json_response(
            {
                **asdict(Profile.read({}, cfg)),
                "follow_level": cfg.get("follow_level", True),
                "scale": panel_scale(),
                "fps": fps,
                "renderer": self.studio.renderer,
                "light": self.studio.renderer == LIGHT,
                "theme_name": theme_name,
                "background": cfg.get("background", "默认"),
                "full_result": self.studio.full_result,
                "sound": sound,
                "renderer_error": warning,
                "appearance": self.studio.appearance,
            }
        )

    @page_api
    async def appearance(self):
        studio = self.studio
        player = player_path(studio.config, studio.root)
        if not player and studio.renderer != LIGHT:
            raise Problem("内置舞台不支持装扮。")
        if request.method == "POST":
            look = normalize(await request.json())
            if player:
                await studio.dressing.resolve(player, look)
            async with self.appearance_lock:
                if not player:
                    # The 2D editor shares the palette but must never clear or
                    # change a previously equipped native outfit.
                    look["parts"] = studio.appearance["parts"]
                data = json.dumps(look, ensure_ascii=False).encode("utf-8")
                await asyncio.to_thread(save, studio.root / "appearance.json", data)
                studio.appearance = look
            result = {"appearance": look}
        elif not player:
            result = {
                "appearance": studio.appearance,
                "groups": [],
                "hint": "名称和称号会同步到视频。空白主题隐藏鼓手，配色在切回默认舞台后生效。原版装扮保留在录制模式中。",
            }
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
        body = await request.json()
        if not player and isinstance(body, dict) and "appearance" in body:
            look = normalize(body["appearance"])
            level = Profile.read(body).level
            png = await studio.preview_look(
                player, look, level, background=body.get("background")
            )
        else:
            png = await studio.preview_look(player, normalize(body))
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
                "stale": self.studio.library.stale and q.get("source") != "local",
            }
        )

    @page_api
    async def accompaniment(self):
        studio = self.studio
        code = request.query.get("code", "").strip()
        if code in PRACTICE:
            return json_response(
                {"code": code, "available": False, "source": ""},
                headers={"Cache-Control": "no-store"},
            )
        song = await studio.library.choose(code)
        refresh = request.query.get("refresh") == "1"
        if not song.has_recording:
            song = await studio.library.with_recording(song, refresh=refresh)
        local = request.query.get("local_library") == "1" and song.has_recording
        audio, source = await studio.soundtrack(
            song,
            player_path(studio.config, studio.root),
            refresh=refresh,
            local_only=local,
        )
        result = {"code": song.code, "available": bool(audio), "source": source}
        if local and not audio:
            result["reference"] = {"sha256": song.sha, "size": song.size}
            result["shared"] = bool(studio.library.shared or studio.ese.enabled)
        elif (
            not audio
            and song.has_recording
            and studio.ese.enabled
            and await studio.ese.available(song)
        ):
            result.update(available=True, source=ESE_SOURCE)
        if not local and song.has_recording and not result["available"]:
            result["needs_audio"] = True
        return json_response(
            result,
            headers={"Cache-Control": "no-store"},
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
                "elapsed": format_elapsed(job.elapsed),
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
