"""OurTaikoPlay single-player scene integration. Only the local admin chooses the player."""

from __future__ import annotations

import json
import math
import os
import plistlib
import secrets
import socket
import struct
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .chart import Problem
from .performance import Stats, Take, critique

WIDTH, HEIGHT = 1280, 720
LIGHT = "OurTaikoPlay 轻量"
CAPTURE = "OurTaikoPlay 录制"
CLASSIC = "内置舞台"


def renderer_name(config):
    # 0.8 saved "OurTaikoPlay" even when the admin never chose a renderer.
    # Only an explicit opt-in to the new capture option can launch Unity.
    value = config.get("renderer")
    return value if value in (CAPTURE, CLASSIC) else LIGHT


def request(take: Take, lead: float, fps: int, frames: int) -> dict:
    milliseconds, buttons = [], []
    for h in take.hits:
        # A missed note must expire in PlaySession without submitting an input.
        if h.verdict == "不可":
            continue
        right = len(buttons) % 2
        buttons.append((0, 3)[right] if h.note.kind in (2, 4) else 1 + right)
        milliseconds.append(round(1000 * h.time, 6))
    return {
        "title": take.chart.title,
        "subtitle": f"{take.chart.course}   ★{take.chart.stars:g}",
        "seed": take.profile.seed,
        "outroFrames": 4 * fps,
        "course": take.chart.course,
        "level": f"AI {take.profile.level:g}",
        "chart": take.chart.replay,
        "notes": len(take.chart.notes),
        "lead": lead,
        "width": WIDTH,
        "height": HEIGHT,
        "frames": frames,
        "fps": fps,
        "milliseconds": milliseconds,
        "buttons": buttons,
    }


def player_path(config, root: Path) -> Path | None:
    """Only the bot owner's configuration can select an executable."""
    if renderer_name(config) != CAPTURE:
        return None
    custom = str(config.get("ourtaiko_player", "")).strip()
    suffix = ".app" if sys.platform == "darwin" else ".exe" if os.name == "nt" else ""
    path = Path(custom) if custom else root / "player" / ("OurTaikoCapture" + suffix)
    if not custom and sys.platform == "darwin" and not path.exists():
        path = Path.home() / "Applications/OurTaikoCapture.app"
    allowed = ("OurTaikoCapture", "OurTaikoCapture.exe")
    if path.name == "OurTaikoCapture.app" and path.is_absolute():
        contents = path / "Contents"
        if not contents.is_dir():
            raise Problem(
                "请先按 renderer/README.md 构建 OurTaikoCapture.app 并配置路径。"
            )
        if (contents / "Resources/TaikoCapture.batch").is_file() and not (
            contents / "Resources/Data/data.unity3d"
        ).is_file():
            raise Problem(
                "找不到 OurTaikoPlay 的本机资源，请恢复游玩版原路径或重新构建录制程序。"
            )
        try:
            info = plistlib.loads((contents / "Info.plist").read_bytes())
            name = info["CFBundleExecutable"]
        except (
            OSError,
            KeyError,
            TypeError,
            ValueError,
            plistlib.InvalidFileException,
        ):
            raise Problem("无法读取 OurTaikoCapture.app 的可执行文件信息。") from None
        if not isinstance(name, str) or not name or Path(name).name != name:
            raise Problem("OurTaikoCapture.app 目录结构异常。")
        path = contents / "MacOS" / name
        allowed = (name,)
    if (
        not path.is_absolute()
        or path.name not in allowed
        or not path.is_file()
        or not os.access(path, os.X_OK)
    ):
        raise Problem(
            "没有找到 OurTaikoPlay 录制程序。请管理员按插件 renderer/README.md "
            "构建 OurTaikoCapture 并配置路径，普通游玩版无法录制。"
        )
    return path


def apply_score(take: Take, data: bytes):
    """Use the session which drew the HUD, including its own clear threshold."""
    try:
        r = json.loads(data)
        fields = (
            "good",
            "ok",
            "miss",
            "combo",
            "best",
            "points",
            "rolls",
            "balloonHits",
            "popped",
            "balloons",
            "gauge",
        )
        if not all(type(r[k]) is int and 0 <= r[k] <= 2147483647 for k in fields):
            raise ValueError
        if (
            not isinstance(r["clear"], bool)
            or r["gauge"] > 100
            or r["popped"] > r["balloons"]
            or not isinstance(r["mistakes"], list)
            or not all(math.isfinite(t) for t in r["mistakes"])
        ):
            raise ValueError
        s = Stats(
            good=r["good"],
            ok=r["ok"],
            miss=r["miss"],
            combo=r["combo"],
            best=r["best"],
            points=r["points"],
            rolls=r["rolls"],
            balloon_hits=r["balloonHits"],
            popped=r["popped"],
            soul=r["gauge"] / 100,
            cleared=r["clear"],
        )
        if s.total != take.states[-1].total or s.best > s.total or s.combo > s.best:
            raise Problem("OurTaikoPlay 判定数与所选谱面不一致，请检查谱面。")
        take.comment = critique(take.profile, s, r["balloons"], r["mistakes"])
        take.balloons = r["balloons"]
        take.game_score = s
    except Problem:
        raise
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise Problem("OurTaikoPlay 返回的成绩无效。") from exc


