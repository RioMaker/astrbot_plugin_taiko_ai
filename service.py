"""Single bounded renderer shared by chat and the authenticated dashboard."""

from __future__ import annotations

import asyncio
import logging
import shutil
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from .appearance import cache_root, current, normalize, plain
from .chart import LABELS, Problem, parse
from .cloud_looks import DressingRoom
from .encoder import ffmpeg
from .ese_link import EseLink
from .fitting import FittingRoom
from .inputs import get_attachment, prepare
from .library import Library, exact_file
from .media import format_elapsed, render
from .ourtaiko import CAPTURE, LIGHT, player_path, renderer_name
from .performance import ASSETS, Profile, perform
from .playback import preview
from .theme import Theme

RETENTION = 1800
VIDEO_CACHE = 96 << 20
UPLOAD_CACHE = 128 << 20
ESE_SOURCE = "Mac ESE 曲库"
OURTAIKO_SOURCE = "OurTaikoPlay 授权库"
PRACTICE = ("示例", "练习", "demo")
LOG = logging.getLogger(__name__)


@dataclass
class Job:
    owner: str
    path: Path
    created: float = field(default_factory=time.time)
    stop: Event = field(default_factory=Event)
    task: asyncio.Task | None = None
    progress: int = 0
    phase: str = "正在读取谱面"
    error: str = ""
    report: str = ""
    started_at: float = field(default_factory=time.monotonic, init=False)
    finished_at: float | None = field(default=None, init=False)

    @property
    def elapsed(self) -> float:
        end = self.finished_at if self.finished_at is not None else time.monotonic()
        return end - self.started_at

    def update(self, n):
        self.progress = n


