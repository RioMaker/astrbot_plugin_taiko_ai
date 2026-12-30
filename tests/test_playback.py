"""Headless single-player rendering, optional theme layers and upgrade paths."""

import asyncio
import struct
import subprocess
import wave
import zlib
from io import BytesIO
from threading import Event
from unittest.mock import AsyncMock

import numpy as np
import pytest
from PIL import Image

from .. import media
from ..appearance import normalize
from ..chart import Problem, parse
from ..ourtaiko import CAPTURE, LIGHT, player_path, renderer_name
from ..performance import ASSETS, Profile, perform
from ..playback import Playback
from ..service import Studio
from ..theme import FILES, Theme
from .test_video import make_wave


def demo(level=15.5):
    return perform(
        parse((ASSETS / "demo.tja").read_bytes()), Profile(level), arcade=True
    )


@pytest.mark.parametrize(
    "saved",
    [{}, {"renderer": "OurTaikoPlay"}, {"renderer": LIGHT}, {"renderer": "unknown"}],
)
def test_no_capture_unless_explicit(tmp_path, saved):
    config = {**saved, "ourtaiko_player": "/no/such/player"}
    assert renderer_name(config) == LIGHT
    assert player_path(config, tmp_path) is None
    assert player_path({"renderer": "内置舞台"}, tmp_path) is None
    with pytest.raises(Problem, match="OurTaikoCapture"):
        player_path({**config, "renderer": CAPTURE}, tmp_path)


@pytest.mark.asyncio
async def test_upgraded_studio_has_no_game_dependency(tmp_path, monkeypatch):
    studio = Studio(
        tmp_path, {"renderer": "OurTaikoPlay", "fps": "20", "ourtaiko_player": "/bad"}
    )
    monkeypatch.setattr(
        media, "capture", lambda *a, **kw: pytest.fail("launched Unity")
    )
    monkeypatch.setattr(media, "mux", lambda *a: pytest.fail("unnecessary second pass"))
    monkeypatch.setattr(
        studio.dressing, "resolve", AsyncMock(side_effect=AssertionError)
    )
    monkeypatch.setattr(studio.fitting, "still", AsyncMock(side_effect=AssertionError))
    look = normalize({"name": "小奏", "parts": {"cos": "9"}})
    try:
        before = await studio.preview_look(None, look, 15.5)
        with Image.open(BytesIO(before)) as shot:
            assert shot.size == (960, 540)
        assert before != await studio.preview_look(None, {**look, "name": "AI"}, 15.5)
        _, job = studio.start(
            "panel",
            {
                "song": "示例",
                "level": 9.5,
                "appearance": look,
                "renderer": CAPTURE,
                "theme_dir": "/bad",
            },
        )
        await job.task
        assert not job.error and LIGHT in job.report and "772,830" in job.report
        assert "合成鼓声" in job.report and job.progress == 100
        assert list(studio.folder.iterdir()) == [job.path]
        decoded = await asyncio.to_thread(
            subprocess.run,
            [
                media.ffmpeg(),
                "-hide_banner",
                "-xerror",
                "-i",
                str(job.path),
                "-f",
                "null",
                "-",
            ],
            check=True,
            capture_output=True,
        )
        assert all(
            word in decoded.stderr.decode()
            for word in ("OurTaikoPlay", "20 fps", "h264", "aac", "960x540")
        )
        studio.dressing.resolve.assert_not_called()
        studio.fitting.still.assert_not_called()
    finally:
        await studio.close()


@pytest.mark.parametrize(
    ("level", "points", "best"), [(0, 0, 0), (9.5, 772830, 11), (15.5, 1003080, 54)]
)
def test_practice_matches_native_reference(level, points, best):
    take = demo(level)
    assert take.final.points == points and take.final.best == best
    assert all(a.points <= b.points for a, b in zip(take.states, take.states[1:]))
    assert all(0 <= s.soul <= 1 for s in take.states)


@pytest.mark.parametrize(
    "course,threshold",
    [("Easy", 0.6), ("Normal", 0.7), ("Hard", 0.7), ("Oni", 0.8), ("Edit", 0.8)],
)
def test_threshold_and_rounding(course, threshold):
    take = perform(
        parse(f"COURSE:{course}\nLEVEL:4\n#START\n123,\n#END".encode()),
        Profile(15.5),
        arcade=True,
    )
    assert take.clear_at == threshold
    assert take.final.cleared
    assert take.final.points == 1000020


