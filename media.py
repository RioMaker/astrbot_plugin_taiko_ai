"""Stream RGB frames to H.264 and add sample-aligned, non-melodic hit feedback."""

from __future__ import annotations

import math
import shutil
import subprocess
import time
import wave
from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Timer

import numpy as np
from PIL import Image

from .chart import Problem
from .credits import audio_tags, stamp
from .encoder import ffmpeg
from .library import MAX_AUDIO, audio_format
from .ourtaiko import HEIGHT, WIDTH, capture
from .performance import Take
from .playback import Playback
from .single import COMPACT_SECONDS, ResultSequence, ending_at
from .stage import H, Stage, W
from .theme import Theme

RATE = 44100
LIMIT = 48 * 1024**2
MAX_DURATION = 730
RESULT_SECONDS = COMPACT_SECONDS


def format_elapsed(seconds: float) -> str:
    if seconds < 0.1:
        return "不足 0.1 秒"
    minutes, seconds = divmod(round(seconds, 1), 60)
    if not minutes:
        return f"{seconds:g} 秒"
    if not seconds:
        return f"{minutes:g} 分钟"
    return f"{minutes:g} 分 {seconds:g} 秒"


@lru_cache(maxsize=4)
def sound(blue, large):
    # A membrane transient or a wooden rim click. Only triggered by actual inputs.
    x = np.arange(int(RATE * (0.082 if blue else 0.19))) / RATE
    noise = np.random.default_rng(7).normal(size=len(x))
    if blue:
        y = (np.sin(8700 * x) + 0.55 * np.sin(12540 * x) + 0.48 * noise) * np.exp(
            -75 * x
        )
    else:
        y = np.sin(
            (860 if not large else 650) * x + 3 * (1 - np.exp(-100 * x))
        ) * np.exp(-24 * x)
        y += 0.42 * np.sin(1480 * x) * np.exp(-36 * x) + 0.35 * noise * np.exp(-240 * x)
    return (0.51 if large else 0.39) * y * np.minimum(1, x * 2800)


def decode_audio(source: Path, dest: Path, duration, delay=0, *, ffmpeg_exe=None):
    if (
        not source.is_file()
        or not 0 < source.stat().st_size <= MAX_AUDIO
        or not (fmt := audio_format(source))
    ):
        raise Problem("请选择有效配乐，文件最大 64 MiB。")
    # Force an audio demuxer and an isolated input. A renamed playlist must not be followed.
    ffmpeg_exe = ffmpeg_exe or ffmpeg()
    local = dest.with_name("decode" + source.suffix.lower())
    tags = dest.with_suffix(".ffmeta")
    if source.resolve() == local.resolve():
        local = dest.with_name("isolated" + source.suffix.lower())
    shutil.copyfile(source, local)
    args = [
        ffmpeg_exe,
        "-v",
        "error",
        "-nostdin",
        "-protocol_whitelist",
        "file",
        "-max_alloc",
        "67108864",
        "-threads",
        "1",
        "-f",
        fmt,
        "-i",
        str(local),
        "-map",
        "0:a:0",
        "-vn",
        "-af",
        f"aresample={RATE},adelay={delay}S:all=1",
        "-t",
        str(duration),
        "-ac",
        "2",
        "-ar",
        str(RATE),
        "-f",
        "s16le",
        "-y",
        str(dest),
        "-map_metadata",
        "0:s:a:0",
        "-map_metadata",
        "0",
        "-map_chapters",
        "-1",
        "-f",
        "ffmetadata",
        str(tags),
    ]
    try:
        subprocess.run(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=75,
            check=True,
        )
        with tags.open("rb") as f:
            credit = audio_tags(f.read(16384))
    except (subprocess.SubprocessError, OSError) as exc:
        raise Problem("配乐解码失败，请检查文件是否完整，或转为 OGG / WAV。") from exc
    finally:
        local.unlink(missing_ok=True)
        tags.unlink(missing_ok=True)
    if dest.stat().st_size < (delay + 1) * 4:
        raise Problem("配乐中没有可用音频。")
    return credit


