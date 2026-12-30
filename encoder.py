"""Find an MP4 encoder, fetching a private binary only when none is usable."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock

from .chart import Problem

LOG = logging.getLogger(__name__)
_DOWNLOAD_LOCK = Lock()
_DOWNLOAD_TIMEOUT = 1800
_HELP = "请安装支持 libx264 和 AAC 的 FFmpeg，或用 IMAGEIO_FFMPEG_EXE 指定路径。"


def _usable(exe: str) -> bool:
    try:
        result = subprocess.run(
            [exe, "-hide_banner", "-encoders"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    names = {
        row[1] for line in result.stdout.splitlines() if len(row := line.split()) > 1
    }
    return {b"libx264", b"aac"} <= names


def _fetch(folder: Path, cancel: Event | None) -> None:
    # Keep pip out of AstrBot's shared environment. Only the binary is retained.
    if getattr(sys, "frozen", False):
        raise Problem("当前运行环境无法调用 pip。" + _HELP)
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--no-input",
        "--disable-pip-version-check",
        "--only-binary=:all:",
        "--no-deps",
        "--no-compile",
        "--target",
        str(folder),
        "imageio-ffmpeg>=0.6,<1",
    ]
    LOG.warning("未找到可用的 FFmpeg，正在通过 pip 下载 imageio-ffmpeg。")
    deadline = time.monotonic() + _DOWNLOAD_TIMEOUT
    # Keep partial wheels under the same temporary directory on cancellation.
    env = dict(os.environ, TMPDIR=str(folder), TMP=str(folder), TEMP=str(folder))
    with subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, env=env
    ) as proc:
        try:
            while proc.poll() is None:
                if cancel and cancel.is_set():
                    raise Problem("演奏已取消。")
                if time.monotonic() >= deadline:
                    raise Problem("下载 FFmpeg 超时，请检查网络。" + _HELP)
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    continue
            if proc.returncode:
                raise Problem("下载 FFmpeg 失败，请检查 pip 和网络。" + _HELP)
        finally:
            if proc.poll() is None:
                proc.kill()


def ffmpeg(cache: Path | None = None, cancel: Event | None = None) -> str:
    """Resolve once per render so decoding, video encoding and muxing agree."""
    if override := os.environ.get("IMAGEIO_FFMPEG_EXE"):
        if _usable(override):
            return override
        raise Problem("IMAGEIO_FFMPEG_EXE 指向的 FFmpeg 不可用，请修正或清除此设置。")
    system = shutil.which("ffmpeg")
    if system and _usable(system):
        return system

    # Older plugin installations may already have a compatible wheel.
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        installed = get_ffmpeg_exe()
    except (ImportError, OSError, RuntimeError):
        installed = None
    if installed and _usable(installed):
        return installed

    if cache is None:
        cache = Path.home() / ".cache" / "astrbot_plugin_taiko_ai"
    target = cache / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    with _DOWNLOAD_LOCK:
        if cancel and cancel.is_set():
            raise Problem("演奏已取消。")
        if target.is_file() and _usable(str(target)):
            return str(target)
        try:
            cache.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=cache) as tmp:
                _fetch(Path(tmp), cancel)
                if cancel and cancel.is_set():
                    raise Problem("演奏已取消。")
                binaries = Path(tmp) / "imageio_ffmpeg" / "binaries"
                for exe in binaries.glob("ffmpeg-*"):
                    if exe.is_file() and _usable(str(exe)):
                        exe.replace(target)
                        return str(target)
                raise Problem("下载的 FFmpeg 不适用于当前系统。" + _HELP)
        except OSError as exc:
            raise Problem(
                "无法准备 FFmpeg，请检查 pip 和缓存目录权限。" + _HELP
            ) from exc
