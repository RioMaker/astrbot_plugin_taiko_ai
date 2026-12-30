"""Use a local data-only TJA fixture. No other plugin installation is required."""

import wave

import numpy as np
import pytest
from PIL import Image

from .. import media, theme, tja_art
from ..chart import Problem, parse
from ..performance import Profile, perform
from ..playback import Playback
from ..theme import Theme
from .test_playback import demo, resource


def asset(root, key):
    path = root / "assets" / tja_art.FILES[key]
    path.parent.mkdir(exist_ok=True, parents=True)
    return path


def make_art(root):
    Image.new("RGBA", (128, 128), "white").save(asset(root, "tja_disc"))
    Image.new("RGBA", (60, 60), "magenta").save(asset(root, "tja_oni"))
    Image.new("RGBA", (60, 60), "lime").save(asset(root, "tja_edit"))


def test_auto_discovery_overlay_and_custom_priority(tmp_path, monkeypatch):
    sibling = tmp_path / "astrbot_plugin_tja_generator"
    monkeypatch.setattr(theme, "TJA_PLUGIN", sibling)
    monkeypatch.setattr(theme, "BUNDLED", tmp_path / "empty")
    config = {"tja_assets_dir": "auto"}
    assert not Theme.read(config).paths
    make_art(sibling)
    (sibling / "video.py").write_text('raise AssertionError("should not import")')
    assert not Theme.read({"tja_assets_dir": ""}).paths
    assert (
        Theme.read(config).paths
        == Theme.read({"tja_assets_dir": str(sibling / "assets")}).paths
    )
    stage = tmp_path / "stage"
    Image.new("RGB", (960, 270), "navy").save(resource(stage, "scene_png"))
    config["theme_dir"] = str(stage)
    play = Playback(demo(), Theme.read(config))
    assert play.frame(1.5).getpixel((31, 325)) == (0, 0, 128)
    for i in (1, 2, 3, 4):
        tile = play.flying[i]
        assert tile.size == ((43, 43) if i < 3 else (59, 59))
        assert tile.getpixel((tile.width // 2, tile.height // 2))[:3] == (
            (255, 244, 220) if i % 2 else (239, 252, 255)
        )
        assert tile.getpixel((tile.width // 2, 10))[:3] == (
            (236, 120, 89) if i % 2 else (104, 201, 208)
        )
    assert play.layers["target"].size == (68, 68)
    Image.new("RGBA", (64, 64), "blue").save(resource(stage, "target"))
    assert "tja_disc" not in Theme.read(config).paths
    config["tja_assets_dir"] = str(sibling)
    assert Theme.read(config).load(False)["target"].size == (68, 68)


@pytest.mark.parametrize(
    ("course", "color"), (("Oni", (255, 0, 255)), ("Edit", (0, 255, 0)))
)
def test_tja_badges_on_lane_and_result(tmp_path, course, color):
    make_art(tmp_path)
    chart = parse(
        f"BPM:120\nCOURSE:{course}\nLEVEL:8\n#START\n1234,\n#END".encode(), course
    )
    take = perform(chart, Profile(15.5), arcade=True)
    art = Playback(take, Theme.read({"tja_assets_dir": str(tmp_path)}))
    assert art.frame(0).getpixel((35, 197)) == color
    assert art.result.getpixel((42, 102)) == color


def test_tja_samples_and_timing(tmp_path):
    make_art(tmp_path)
    for key, amplitude in (("don", 12000), ("ka", -16000)):
        with wave.open(str(asset(tmp_path, key)), "wb") as out:
            out.setparams((1, 2, media.RATE, 0, "NONE", ""))
            out.writeframes(np.full(100, amplitude, dtype="<i2").tobytes())
    art = Theme.read({"tja_assets_dir": str(tmp_path)})
    assert art.sound == "TJA 咚咔采样"
    take = perform(parse(b"BPM:120\n#START\n1234,\n#END"), Profile(15.5), arcade=True)
    wav, _ = media.mix(take, 1.5, 5, None, tmp_path, theme=art)
    pcm = np.fromfile(wav, "<i2").reshape((-1, 2))
    for h, n in zip(
        take.hits,
        (12000 * 0.28, -16000 * 0.28, 12000 * 0.38, -16000 * 0.38),
        strict=True,
    ):
        at = round((1.5 + h.time) * media.RATE)
        assert pcm[at - 1, 0] == 0 and pcm[at + 100, 0] == 0
        assert pcm[at, 0] == pytest.approx(n * 0.88, abs=2)
    asset(tmp_path, "ka").unlink()
    with pytest.raises(Problem, match="TJA 鼓声"):
        Theme.read({"tja_assets_dir": str(tmp_path)})


def test_tja_invalid_or_escaped_art(tmp_path):
    conf = {"tja_assets_dir": str(tmp_path)}
    with pytest.raises(Problem, match="TJA 音符"):
        Theme.read(conf)
    disc = asset(tmp_path, "tja_disc")
    disc.write_text("version https://git-lfs.github.com/spec/v1\n")
    with pytest.raises(Problem, match="TJA 音符"):
        Theme.read(conf)
    Image.new("RGBA", (24, 24)).save(disc)
    with pytest.raises(Problem, match="128"):
        Theme.read(conf).load(True)
    outside = tmp_path / "outside.png"
    disc.rename(outside)
    disc.symlink_to(outside)
    with pytest.raises(Problem, match="路径"):
        Theme.read(conf)