def pcm_sample(path, seconds=2):
    """Read a short mono PCM sample with its natural tail."""
    try:
        with wave.open(str(path), "rb") as wav:
            if (
                wav.getparams()[:3] != (1, 2, RATE)
                or not 0 < wav.getnframes() <= seconds * RATE
            ):
                raise ValueError
            data = wav.readframes(wav.getnframes())
            if len(data) != 2 * wav.getnframes() or not any(data):
                raise ValueError
            return np.frombuffer(data, "<i2").astype(np.float32) / 32768
    except (EOFError, OSError, ValueError, wave.Error) as exc:
        raise Problem(
            f"音效 {path.name} 需为不超过 {seconds} 秒的 44.1 kHz 单声道 16 位 PCM。"
        ) from exc


def theme_sounds(theme, folder, *, ffmpeg_exe=None):
    if not theme or "don" not in theme.paths:
        return None
    sounds = {}
    for blue, key in enumerate(("don", "ka")):
        if theme.paths[key].suffix == ".wav":
            pcm = pcm_sample(theme.paths[key])
            sounds[blue, False] = pcm * 0.28
            sounds[blue, True] = pcm * 0.38
            continue
        sample_path = folder / f"{key}.pcm"
        decode_audio(theme.paths[key], sample_path, 1, ffmpeg_exe=ffmpeg_exe)
        stereo = np.fromfile(sample_path, "<i2").reshape(-1, 2)
        samples = stereo.mean(axis=1, dtype=np.float32) * (0.72 / 32768)
        sounds[blue, False] = sounds[blue, True] = samples
        sample_path.unlink()
    return sounds