class Studio:
    def __init__(self, root, config):
        self.root = Path(root).resolve()
        self.config = config
        self.library = Library(
            self.root, config.get("audio_dir", ""), config.get("ourtaiko_audio_dir", "")
        )
        self.folder = self.root / "temporary"
        self.folder.mkdir(exist_ok=True, parents=True)
        (self.root / "audio").mkdir(exist_ok=True)
        self.ese = EseLink(self.root)
        self.uploads = {}
        self.appearance = current(self.root)
        self.dressing = DressingRoom(self.root, config)
        self.fitting = FittingRoom(self.folder)
        self.preview_lock = asyncio.Lock()
        self.jobs = {}
        self.active = None
        self.reaper = None
        self.prune()

    def prune(self):
        cutoff = time.time() - RETENTION
        if self.active:
            return
        videos = []
        for path in self.folder.iterdir():
            if path.is_symlink():
                continue
            stat = path.stat()
            if path.is_file():
                if stat.st_mtime < cutoff:
                    path.unlink(missing_ok=True)
                elif path.suffix == ".mp4":
                    videos.append((stat.st_mtime_ns, path, stat.st_size))
            elif path.name.startswith("record-") and stat.st_mtime < cutoff:
                # An interrupted capture can leave a large PCM file behind.
                shutil.rmtree(path)
        used = 0
        for index, (_, path, size) in enumerate(sorted(videos, reverse=True)):
            used += size
            if index >= 12 or used > VIDEO_CACHE:
                path.unlink(missing_ok=True)
        self.uploads = {k: v for k, v in self.uploads.items() if v[1].is_file()}
        for key, job in list(self.jobs.items()):
            if (
                job.created < cutoff
                or len(self.jobs) > 12
                or (job.report and not job.path.exists())
            ):
                job.path.unlink(missing_ok=True)
                del self.jobs[key]

    def try_prune(self):
        try:
            self.prune()
        except OSError:
            LOG.warning("无法清理过期演奏文件", exc_info=True)

    async def _cleanup(self):
        while True:
            await asyncio.sleep(120)
            self.try_prune()

    def start_cleanup(self):
        if self.reaper is None:
            self.reaper = asyncio.create_task(self._cleanup())

    def upload(self, owner, key):
        if (
            not isinstance(key, str)
            or key not in self.uploads
            or self.uploads[key][0] != owner
        ):
            raise Problem("上传文件已过期，请重新选择文件。")
        return self.uploads[key][1]

    def lookup(self, owner, key):
        job = self.jobs.get(key)
        if not job or job.owner != owner:
            raise Problem("找不到演奏任务，可能已过期。")
        return job

    async def soundtrack(
        self, song, player, *, refresh=False, local_only=False, offline=False
    ):
        game_caches = []
        if song.source != "local" and self.config.get("game_audio", True):
            if cache := cache_root({}, player):
                game_caches.append(cache)
            if sys.platform == "darwin":
                game_caches.extend(
                    (
                        Path.home() / "Applications/OurTaikoPlay.app/cache/fanmade",
                        Path("/Applications/OurTaikoPlay.app/cache/fanmade"),
                    )
                )
        audio = await self.library.soundtrack(
            song, tuple(dict.fromkeys(game_caches)), refresh=refresh
        )
        source = ""
        if audio:
            if song.source == "local":
                source = "本地谱包"
            elif any(audio.is_relative_to(cache) for cache in game_caches):
                source = "OurTaikoPlay 缓存"
            else:
                source = "已连接曲库"
        elif not local_only:
            audio = await self.library.shared_audio(
                song, refresh=refresh, offline=offline
            )
            if audio:
                source = OURTAIKO_SOURCE
        return audio, source

    async def job_soundtrack(self, job, song, player, folder, imported):
        if job.stop.is_set():
            return None, ""
        job.phase = "正在核对谱面对应的原曲"
        audio, source = await self.soundtrack(song, player, offline=True)
        if audio or imported or not song.has_recording:
            return audio, source
        if not job.stop.is_set() and self.ese.enabled:
            job.phase = f"正在从 {ESE_SOURCE} 读取原曲"
            audio = await self.ese.fetch(song, folder, job.stop)
            if audio:
                return audio, ESE_SOURCE
        return None, ""

    @property
    def renderer(self):
        return renderer_name(self.config)

    async def theme(self, background=None):
        if self.renderer == LIGHT:
            cfg = (
                self.config
                if background is None
                else dict(self.config, background=background)
            )
            return await asyncio.to_thread(Theme.read, cfg, data_dir=self.root)
        if background is not None:
            raise Problem("切换背景主题请使用 OurTaikoPlay 轻量模式。")
        return None

    @property
    def full_result(self):
        return self.renderer == LIGHT and bool(self.config.get("full_result", False))

    @property
    def show_timing_ms(self):
        return self.config.get("show_timing_ms", False) is True

    def fps(self):
        fps = str(self.config.get("fps", 30))
        if fps == "20" and self.renderer == CAPTURE:
            raise Problem("原版录制请使用 30 或 60 帧。")
        if fps not in ("20", "30", "60"):
            raise Problem("请在配置中选择 20、30 或 60 帧。")
        return int(fps)

    def start(self, owner, args, attachments=()):
        if self.active:
            raise Problem("当前有演奏正在生成，请稍后再试。")
        self.start_cleanup()
        self.prune()
        profile = Profile.read(args, self.config)
        fps = self.fps()
        side = str(args.get("side", "auto"))
        if side not in ("auto", "P1", "P2"):
            raise Problem("轨道可选 auto、P1 或 P2。")
        route = str(args.get("route", "auto"))
        if route == "auto":
            route = profile.route
        if route not in ("N", "E", "M"):
            raise Problem("分支可选 auto、N、E 或 M。")
        title = args.get("song", "")
        if not isinstance(title, str) or len(title) > 128:
            raise Problem("请输入有效的曲名或编号。")
        credit = plain(args.get("credit", ""), "配乐署名", 80)
        look = normalize(args.get("appearance", self.appearance))
        keys = args.get("files", [])
        if not isinstance(keys, list) or len(keys) + len(attachments) > 2:
            raise Problem("只可提交一份谱面和一份配乐。")
        files = [self.upload(owner, k) for k in keys]
        if not title.strip() and not files and not attachments:
            raise Problem("请先选曲或上传 TJA。")
        token = uuid.uuid4().hex
        job = Job(owner, self.folder / (token + ".mp4"))
        self.active = job
        self.jobs[token] = job
        job.task = asyncio.create_task(
            self._run(
                job,
                title.strip(),
                profile,
                args.get("course", "auto"),
                route,
                side,
                fps,
                files,
                attachments,
                credit,
                look,
                args.get("require_music") is True,
                args.get("background"),
            )
        )
        return token, job

    async def _run(
        self,
        job,
        title,
        profile,
        course,
        route,
        side,
        fps,
        files,
        attachments,
        credit,
        look,
        require_music,
        background,
    ):
        try:
            with TemporaryDirectory(dir=self.folder, prefix="record-") as tmp:
                folder = Path(tmp)
                if job.stop.is_set():
                    raise Problem("演奏已取消。")
                player = player_path(self.config, self.root)
                theme = await self.theme(background)
                appearance = look if theme else None
                if player:
                    await self.fitting.close()
                    if look != normalize({}):
                        job.phase = "正在核对小咚装扮"
                        appearance = await self.dressing.resolve(player, look)
                for i, component in enumerate(attachments):
                    files.append(await get_attachment(component, folder, i))
                data, audio = await asyncio.to_thread(prepare, files, folder)
                matched = False
                audio_source = ""
                source = "导入谱面"
                song = None
                imported = data is not None
                if data is not None:
                    if title:
                        raise Problem("已上传 TJA，请清空歌名或移除谱面后再点歌。")
                    if not audio:
                        song = await asyncio.to_thread(self.library.match_upload, data)
                elif title in PRACTICE:
                    data = (ASSETS / "demo.tja").read_bytes()
                    source = "内置练习"
                else:
                    song = await self.library.choose(title)
                    source = (
                        "本地曲目 " if song.source == "local" else "OurTaiko "
                    ) + song.code
                    job.phase = f"正在获取 {song.title}"
                    data, song = await self.library.playable(song)
                chart = await asyncio.to_thread(parse, data, course, route, side)
                if song and not imported and song.source != "local":
                    chart.title = song.title
                if song and audio:
                    matched = song.has_recording and await asyncio.to_thread(
                        exact_file, self.folder, audio, song
                    )
                    if require_music and not matched:
                        raise Problem("本机曲库文件与所选曲目不符，请重新匹配。")
                    audio_source = "本机曲库" if require_music else "上传配乐"
                elif song:
                    audio, audio_source = await self.job_soundtrack(
                        job, song, player, folder, imported
                    )
                    matched = bool(audio)
                if matched and not imported and song.offset is not None:
                    # OurTaikoPlay substitutes the catalog offset for the TJA header.
                    chart.offset = song.offset
                if matched and not credit:
                    credit = " · ".join(filter(None, (song.subtitle, song.title)))
                if job.stop.is_set():
                    raise Problem("演奏已取消。")
                if require_music and not audio:
                    raise Problem("原曲已不可用，请检查已连接曲库或上传配乐。")
                take = await asyncio.to_thread(
                    perform, chart, profile, arcade=bool(theme)
                )
                mode = (
                    f"原曲（{audio_source}）"
                    if matched
                    else "上传配乐"
                    if audio
                    else "纯鼓声"
                )
                engine = "OurTaikoPlay 原版音效" if player else self.renderer
                if theme:
                    if theme.blank:
                        engine += " · 空白背景"
                    engine += f" · {theme.sound}"
                    if not audio and any(key.startswith("cue_") for key in theme.paths):
                        mode = "无配乐"
                if song and not audio:
                    mode = "未匹配原曲，" + mode
                job.phase = "正在准备 FFmpeg（首次使用可能需要下载）"
                ffmpeg_exe = await asyncio.to_thread(
                    ffmpeg, self.root / "bin", job.stop
                )
                job.phase = f"{chart.title} · {engine} · {mode} · 正在生成视频"
                await asyncio.to_thread(
                    render,
                    take,
                    job.path,
                    audio,
                    fps,
                    job.update,
                    job.stop,
                    player=player,
                    theme=theme,
                    appearance=appearance,
                    credit=credit,
                    matched=matched,
                    full_result=self.full_result,
                    show_timing_ms=self.show_timing_ms,
                    ffmpeg_exe=ffmpeg_exe,
                )
                if job.stop.is_set():
                    raise Problem("演奏已取消。")
                job.report = f"{take.describe()}\n{source} · {engine} · {mode} · 种子 {profile.seed}"
                if not imported and song and song.source != "local" and not audio:
                    job.report += f"\n如需配乐，可引用 OGG 文件并发送 /aiplay {song.code} {LABELS[chart.course]}"
                if chart.simplified:
                    job.report += "\n特殊音符或非水平滚动已简化。"
                job.phase = "演奏完成"
                job.progress = 100
        except Problem as exc:
            job.error = str(exc)
        except Exception:
            LOG.exception("演奏生成失败")
            job.error = "演奏生成失败，请查看插件日志。"
        finally:
            job.finished_at = time.monotonic()
            if job.report:
                job.report += f"\n生成用时 {format_elapsed(job.elapsed)}"
            if self.renderer == CAPTURE:
                await self.trim_wardrobe()
            self.active = None
            job.created = time.time()
            if not job.report:
                job.path.unlink(missing_ok=True)
            self.try_prune()

    async def trim_wardrobe(self):
        try:
            await asyncio.to_thread(self.dressing.trim)
        except OSError:
            LOG.warning("装扮缓存清理失败", exc_info=True)

    async def preview_look(self, player, look, level=Profile.level, *, background=None):
        if self.active:
            raise Problem("正在生成视频，请稍后再预览。")
        if not player:
            if self.renderer != LIGHT:
                raise Problem("内置舞台不支持装扮预览。")
            async with self.preview_lock:
                if self.active:
                    raise Problem("正在生成视频，请稍后再预览。")
                return await asyncio.to_thread(
                    preview,
                    look,
                    await self.theme(background),
                    level,
                    show_timing_ms=self.show_timing_ms,
                )
        costume = await self.dressing.resolve(player, look, preview=True)
        if self.active:
            raise Problem("正在生成视频，请稍后再预览。")
        try:
            return await self.fitting.still(player, costume)
        finally:
            await self.trim_wardrobe()

    async def close(self):
        await self.fitting.close()
        if self.reaper:
            self.reaper.cancel()
            await asyncio.gather(self.reaper, return_exceptions=True)
        if self.active:
            self.active.stop.set()
            await asyncio.shield(self.active.task)
