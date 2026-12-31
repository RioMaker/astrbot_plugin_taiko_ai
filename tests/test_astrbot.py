import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "strength,description",
    [("14.5", "AI 14.5（超人合格～超人金合格）"), ("金虹达人", "AI 15.5（金虹达人）")],
)
@pytest.mark.parametrize(
    "player",
    [
        "",
        *([os.environ["OURTAIKO_PLAYER"]] if os.environ.get("OURTAIKO_PLAYER") else []),
    ],
    ids=lambda x: "native" if x else "builtin",
)
async def test_plugin_and_quoted_tja(
    tmp_path, monkeypatch, player, strength, description
):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    pytest.importorskip("astrbot")
    from astrbot.api import AstrBotConfig
    from astrbot.api.platform import (
        AstrBotMessage,
        MessageMember,
        MessageType,
        PlatformMetadata,
    )
    from astrbot.core.pipeline.context_utils import call_handler
    from astrbot.core.pipeline.scheduler import PipelineScheduler
    from astrbot.core.star import PluginManager
    from astrbot.dashboard.services.plugin_page_service import PluginPageService

    from ..main import AstrMessageEvent, Comp, Context, StarTools, TaikoAI

    root = Path(__file__).resolve().parents[1]
    meta = PluginManager._load_plugin_metadata(str(root))
    meta.root_dir_name = root.name
    service = PluginPageService(SimpleNamespace(plugin_store_path=root.parent))
    pages = await service.serialize_plugin_pages(meta)
    assert [(p["name"], p["title"]) for p in pages] == [("stage", "太鼓 AI 演奏")]
    schema = PluginManager._load_plugin_config_schema(str(root / "_conf_schema.json"))
    config = AstrBotConfig(str(tmp_path / "config.json"), schema=schema)
    assert config["level"] == 11.4 and config["balloon"] == 30

    assert config["admin_only"] is True
    assert (
        config["play_start_message"] == "已开始准备太鼓演奏，完成后会发送视频和成绩。"
    )
    assert config["show_timing_ms"] is False
    assert config["use_rp_awards"] is True
    assert config["renderer"] == "OurTaikoPlay 轻量"
    assert config["background"] == "默认" and not config["ourtaiko_audio_dir"]
    assert config["game_audio"] is True
    if player:
        config["renderer"] = "OurTaikoPlay 录制"
        config["ourtaiko_player"] = player

    class Host:
        register_web_api = Context.register_web_api

        def __init__(self):
            self.registered_web_apis = []

    host = Host()
    monkeypatch.setattr(StarTools, "get_data_dir", lambda _name: tmp_path)
    plugin = TaikoAI(host, config)
    assert len(host.registered_web_apis) == 11
    await plugin.initialize()
    try:
        defaults = json.loads((await plugin.defaults()).body)
        assert "ourtaiko_connected" not in defaults
        assert defaults["background"] == "默认"
        assert defaults["follow_level"] is True
        assert defaults["roll"] == defaults["balloon"] == 23.3
        assert len(defaults["scale"]) == 311
        assert defaults["scale"][290]["hz"] == 35.6
        file = tmp_path / "test.tja"
        file.write_bytes(b"BPM:200\n#START\n1020,\n#END")
        msg = AstrBotMessage()
        msg.type = MessageType.GROUP_MESSAGE
        msg.message_id = "msg"
        msg.sender = MessageMember("123", "Tester")
        msg.message = [
            Comp.Reply(id=1, chain=[Comp.File(name="test.tja", file=str(file))])
        ]
        event = AstrMessageEvent(
            f"aiplay {strength}",
            msg,
            PlatformMetadata("aiocqhttp", "test", "test"),
            "session",
        )
        event.role = "admin"
        event.send = AsyncMock()
        replies = []

        async def capture(evt):
            if evt.get_result() and evt.get_result().chain:
                replies.append(evt.get_result().chain[0].text)
                evt.clear_result()

        scheduler = PipelineScheduler(SimpleNamespace())
        scheduler.stages = [
            SimpleNamespace(process=lambda evt: call_handler(evt, plugin.cmd_play)),
            SimpleNamespace(process=capture),
        ]
        await scheduler._process_stages(event)
        assert len(replies) == 2
        assert replies[0] == config["play_start_message"]
        assert "全良" in replies[-1] and "纯鼓声" in replies[-1], replies
        assert replies[-1].count("生成用时") == 1
        assert description in replies[-1]
        assert config["level"] == 11.4
        assert ("OurTaikoPlay 原版音效" if player else "OurTaikoPlay 轻量") in replies[
            -1
        ]
        video = event.send.await_args.args[0].chain[0]
        assert isinstance(video, Comp.Video)
        assert Path(video.path).stat().st_size > 0 and file.exists()
    finally:
        await plugin.terminate()


