import json
import math
import os
import plistlib
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from threading import Event

import numpy as np
import pytest

from .. import media
from ..chart import Problem, parse
from ..ourtaiko import HEIGHT, WIDTH, Stream, apply_score, player_path, request
from ..performance import ASSETS, Profile, perform
from ..renderer.build_player import RUNTIME, SCENE, inspect_project, scripts
from ..service import Studio

TJA = b"""TITLE:Test
WAVE:../../danger.ogg
OFFSET:-0.4
BPM:120
COURSE:Oni
#START P1
111,
#END
#START P2
#BRANCHSTART p,20,80
#N
1,
#E
2,
#M
#GOGOSTART
1234,
#GOGOEND
#BRANCHEND
#LYRIC hidden
#MEASURE 1/4
#BPMCHANGE 200
#SCROLL 1.5
#DELAY 0.5
1000,
#END
"""
SCORE = {
    "good": 1,
    "ok": 0,
    "miss": 1,
    "combo": 0,
    "best": 1,
    "points": 678900,
    "rolls": 0,
    "balloonHits": 0,
    "balloons": 0,
    "popped": 0,
    "clear": True,
    "gauge": 70,
    "mistakes": [0.5],
}


def take_for_test():
    return perform(parse(b"BPM:240\n#START\n12,\n#END"), Profile(15.5))


def test_replay_chart_isolation_and_inputs():
    chart = parse(TJA, "Oni", "M", "P2")
    packet = request(perform(chart, Profile(15.5)), 1.5, 30, 180)
    tja = packet["chart"]
    assert "WAVE" not in tja and "hidden" not in tja and "P1" not in tja
    assert "BRANCH" not in tja and "OFFSET:0" in tja and "1234," in tja
    assert parse(tja.encode()).notes == chart.notes
    assert packet["milliseconds"] == [0, 500, 1000, 1500, 2500]
    assert packet["buttons"] == [1, 3, 1, 3, 1]
    stopped = request(perform(chart, Profile(0)), 1.5, 30, 180)
    assert not stopped["buttons"] and not stopped["milliseconds"]


def test_replay_keeps_bar_delimiter_after_directive():
    chart = parse(b"BPM:200\n#START\n#GOGOSTART\n10\n#GOGOEND\n,\n2,\n#END")
    assert "#GOGOEND\n," in chart.replay
    assert parse(chart.replay.encode()).notes == chart.notes


def test_score_replaces_prediction():
    take = take_for_test()
    apply_score(take, json.dumps(SCORE).encode())
    assert "通关  678,900" in take.describe() and "0–5" in take.describe()
    for invalid in (
        {"good": 100},
        {"clear": 1},
        {"gauge": 101},
        {"best": 6},
        {"miss": -5},
    ):
        with pytest.raises(Problem):
            apply_score(take, json.dumps({**SCORE, **invalid}).encode())


@pytest.mark.asyncio
async def test_no_fallback_or_path_override(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    st = Studio(tmp_path, {"renderer": "OurTaikoPlay 录制"})
    try:
        _, job = st.start(
            "test",
            {"song": "示例", "renderer": "内置舞台", "ourtaiko_player": sys.executable},
        )
        await job.task
        assert "OurTaikoCapture" in job.error and not job.path.exists()
    finally:
        await st.close()


def test_player_mac_bundle(tmp_path):
    app = tmp_path / "OurTaikoCapture.app" / "Contents"
    executable = app / "MacOS" / "OurTaikoPlay"
    executable.parent.mkdir(parents=True)
    executable.touch(mode=0o700)
    (app / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleExecutable": executable.name})
    )
    assert (
        player_path(
            {"renderer": "OurTaikoPlay 录制", "ourtaiko_player": str(app.parent)},
            tmp_path,
        )
        == executable
    )
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "../Other"}))
    with pytest.raises(Problem):
        player_path(
            {"renderer": "OurTaikoPlay 录制", "ourtaiko_player": str(app.parent)},
            tmp_path,
        )


