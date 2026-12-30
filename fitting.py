"""Demand-driven still previews. Keep one warm game process while the panel is active."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .chart import Problem
from .library import save
from .ourtaiko import launch_command, launch_error

IDLE = 12


class FittingRoom:
    def __init__(self, root):
        self.root = root
        self.lock = asyncio.Lock()
        self.idle = None
        self.process = None
        self.temp = None
        self.player = None

    async def _stop(self):
        if self.idle is not None and self.idle is not asyncio.current_task():
            self.idle.cancel()
        self.idle = None
        if self.process is not None:
            if self.process.returncode is None:
                (Path(self.temp.name) / "close").touch()
                try:
                    await asyncio.wait_for(self.process.wait(), timeout=1)
                except TimeoutError:
                    try:
                        self.process.kill()
                    except ProcessLookupError:
                        pass
                    await self.process.wait()
            self.process = None
        if self.temp is not None:
            self.temp.cleanup()
            self.temp = None
        self.player = None

    async def close(self):
        async with self.lock:
            await self._stop()

    async def _release(self):
        await asyncio.sleep(IDLE)
        await self.close()

    async def _run(self, player, look):
        payload = json.dumps(
            {"preview": True, "appearance": look}, ensure_ascii=False
        ).encode()
        if (
            self.process is None
            or self.player != player
            or self.process.returncode is not None
        ):
            await self._stop()
            self.temp = TemporaryDirectory(dir=self.root, prefix="record-fit-")
            folder = Path(self.temp.name)
            job = folder / "request.json"
            job.write_bytes(payload)
            self.player = player
            self.process = await asyncio.create_subprocess_exec(
                *launch_command(player, job),
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            folder = Path(self.temp.name)
            (folder / "ready").unlink(missing_ok=True)
            (folder / "preview.png").unlink(missing_ok=True)
            save(folder / "next.json", payload)
        while not (folder / "ready").is_file():
            if self.process.returncode is not None or (folder / "asset-error").exists():
                raise launch_error(folder)
            await asyncio.sleep(0.025)
        image = folder / "preview.png"
        if not image.is_file() or image.stat().st_size > 1 << 20:
            raise Problem("原版试穿画面不可用，请重新加载。")
        data = image.read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise Problem("装扮预览返回了无效图片。")
        return data

    async def still(self, player, look):
        async with self.lock:
            if self.idle is not None:
                self.idle.cancel()
                self.idle = None
            try:
                data = await asyncio.wait_for(self._run(player, look), 25)
            except (TimeoutError, OSError) as exc:
                await self._stop()
                raise Problem("原版试穿超时或启动失败，请确认录制程序已更新。") from exc
            except BaseException:
                await self._stop()
                raise
            self.idle = asyncio.create_task(self._release())
            return data
