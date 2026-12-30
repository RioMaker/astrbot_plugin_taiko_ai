"""Data-only themes must work independently of any installed game or song."""

import wave

import numpy as np
import pytest
from PIL import Image

from .. import media, theme
from ..chart import Problem
from ..playback import Playback
from ..single import ResultSequence, ending_at
from ..theme import Theme
from .test_playback import demo, resource
from .test_tja_art import make_art


def picture(folder, key, color):
    art = Image.new("RGBA", (40, 40))
    art.paste(color, (4, 4, 36, 36))
    art.save(resource(folder, key))


def cue(folder, name, frames=100):
    with wave.open(str(resource(folder, "cue_" + name)), "wb") as stream:
        stream.setparams((1, 2, media.RATE, 0, "NONE", ""))
        stream.writeframes(np.full(frames, 12000, dtype="<i2").tobytes())


def test_local_icons_actors_and_seek(tmp_path, monkeypatch):
    sibling = tmp_path / "tja"
    make_art(sibling)
    monkeypatch.setattr(theme, "TJA_PLUGIN", sibling)
    for key in (
        "icon1",
        "icon2",
        "icon20",
        "icon21",
        "icon22",
        "icon23",
        "icon29",
        "icon33",
        "actor_idle",
        "actor_rest",
        "actor_cheer",
        "actor_friend0",
        "actor_perfect",
    ):
        picture(tmp_path, key, "gold")
    picture(tmp_path, "actor_don", "red")
    config = {"theme_dir": str(tmp_path), "tja_assets_dir": "auto"}
    skin = Theme.read(config)
    assert "tja_disc" not in skin.paths
    play = Playback(demo(14.5), skin)
    assert play.flying[1].size == (43, 43)
    assert play.flying[3].size == (63, 63)
    assert play.layers["roll", 5][1].size == (22, 43)
    assert play.layers["良"].height == 36
    assert play.layers["course", 3].height == 44
    frame = play.frame(2.1).tobytes()
    for t in (0.01, 11.18, 17.9, -0.25, 2.4):
        play.frame(t)
    assert frame == play.frame(2.1).tobytes()
    assert play.board.hero[0] is play.layers["actor_rest"]
    assert play.board.reaction is play.layers["actor_cheer"]
    assert play.result.getpixel((119, 390)) == (255, 215, 0)
    config["tja_assets_dir"] = str(sibling)
    assert Theme.read(config).load(False)[1].getpixel((21, 21))[:3] == (255, 244, 220)


def test_local_files_are_optional_and_checked(tmp_path):
    cfg = {"theme_dir": str(tmp_path)}
    cue(tmp_path, "don")
    with pytest.raises(Problem, match="同时提供"):
        Theme.read(cfg)
    cue(tmp_path, "ka")
    assert Theme.read(cfg).sound == "本地主题鼓声"
    picture(tmp_path, "actor_idle", (0, 0, 0, 0))
    with pytest.raises(Problem, match="idle.png"):
        Theme.read(cfg).load(True)
    resource(tmp_path, "actor_don").symlink_to(resource(tmp_path, "actor_idle"))
    with pytest.raises(Problem, match="路径"):
        Theme.read(cfg)
    cue(tmp_path, "complete", 3 * media.RATE + 1)
    with pytest.raises(Problem, match="3 秒"):
        media.pcm_sample(resource(tmp_path, "cue_complete"), 3)


@pytest.mark.parametrize("seconds", [4, 15])
def test_cues_use_actual_hits_and_result_clock(tmp_path, seconds):
    for name in ("balloon", "combo50", "combo100", "full", "meter", "row"):
        cue(tmp_path, name)
    cue(tmp_path, "complete", media.RATE * 2)
    take = demo(14.5)
    seq = ResultSequence.from_take(take)
    speed = seq.speed(full=seconds != 4)
    paths = Theme.read({"theme_dir": str(tmp_path)}).paths
    lead, result = 1.5, 23.25
    cues = media.theme_cues(take, paths, lead, result, seconds)
    starts = [when for when, _ in cues]
    pop = next(h.time for h in take.hits if h.verdict == "击破")
    combo = next(
        h.time for h, s in zip(take.hits, take.states[1:], strict=True) if s.combo == 50
    )
    for expected in (
        lead + pop,
        lead + combo,
        lead + ending_at(take, result - lead),
        result + (seq.gauge_at + seq.cell_time) / speed,
        result + seq.row_at(4) / speed,
        result + seq.crown_at / speed,
    ):
        assert starts.count(round(expected * media.RATE)) == 1
    assert sum(when < result * media.RATE for when in starts) == 3
    assert cues[-1][0] + len(cues[-1][1]) < (result + seconds) * media.RATE
    if seconds == 15:
        assert starts[-1] == round((result + seq.message_at) * media.RATE)
        assert len(cues) == 3 + 50 + 5 + 2 + 1


def test_local_rolls_keep_timing_without_long_overlapping_tails(tmp_path):
    for name in ("don", "ka"):
        cue(tmp_path, name, media.RATE)
    skin = Theme.read({"theme_dir": str(tmp_path)})
    take = demo(14.5)
    kit = media.theme_sounds(skin, tmp_path)
    strikes = media.strikes_for(take, 1.5, kit, soften_rolls=True)
    for hit, (at, sample) in zip(take.hits, strikes, strict=True):
        assert at == round((hit.time + 1.5) * media.RATE)
        if hit.note.tap:
            assert len(sample) == media.RATE
        else:
            assert len(sample) <= media.RATE // 10 and 0 < sample[-1] < sample[0] * 0.01


@pytest.mark.asyncio
async def test_persistent_skin_survives_update_and_respects_overrides(
    tmp_path, monkeypatch
):
    from ..service import Studio

    bundled = tmp_path / "package" / "assets" / "ourtaiko"
    public = tmp_path / "custom"
    data = tmp_path / "plugin_data"
    local = data / "Taiko-Local"
    sibling = tmp_path / "generator"
    make_art(sibling)
    monkeypatch.setattr(theme, "TJA_PLUGIN", sibling)
    monkeypatch.setattr(theme, "BUNDLED", bundled)
    picture(bundled, "icon1", "purple")
    picture(public, "icon1", "black")
    picture(local, "actor_idle", "red")
    picture(local, "icon1", "blue")
    for name in ("don", "ka"):
        cue(local, name)
    config = {"theme_dir": "", "tja_assets_dir": "auto", "full_result": True}
    studio = Studio(data, config)
    try:
        assert studio.full_result
        selected = await studio.theme()
        assert selected.title == "本地祭典" and selected.sound == "本地主题鼓声"
        assert selected.paths["icon1"] == resource(local, "icon1")
        assert "tja_disc" not in selected.paths
        config["theme_dir"] = str(public)
        assert (await studio.theme()).paths["icon1"] == resource(public, "icon1")
        config["theme_dir"] = ""
        config["tja_assets_dir"] = str(sibling)
        assert (await studio.theme()).title == "本地角色 · TJA 音符"
        config["tja_assets_dir"] = "auto"
        local.rename(data / "backup")
        assert (await studio.theme()).paths["icon1"] == resource(bundled, "icon1")
        local.symlink_to(public, target_is_directory=True)
        assert (await studio.theme()).paths["icon1"] == resource(bundled, "icon1")
        config["renderer"] = "内置舞台"
        assert await studio.theme() is None and not studio.full_result
    finally:
        await studio.close()
