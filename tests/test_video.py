import subprocess
import wave
from threading import Event

import numpy as np
import pytest

from ..chart import Problem, parse
from ..media import RATE, decode_audio, ffmpeg, format_elapsed, mix, render
from ..performance import Profile, perform


def test_format_elapsed():
    assert format_elapsed(0.001) == "不足 0.1 秒"
    assert format_elapsed(12.34) == "12.3 秒"
    assert format_elapsed(59.99) == "1 分钟"
    assert format_elapsed(125.6) == "2 分 5.6 秒"


def make_wave(path):
    # One non-musical test pulse at 250 ms.
    samples = np.zeros(RATE, dtype="<i2")
    samples[RATE // 4 : RATE // 4 + 100] = 18700
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", ""))
        f.writeframes(samples.tobytes())


@pytest.mark.parametrize(
    ("ext", "codec"),
    [
        ("ogg", "libvorbis"),
        ("mp3", "libmp3lame"),
        ("m4a", "aac"),
        ("flac", "flac"),
        ("aac", "aac"),
        ("opus", "libopus"),
    ],
)
def test_codecs(tmp_path, ext, codec):
    source = tmp_path / "pulse.wav"
    audio = tmp_path / ("pulse." + ext)
    make_wave(source)
    subprocess.run(
        [ffmpeg(), "-v", "error", "-i", str(source), "-c:a", codec, str(audio)],
        check=True,
    )
    raw = tmp_path / "out.pcm"
    decode_audio(audio, raw, 2)
    assert abs(raw.stat().st_size - 4 * RATE) < RATE * 0.3
    assert np.max(np.fromfile(raw, "<i2")) > 1000


@pytest.mark.parametrize("offset", [-0.5, 0.25])
def test_offset_and_level_zero(tmp_path, offset):
    source = tmp_path / "pulse.wav"
    make_wave(source)
    chart = parse(f"OFFSET:{offset}\nBPM:120\n#START\n1,\n#END".encode())
    path, _ = mix(perform(chart, Profile(0)), 1.5, 4, source, tmp_path)
    stereo = np.fromfile(path, "<i2").reshape((-1, 2))
    assert np.flatnonzero(stereo[:, 0])[0] == int((1.5 + offset + 0.25) * RATE)
    assert np.count_nonzero(stereo[:, 0]) == 100


def test_decode_failure_and_no_overlap(tmp_path):
    source = tmp_path / "pulse.wav"
    source.write_bytes(b"invalid")
    with pytest.raises(Problem, match="解码失败"):
        decode_audio(source, tmp_path / "test.pcm", 3)
    make_wave(source)
    chart = parse(b"OFFSET:-2\n#START\n1,\n#END")
    with pytest.raises(Problem, match="结束"):
        mix(perform(chart, Profile()), 2, 4, source, tmp_path)


def test_timing_render_and_cancel(tmp_path):
    take = perform(parse(b"BPM:240\n#START\n12,\n#END"), Profile(15.5))
    path = tmp_path / "test.mp4"
    cancel = Event()
    cancel.set()
    with pytest.raises(Problem, match="取消"):
        render(take, path, cancel=cancel)
    assert not path.exists()
    duration = render(take, path)
    result = subprocess.run(
        [
            ffmpeg(),
            "-hide_banner",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-f",
            "s16le",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    log = result.stderr.decode()
    assert "h264" in log and "aac" in log and "960x540" in log
    audio = np.frombuffer(result.stdout, "<i2")
    assert len(audio) / RATE == pytest.approx(duration, abs=0.05)
    assert np.flatnonzero(abs(audio) > 2000)[0] / RATE == pytest.approx(1.5, abs=0.005)
    assert np.max(abs(audio[2 * RATE : 2 * RATE + 4000])) > 3000
    assert np.max(abs(audio[3 * RATE :])) < 300
    subprocess.run(
        [ffmpeg(), "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
        check=True,
    )


def test_audio_credits(tmp_path):
    from ..credits import audio_tags

    assert (
        audio_tags(b"title=Click\\=A\nartist=Test\ncomment=hidden\n")
        == "Test · Click=A"
    )
    assert audio_tags(b"date=2025\nencoder=ffmpeg\ntitle=/Users/test/file.ogg\n") == ""
    assert audio_tags(b"composer=Studio\n[CHAPTER]\ntitle=Skip") == "Studio"
    source = tmp_path / "pulse.wav"
    make_wave(source)
    ogg = tmp_path / "isolated.ogg"
    subprocess.run(
        [
            ffmpeg(),
            "-v",
            "error",
            "-i",
            str(source),
            "-c:a",
            "libvorbis",
            "-metadata",
            "artist=Audio Test",
            "-metadata",
            "title=Click",
            "-metadata",
            "comment=Private",
            str(ogg),
        ],
        check=True,
    )
    take = perform(parse(b"BPM:240\n#START\n12,\n#END"), Profile(15.5))
    for credit, expected in [("", "Audio Test · Click"), ("手动署名", "手动署名")]:
        path = tmp_path / "video.mp4"
        render(take, path, audio=ogg, credit=credit)
        meta = subprocess.check_output(
            [ffmpeg(), "-v", "error", "-i", str(path), "-f", "ffmetadata", "pipe:1"]
        ).decode()
        assert expected in meta and "Private" not in meta and "isolated" not in meta
        assert "OurTaikoPlay" not in meta
    assert ogg.exists() and not list(tmp_path.glob("*.pcm"))


def test_stamp_readable_bounded_and_translucent(tmp_path):
    from PIL import Image

    from ..credits import stamp
    from ..stage import fitted

    for size, native in [((1280, 720), True), ((960, 540), False)]:
        path, info = stamp(tmp_path, size, native)
        line = info.split(" | ")[0]
        assert fitted(line, max(10, round(size[1] / 60)), size[0] // 4 - 6)[0] == line
        assert "音乐" not in info
        path, info = stamp(tmp_path, size, native, "练习" * 40)
        assert "练习" * 40 in info
        with Image.open(path) as image:
            assert image.width <= size[0] // 4 and image.height < size[1] * 0.065
            assert image.getchannel("A").getextrema() == (0, 174)
            assert image.getbbox()[0] > 0 and image.getbbox()[2] < image.width


def test_native_mixer_handles_negative_and_positive_peaks():
    from io import BytesIO

    from ..media import write_effects

    music = BytesIO(np.array([20000, -21000, 0, 400, 10, 20], dtype="<i2").tobytes())
    block = bytearray(8)

    class Channel:
        def read(self, dest):
            dest[:] = np.array([30000, -30000, 1200, -1000], dtype="<i2").tobytes()

    write_effects(Channel(), music, block, True)
    assert music.tell() == 8
    result = np.frombuffer(music.getvalue(), dtype="<i2")
    assert 28000 < result[0] < 32767 and -32767 < result[1] < -28000
    assert list(result[2:]) == [864, -320, 10, 20]
    with pytest.raises(Problem, match="长度不一致"):
        write_effects(Channel(), music, block, True)


@pytest.mark.parametrize("fps", [30, 60])
def test_verified_track_keeps_tail_before_results(tmp_path, fps):
    from ..media import RESULT_SECONDS

    # A pulse in the original recording lies well beyond the last chart note.
    pulse = tmp_path / "tail.wav"
    data = np.zeros(5 * RATE + 143, dtype="<i2")
    data[-500:-200] = 16500
    with wave.open(str(pulse), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", ""))
        f.writeframes(data.tobytes())
    take = perform(parse(b"OFFSET:-1.5\nBPM:240\n#START\n1,\n#END"), Profile(0))
    path, _ = mix(take, 1.5, 7.2, pulse, tmp_path, native=True, complete_fps=fps)
    pcm = np.fromfile(path, "<i2").reshape(-1, 2)
    assert len(pcm) % (RATE // fps) == 0
    assert (
        RESULT_SECONDS + 0.25
        <= (len(pcm) - len(data)) / RATE
        < RESULT_SECONDS + 0.25 + 1 / fps
    )
    assert np.flatnonzero(pcm[:, 0])[-1] == len(data) - 201
    assert not np.any(pcm[-RESULT_SECONDS * RATE :])


@pytest.mark.parametrize(
    ("codec", "ext"), [("libvorbis", "ogg"), ("libmp3lame", "mp3")]
)
def test_decode_player_object_without_extension(tmp_path, codec, ext):
    import hashlib

    source = tmp_path / "click.wav"
    make_wave(source)
    named = tmp_path / ("click." + ext)
    subprocess.run(
        [ffmpeg(), "-v", "error", "-i", str(source), "-c:a", codec, str(named)],
        check=True,
    )
    path = named.rename(tmp_path / hashlib.sha256(named.read_bytes()).hexdigest())
    out = tmp_path / "out.pcm"
    decode_audio(path, out, 2)
    assert np.max(np.fromfile(out, "<i2")) > 1000 and path.exists()
