import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "strength,description",
    [("14.5", "AI 14.5（超人金合格～达人合格）"), ("金虹达人", "AI 15.5（金虹达人）")],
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
    assert config["level"] == 8 and config["balloon"] == 30

    assert config["admin_only"] is True
    assert config["renderer"] == "OurTaikoPlay 轻量"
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
        assert defaults["follow_level"] is True
        assert defaults["roll"] == defaults["balloon"] == 23.3
        assert len(defaults["scale"]) == 311
        assert defaults["scale"][290]["hz"] == 44.7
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
        assert "全良" in replies[-1] and "纯鼓声" in replies[-1], replies
        assert description in replies[-1]
        assert config["level"] == 8
        assert ("OurTaikoPlay 原版音效" if player else "OurTaikoPlay 轻量") in replies[
            -1
        ]
        video = event.send.await_args.args[0].chain[0]
        assert isinstance(video, Comp.Video)
        assert Path(video.path).stat().st_size > 0 and file.exists()
    finally:
        await plugin.terminate()