def strikes_for(take, lead, samples, *, soften_rolls=False):
    strikes = []
    rolls = {}
    if samples and soften_rolls:
        # A long resonant sample struck over 40 times a second can drown
        # out the backing track. Preserve the attacks and damp only their tails.
        for large in (False, True):
            attack = samples[False, large][: RATE // 10]
            time = np.arange(len(attack), dtype=np.float32) / RATE
            damped = attack * np.exp(-np.maximum(time - 0.006, 0) / 0.016)
            rolls[large] = [damped * gain for gain in (0.95, 0.42, 0.67, 0.48)]
    for h in take.hits:
        if h.verdict == "不可":
            continue
        blue = h.note.kind in (2, 4)
        large = h.note.kind in (3, 4, 6, 9) or h.verdict == "击破"
        if rolls and not h.note.tap:
            sample = rolls[large][(h.count - 1) % 4]
        else:
            sample = samples[blue, large] if samples else sound(blue, large)
        strikes.append((round((lead + h.time) * RATE), sample))
    return strikes


def theme_cues(take, paths, lead, result_start, result_seconds):
    """Trigger feedback on the same hit and result clocks as Playback."""
    sounds = {}
    cues = []

    def add(name, when, gain, *, finish=None):
        path = paths.get("cue_" + name)
        if not path:
            return
        if (name, gain) not in sounds:
            sounds[name, gain] = pcm_sample(path, 3) * gain
        sample = sounds[name, gain]
        if finish is not None:
            when = min(when, finish - len(sample) / RATE)
        cues.append((round(when * RATE), sample))

    seq = ResultSequence.from_take(take)
    full = seq.clear and take.final.grade in ("全良", "全连")
    ending = lead + ending_at(take, result_start - lead)
    for i, hit in enumerate(take.hits, 1):
        when = lead + hit.time
        if hit.verdict == "击破":
            add("balloon", when, 0.29)
        elif hit.verdict == "不可" and take.states[i - 1].combo >= 10:
            add("break", when, 0.36)
        elif hit.note.tap:
            combo = take.states[i].combo
            # Give the final announcement priority over a simultaneous milestone.
            milestone = combo == 50 or combo > 0 and combo % 100 == 0
            if milestone and (
                not full or "cue_full" not in paths or when + 1.1 < ending
            ):
                add(f"combo{combo}", when, 0.48)
    if full and ending < result_start:
        add("full", ending, 0.40)

    speed = seq.speed(full=result_seconds != COMPACT_SECONDS)
    for i in range(1, seq.cells + 1, max(1, math.ceil(speed))):
        add("meter", result_start + (seq.gauge_at + seq.cell_time * i) / speed, 0.17)
    for i in range(5):
        add("row", result_start + seq.row_at(i) / speed, 0.32)
    add("don", result_start + seq.score_at / speed, 0.32)
    if seq.rank:
        add("row", result_start + seq.rank_at / speed, 0.39)
    if seq.clear:
        add("row", result_start + seq.crown_at / speed, 0.43)
    add(
        "complete" if full else "passed" if seq.clear else "failed",
        result_start + seq.message_at / speed,
        0.46,
        finish=result_start + result_seconds - 0.05,
    )
    return cues


def mix(
    take,
    lead,
    duration,
    source,
    folder,
    *,
    native=False,
    complete_fps=None,
    theme=None,
    result_seconds=RESULT_SECONDS,
    ffmpeg_exe=None,
):
    # Delay the decoded stream by an exact sample count, then mix in that
    # same file. No second full-length WAV is needed while encoding.
    path = folder / "mix.pcm"
    tags = ""
    total = round(duration * RATE)
    start = round((lead + take.chart.offset) * RATE)
    if source:
        if start >= (lead + take.chart.duration) * RATE:
            raise Problem("OFFSET 超过谱面时长，配乐与谱面没有重叠。")
        tags = decode_audio(
            source,
            path,
            MAX_DURATION if complete_fps else duration,
            start,
            ffmpeg_exe=ffmpeg_exe,
        )
        samples = path.stat().st_size // 4
        if samples <= round(lead * RATE):
            raise Problem("配乐在第一小节前已经结束，请检查 OFFSET。")
        if complete_fps:
            # A chart can end before the recording does. Preserve every sample
            # in a verified track, then switch scenes on a video frame boundary.
            frame = RATE // complete_fps
            music_end = math.ceil((samples + RATE // 4) / frame) * frame
            total = max(total, music_end + result_seconds * RATE)
            if total > MAX_DURATION * RATE:
                raise Problem("原曲与谱面合成后超出视频时长限制。")
    strikes = []
    if not native:
        paths = theme.paths if theme else {}
        strikes = strikes_for(
            take,
            lead,
            theme_sounds(theme, folder, ffmpeg_exe=ffmpeg_exe),
            soften_rolls="cue_don" in paths and paths["cue_don"] == paths.get("don"),
        )
        if any(key.startswith("cue_") for key in paths):
            strikes.extend(
                theme_cues(
                    take, paths, lead, total / RATE - result_seconds, result_seconds
                )
            )
            strikes.sort(key=lambda event: event[0])
    stop = round((lead + take.chart.duration + 1) * RATE)
    with path.open("a+b") as file:
        file.truncate(total * 4)
    if native and not source:
        return path, tags
    # Keep resident audio bounded on memory-constrained hosts. A writable
    # mapping can otherwise retain the whole track until the final flush.
    with path.open("r+b") as pcm:
        index = 0
        for lo in range(0, total, RATE):
            hi = min(total, lo + RATE)
            buf = np.zeros((hi - lo, 2), dtype=np.float32)
            if source and (complete_fps or lo < stop):
                data = pcm.read(4 * (hi - lo))
                buf[:] = np.frombuffer(data, "<i2").reshape(-1, 2) * (0.69 / 32768)
                if not complete_fps:
                    fade = np.clip((stop - np.arange(lo, hi)) / (RATE * 0.45), 0, 1)
                    buf *= fade[:, None]
                pcm.seek(lo * 4)
            while (
                index < len(strikes)
                and strikes[index][0] + len(strikes[index][1]) <= lo
            ):
                index += 1
            for j in range(index, len(strikes)):
                pos, sample = strikes[j]
                if pos >= hi:
                    break
                a = max(lo, pos)
                b = min(hi, pos + len(sample))
                if b > a:
                    buf[a - lo : b - lo] += sample[a - pos : b - pos, None]
            if theme:
                # Leave headroom for AAC transients on both stereo channels and
                # soften the peaks of overlapping hits before encoding.
                buf *= 0.88
                peaks = np.abs(buf) > 0.68
                loud = buf[peaks]
                buf[peaks] = np.sign(loud) * (
                    0.68 + 0.08 * np.tanh((np.abs(loud) - 0.68) / 0.08)
                )
            pcm.write((np.clip(buf, -1, 1) * 32767).astype("<i2").tobytes())
    return path, tags


def write_effects(stream, track, block, has_music):
    # Each native frame carries exactly 1/fps second of the game's mixed bus.
    # Update the same audio file in place to avoid duplicating long tracks.
    stream.read(block)
    if not has_music:
        track.write(block)
        return
    start = track.tell()
    music = np.frombuffer(track.read(len(block)), dtype="<i2")
    effects = np.frombuffer(block, dtype="<i2")
    if len(music) != len(effects):
        raise Problem("配乐和游戏音效长度不一致。")
    # Preserve normal levels, compress only peaks that would clip.
    # Keep the accompaniment intelligible during dense rolls and combo calls.
    total = effects.astype(np.float32) * 0.72 + music
    peak = np.abs(total)
    loud = peak > 28000
    total[loud] = np.sign(total[loud]) * (
        28000 + 4700 * np.tanh((peak[loud] - 28000) / 4700)
    )
    track.seek(start)
    track.write(total.astype("<i2").tobytes())


def audio_options(track, comment):
    """Use the second FFmpeg input for the finished stereo track."""
    return [
        "-f",
        "s16le",
        "-ar",
        str(RATE),
        "-ac",
        "2",
        "-i",
        str(track),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-threads:a",
        "1",
        "-metadata",
        f"comment={comment}",
        "-movflags",
        "+faststart",
    ]


def mux(video, track, comment, out, ffmpeg_exe):
    # H.264 is already encoded. Only the completed audio stream needs encoding.
    subprocess.run(
        [
            ffmpeg_exe,
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(video),
            *audio_options(track, comment),
            "-c:v",
            "copy",
            "-y",
            str(out),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=90,
        check=True,
    )


def render(
    take: Take,
    output: Path,
    audio=None,
    fps=30,
    progress=None,
    cancel: Event | None = None,
    *,
    player: Path | None = None,
    theme: Theme | None = None,
    appearance=None,
    credit="",
    matched=False,
    native_sound=True,
    full_result=False,
    show_timing_ms=False,
    size_limit=LIMIT,
    ffmpeg_exe=None,
):
    # Chat and the dashboard use LIMIT. A direct local export can choose a
    # larger bit budget without increasing the bot's upload or cache limits.
    if not LIMIT <= size_limit <= 128 << 20:
        raise Problem("请将本机导出上限设为 48 至 128 MiB。")
    if player and theme:
        raise Problem("轻量主题不能与录制程序同时使用。")
    if fps not in (20, 30, 60) or (player and fps == 20):
        raise Problem("帧率仅支持 20、30 或 60，原版录制请用 30 或 60。")
    if cancel and cancel.is_set():
        raise Problem("演奏已取消。")
    chart = take.chart
    lead = max(1.5 - min(0, chart.notes[0].time), -chart.offset if audio else 0)
    play_frames = math.ceil((lead + chart.duration + 0.65) * fps)
    stage = (
        Playback(
            take,
            theme,
            appearance,
            full_result=full_result,
            show_timing_ms=show_timing_ms,
        )
        if theme
        else None
    )
    result_seconds = stage.result_seconds if stage else RESULT_SECONDS
    frames = play_frames + result_seconds * fps
    size = (WIDTH, HEIGHT) if player else (W, H)
    duration = frames / fps
    if duration > MAX_DURATION:
        raise Problem("视频时长超限，请检查 OFFSET 和延迟。")
    ffmpeg_exe = ffmpeg_exe or ffmpeg(cancel=cancel)
    if not player and not theme:
        stage = Stage(take)
        stage.end = math.inf
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent, prefix="record-") as tmp:
        folder = Path(tmp)
        native = bool(player and native_sound)
        track, tags = mix(
            take,
            lead,
            duration,
            audio,
            folder,
            native=native,
            theme=theme,
            complete_fps=fps if matched else None,
            result_seconds=result_seconds,
            ffmpeg_exe=ffmpeg_exe,
        )
        block = bytearray(4 * RATE // fps)
        if matched and audio:
            frames = track.stat().st_size // len(block)
            play_frames = frames - result_seconds * fps
            duration = frames / fps
        music = ""
        if audio:
            music = credit or tags or ("本地曲库" if matched else "用户上传")
        online = bool(
            player
            and appearance
            and (
                appearance.get("plateFiles")
                or any(f.get("path") for f in appearance["files"])
            )
        )
        overlay, comment = stamp(
            folder,
            size,
            bool(player),
            music,
            matched,
            original_audio=native,
            online=online,
            theme=theme,
        )
        completed = folder / "output.mp4"
        video = completed if theme else folder / "visual.mp4"
        if theme:
            stage.end = play_frames / fps - lead
            # Keep credits above custom foreground layers. The complete audio
            # track is ready, so FFmpeg can mux it during the video pass.
            with Image.open(overlay) as mark:
                xy = W - mark.width - 12, H - mark.height - 7
                stage.credit = (mark.copy(), xy)
            inputs = audio_options(track, comment)
        else:
            base = "vflip" if player else "null"
            margin = 46 if player else 9
            filters = (
                f"[0:v]{base}[base];[base][1:v]overlay=x=W-w-12:y=H-h-{margin}"
                ":eof_action=repeat[out]"
            )
            inputs = ["-i", str(overlay), "-filter_complex", filters, "-map", "[out]"]
        cap = min(
            4400 if player else 5400 if theme and fps == 60 else 2700,
            int(365000 * size_limit / LIMIT / duration) - 140,
        )
        cmd = [
            ffmpeg_exe,
            "-nostdin",
            "-v",
            "error",
            "-filter_threads",
            "1",
            "-filter_complex_threads",
            "1",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{size[0]}x{size[1]}",
            "-framerate",
            str(fps),
            # Each uncompressed frame takes at least 1.5 MB.
            "-thread_queue_size",
            "2",
            "-i",
            "pipe:0",
            *inputs,
            "-c:v",
            "libx264",
            "-threads:v",
            "1" if theme else "3",
            "-preset",
            "veryfast" if theme else "medium" if duration > 90 else "fast",
            *(["-tune", "zerolatency"] if theme else []),
            "-crf",
            "21",
            "-maxrate",
            f"{cap}k",
            "-bufsize",
            f"{cap * 2}k",
            "-pix_fmt",
            "yuv420p",
            "-y",
            str(video),
        ]
        try:
            source = (
                capture(
                    player,
                    folder,
                    take,
                    lead,
                    fps,
                    play_frames,
                    cancel,
                    appearance,
                    native_sound=native,
                    show_timing_ms=show_timing_ms,
                )
                if player
                else nullcontext()
            )
            with (
                source as stream,
                track.open("r+b") if native else nullcontext() as effect_track,
                subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ) as proc,
            ):
                deadline = time.monotonic() + 900
                watchdog = Timer(900, proc.kill)
                watchdog.daemon = True
                watchdog.start()
                try:
                    end_frame = None
                    for i in range(frames):
                        if cancel and cancel.is_set():
                            raise Problem("演奏已取消。")
                        if time.monotonic() > deadline:
                            raise Problem("视频渲染超时。")
                        t = i / fps - lead
                        if theme and i >= play_frames:
                            buf = stage.outro((i - play_frames) / fps).tobytes()
                        elif i == play_frames and not (stream and stream.animated):
                            if stream:
                                end_frame = stream.frame()
                                stream.finish(take)
                            else:
                                end_frame = stage.result.tobytes()
                            buf = end_frame
                        elif end_frame is not None:
                            buf = end_frame
                        elif stream:
                            buf = stream.frame()
                        else:
                            buf = stage.frame(t).tobytes()
                        if native:
                            write_effects(stream, effect_track, block, bool(audio))
                        proc.stdin.write(buf)
                        if progress and i % fps == 0:
                            progress(int(99 * i / frames))
                    if stream and stream.animated:
                        stream.finish(take)
                    proc.stdin.close()
                    if proc.wait(timeout=60):
                        raise Problem("FFmpeg 编码失败，请检查 H.264 和 AAC 支持。")
                finally:
                    watchdog.cancel()
                    if proc.poll() is None:
                        proc.kill()
            if cancel and cancel.is_set():
                raise Problem("演奏已取消。")
            if not theme:
                mux(video, track, comment, completed, ffmpeg_exe)
        except (OSError, subprocess.SubprocessError) as exc:
            raise Problem("视频编码失败，请检查 FFmpeg 和剩余空间。") from exc
        if not 0 < completed.stat().st_size <= size_limit:
            raise Problem(f"视频超过 {size_limit >> 20} MiB，请选择较短的谱面。")
        completed.replace(output)
    return duration