def check(cancel, until):
    if cancel and cancel.is_set():
        raise Problem("演奏已取消。")
    if time.monotonic() >= until:
        raise Problem("OurTaikoPlay 录制超时，请检查图形设备和录制程序。")


class Stream:
    def __init__(self, connection, cancel):
        self.socket = connection
        self.cancel = cancel
        self.buffer = bytearray(WIDTH * HEIGHT * 3)
        self.animated = False

    def read(self, dest, timeout=30):
        view = memoryview(dest)
        until = time.monotonic() + timeout
        while view:
            check(self.cancel, until)
            try:
                used = self.socket.recv_into(view)
            except TimeoutError:
                continue
            if not used:
                raise Problem("OurTaikoPlay 录制中断，请检查谱面与本机图形环境。")
            view = view[used:]
        return dest

    def frame(self):
        # Unity sends RGB24 from bottom to top. FFmpeg flips it while encoding.
        return self.read(self.buffer)

    def finish(self, take):
        size = struct.unpack("<I", self.read(bytearray(4)))[0]
        if not 0 < size <= 1024 * 1024:
            raise Problem("OurTaikoPlay 成绩长度无效。")
        apply_score(take, self.read(bytearray(size)))


def launch_command(player, job):
    # Only the new macOS build advertises a render target independent of
    # the window. Passing -batchmode to an older player would yield 640x480.
    background = (
        player.parent.name == "MacOS"
        and (player.parent.parent / "Resources/TaikoCapture.batch").is_file()
    )
    return [
        str(player),
        *(["-batchmode"] if background else []),
        "-taikoJob",
        str(job),
        "-logFile",
        str(job.parent / "unity.log"),
        "-screen-fullscreen",
        "0",
        "-screen-width",
        str(WIDTH),
        "-screen-height",
        str(HEIGHT),
    ]


def launch_error(folder):
    if (folder / "asset-error").exists():
        return Problem("所选装扮加载失败，请检查网络或重新读取装扮目录。")
    return Problem("录制端启动失败，请使用本版 OurTaikoCapture 并检查图形环境。")


@contextmanager
def capture(
    player,
    folder,
    take,
    lead,
    fps,
    frames,
    cancel,
    appearance=None,
    *,
    native_sound=True,
    show_timing_ms=False,
):
    """One local, authenticated stream per render. Never stage a movie's worth of RGB on disk."""
    if cancel and cancel.is_set():
        raise Problem("演奏已取消。")
    folder = folder.resolve()
    job = folder / "request.json"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(0.25)
        token = secrets.token_hex(32)
        payload = request(take, lead, fps, frames)
        if appearance:
            payload["appearance"] = appearance
        payload.update(
            port=server.getsockname()[1],
            token=token,
            nativeSound=native_sound,
            showTimingMs=show_timing_ms,
        )
        job.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        command = launch_command(player, job)
        try:
            proc = subprocess.Popen(
                command,
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise Problem(
                "无法启动 OurTaikoCapture，请检查录制程序与执行权限。"
            ) from exc
        try:
            deadline = time.monotonic() + 75
            while True:
                check(cancel, deadline)
                if proc.poll() is not None:
                    raise launch_error(folder)
                try:
                    connection, _ = server.accept()
                    break
                except TimeoutError:
                    continue
            with connection:
                connection.settimeout(0.25)
                stream = Stream(connection, cancel)
                # The ! handshake adds interleaved stereo sound and supports looks.
                header = stream.read(bytearray(65), 5)
                if header[:64] != token.encode() or header[-1:] not in (
                    b"\n",
                    b"+",
                    b"*",
                    b"!",
                ):
                    raise Problem("OurTaikoPlay 录制连接校验失败。")
                if native_sound != (header[-1:] == b"!"):
                    raise Problem(
                        "原版音效需要新版 OurTaikoCapture，请用本版源码重新构建。"
                    )
                if appearance and header[-1:] not in (b"*", b"!"):
                    raise Problem(
                        "录制程序版本过旧，请使用本版源码重新构建以应用小咚装扮。"
                    )
                stream.animated = header[-1:] in (b"+", b"*", b"!")
                yield stream
        except ConnectionError as exc:
            raise Problem("OurTaikoPlay 录制连接中断。") from exc
        finally:
            if proc.poll() is None:
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