def test_tempo_gogo_and_long_note_timing():
    play = Playback(demo(), Theme())
    assert play.beat(9.6) == pytest.approx(24)
    assert play.beat(10.6) == pytest.approx(27)
    assert play.frame(6.39).getpixel((700, 149)) != play.frame(6.41).getpixel(
        (700, 149)
    )
    assert play.frame(13).getpixel((700, 149)) == play.frame(6.39).getpixel((700, 149))
    assert play.upcoming(5.8)[0].kind == 5
    # Bursting a balloon removes the head before its nominal tail.
    popped = next(hit for hit in play.take.hits if hit.verdict == "击破")
    assert play.done[id(popped.note)] < popped.note.end
    assert play.outro(0).tobytes() != play.outro(1.25).tobytes()


def simple_band(color):
    """Original solid quad, written with the v1 chunk/UV/position layout."""

    def string(s):
        return struct.pack("<H", len(s)) + s

    def chunk(tag, payload):
        return tag + struct.pack("<I", len(payload)) + payload

    texture = BytesIO()
    Image.new("RGBA", (4, 4), color).save(texture, "PNG")
    info = struct.pack("<5fHH", 0, 0, 96, 27, 1, 1, 1) + string(b"test")
    mesh = string(b"paper") + struct.pack(
        "<BHH8H6H", 0, 4, 6, 0, 0, 65535, 0, 65535, 65535, 0, 65535, 0, 1, 2, 2, 3, 0
    )
    frame = string(b"normal_1") + struct.pack("<fBIIH", 30.0, 1, 1, 0, 1)
    frame += struct.pack(
        "<HB4B8h", 0, 0, 255, 255, 255, 255, 0, 27, 96, 27, 96, 0, 0, 0
    )
    return (
        b"OTAN\x01\0\0\0"
        + chunk(b"INFO", info)
        + chunk(b"TEXR", texture.getvalue())
        + chunk(b"PART", zlib.compress(mesh, wbits=-15))
        + chunk(b"CLIP", zlib.compress(frame, wbits=-15))
    )


def resource(root, key):
    path = root / FILES[key]
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def test_local_theme_v1_static_layers_and_atlas(tmp_path):
    root = tmp_path / "Assets/OurTaiko"
    resource(root, "scene").write_bytes(simple_band((5, 10, 20, 255)))
    Image.new("RGBA", (30, 40), "red").save(resource(root, "drum"))
    atlas = Image.new("RGBA", (576, 2304))
    for i in (1, 2, 3, 4, 5, 6, 7, 9):
        atlas.paste((i * 20, 100, 200, 255), (0, (i - 1) * 192, 192, i * 192))
    atlas.save(resource(root, "atlas"))
    theme = Theme.read({"theme_dir": str(tmp_path)})
    play = Playback(demo(), theme)
    assert play.frame(-0.2).getpixel((40, 400)) == (5, 10, 20)
    assert play.frame(-0.2).getpixel((200, 200)) == (255, 0, 0)
    for i in (1, 2, 3, 4, 5, 6, 7, 9):
        assert play.layers[i].getpixel((48, 48)) == (i * 20, 100, 200, 255)
    resource(root, "footer").write_bytes(simple_band((22, 30, 45, 255)))
    footer = Theme.read({"theme_dir": str(root)}).load(False)["footer"]
    assert footer.size == (960, 270) and footer.getpixel((40, 130)) == (22, 30, 45, 255)
    resource(root, "scene").write_bytes(b"OTAN\1\0xx")
    with pytest.raises(Problem, match="otanim"):
        theme.load(False)


def test_pointer_and_untrusted_theme_paths(tmp_path):
    with pytest.raises(Problem, match="绝对路径"):
        Theme.read({"theme_dir": "../"})
    config = {"theme_dir": str(tmp_path)}
    resource(tmp_path, "atlas").write_text(
        "version https://git-lfs.github.com/spec/v1\n"
    )
    with pytest.raises(Problem, match="LFS"):
        Theme.read(config)
    resource(tmp_path, "don").write_bytes(b"OggS")
    with pytest.raises(Problem, match="同时"):
        Theme.read(config)
    resource(tmp_path, "ka").symlink_to(resource(tmp_path, "don"))
    with pytest.raises(Problem, match="大小与路径"):
        Theme.read(config)


