"""Check the drumroll geometry without depending on an installed skin."""

import math

import pytest
from PIL import Image, ImageDraw

from ..playback import token
from ..roll_art import draw_roll


def render(*, x=48, right=139, kind=5, layers=None, count=0, age=math.inf):
    layers = layers or {}
    icon = layers.get(kind) or token(kind, kind == 6)
    frame = Image.new("RGB", (200, 96))
    draw_roll(frame, layers, kind, x, 48, right, icon, count, age)
    return frame


@pytest.mark.parametrize("layers", [{}, {"tja": True}])
def test_round_caps_fixed_diameter_and_short_notes(layers):
    heights = []
    for kind in (5, 6):
        frame = render(kind=kind, layers=layers)
        _, top, end, bottom = frame.getbbox()
        heights.append(bottom - top)
        assert abs((end - 139) * 2 - heights[-1]) <= 4
        assert frame.getpixel((end - 3, top + 3)) == (0, 0, 0)
        assert all(frame.getpixel((i, 48))[0] > 220 for i in range(92, 145))
        # Resizing a roll should affect only the straight portion.
        short = render(kind=kind, layers=layers, right=108)
        assert short.crop((108, 0, 158, 96)) == frame.crop((139, 0, 189, 96))
        assert render(kind=kind, layers=layers, right=48).getbbox()
    assert heights[1] > heights[0]


def test_clipped_roll_heats_from_its_own_strikes_and_cools():
    def strip(count, age):
        return render(x=-100_000, right=200_000, count=count, age=age)

    cold = strip(0, 0)
    warm = strip(3, 0.04)
    hot = strip(12, 0.02)
    assert (
        cold.getpixel((0, 48))[1] > warm.getpixel((0, 48))[1] > hot.getpixel((0, 48))[1]
    )
    assert hot.getpixel((0, 48)) == hot.getpixel((199, 48))
    assert strip(12, 0.35) == cold
    assert strip(3, 0.04) == warm


def test_padded_atlas_with_or_without_its_own_strip():
    head = Image.new("RGBA", (96, 96))
    assert render(layers={5: head}) == render(layers={"tja": True})
    ImageDraw.Draw(head).ellipse((27, 27, 68, 68), "white")
    layers = {5: head}
    fallback = render(layers=layers)
    assert fallback.getbbox()[1::2] == (27, 69)
    body = Image.new("RGBA", (36, 96))
    body.paste("red", (0, 28, 36, 68))
    cap = Image.new("RGBA", (40, 96))
    cap.paste("orange", (0, 28, 24, 68))
    layers["roll", 5] = body, cap
    native = render(layers=layers)
    assert native.getpixel((138, 48)) == (255, 0, 0)
    assert native.getpixel((139, 48)) == (255, 165, 0)
    assert render(layers={**layers, "tja": True}) == render(layers={"tja": True})


def test_local_head_corners_and_odd_width_join():
    # Local 020 contains the first half-head of straight bar behind the face.
    head = Image.new("RGBA", (43, 43))
    draw = ImageDraw.Draw(head)
    draw.rectangle((21, 0, 42, 42), "gold")
    draw.ellipse((0, 0, 42, 42), "white")
    body = Image.new("RGBA", (43, 43), "gold")
    cap = Image.new("RGBA", (22, 43))
    ImageDraw.Draw(cap).ellipse((-21, 0, 21, 42), "gold")
    layers = {5: head, ("roll", 5): (body, cap)}
    tiny = render(layers=layers, right=51)
    assert tiny.getpixel((68, 28)) == (0, 0, 0)
    assert tiny.getpixel((48, 48)) == (255, 255, 255)
    for end in (139, 140):
        frame = render(layers=layers, right=end)
        assert all(
            frame.getpixel((i, 48)) == (255, 215, 0) for i in range(70, end + 22)
        )
    assert head.getpixel((40, 1)) == (255, 215, 0, 255)
