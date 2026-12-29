import subprocess
import wave
from threading import Event

import numpy as np
import pytest

from ..chart import Problem, parse
from ..media import RATE, decode_audio, ffmpeg, mix, render
from ..performance import Profile, perform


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
    path = mix(perform(chart, Profile(0)), 1.5, 4, source, tmp_path)
    with wave.open(str(path)) as f:
        stereo = np.frombuffer(f.readframes(f.getnframes()), "<i2").reshape((-1, 2))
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
