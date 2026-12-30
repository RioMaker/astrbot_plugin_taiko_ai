import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from .. import encoder
from ..chart import Problem


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.delenv("IMAGEIO_FFMPEG_EXE", raising=False)
    monkeypatch.setattr(encoder.shutil, "which", lambda name: None)
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", None)
    monkeypatch.setattr(
        encoder.subprocess, "Popen", lambda *a, **kw: pytest.fail("pip")
    )


def test_system_precedes_installed_package_and_cache(tmp_path, monkeypatch):
    wheel = Mock(side_effect=AssertionError("should not query imageio-ffmpeg"))
    monkeypatch.setitem(
        sys.modules, "imageio_ffmpeg", SimpleNamespace(get_ffmpeg_exe=wheel)
    )
    monkeypatch.setattr(encoder.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(encoder, "_usable", lambda exe: exe == "/usr/bin/ffmpeg")
    assert encoder.ffmpeg(tmp_path) == "/usr/bin/ffmpeg"
    assert not list(tmp_path.iterdir())


def test_explicit_override_never_silently_replaced(tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGEIO_FFMPEG_EXE", "custom")
    monkeypatch.setattr(encoder.shutil, "which", lambda name: "system")
    monkeypatch.setattr(encoder, "_usable", lambda exe: exe == "custom")
    assert encoder.ffmpeg(tmp_path) == "custom"
    monkeypatch.setenv("IMAGEIO_FFMPEG_EXE", "missing")
    with pytest.raises(Problem, match="IMAGEIO_FFMPEG_EXE"):
        encoder.ffmpeg(tmp_path)


@pytest.mark.parametrize("missing", [b"libx264", b"aac"])
def test_check_encoders_and_reuse_existing_wheel(tmp_path, monkeypatch, missing):
    encoders = b" V....D libx264 H.264\n V....D libx264rgb H.264\n A....D aac AAC"

    def probe(args, **kwargs):
        assert args[1:] == ["-hide_banner", "-encoders"] and kwargs["timeout"]
        output = (
            encoders.replace(missing + b" ", b"other ")
            if args[0] == "system"
            else encoders
        )
        return SimpleNamespace(stdout=output)

    monkeypatch.setattr(encoder.shutil, "which", lambda name: "system")
    monkeypatch.setattr(encoder.subprocess, "run", probe)
    monkeypatch.setitem(
        sys.modules, "imageio_ffmpeg", SimpleNamespace(get_ffmpeg_exe=lambda: "wheel")
    )
    assert encoder.ffmpeg(tmp_path) == "wheel"


def fake_binary(folder, data=b"working"):
    binaries = folder / "imageio_ffmpeg" / "binaries"
    binaries.mkdir(parents=True)
    (binaries / "ffmpeg-test").write_bytes(data)


def test_download_once_and_reuse_from_disk(tmp_path, monkeypatch):
    fetch = Mock(side_effect=lambda folder, cancel: fake_binary(folder))
    monkeypatch.setattr(encoder, "_fetch", fetch)
    monkeypatch.setattr(
        encoder, "_usable", lambda exe: Path(exe).read_bytes() == b"working"
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        paths = list(pool.map(encoder.ffmpeg, [tmp_path, tmp_path]))
    assert paths[0] == paths[1] == encoder.ffmpeg(tmp_path)
    assert list(tmp_path.iterdir()) == [Path(paths[0])]
    fetch.assert_called_once()


def test_failed_probe_not_cached_and_retry_succeeds(tmp_path, monkeypatch):
    monkeypatch.setattr(
        encoder, "_usable", lambda exe: Path(exe).read_bytes() == b"working"
    )
    monkeypatch.setattr(
        encoder, "_fetch", lambda folder, cancel: fake_binary(folder, b"bad")
    )
    with pytest.raises(Problem, match="不适用"):
        encoder.ffmpeg(tmp_path)
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(encoder, "_fetch", lambda folder, cancel: fake_binary(folder))
    assert Path(encoder.ffmpeg(tmp_path)).read_bytes() == b"working"


@pytest.mark.parametrize("outcome", ["取消", "超时", "失败"])
def test_bounded_isolated_download(tmp_path, monkeypatch, outcome):
    cancel = Event()
    process = MagicMock()
    process.__enter__.return_value = process
    process.poll.return_value = 1 if outcome == "失败" else None
    process.returncode = 1 if outcome == "失败" else None
    if outcome == "超时":
        monkeypatch.setattr(encoder, "_DOWNLOAD_TIMEOUT", 0)

    def start(args, **kwargs):
        assert args[:4] == [sys.executable, "-m", "pip", "install"]
        assert "--only-binary=:all:" in args and "--no-deps" in args
        target = Path(args[args.index("--target") + 1])
        assert target.parent == tmp_path and kwargs["env"]["TMPDIR"] == str(target)
        if outcome == "取消":
            cancel.set()
        return process

    monkeypatch.setattr(encoder.subprocess, "Popen", start)
    with pytest.raises(Problem, match=outcome):
        encoder.ffmpeg(tmp_path, cancel)
    assert process.kill.called == (outcome != "失败")
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_studio_only_fetches_for_video_and_reuses_private_binary(
    tmp_path, monkeypatch
):
    import threading

    from .. import service

    fetches = []
    rendered = []

    def fetch(folder, cancel):
        assert threading.current_thread() is not threading.main_thread()
        assert cancel is studio.active.stop and "FFmpeg" in studio.active.phase
        fetches.append(folder)
        fake_binary(folder)

    def render(take, path, *args, **kwargs):
        rendered.append(Path(kwargs["ffmpeg_exe"]))
        path.touch()

    monkeypatch.setattr(encoder, "_fetch", fetch)
    monkeypatch.setattr(
        encoder, "_usable", lambda exe: Path(exe).read_bytes() == b"working"
    )
    monkeypatch.setattr(service, "render", render)
    studio = service.Studio(tmp_path, {"renderer": "内置舞台"})
    try:
        studio.start_cleanup()
        assert not fetches and not (tmp_path / "bin").exists()
        for _ in range(2):
            _, job = studio.start("tester", {"song": "示例"})
            await job.task
            assert not job.error
        assert len(fetches) == 1
        assert rendered[0] == rendered[1]
        assert rendered[0].parent == tmp_path / "bin" and rendered[0].is_file()
    finally:
        await studio.close()