def test_stream_interrupted_or_cancelled():
    a, b = socket.socketpair()
    with a, b:
        cancel = Event()
        stream = Stream(a, cancel)
        cancel.set()
        with pytest.raises(Problem, match="取消"):
            stream.frame()
        cancel.clear()
        b.sendall(b"partial")
        b.close()
        with pytest.raises(Problem, match="中断"):
            stream.frame()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable fixture")
@pytest.mark.parametrize("animated,show_ms", [(False, True), (True, False)])
def test_native_pipe_encoding_and_orientation(tmp_path, monkeypatch, animated, show_ms):
    # Colour fields only, not a simulation of the scene or its art.
    player = tmp_path / "OurTaikoCapture"
    player.write_text(
        f"#!{sys.executable}\nanimated={animated!r}\nshow_ms={show_ms!r}\n"
        + """
import sys, json, socket, struct
with open(sys.argv[sys.argv.index('-taikoJob')+1],encoding="utf-8") as f:
    job=json.load(f)
assert job['showTimingMs'] is show_ms
part=job['width']*job['height']//2
frame=bytes((10,30,220))*part+bytes((240,30,15))*part
s=socket.create_connection(('127.0.0.1',job['port']))
s.sendall((job['token']+('+' if animated else '\\n')).encode())
for i in range(job['frames']):
    s.sendall(frame)
green=bytes((25,230,25))*(2*part)
for i in range(job['outroFrames'] if animated else 1):
    s.sendall(frame if animated and i < job['fps'] else green)
"""
        + f"data={json.dumps(SCORE).encode()!r}\n"
        + """
s.sendall(struct.pack('<I',len(data))+data)
s.close()
"""
    )
    player.chmod(0o700)
    assert (
        player_path(
            {"renderer": "OurTaikoPlay 录制", "ourtaiko_player": str(player)}, tmp_path
        )
        == player
    )
    monkeypatch.setattr(media, "Stage", lambda _: pytest.fail("legacy stage selected"))
    take = take_for_test()
    out = tmp_path / "recording.mp4"
    options = {"show_timing_ms": True} if show_ms else {}
    duration = media.render(take, out, player=player, native_sound=False, **options)
    assert take.final.points == 678900

    def frame(at):
        result = subprocess.run(
            [
                media.ffmpeg(),
                "-v",
                "error",
                "-ss",
                str(at),
                "-i",
                str(out),
                "-frames:v",
                "1",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "pipe:1",
            ],
            capture_output=True,
            check=True,
        )
        return np.frombuffer(result.stdout, dtype=np.uint8).reshape(HEIGHT, WIDTH, 3)

    first = frame(0)
    assert first[10, 10, 0] > 220 and first[-10, 10, 2] > 200
    last = frame(duration - 1)
    assert last[300, 500, 1] > 205
    # The small white overlay survives the RGB flip and the whole outro.
    for shot in (first, last):
        assert (shot[-70:-44, -334:, 0] > 120).sum() > 80
        assert shot[-40:, -334:, 0].mean() < 50
    assert bool(frame(duration - 3.5)[300, 500, 1] < 100) == animated
    assert [p for p in tmp_path.iterdir() if p.is_dir()] == []


@pytest.mark.parametrize("skin", ["DefaultSkin/Graphics", "Art"])
def test_temporary_build_files(tmp_path, skin):
    project = tmp_path / "project"
    for name in [
        SCENE,
        Path("Assets/Scenes/Result/Result.Enso.unity"),
        RUNTIME / "PlayerLane.cs",
        RUNTIME / "PlayScene.cs",
        Path("Assets/OurTaiko/Editor/Other.cs"),
    ]:
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).touch()
    with pytest.raises(SystemExit, match="演奏资源"):
        inspect_project(project)
    base = project / "Assets/OurTaiko" / skin
    for path in ("game/lane/drum.png", "game/notes/notes_atlas.png"):
        (base / path).parent.mkdir(parents=True, exist_ok=True)
        (base / path).write_bytes(bytes(180))
    assert inspect_project(project) == base
    before = set(project.rglob("*"))
    with pytest.raises(RuntimeError), scripts(project):
        assert (project / RUNTIME / "OurTaikoCapture.cs").exists()
        raise RuntimeError
    assert set(project.rglob("*")) == before
    dest = project / RUNTIME / "TaikoReplay.cs"
    dest.write_text("preserve me")
    with pytest.raises(SystemExit), scripts(project):
        pass
    assert dest.read_text() == "preserve me"