def test_external_hits_use_ogg_without_game(tmp_path, monkeypatch):
    pulse = tmp_path / "local.wav"
    make_wave(pulse)
    for key in ("don", "ka"):
        subprocess.run(
            [
                media.ffmpeg(),
                "-v",
                "error",
                "-i",
                str(pulse),
                "-c:a",
                "libvorbis",
                str(resource(tmp_path, key)),
            ],
            check=True,
        )
    theme = Theme.read({"theme_dir": str(tmp_path)})
    monkeypatch.setattr(media, "sound", lambda *args: pytest.fail("unexpected synth"))
    take = perform(parse(b"BPM:240\n#START\n12,\n#END"), Profile(15.5))
    path, _ = media.mix(take, 1.5, 5, None, tmp_path, theme=theme)
    samples = np.abs(np.fromfile(path, "<i2")[::2])
    for t in (1.5, 2):
        start = round(media.RATE * t)
        assert samples[start : start + 5000].max() == 0
        assert samples[start + 10800 : start + 11500].max() > 1000


def test_light_mix_reserves_headroom_across_second_boundary(tmp_path, monkeypatch):
    pulse = np.array([0.1, -0.1, 1.2, -1.2], dtype=np.float32)
    monkeypatch.setattr(media, "sound", lambda *args: pulse)
    take = perform(parse(b"BPM:240\n#START\n1,\n#END"), Profile(15.5))
    path, _ = media.mix(take, 1 - 2 / media.RATE, 2, None, tmp_path, theme=Theme())
    stereo = np.fromfile(path, "<i2").reshape(-1, 2) / 32767
    assert np.array_equal(stereo[:, 0], stereo[:, 1])
    assert stereo[media.RATE - 2 : media.RATE + 2, 0] == pytest.approx(
        [0.088, -0.088, 0.76, -0.76], abs=0.001
    )


@pytest.mark.parametrize("fps", [20, 30, 60])
def test_music_tail_and_animated_result(tmp_path, fps):
    pulse = tmp_path / "tail.wav"
    data = np.zeros(5 * media.RATE + 115, dtype="<i2")
    data[-1000:-500] = 18000
    with wave.open(str(pulse), "wb") as audio:
        audio.setparams((1, 2, media.RATE, 0, "NONE", ""))
        audio.writeframes(data.tobytes())
    take = perform(
        parse(b"OFFSET:-1.5\nBPM:240\n#START\n12,\n#END"), Profile(15.5), arcade=True
    )
    path = tmp_path / "tail.mp4"
    length = media.render(take, path, pulse, fps=fps, theme=Theme(), matched=True)
    assert 9.25 < length < 9.31

    def read(*args):
        return subprocess.check_output(
            [media.ffmpeg(), "-v", "error", "-xerror", "-i", str(path), *args, "pipe:1"]
        )

    audio = np.abs(np.frombuffer(read("-ac", "1", "-f", "s16le"), "<i2"))
    assert len(audio) / media.RATE == pytest.approx(length, abs=0.04)
    assert np.flatnonzero(audio > 2000)[0] / media.RATE == pytest.approx(1.5, abs=0.005)
    assert audio[4 * media.RATE : 5 * media.RATE].max() > 2000
    assert audio[-3 * media.RATE :].max() < 100
    frames = np.frombuffer(
        read("-vf", "fps=2,scale=160:90", "-pix_fmt", "rgb24", "-f", "rawvideo"),
        np.uint8,
    ).reshape(-1, 90, 160, 3)
    # The dark lane stays on screen during the music tail.
    assert frames[9, 32, 120].mean() < 70 and frames[12, 32, 120].mean() > 100
    assert not np.array_equal(frames[12], frames[13])


