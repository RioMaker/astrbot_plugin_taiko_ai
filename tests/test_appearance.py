import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ..appearance import COLORS, Wardrobe, cache_root, current, for_player, normalize
from ..chart import Problem


def cached(root, name):
    data = (name + " test placeholder").encode()
    sha = hashlib.sha256(data).hexdigest()
    path = root / "objects" / sha[:2] / sha
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return sha, len(data)


def manifests(root):
    plates = {
        "set": {
            "version": 1,
            "files": {
                "composition/plates": cached(root, "plates")[0],
                "band/test": cached(root, "band")[0],
            },
        },
        "parts": {
            "presets": [
                {"kind": kind, "name": "gold", "layers": {"band": "band/test"}}
                for kind in ("player", "ai")
            ]
            + [
                {
                    "kind": "player",
                    "name": "missing",
                    "layers": {"band": "band/missing"},
                }
            ]
        },
    }
    (root / "nameplate-set.json").write_text(json.dumps(plates))
    files = []
    for kind in ("head", "body", "cos", "paint", "puchi", "background"):
        sha, size = cached(root, kind)
        files.append({"kind": kind, "id": 9, "size": size, "sha256": sha})
    files.append({"kind": "paint", "id": 7, "size": 3, "sha256": "../x"})
    (root / "don-looks.json").write_text(json.dumps({"private-key": {"files": files}}))


def test_native_defaults_and_cache_isolation(tmp_path):
    assert normalize({}) == {
        "colors": COLORS,
        "name": "",
        "title": "TaikoLab",
        "parts": {},
    }
    assert for_player({}, tmp_path, normalize({})) is None
    assert normalize({"title": ""})["title"] == ""
    assert current(tmp_path) == normalize({})
    (tmp_path / "appearance.json").write_text("[]")
    assert current(tmp_path) == normalize({})
    with pytest.raises(Problem):
        cache_root({"appearance_cache": "../relative"}, None)
    assert Wardrobe({}, None).public(normalize({}))["groups"] == []
    assert not (tmp_path / "objects").exists()


@pytest.mark.parametrize(
    "value",
    [
        {"name": "<size>bad"},
        {"title": "a\nb"},
        {"name": "名" * 13},
        {"title": "题" * 21},
        {"colors": ["#000000"]},
        {"colors": ["#FFFFFF", "#FFFFFF", "red"]},
        {"parts": {"head": "1"}},
        {"parts": {"head": "1", "body": "1", "cos": "2"}},
        {"parts": {"cos": 1}},
        {"parts": {"path": "/tmp"}},
        {"files": []},
        {"cacheRoot": "/tmp"},
        [],
        None,
    ],
)
def test_unsafe_appearance(value):
    with pytest.raises(Problem):
        normalize(value)


def test_choices_and_local_only_resolution(tmp_path):
    manifests(tmp_path)
    config = {"appearance_cache": str(tmp_path), "appearance_cloud": False}
    w = Wardrobe(config, None)
    assert set(w.plates) == {"gold", "ai:gold"}
    assert len(w.files) == 6
    look = normalize(
        {
            "name": " 小奏 ",
            "title": "测试",
            "colors": ["#adc123"] * 3,
            "parts": {"head": "9", "body": "9", "plate": "ai:gold", "puchi": "9"},
        }
    )
    public = w.public(look)
    doc = json.dumps(public)
    assert "private-key" not in doc and "sha256" not in doc and str(tmp_path) not in doc
    assert len(public["groups"]) == 7
    resolved = w.resolve(look)
    assert resolved["name"] == "小奏" and resolved["colors"][0] == "#ADC123"
    assert resolved["plate"] == "ai:gold"
    assert {f["kind"] for f in resolved["files"]} == {"head", "body", "puchi"}
    with pytest.raises(Problem):
        w.resolve(normalize({"parts": {"plate": "missing"}}))
    with pytest.raises(Problem):
        w.resolve(normalize({"parts": {"paint": "7"}}))
    (tmp_path / "don-looks.json").write_text("{invalid")
    assert "缺失" in Wardrobe(config, None).public(look)["hint"]
    assert (tmp_path / "nameplate-set.json").exists()


def test_macos_uses_the_linked_game_cache(tmp_path):
    data = tmp_path / "OurTaikoPlay.app/Contents/Resources/Data/data.unity3d"
    data.parent.mkdir(parents=True)
    data.touch()
    app = tmp_path / "OurTaikoCapture.app/Contents"
    (app / "Resources/Data").mkdir(parents=True)
    (app / "Resources/Data/data.unity3d").symlink_to(data)
    assert (
        cache_root({}, app / "MacOS/OurTaikoCapture")
        == tmp_path / "OurTaikoPlay.app/cache/fanmade"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("native", [True, False])
async def test_web_appearance_save_and_reload(tmp_path, monkeypatch, native):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    pytest.importorskip("astrbot")
    from astrbot.api.web import PluginRequest, bind_request_context
    from starlette.requests import Request

    from ..main import Context, StarTools, TaikoAI
    from ..ourtaiko import CAPTURE, LIGHT
    from ..service import Studio

    manifests(tmp_path)
    monkeypatch.setattr(StarTools, "get_data_dir", lambda _: tmp_path)
    parts = {"plate": "ai:gold"}
    if native:
        monkeypatch.setattr(
            "{}.main.player_path".format(__package__.rsplit(".", 1)[0]),
            lambda *_: Path("/test/player"),
        )
    else:
        (tmp_path / "appearance.json").write_text(json.dumps({"parts": parts}))
    host = SimpleNamespace(registered_web_apis=[])
    host.register_web_api = Context.register_web_api.__get__(host)
    config = {"appearance_cache": str(tmp_path), "appearance_cloud": False}
    config["renderer"] = CAPTURE if native else LIGHT
    plugin = TaikoAI(host, config)
    _, handler, methods, _ = next(
        r for r in host.registered_web_apis if r[0].endswith("/appearance")
    )
    assert set(methods) == {"GET", "POST"}

    async def call(method, payload=None):
        async def receive():
            return {
                "type": "http.request",
                "body": json.dumps(payload).encode(),
                "more_body": False,
            }

        req = Request(
            {
                "type": "http",
                "method": method,
                "path": "/appearance",
                "headers": [],
                "query_string": b"",
            },
            receive,
        )
        with bind_request_context(PluginRequest(req, username="admin")):
            res = await handler()
        return res.status_code, json.loads(res.body)

    look = normalize({"name": "小奏", "title": "测试", "parts": parts})
    try:
        status, data = await call("GET")
        assert status == 200 and len(data["groups"]) == (7 if native else 0)
        payload = look if native else {**look, "parts": {}}
        assert await call("POST", payload) == (200, {"appearance": look})
        assert (await call("POST", {"cacheRoot": "invalid"}))[0] == 400
        assert (await call("GET"))[1]["appearance"] == look
        assert Studio(tmp_path, config).appearance == look
    finally:
        await plugin.terminate()