@pytest.mark.skipif(
    not os.getenv("OURTAIKO_MANAGED"),
    reason="Local OurTaikoPlay managed assemblies required",
)
def test_game_assembly_replay(tmp_path):
    folder = Path(__file__).parent / "replay"
    dotnet = shutil.which("dotnet")
    assert dotnet
    subprocess.run(
        [
            dotnet,
            "build",
            str(folder / "Check.csproj"),
            "--nologo",
            "-o",
            str(tmp_path),
            "-p:BaseIntermediateOutputPath=" + str(tmp_path / "obj") + "/",
        ],
        check=True,
    )
    for level, expected in [
        (0, (0, 0, 54)),
        (5.95, (30, 23, 1)),
        (12.3, (52, 2, 0)),
        (14.5, (54, 0, 0)),
        (15.5, (54, 0, 0)),
    ]:
        for data in [(ASSETS / "demo.tja").read_bytes(), TJA]:
            chart = parse(data, "Oni", "M", "P2" if data == TJA else "auto")
            take = perform(chart, Profile.read({"level": level}))
            for fps in (30, 60):
                args = request(take, 1.5, fps, math.ceil((chart.duration + 2.15) * fps))
                result = subprocess.run(
                    [
                        dotnet,
                        str(tmp_path / "Check.dll"),
                        os.environ["OURTAIKO_MANAGED"],
                    ],
                    input=json.dumps(args).encode() + b"\n",
                    capture_output=True,
                    check=True,
                )
                apply_score(take, result.stdout)
                s = take.final
                if data != TJA:
                    assert (s.good, s.ok, s.miss) == expected
                    if level == 5.95:
                        assert s.best == 40
                    if level == 12.3:
                        assert (
                            s.points == 984360
                            and s.balloon_hits == 26
                            and s.rolls == 55
                        )
                    if level == 14.5:
                        assert (s.points, s.rolls, s.balloon_hits) == (1005880, 79, 33)
                elif level == 15.5:
                    assert s.good == 5


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS discovery")
def test_mac_capture_discovery(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    root = tmp_path / "data"
    app = tmp_path / "Applications/OurTaikoCapture.app/Contents"
    executable = app / "MacOS/OurTaikoCapture"
    executable.parent.mkdir(parents=True)
    executable.touch(mode=0o700)
    (app / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleExecutable": executable.name})
    )
    assert player_path({"renderer": "OurTaikoPlay 录制"}, root) == executable
    assert player_path({"renderer": "内置舞台"}, root) is None
    (app / "Resources/Data").mkdir(parents=True)
    (app / "Resources/TaikoCapture.batch").touch()
    with pytest.raises(Problem, match="本机资源"):
        player_path({"renderer": "OurTaikoPlay 录制"}, root)
    (app / "Resources/Data/data.unity3d").touch()
    assert player_path({"renderer": "OurTaikoPlay 录制"}, root) == executable


@pytest.mark.skipif(
    not os.getenv("OURTAIKO_PLAYER"), reason="Local Unity player required"
)
def test_local_native_capture(tmp_path):
    player = player_path(
        {
            "renderer": "OurTaikoPlay 录制",
            "ourtaiko_player": os.environ["OURTAIKO_PLAYER"],
        },
        tmp_path,
    )
    take = perform(
        parse((ASSETS / "demo.tja").read_bytes()), Profile.read({"level": 12.3})
    )
    out = tmp_path / "capture.mp4"
    length = media.render(take, out, fps=30, player=player)
    assert take.game_score is not None and take.final.points == 984360
    assert (take.final.good, take.final.ok, take.final.miss) == (52, 2, 0)
    frames = subprocess.run(
        [
            media.ffmpeg(),
            "-v",
            "error",
            "-xerror",
            "-i",
            str(out),
            "-vf",
            "fps=1,scale=160:90",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    rgb = np.frombuffer(frames.stdout, dtype=np.uint8).reshape(-1, 90, 160, 3)
    assert len(rgb) == round(length)
    assert all(frame.std() > 30 for frame in rgb)
    assert np.abs(rgb[-2].astype(int) - rgb[3]).mean() > 30
    assert not np.array_equal(rgb[-1], rgb[-2])
    # The three controls had black borders across the footer of Result.Enso.
    for footer in (
        rgb[-2, 83:89, 33:63],
        rgb[-2, 83:89, 65:96],
        rgb[-2, 85:89, 118:134],
    ):
        assert footer.max(axis=2).min() > 95


@pytest.mark.skipif(
    not os.getenv("OURTAIKO_PLAYER"), reason="Local Unity player required"
)
def test_native_outfit_in_both_scenes(tmp_path):
    from ..appearance import for_player, normalize

    cfg = {
        "renderer": "OurTaikoPlay 录制",
        "ourtaiko_player": os.environ["OURTAIKO_PLAYER"],
    }
    player = player_path(cfg, tmp_path)
    look = normalize(
        {
            "name": "小奏",
            "title": "练习",
            "colors": ["#11E026", "#E511F0", "#EDEDED"],
        }
    )
    take = take_for_test()
    out = tmp_path / "look.mp4"
    duration = media.render(
        take, out, player=player, appearance=for_player(cfg, player, look)
    )
    assert take.final.good == 2
    for at, region in ((1.2, "260:175:0:0"), (duration - 0.4, "260:165:0:452")):
        pixels = subprocess.check_output(
            [
                media.ffmpeg(),
                "-v",
                "error",
                "-ss",
                str(at),
                "-i",
                str(out),
                "-frames:v",
                "1",
                "-vf",
                "crop=" + region,
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "pipe:1",
            ]
        )
        r, g, b = np.frombuffer(pixels, np.uint8).reshape(-1, 3).T
        assert np.count_nonzero((r < 65) & (g > 155) & (b < 95)) > 1000
        assert np.count_nonzero((r > 155) & (g < 85) & (b > 155)) > 1000


@pytest.mark.skipif(
    not os.getenv("OURTAIKO_PLAYER"), reason="Local Unity player required"
)
@pytest.mark.parametrize("level,fps,accompaniment", [(0, 30, False), (15.5, 60, True)])
def test_native_strike_timing_and_mixing(
    tmp_path, monkeypatch, level, fps, accompaniment
):
    from .test_video import make_wave

    player = player_path(
        {
            "renderer": "OurTaikoPlay 录制",
            "ourtaiko_player": os.environ["OURTAIKO_PLAYER"],
        },
        tmp_path,
    )
    monkeypatch.setattr(
        media, "sound", lambda *_: pytest.fail("synthetic hit in native mode")
    )
    chart = parse(b"BPM:240\n#START\n12,\n#END")
    take = perform(chart, Profile(level))
    out = tmp_path / "native.mp4"
    source = None
    if accompaniment:
        # A short uploaded marker at 250 ms, between the two native drum hits.
        source = tmp_path / "click.wav"
        make_wave(source)
    length = media.render(take, out, source, fps=fps, player=player)
    audio = np.frombuffer(
        subprocess.check_output(
            [
                media.ffmpeg(),
                "-v",
                "error",
                "-xerror",
                "-i",
                str(out),
                "-map",
                "0:a:0",
                "-ac",
                "1",
                "-f",
                "s16le",
                "pipe:1",
            ]
        ),
        "<i2",
    ).astype(int)
    assert len(audio) / media.RATE == pytest.approx(length, abs=0.04)
    if level == 0:
        assert not np.any(audio)
        return
    signal = np.abs(audio)
    assert np.flatnonzero(signal > 2000)[0] / media.RATE == pytest.approx(
        1.5, abs=0.005
    )
    for t in (1.75, 2.0):
        start = round(t * media.RATE)
        assert signal[start : start + 1200].max() > 3000
    assert signal.max() < 32767
    assert not np.any(signal[-media.RATE * 3 :])
