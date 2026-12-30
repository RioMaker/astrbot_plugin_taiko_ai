"""Check the silhouettes, joins and hit-driven transitions on a transparent lane."""

import math

import pytest
from PIL import Image, ImageDraw

from ..balloon_art import POP_SECONDS, draw_balloon

X, Y = 96, 100


def render(kind=7, count=0, *, target=12, age=math.inf, layers=None, icon=None):
    lane = Image.new("RGBA", (320, 200))
    draw_balloon(
        lane,
        layers or {},
        kind,
        X,
        Y,
        icon,
        count,
        target,
        age,
        target > 0 and count >= target,
    )
    return lane


@pytest.mark.parametrize("layers", [{}, {"tja": True}])
def test_balloon_keeps_a_short_connected_tail_until_the_first_hit(layers):
    approach = render(layers=layers)
    assert approach.tobytes() == render(target=9999, layers=layers).tobytes()
    alpha = approach.getchannel("A")
    assert all(alpha.getpixel((x, Y)) > 200 for x in range(X, X + 84))
    # Slim neck, rounded pouch. No long bar beyond the tip.
    assert alpha.getpixel((X + 34, Y - 10)) == 0
    assert alpha.getpixel((X + 73, Y - 10)) == 255
    assert alpha.getbbox()[2] <= X + 92
    heights = [
        render(7, i, layers=layers).crop((X + 38, 0, X + 134, 200)).getbbox()[3]
        for i in (0, 1, 2, 4, 6, 8, 10)
    ]
    assert heights == sorted(set(heights))
    assert render(count=20, target=0, layers=layers) == render(count=1, layers=layers)


def test_local_face_keeps_its_expression_and_source_pixels():
    face = Image.new("RGBA", (43, 43), (133, 201, 42, 255))
    face.putpixel((21, 21), (0, 0, 0, 255))
    lane = render(icon=face)
    red, green, blue, _ = lane.getpixel((X, Y - 8))
    assert red > green > blue
    assert lane.getpixel((X, Y)) == (0, 0, 0, 255)
    assert face.getpixel((21, 13)) == (133, 201, 42, 255)


def test_party_popper_is_a_gold_split_ball_without_a_tail():
    lane = render(9, icon=Image.new("RGBA", (63, 63), "lime"))
    assert lane.getbbox()[2] <= X + 35
    assert lane.getpixel((X - 8, Y))[0] > 200
    assert lane.getpixel((X + 8, Y))[0] > 200
    assert lane.getpixel((X, Y))[0] < 80
    assert render(9, 1, age=0).getbbox()[2] > lane.getbbox()[2]


@pytest.mark.parametrize("kind", [7, 9])
def test_pop_is_a_seekable_flash_and_stops_at_the_deadline(kind):
    contact = render(kind, 12, age=0)
    confetti = render(kind, 12, age=0.3)
    assert contact.getbbox() and confetti.getbbox()
    assert contact.tobytes() != confetti.tobytes()
    assert render(kind, 12, age=POP_SECONDS).getbbox() is None
    assert contact.tobytes() == render(kind, 12, age=0).tobytes()


def test_padded_atlas_uses_the_original_seam_and_inflation_cels():
    head = Image.new("RGBA", (96, 96))
    ImageDraw.Draw(head).rectangle((36, 42, 95, 54), "gold")
    layers = {
        "balloon_tail": Image.new("RGBA", (96, 96), "red"),
        "inflation": [Image.new("RGBA", (192, 180), (i, 0, 0, 255)) for i in range(8)],
    }
    approach = render(layers=layers, icon=head)
    assert approach.getpixel((X + 38, Y)) == (255, 215, 0, 255)
    assert approach.getpixel((X + 39, Y)) == (255, 0, 0, 255)
    for count, cel in zip((1, 2, 4, 6, 8, 10), (0, 2, 3, 4, 5, 6), strict=True):
        inflated = render(count=count, layers=layers, icon=head)
        assert inflated.getpixel((X + 109, Y - 6)) == (cel, 0, 0, 255)


def test_partial_atlas_keeps_a_connected_pouch_and_respects_tja_priority():
    body = Image.new("RGBA", (192, 180))
    head = Image.new("RGBA", (96, 96))
    layers = {"inflation": [body] * 8}
    assert render(icon=head, count=1, layers=layers) == render(count=1)
    body.paste("pink", (63, 80, 150, 120))
    image = render(count=1, layers=layers)
    assert all(image.getpixel((X + i, Y))[3] > 160 for i in range(70))
    assert image.getpixel((X + 31, Y)) == (255, 192, 203, 255)
    assert render(count=1, layers={**layers, "tja": True}) == render(
        count=1, layers={"tja": True}
    )
