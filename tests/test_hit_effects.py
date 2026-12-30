"""Deterministic judgement flashes on the 960 × 540 presentation clock."""

import pytest
from PIL import Image

from ..chart import Note
from ..hit_effects import draw_hit, landing
from ..performance import Hit


def flash(kind, verdict, age, *, count=0, layers=None):
    canvas = Image.new("RGB", (160, 160))
    hit = Hit(1, Note(1, kind, 600, 2), verdict, count)
    draw_hit(canvas, layers or {}, 80, 80, hit, age)
    return canvas


def test_tap_flash_follows_judgement_and_chart_time():
    peak = flash(1, "良", 0.067)
    silver = flash(2, "可", 0.067)
    assert peak.getpixel((80, 80))[2] < silver.getpixel((80, 80))[2]
    assert peak.getbbox()[0] < flash(1, "良", 0).getbbox()[0]
    assert flash(3, "良", 0.067).getbbox()[0] < peak.getbbox()[0]
    assert flash(4, "可", 0.067).getbbox()[0] < silver.getbbox()[0]
    assert sum(flash(1, "良", 0.18).tobytes()) < sum(peak.tobytes())
    assert flash(1, "良", -0.01).getbbox() is None
    assert flash(1, "良", 0.2).getbbox() is None
    assert flash(1, "不可", 0.01).getbbox() is None
    assert flash(1, "良", 0.067) == peak


def test_custom_burst_is_local_to_the_theme_and_good_taps():
    tile = Image.new("RGBA", (40, 40), "magenta")
    layers = {"burst": tile}
    before = flash(1, "良", 0.05)
    mounted = flash(1, "良", 0.05, layers=layers)
    assert mounted.getpixel((80, 80)) == (255, 0, 255)
    assert flash(1, "可", 0.05, layers=layers) == flash(1, "可", 0.05)
    assert mounted != before == flash(1, "良", 0.05)
    assert tile == Image.new("RGBA", tile.size, "magenta")


@pytest.mark.parametrize(
    "kind,verdict", [(5, "连打"), (6, "连打"), (7, "气球"), (9, "气球")]
)
def test_long_hits_alternate_without_filling_the_target(kind, verdict):
    first = flash(kind, verdict, 0, count=1)
    assert first.getbbox() and first.getpixel((80, 80)) == (0, 0, 0)
    for fps in (20, 30, 60):
        assert first != flash(kind, verdict, 0, count=1 + 60 // fps)
    assert flash(kind, verdict, 0.1, count=2).getbbox() is None
    if verdict == "气球":
        assert flash(kind, "击破", 0, count=3).getbbox() is None


def test_landing_leaves_the_soul_centre_clear():
    for radius, step in ((46, 0), (87, 7)):
        tile = landing(radius, step)
        c = tile.width // 2
        assert tile.getbbox()
        assert tile.crop((c - 18, c - 18, c + 18, c + 18)).getbbox() is None
