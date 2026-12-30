"""Contract checks for the source-driven 1P renderer and standalone export."""

import subprocess
import wave

import numpy as np
import pytest
from PIL import Image

from .. import media
from ..__main__ import main
from ..chart import parse
from ..performance import Profile, perform
from ..playback import Playback
from ..single import (
    ARC_SECONDS,
    PLAY,
    RESULT,
    SCENE,
    ResultSequence,
    arc_kind,
    arc_position,
    centre,
    curve,
    score_rank,
)
from ..theme import Theme
from .test_playback import demo, resource


def test_scene_snapshot_and_arc_clock():
    assert len(SCENE["revision"]) == 40
    assert PLAY["LaneBackground"] == [249, 138, 711, 132]
    assert centre(RESULT["Message"]) == (335, 398)
    assert ARC_SECONDS == pytest.approx(0.5001)
    for t, rect in ((0, "JudgeCircle"), (ARC_SECONDS, "Soul")):
        assert arc_position(t) == pytest.approx(centre(PLAY[rect]), abs=0.02)
    assert arc_position(0.25)[1] < 10
    assert curve("add_alpha", 0.025) == pytest.approx(0.5)
    assert curve("add_alpha", 0.45) == 0
    assert curve("msg", 39) == pytest.approx(1.2)
    assert curve("digit_judge", 25) == pytest.approx(1.3)
    assert curve("digit_score", 31) == pytest.approx(1.4)
    assert len(SCENE["clouds"]) == 11


def test_chart_rank_budget_matches_score_rank_util():
    for body, ceiling in (
        ("1110,", 1000020),
        ("1111,", 1000000),
        ("1234,\n5008,\n7008,\n9008,", 1000020),
    ):
        chart = parse(
            (
                "BPM:120\nCOURSE:Oni\nLEVEL:8\nBALLOON:20,2\n#START\n" + body + "\n#END"
            ).encode()
        )
        take = perform(chart, Profile(15.5), arcade=True)
        assert take.kiwami == ceiling
    for i, line in enumerate(
        (500010, 600012, 700014, 800016, 900018, 950019, 1000020), 1
    ):
        assert score_rank(line, 1000020) == i
        assert score_rank(line - 1, 1000020) == i - 1
    assert score_rank(617283, 1234567) == 0
    take = demo(14.5)
    assert take.kiwami == 1_000_480
    assert [rank for _, rank in Playback(take, Theme()).ranks] == list(range(1, 8))


def test_roll_arcs_and_expression_tiers_follow_strikes():
    play = Playback(demo(14.5), Theme())
    assert len(play.arcs) == 54 + 99 + 1
    for hit in play.take.hits:
        if hit.note.balloon:
            assert arc_kind(hit) == (3 if hit.verdict == "击破" else None)
        if hit.note.kind == 6:
            assert arc_kind(hit) == 3
    assert not Playback(demo(0), Theme()).arcs
    chart = parse(("BPM:120\n#START\n" + "1111,\n" * 27 + "#END").encode())
    play = Playback(perform(chart, Profile(15.5), arcade=True), Theme())
    for beat, expression in (
        (8, "rest"),
        (9, "open"),
        (9.5, "closed"),
        (49.25, "closed"),
        (99, "angry"),
        (99.25, "closed"),
    ):
        assert play.expression(beat / 2, beat) == expression


def test_result_clocks_reveal_distinct_rows_then_crown_then_message():
    take = demo(14.5)
    play = Playback(take, Theme(), full_result=True)
    seq = play.sequence
    assert seq.gauge(seq.gauge_at) == 0
    assert seq.gauge(seq.gauge_at + 10 * 7 / 120) == 10
    assert seq.gauge(5) == 50
    assert seq.row_at(0) == pytest.approx(5, abs=1e-5)
    assert seq.row_at(4) - seq.row_at(0) == pytest.approx(200 / 120)
    assert seq.score_at == pytest.approx(7.5, abs=1e-5)
    assert seq.crown_at - seq.rank_at == pytest.approx(2)
    assert seq.message_at - seq.crown_at == pytest.approx(1.25)
    assert play.result_seconds == 15
    assert play.board.values == (54, 0, 0, 138, 54)

    def area(t, box):
        return play.outro(t).crop(box).tobytes()

    for j in range(5):
        y = 157 + j * 31
        box = (404, y - 12, 440, y + 12)
        assert area(seq.row_at(j) - 0.05, box) != area(seq.row_at(j) + 0.12, box)
    for at, box in (
        (seq.score_at, (55, 165, 230, 199)),
        (seq.rank_at, (58, 217, 131, 280)),
        (seq.crown_at, (168, 227, 222, 284)),
        (seq.message_at, (254, 372, 410, 427)),
    ):
        assert area(at - 0.04, box) != area(at + 0.35, box)
    frame = play.outro(13.24)
    play.outro(0.2)
    assert frame.tobytes() == play.outro(13.24).tobytes()
    assert play.outro(13.2).tobytes() != play.outro(14.3).tobytes()
    compact = Playback(take, Theme())
    assert compact.result_seconds == 4
    assert (
        compact.outro(3.7).crop((44, 143, 446, 297)).tobytes()
        == play.outro(14.7).crop((44, 143, 446, 297)).tobytes()
    )


def test_failure_and_near_clear_have_distinct_messages():
    take = demo(0)
    failed = ResultSequence.from_take(take)
    assert failed.rank == 0 and not failed.clear and failed.cells == 0
    assert failed.message_at == failed.crown_at == failed.rank_at
    take.final.soul = 0.31
    near = Playback(take, Theme())
    assert near.sequence.message != failed.message
    assert near.board.crown is None and near.board.success is None
    assert near.result.size == (960, 540)
    assert near.sequence.gauge(20) == 15


