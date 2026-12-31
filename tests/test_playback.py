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
from PIL import Image, ImageChops

from .. import __main__, media
from ..appearance import normalize
from ..chart import Problem, parse
from ..inputs import command
from ..ourtaiko import CAPTURE, LIGHT, player_path, renderer_name
from ..performance import ASSETS, Profile, Stats, perform
from ..playback import Playback, combo_tile, flames, rate_tenths, rate_tile
from ..service import Studio
from ..theme import FILES, Theme
from .test_video import make_wave


def demo(level=15.5):
    return perform(
        parse((ASSETS / "demo.tja").read_bytes()),
        Profile.read({"level": level}),
        arcade=True,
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
                "level": 12.3,
                "appearance": look,
                "renderer": CAPTURE,
                "theme_dir": "/bad",
            },
        )
        await job.task
        assert not job.error and LIGHT in job.report and "984,360" in job.report
        assert "AI 12.3（九段金合格）" in job.report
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
            for word in ("OurTaikoPlay", "GPL-3.0", "20 fps", "h264", "aac", "960x540")
        )
        studio.dressing.resolve.assert_not_called()
        studio.fitting.still.assert_not_called()
    finally:
        await studio.close()


@pytest.mark.parametrize(
    ("level", "points", "best"),
    [
        (0, 0, 0),
        (5.95, 770030, 40),
        (12.3, 984360, 54),
        (14.5, 1005880, 54),
        (15.5, 1011380, 54),
    ],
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


def test_judge_rate_truncates_half_credit_and_starts_at_full():
    assert rate_tenths(Stats()) == 1000
    assert rate_tenths(Stats(good=1, ok=1, miss=1)) == 500
    assert rate_tenths(Stats(good=2, miss=1)) == 666
    assert rate_tenths(Stats(good=1999, ok=1)) == 999
    assert rate_tile(999).tobytes() != rate_tile(1000).tobytes()


def test_gogo_overlay_loops_and_keeps_judge_centre_clear():
    assert flames(0).getpixel((64, 76))[3] == 0
    assert flames(0).tobytes() != flames(1).tobytes()
    chart = parse(b"BPM:120\n#START\n#GOGOSTART\n0000,\n#GOGOEND\n0001,\n#END")
    play = Playback(perform(chart, Profile(15.5), arcade=True), Theme())

    def ring(t):
        return play.frame(t).crop((256, 146, 360, 235)).tobytes()

    # At exactly zero the moving bar line crosses the ring.
    first = ring(0.25)
    assert first != ring(0.35)
    assert first != ring(2.25)
    # GogoEntry shrinks the flame until 0.3334s, then the fire loops.
    assert first != ring(0.75)
    assert ring(0.75) == ring(1.25)
    assert first == ring(0.25)


def test_combo_announcement_ignores_roll_hits_and_can_seek():
    body = ("1111111111,\n" * 5 + "50000008,\n") * 4
    chart = parse(f"BPM:120\n#START\n{body}#END".encode())
    play = Playback(perform(chart, Profile(15.5), arcade=True), Theme())
    assert [count for _, count in play.milestones] == [50, 100, 200]
    start = play.milestones[0][0]
    # The roll counter and the announcement have distinct areas on screen.
    frame = play.frame(start + 0.4)
    centre = (401, 28)
    assert frame.getpixel(centre) == combo_tile(50).getpixel((100, 25))[:3]
    assert frame.getpixel((314, 74)) != play.base.getpixel((314, 74))
    blank = Image.new("RGB", frame.size)
    play.announce(blank, start + 1.8)
    assert blank.getbbox() is None
    play.announce(blank, start + 0.05)
    assert blank.getbbox() is not None
    assert play.frame(start + 0.4).tobytes() == frame.tobytes()


def test_bundled_result_crowns_are_distinct_and_not_shown_on_failure():
    from ..festival import ui_tile

    take = demo()
    for stats, sprite in (
        (Stats(good=3, soul=1, cleared=True), "crown_dfc"),
        (Stats(good=2, ok=1, soul=0.9, cleared=True), "crown_fc"),
        (Stats(good=2, ok=1, soul=0.75, cleared=False), None),
        (Stats(good=2, miss=1, soul=0.82, cleared=True), "crown_clear"),
        (Stats(miss=2), None),
        (Stats(rolls=10), None),
    ):
        take.states[-1] = stats
        crown = Playback(take, Theme()).result.crop((160, 224, 232, 284))
        if sprite:
            source = ui_tile(sprite)
            assert source.size == (144, 120)
            assert crown.getpixel((36, 32)) == pytest.approx(
                source.getpixel((72, 64))[:3], abs=3
            )
        else:
            # The crown slot is blank on a failed gauge.
            assert crown.getpixel((66, 42)) == (255, 240, 235)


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


@pytest.mark.parametrize("level,full", [(0, False), (15.5, True)])
def test_blank_play_and_result_keep_foreground(tmp_path, level, full):
    hidden = (
        "header_png",
        "scene_png",
        "dancer0",
        "sky",
        "result_header",
        "don_back",
        "player",
        "stamp0",
        "rating_good",
        "rating_bad",
        "actor_idle",
        "actor_don",
        "actor_roll1",
        "actor_rest",
        "actor_cheer",
        "actor_sad",
        "actor_friend0",
    )
    for key in hidden:
        Image.new("RGB", (12, 12), "blue").save(resource(tmp_path, key))
    Image.new("RGB", (30, 40), "red").save(resource(tmp_path, "drum"))
    theme = Theme.read({"background": "空白", "theme_dir": str(tmp_path)})
    take = demo(level)
    play = Playback(take, theme, full_result=full)
    assert set(hidden).issubset(theme.paths)
    assert all(key.removesuffix("_png") not in play.layers for key in hidden)
    assert not play.hero and not play.board.hero and play.board.reaction is None
    white = (255, 255, 255)
    assert play.frame(-0.2).getpixel((200, 200)) == (255, 0, 0)
    for time in (-0.2, 2.07, 5.2, 6.3, 8.12):
        frame = np.asarray(play.frame(time))
        # The score badge can now use the space above the score on white.
        assert np.all(frame[:105, 125:190] == 255)
        if not play.ranks or time < play.ranks[0][0]:
            assert np.all(frame[:105, 60:190] == 255)
        assert np.all(frame[310:, :] == 255)
        assert np.any(frame[140:240, 300:] != 255)
    for t in (0, 0.5, play.result_seconds):
        frame = play.outro(t)
        assert frame.getpixel((900, 520)) == frame.getpixel((30, 20)) == white
        assert np.all(np.asarray(frame)[90:, :230] == 255)
    assert np.any(np.asarray(play.result)[100:310, 450:510] != 255)
    assert not Theme.read({}).blank


@pytest.mark.parametrize("background", ["默认", "空白"])
def test_timing_ms_is_opt_in_and_keeps_judgements(background):
    take = demo(9.5)
    theme = Theme.read({"background": background})
    default = Playback(take, theme)
    enabled = Playback(take, theme, show_timing_ms=True)
    for hit in (default.taps[1], default.taps[3]):
        t = hit.time + 0.04
        diff = ImageChops.difference(default.frame(t), enabled.frame(t))
        left, top, right, bottom = diff.getbbox()
        assert 135 <= left < right <= 266 and 105 <= top < bottom <= 135
        normal = Image.new("RGB", diff.size)
        default.feedback(normal, t)
        assert normal.getbbox() and not normal.crop((135, 105, 266, 135)).getbbox()
    assert default.frame(5.4) == enabled.frame(5.4)


def test_roll_passes_target_while_balloon_waits_until_pop_or_timeout():
    from ..playback import EDGE, X, travel

    play = Playback(demo(14.5), Theme())

    def at(t, note):
        return [
            (x, right, hit)
            for n, x, right, hit in play.lane_notes(t, X, EDGE, travel)
            if n is note
        ]

    small, balloon, big, expired = play.long
    for note in (small, big):
        [(x, right, hit)] = at(note.end + 0.04, note)
        assert x < 0 and EDGE < right < X and hit.note is note
        assert not at(note.end + 0.5, note)
    [(x, right, hit)] = at(8.12, balloon)
    assert x == right == X and hit.count == 4
    assert not at(8.3, balloon)
    row = list(play.lane_notes(expired.end - 0.01, X, EDGE, travel))
    assert row[0][0] is expired and any(n.tap for n, *_ in row[1:])
    assert not at(expired.end, expired)
    for t in (5.4, 8.18, 8.24, 13.9):
        frame = play.frame(t)
        play.frame(0)
        assert frame == play.frame(t)


def test_long_note_counters_count_in_opposite_directions_and_retire(monkeypatch):
    from .. import long_notes

    play = Playback(demo(14.5), Theme())
    numbers = []
    original = long_notes.lettering

    def digits(number, *args):
        numbers.append(number)
        return original(number, *args)

    monkeypatch.setattr(long_notes, "lettering", digits)
    for t in (4.85, 5.4, 6.6, 8.12, 8.18, 8.24, 8.45, 13.9, 14.01):
        play.feedback(Image.new("RGB", play.base.size), t)
    # The fan clears on the next ordinary strike. Zero lingers briefly on
    # a pop, while a timeout simply removes the last remaining count.
    assert numbers == [2, 21, 5, 2, 0, 57]


@pytest.mark.asyncio
async def test_blank_preview_and_chat_are_per_play(tmp_path):
    studio = Studio(tmp_path, {"background": "默认"})
    try:
        args = command("/aiplay 14.5 示例 主题=空白")
        assert args["song"] == "示例" and args["background"] == "空白"
        assert command("/aiplay O42 背景＝默认")["background"] == "默认"
        before = await studio.preview_look(None, {})
        blank = await studio.preview_look(None, {}, background=args["background"])
        with Image.open(BytesIO(blank)) as frame:
            assert frame.getpixel((475, 455)) == (255, 255, 255)
            assert frame.getpixel((108, 65)) == (255, 255, 255)
        assert before != blank and before == await studio.preview_look(None, {})
        assert not studio.show_timing_ms
        studio.config["show_timing_ms"] = True
        assert blank != await studio.preview_look(None, {}, background="空白")
        studio.config["background"] = "空白"
        assert (await studio.theme()).blank and not (await studio.theme("默认")).blank
        with pytest.raises(Problem, match="背景主题"):
            await studio.theme("../unsafe")
        studio.config["renderer"] = "内置舞台"
        with pytest.raises(Problem, match="轻量"):
            await studio.theme("空白")
    finally:
        await studio.close()


def test_cli_blank_and_timing_are_independent(tmp_path, monkeypatch):
    rendered = []

    def render(take, output, audio, **options):
        rendered.append((options["theme"].blank, options["show_timing_ms"]))
        return 1

    monkeypatch.setattr(__main__, "render", render)
    for opts in ([], ["--blank"], ["--show-ms"], ["--blank", "--show-ms"]):
        __main__.main(["-o", str(tmp_path / "demo.mp4"), *opts])
    assert rendered == [(False, False), (True, False), (False, True), (True, True)]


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
