"""The user's score art can be read without loading the neighbouring plugin."""

import struct

import pytest
from PIL import Image

from .. import award_art
from ..chart import Problem
from ..hud import medal, rank_frame
from ..playback import Playback
from ..theme import Theme
from .test_playback import demo, resource


def sheet(path):
    atlas = Image.new("RGBA", (568, 868))
    for rank in range(1, 8):
        for frame in range(1 if rank == 1 else 4):
            x, y = frame * 142 + 4, (rank - 1) * 124 + 6
            atlas.paste((rank * 30, frame * 80, 10, 255), (x, y, x + 100, y + 100))
    atlas.save(path)


def profile(tmp_path, monkeypatch, folder):
    monkeypatch.setattr(award_art, "PLUGIN_ROOT", tmp_path)
    root = tmp_path / folder / "resource/image"
    root.mkdir(parents=True)
    (root.parent.parent / "__init__.py").write_text('raise AssertionError("data only")')
    sheet(root / "ScoreRank.png")
    for name, colour in (("yinguan", "cyan"), ("jinguan", "gold"), ("hongguan", "red")):
        image = Image.new("RGBA", (180, 180))
        image.paste(colour, (20, 26, 166, 160))
        image.save(root / (name + ".png"))
    return root


@pytest.mark.parametrize("folder", award_art.RP_FOLDERS)
def test_score_rows_and_sweep_are_seekable(tmp_path, monkeypatch, folder):
    root = profile(tmp_path, monkeypatch, folder)
    path = root / "ScoreRank.png"
    data = path.read_bytes()
    # The original atlas has an invalid checksum on its optional ICC chunk.
    extra = struct.pack(">I", 5) + b"iCCPabc\0\0" + bytes(4)
    data = data[:33] + extra + data[33:]
    path.write_bytes(data)
    layers = Theme.read({}).load(True)
    assert path.read_bytes() == data
    assert rank_frame(layers, 0, 1) is None
    for rank in range(1, 8):
        base = rank_frame(layers, rank, 1)
        assert base.getpixel((36, 36)) == (rank * 30, 0, 10, 255)
        assert rank_frame(layers, rank, -0.01) is None
        assert rank_frame(layers, rank, 0.28) is base
        assert rank_frame(layers, rank, 0.50) is base
        highlights = [rank_frame(layers, rank, t) for t in (0.36, 0.41, 0.46)]
        assert all(h.size == base.size for h in highlights)
        assert [h.getpixel((36, 36))[1] for h in highlights] == (
            [0, 0, 0] if rank == 1 else [52, 104, 156]
        )
    off = Theme.read({"use_rp_awards": False}).load(True)
    assert rank_frame(off, 7, 1) is medal(7) and "crown_fc" not in off


@pytest.mark.parametrize(
    "level,rank,crown",
    [
        (0, 0, None),
        (4.4, 2, None),
        (8.55, 4, "crown_clear"),
        (12.3, 6, "crown_fc"),
        (14.5, 7, "crown_dfc"),
    ],
)
def test_white_lane_and_result_keep_score_and_crown_independent(
    tmp_path, monkeypatch, level, rank, crown
):
    profile(tmp_path, monkeypatch, award_art.RP_FOLDERS[0])
    play = Playback(demo(level), Theme.read({"background": "空白"}))
    assert play.sequence.rank == rank
    if rank:
        colour = (rank * 30, 0, 10)
        t = play.ranks[-1][0] + 0.30
        assert play.frame(t).getpixel((76, 69)) == colour
        assert play.result.getpixel((335, 254)) == colour
        shine = (rank * 30, 104, 10)
        assert play.frame(t + 0.11).getpixel((76, 69)) == shine
        outro = play.outro(play.sequence.rank_at / play.board.speed + 0.41)
        # The result animation composites several partially transparent copies.
        assert outro.getpixel((335, 254)) == pytest.approx(shine, abs=3)
    if crown:
        assert play.board.crown is play.layers[crown]
        assert play.board.crown.height == 76
        assert abs(play.board.crown.width - 76 * 146 / 134) <= 1
        assert (
            play.result.getpixel((436, 254))
            == play.layers[crown].getpixel((40, 38))[:3]
        )
    else:
        assert play.board.crown is None


def test_explicit_art_beats_automatic_discovery(tmp_path, monkeypatch):
    profile(tmp_path, monkeypatch, award_art.RP_FOLDERS[0])
    skin = tmp_path / "skin"
    Image.new("RGBA", (44, 44), "lime").save(resource(skin, "rank5"))
    Image.new("RGBA", (44, 44), "blue").save(resource(skin, "icon18"))
    Image.new("RGBA", (44, 44), "pink").save(resource(skin, "multi_crown_dfc"))
    layers = Theme.read({"theme_dir": str(skin)}).load(True)
    assert rank_frame(layers, 5, 0.41).getpixel((40, 40))[:3] == (0, 255, 0)
    assert ("rank_shine", 4) in layers
    assert layers["crown_fc"].getpixel((5, 5))[:3] == (0, 0, 255)
    assert "crown_dfc" not in layers and "crown_clear" in layers
    Image.new("RGBA", (44, 44), "lime").save(resource(skin, "award_crown_fc"))
    sheet(resource(skin, "award_ranks"))
    manual = Theme.read({"theme_dir": str(skin), "use_rp_awards": False}).load(True)
    assert manual["crown_fc"].getpixel((5, 5))[:3] == (0, 255, 0)
    assert ("rank_shine", 5) in manual
    assert "crown_clear" not in manual


def test_optional_art_does_not_break_the_theme(tmp_path, monkeypatch):
    root = profile(tmp_path, monkeypatch, award_art.RP_FOLDERS[0])
    (root / "ScoreRank.png").write_bytes(
        b"version https://git-lfs.github.com/spec/v1\n"
    )
    (root / "jinguan.png").rename(tmp_path / "outside.png")
    (root / "jinguan.png").symlink_to(tmp_path / "outside.png")
    layers = Theme.read({}).load(True)
    assert "rank1" not in layers and "crown_fc" not in layers
    assert "crown_clear" in layers
    skin = tmp_path / "bad"
    Image.new("RGBA", (142, 124), "red").save(resource(skin, "award_ranks"))
    with pytest.raises(Problem, match="ScoreRank.png"):
        Theme.read({"theme_dir": str(skin)}).load(True)