def test_source_only_checkout_and_local_png_overrides(tmp_path):
    assets = tmp_path / "Assets"
    root = assets / "OurTaiko"
    for scene in ("Play/Play.Single", "Result/Result.Enso"):
        path = assets / "Scenes" / (scene + ".unity")
        path.parent.mkdir(parents=True)
        path.write_text("%YAML 1.1")
    resource(root, "atlas").write_text("version https://git-lfs.github.com/spec/v1\n")
    config = {"theme_dir": str(tmp_path)}
    assert Theme.read(config).paths == {}
    Image.new("RGBA", (711, 132), "teal").save(resource(root, "lane"))
    Image.new("RGBA", (84, 84), "lime").save(resource(root, "crown_dfc"))
    sheet = Image.new("RGBA", (1280, 82))
    for i in range(10):
        sheet.paste("red", (i * 64, 0, (i + 1) * 64, 82))
        sheet.paste((20 * i, 100, 230, 255), ((i + 10) * 64, 0, (i + 11) * 64, 82))
    sheet.save(resource(root, "score_num"))
    play = Playback(demo(14.5), Theme.read(config))
    assert play.frame(-1).getpixel((720, 150)) == (0, 128, 128)
    assert play.result.getpixel((196, 254)) == (0, 255, 0)
    assert play.result.getpixel((212, 182)) == (0, 100, 230)
    assert play.result.getpixel((189, 182)) == (160, 100, 230)
    assert play.outro(0.5).getpixel((196, 254)) != (0, 255, 0)


def test_standalone_with_long_audio_and_no_capture(tmp_path, monkeypatch, capsys):
    def forbid(*args, **kwargs):
        pytest.fail("game launched")

    monkeypatch.setattr(media, "capture", forbid)
    tja = tmp_path / "one.tja"
    tja.write_text("TITLE:Solo\nBPM:240\n#START\n12,\n#END")
    music = tmp_path / "tail.wav"
    samples = np.zeros(media.RATE * 4, dtype="<i2")
    samples[-1800:-900] = 14000
    with wave.open(str(music), "wb") as audio:
        audio.setparams((1, 2, media.RATE, 0, "NONE", ""))
        audio.writeframes(samples.tobytes())
    out = tmp_path / "result.mp4"
    main(
        [
            str(tja),
            "--level",
            "15.5",
            "--audio",
            str(music),
            "--fps",
            "20",
            "--full-result",
            "-o",
            str(out),
        ]
    )
    report = capsys.readouterr().out
    assert "1,000,000" in report
    assert "视频时长" in report and report.count("生成用时") == 1
    data = subprocess.check_output(
        [
            media.ffmpeg(),
            "-v",
            "error",
            "-xerror",
            "-i",
            str(out),
            "-ac",
            "1",
            "-f",
            "s16le",
            "pipe:1",
        ]
    )
    track = np.frombuffer(data, dtype="<i2")
    assert len(track) / media.RATE == pytest.approx(20.75, abs=0.04)
    assert track[5 * media.RATE : 6 * media.RATE].max() > 3000
    assert np.max(np.abs(track[6 * media.RATE :])) < 100


def test_open_checkout_layers_follow_actual_input_and_seek(tmp_path):
    root = tmp_path / "Assets/OurTaiko"
    for key, size, color in (
        ("room", (960, 540), "navy"),
        ("judge_panel", (64, 64), "lime"),
        ("judge_bar", (68, 34), "white"),
        ("stamp0", (160, 160), "magenta"),
        ("stamp2", (160, 160), "orange"),
        ("stamp9", (160, 160), "cyan"),
        ("rating_good", (160, 160), "yellow"),
        ("multi_crown_dfc", (64, 52), "blue"),
    ):
        Image.new("RGBA", size, color).save(resource(root, key))
    resource(root, "crown_dfc").write_text(
        "version https://git-lfs.github.com/spec/v1\n"
    )
    theme = Theme.read({"theme_dir": str(tmp_path)})
    play = Playback(demo(14.5), theme)
    before = play.frame(2.1)
    assert before.getpixel((40, 321)) == (0, 0, 128)
    assert before.getpixel((240, 51)) == (0, 255, 0)
    assert before.getpixel((108, 55)) == (255, 0, 255)
    assert before.getpixel((480, 365)) == (255, 165, 0)
    assert play.frame(8.12).getpixel((108, 55)) == (0, 255, 255)
    assert play.result.getpixel((119, 390)) == (255, 255, 0)
    assert play.result.getpixel((196, 254)) == (0, 0, 255)
    assert before.tobytes() == play.frame(2.1).tobytes()
    assert (
        play.frame(2.1 + 1 / 60).crop((401, 310, 552, 480)).tobytes()
        != before.crop((401, 310, 552, 480)).tobytes()
    )
    assert Playback(demo(), Theme()).frame(2.1).getpixel((108, 55)) != (255, 0, 255)


def test_custom_layers_take_priority_over_open_stamps(tmp_path):
    for key in ("stamp0", "stamp2", "room", "multi_crown_dfc", "rating_good"):
        Image.new("RGB", (32, 32), "red").save(resource(tmp_path, key))
    for key in ("player", "dancer0", "scene_png", "crown_dfc"):
        Image.new("RGB", (32, 32), "blue").save(resource(tmp_path, key))
    play = Playback(demo(), Theme.read({"theme_dir": str(tmp_path)}))
    frame = play.frame(2.1)
    assert all(
        frame.getpixel(xy) == (0, 0, 255) for xy in ((108, 55), (480, 390), (366, 321))
    )
    assert play.board.reaction is None
    assert play.result.getpixel((119, 390)) == (0, 0, 255)
    assert play.result.getpixel((196, 254)) == (0, 0, 255)