@pytest.mark.asyncio
async def test_saved_rank_migrates_once_across_reloads(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    pytest.importorskip("astrbot")
    from astrbot.api import AstrBotConfig

    from .. import main

    monkeypatch.setattr(main.StarTools, "get_data_dir", lambda _: tmp_path)
    schema = json.loads((Path(main.__file__).parent / "_conf_schema.json").read_text())
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"level": 5.0, "roll": 22, "seed": 1000}))
    for expected in (9.75, 9.75, 5.0):
        config = AstrBotConfig(str(path), schema=schema)
        if expected == 5.0:
            # Choosing 5.0 after upgrading now means 二级金合格.
            config["level"] = 5.0
            config.save_config()
        host = SimpleNamespace(register_web_api=lambda *args: None)
        plugin = main.TaikoAI(host, config)
        try:
            assert config["level"] == expected
            assert config["roll"] == 22 and config["seed"] == 1000
            assert json.loads(path.read_bytes())["level"] == expected
            assert main.Profile.read({"level": 5}, config).level == 5
        finally:
            await plugin.terminate()


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["收到！\n正在准备演奏。", "", "  \n  "])
async def test_play_start_message(tmp_path, monkeypatch, message):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    pytest.importorskip("astrbot")
    from astrbot.api import AstrBotConfig

    from .. import main, service

    schema = json.loads((Path(main.__file__).parent / "_conf_schema.json").read_text())
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"renderer": "内置舞台", "play_start_message": message}))
    plugin = object.__new__(main.TaikoAI)
    plugin.studio = service.Studio(tmp_path, AstrBotConfig(str(path), schema=schema))
    monkeypatch.setattr(service, "ffmpeg", lambda *_: "ffmpeg")
    monkeypatch.setattr(service, "render", lambda take, path, *a, **kw: path.touch())
    event = SimpleNamespace(get_messages=list, plain_result=str, send=AsyncMock())
    try:
        replies = [reply async for reply in plugin._play(event, "/aiplay 示例")]
        assert replies[:-1] == ([message] if message.strip() else [])
        event.send.assert_awaited_once()
        assert replies[-1].count("生成用时") == 1
    finally:
        await plugin.terminate()


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_long_play_reports_time_only_on_completion(tmp_path, monkeypatch, cancel):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    pytest.importorskip("astrbot")
    from .. import main, service

    plugin = object.__new__(main.TaikoAI)
    plugin.studio = service.Studio(tmp_path, {"renderer": "内置舞台"})

    async def send_video(_):
        nonlocal now
        now += 15

    monkeypatch.setattr(service, "ffmpeg", lambda *_: "ffmpeg")
    monkeypatch.setattr(service, "render", lambda take, path, *a, **kw: path.touch())
    event = SimpleNamespace(get_messages=list, plain_result=str, send=send_video)
    replies = plugin._play(event, "/aiplay 示例")
    try:
        assert await anext(replies) == main.DEFAULT_PLAY_START_MESSAGE
        job = plugin.studio.active
        now = job.started_at + 123.4
        monkeypatch.setattr(
            service, "time", SimpleNamespace(monotonic=lambda: now, time=time.time)
        )
        job.update(42)
        if cancel:
            job.stop.set()
            assert [message async for message in replies] == ["演奏已取消。"]
            return
        [report] = [message async for message in replies]
        assert report.count("生成用时") == 1
        assert report.endswith("生成用时 2 分 3.4 秒")
        assert job.elapsed == pytest.approx(123.4)
        assert now - job.started_at == pytest.approx(138.4)
    finally:
        await plugin.terminate()


@pytest.mark.asyncio
async def test_panel_elapsed_stops_with_report(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    pytest.importorskip("astrbot")
    from .. import main, service

    plugin = object.__new__(main.TaikoAI)
    plugin.studio = service.Studio(tmp_path, {"renderer": "内置舞台"})
    monkeypatch.setattr(service, "render", lambda take, path, *a, **kw: path.touch())
    try:
        key, job = plugin.studio.start("page:tester", {"song": "示例"})
        request = SimpleNamespace(username="tester", query={"id": key})
        monkeypatch.setattr(main, "request", request)
        now = job.started_at + 5.2
        monkeypatch.setattr(
            service, "time", SimpleNamespace(monotonic=lambda: now, time=time.time)
        )
        running = json.loads((await plugin.status()).body)
        assert not running["report"] and running["elapsed"] == "5.2 秒"
        now += 60
        await job.task
        now += 30
        done = json.loads((await plugin.status()).body)
        assert done["elapsed"] == "1 分 5.2 秒"
        assert done["report"].endswith("生成用时 " + done["elapsed"])
    finally:
        await plugin.terminate()