def test_cancel_during_light_render(tmp_path):
    cancel = Event()
    with pytest.raises(Problem, match="取消"):
        media.render(
            demo(),
            tmp_path / "fail.mp4",
            theme=Theme(),
            cancel=cancel,
            progress=lambda _: cancel.set(),
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "body,expected",
    [
        ("1111,", [0, 0, 0, 0]),
        ("11100000,", [1, 2, 0]),
        ("12120000,", [1, 4, 1, 3]),
        ("#BPMCHANGE 60\n#SCROLL 2\n1110222000000000,", [1, 2, 0, 4, 4, 3]),
        ("1111111111100000,", [1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 0]),
        ("60000008,\n70000008,\n90000008,", [8, 9, 11]),
    ],
)
def test_note_captions_follow_beats(body, expected):
    chart = parse(f"BPM:120\n#START\n{body}\n#END".encode())
    play = Playback(perform(chart, Profile(15.5), arcade=True), Theme())
    assert [play.words[id(n)] for n in chart.notes] == expected


def test_measure_travel_dancer_entries_and_seeking():
    from ..playback import W, X, dancer_count, travel

    for bpm in (90, 120, 150, 220):
        assert travel(6 * bpm) * 240 / bpm == pytest.approx(W - X)
    assert [dancer_count(s, 0.8) for s in (0, 0.39, 0.4, 0.79, 0.8, 1)] == [
        3,
        3,
        4,
        4,
        5,
        5,
    ]
    play = Playback(demo(), Theme())
    assert play.entries[3][0] < play.entries[4][0]
    after = play.entries[4][0] + 0.13
    final = play.frame(after)
    play.frame(0)
    assert play.frame(after).tobytes() == final.tobytes()


def test_custom_pack_overrides_and_sprite_rows(tmp_path, monkeypatch):
    from .. import theme

    bundled = tmp_path / "packed"
    monkeypatch.setattr(theme, "BUNDLED", bundled)
    assert not Theme.read({}).paths
    row = Image.new("RGBA", (128, 16))
    for i in range(8):
        row.paste((25 * i, 10, 20, 255), (16 * i, 0, 16 * (i + 1), 16))
    row.save(resource(bundled, "player"))
    row.save(resource(bundled, "dancer0"))
    for layer, color, size in (
        ("header_png", "green", (960, 138)),
        ("scene_png", "red", (960, 270)),
        ("clear_png", "blue", (960, 270)),
    ):
        Image.new("RGBA", size, color).save(resource(bundled, layer))
    footer = Image.new("RGBA", (960, 270))
    footer.paste("yellow", (0, 245, 960, 270))
    footer.save(resource(bundled, "footer_png"))
    art = Playback(demo(), Theme.read({}))
    start = art.frame(0)
    assert start.getpixel((12, 32)) == (0, 128, 0)
    assert start.getpixel((11, 482)) == (255, 0, 0)
    assert start.getpixel((108, 65)) == (0, 10, 20)
    assert art.frame(0.1).getpixel((108, 65)) == (25, 10, 20)
    assert art.frame(0.1).getpixel((480, 400)) == (25, 10, 20)
    finish = art.frame(art.take.chart.duration)
    assert finish.getpixel((11, 482)) == (0, 0, 255)
    assert finish.getpixel((11, 520)) == (255, 255, 0)
    mount = tmp_path / "custom"
    resource(mount, "scene").write_bytes(simple_band((70, 90, 110, 255)))
    assert set(Theme.read({"theme_dir": str(mount)}).paths) == {"scene"}


def test_caption_badge_and_alt_atlas_rows(tmp_path):
    for key, w, h, rows in (("moji", 256, 48, 12), ("badge", 132, 96, 7)):
        sheet = Image.new("RGB", (w, rows * h))
        for i in range(rows):
            sheet.paste((i * 10, 100, 45), (0, i * h, w, (i + 1) * h))
        sheet.save(resource(tmp_path, key))
    atlas = Image.new("RGBA", (384, 2304))
    atlas.paste("blue", (192, 0, 384, 192))
    atlas.save(resource(tmp_path, "atlas"))
    pack = Theme.read({"theme_dir": str(tmp_path)})
    layers = pack.load(False)
    assert layers["moji"][9].getpixel((64, 12)) == (90, 100, 45, 255)
    assert layers["badge"][4].getpixel((32, 24)) == (40, 100, 45, 255)
    assert layers["alt", 1].getpixel((48, 48)) == (0, 0, 255, 255)
    assert ("alt", 2) not in layers
    Image.new("RGB", (256, 20)).save(resource(tmp_path, "moji"))
    with pytest.raises(Problem, match="moji.png"):
        pack.load(False)
