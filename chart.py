"""TJA timing in seconds relative to #START. Audio starts at OFFSET on that clock."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

MAX_TJA = 4 * 1024**2
MAX_SECONDS = 600
COURSES = ("Easy", "Normal", "Hard", "Oni", "Edit")
TITLE_FIELDS = (
    "TITLE",
    "TITLEJA",
    "TITLEZH",
    "TITLEZH_TW",
    "TITLECN",
    "TITLETW",
    "TITLEEN",
)
LABELS = dict(zip(COURSES, ("简单", "普通", "困难", "鬼", "里")))
ALIASES = {
    v.casefold(): k for i, k in enumerate(COURSES) for v in (k, str(i), LABELS[k])
}
ALIASES.update(
    {
        "梅": "Easy",
        "竹": "Normal",
        "一般": "Normal",
        "松": "Hard",
        "魔王": "Oni",
        "表魔王": "Oni",
        "表鬼": "Oni",
        "里魔王": "Edit",
        "裏魔王": "Edit",
        "裏鬼": "Edit",
        "uraoni": "Edit",
        "表": "Oni",
        "裏": "Edit",
        "里鬼": "Edit",
        "ura": "Edit",
        "おに": "Oni",
        "自动": "auto",
        "auto": "auto",
    }
)


STAR_LIMITS = dict(zip(COURSES, (5, 7, 8, 10, 10)))


class Problem(ValueError):
    """Safe to present in chat or the dashboard."""


def number(raw, label, low, high):
    try:
        n = float(str(raw).strip())
    except (ValueError, OverflowError):
        n = math.nan
    if not low <= n <= high:
        raise Problem(f"{label}应在 {low} 到 {high} 之间。")
    return n


def course_name(value):
    key = str(value).strip().casefold()
    if key not in ALIASES:
        raise Problem("难度可选梅（简单）、竹（一般）、松（困难）、鬼（表）或里。")
    return ALIASES[key]


def text_line(s):
    return " ".join("".join(c for c in s if c.isprintable()).split())[:100]


def chart_titles(meta):
    return tuple(
        title for k in TITLE_FIELDS if k in meta and (title := text_line(meta[k]))
    )


def decode(data: bytes):
    if not 0 < len(data) <= MAX_TJA:
        raise Problem("需要一份非空且不超过 4 MiB 的 TJA。")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeError:
            raise Problem("TJA 的 UTF-16 编码不完整。") from None
    for encoding in ("utf-8-sig", "cp932", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeError:
            pass
    raise Problem("无法识别 TJA 编码，请转换为 UTF-8。")


@dataclass(frozen=True)
class Note:
    time: float
    kind: int
    speed: float
    end: float
    target: int = 0
    gogo: bool = False

    @property
    def tap(self):
        return self.kind in (1, 2, 3, 4)

    @property
    def balloon(self):
        return self.kind in (7, 9)


@dataclass
class Chart:
    title: str
    course: str
    stars: float
    bpm: float
    offset: float
    notes: list[Note] = field(default_factory=list)
    bars: list[tuple[float, float]] = field(default_factory=list)
    duration: float = 0
    branch: str = ""
    side: str = ""
    simplified: bool = False
    replay: str = field(default="", repr=False)
    tempo: list[tuple[float, float]] = field(default_factory=list)
    fever: list[tuple[float, bool]] = field(default_factory=list)

    @property
    def label(self):
        return " ".join(
            s
            for s in (LABELS[self.course], f"★{self.stars:g}", self.side, self.branch)
            if s
        )


def strip_comments(text):
    # Consume delimited comments in one pass, including a truncated final comment.
    start = 0
    while True:
        pos = text.find("/*", start)
        if pos < 0:
            yield text[start:]
            return
        yield text[start:pos]
        end = text.find("*/", pos + 2)
        if end < 0:
            return
        start = end + 2


def blocks(data: bytes):
    meta, body, result = {}, None, {}
    for raw in "".join(strip_comments(decode(data))).splitlines():
        line = raw.partition("//")[0].strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("#START"):
            if body is not None:
                raise Problem("谱面缺少 #END。")
            side = upper[6:].strip()
            body = []
        elif upper == "#END" and body is not None:
            course = ALIASES.get(meta.get("COURSE", "oni").casefold())
            if course in COURSES and side in ("", "P1", "P2"):
                result.setdefault((course, side), (meta.copy(), body))
            body = None
        elif body is not None:
            body.append(upper)
        elif ":" in line:
            key, _, v = line.partition(":")
            key = key.strip().upper()
            if key == "COURSE" and result:
                for name in (
                    "LEVEL",
                    "BALLOON",
                    "BALLOONNOR",
                    "BALLOONEXP",
                    "BALLOONMAS",
                ):
                    meta.pop(name, None)
            if key in {
                "COURSE",
                "LEVEL",
                *TITLE_FIELDS,
                "SUBTITLE",
                "BPM",
                "OFFSET",
                "BALLOON",
                "BALLOONNOR",
                "BALLOONEXP",
                "BALLOONMAS",
            }:
                meta[key] = v.strip()
    if not result:
        raise Problem("没有完整的单曲谱面，请检查 COURSE、#START 和 #END。")
    return result


def select_route(lines, route):
    """Select exactly one branch per split, including splits ending at #END."""
    out, paths, current = [], {}, ""

    def flush():
        if paths:
            out.extend(paths.get(route, paths.get("N", next(iter(paths.values())))))
            paths.clear()

    for line in lines:
        if line.startswith("#BRANCHSTART") or line == "#BRANCHEND":
            flush()
            current = ""
        elif line in ("#N", "#E", "#M"):
            current = line[1:]
            paths[current] = []
        elif current:
            paths[current].append(line)
        else:
            out.append(line)
    flush()
    return out


def measures(lines):
    """Count all slots of a bar before applying its interleaved directives."""
    parts, count = [], 0
    for line in lines:
        if line.startswith("#"):
            if line.startswith("#BPMCHANGE ") and line.endswith(","):
                parts.append(line[:-1])
                yield parts, count
                parts, count = [], 0
            else:
                parts.append(line)
            continue
        chunks = line.split(",")
        for i, chunk in enumerate(chunks):
            if i:
                yield parts, count
                parts, count = [], 0
            chunk = "".join(chunk.split())
            if chunk:
                if not re.fullmatch("[0-9ABCFG]+", chunk):
                    raise Problem("谱面含不支持的音符，请检查 TJA 小节内容。")
                parts.append(chunk)
                count += len(chunk)
    if count:
        yield parts, count


def parse(data: bytes, course="auto", route="M", side="auto") -> Chart:
    entries = blocks(data)
    course = course_name(course)
    if course == "auto":
        course = next(
            k
            for k in ("Oni", "Edit", "Hard", "Normal", "Easy")
            if any(c == k for c, _ in entries)
        )
    if route not in ("N", "E", "M"):
        raise Problem("谱面分支应为 N、E 或 M。")
    if side == "auto":
        side = next((s for s in ("", "P1", "P2") if (course, s) in entries), "")
    if (course, side) not in entries:
        choices = "、".join(LABELS[k] + s for k, s in entries)
        raise Problem(f"没有所选难度或轨道，可选 {choices}。")
    meta, lines = entries[course, side]
    bpm = number(meta.get("BPM", 120), "BPM", 0.01, 100000)
    chart = Chart(
        next(iter(chart_titles(meta)), "未命名谱面"),
        course,
        number(meta.get("LEVEL") or 0, "星级", 0, 999),
        bpm,
        number(meta.get("OFFSET", 0), "OFFSET", -120, 120),
        side=side,
    )
    if any(line.startswith("#BRANCHSTART") for line in lines):
        chart.branch = {"N": "普通谱面", "E": "玄人谱面", "M": "达人谱面"}[route]
        lines = select_route(lines, route)
    balloons = meta.get(
        {"N": "BALLOONNOR", "E": "BALLOONEXP", "M": "BALLOONMAS"}[route]
    ) or meta.get("BALLOON", "")
    targets = iter(
        int(number(x, "气球击数", 0, 1000000)) for x in balloons.split(",") if x.strip()
    )
    time, beats, scroll = 0.0, 4.0, 1.0
    barline, gogo, pending = True, False, None
    # Give the external player only the selected part and branch. No asset paths,
    # scripts, lyric directives or unrelated metadata cross this boundary.
    replay = []
    for idx, (parts, count) in enumerate(measures(lines)):
        if idx >= 20000 or count > 65536:
            raise Problem("谱面小节数量或分辨率过高。")
        first = True
        if not count:
            parts.append("0")
        for part in parts:
            if part.startswith("#"):
                command, *args = part.split(maxsplit=1)
                raw = args[0] if args else ""
                if command == "#BPMCHANGE":
                    bpm = number(raw, "BPM", 0.01, 100000)
                    chart.tempo.append((time, bpm))
                    replay.append(f"#BPMCHANGE {bpm}")
                elif command == "#MEASURE":
                    a, _, b = raw.partition("/")
                    beats = (
                        4
                        * number(a, "拍号分子", 0.001, 100000)
                        / number(b, "拍号分母", 0.001, 100000)
                    )
                    replay.append(f"#MEASURE {a.strip()}/{b.strip()}")
                elif command == "#DELAY":
                    delay = number(raw, "延迟", -60, 120)
                    time += delay
                    replay.append(f"#DELAY {delay}")
                elif command == "#SCROLL":
                    try:
                        x = complex(raw.replace("I", "j").replace(",", ".")).real
                    except ValueError:
                        raise Problem("无法读取 #SCROLL。") from None
                    scroll = number(x, "滚速", -10000, 10000)
                    replay.append(f"#SCROLL {scroll}")
                    if scroll <= 0 or "I" in raw:
                        chart.simplified = True
                elif command in ("#GOGOSTART", "#GOGOEND"):
                    gogo = command == "#GOGOSTART"
                    chart.fever.append((time, gogo))
                    replay.append(command)
                elif command in ("#BARLINEON", "#BARLINEOFF"):
                    barline = command == "#BARLINEON"
                    replay.append(command)
                elif command in ("#HBSCROLL", "#BMSCROLL", "#JPOSSCROLL"):
                    chart.simplified = True
                elif command == "#NEXTSONG":
                    raise Problem("暂不支持段位道场串烧，请选择单曲。")
                continue
            speed = bpm * 6 * scroll
            if first and barline:
                chart.bars.append((time, speed))
            first = False
            step = 60 * beats / (bpm * (count or 1))
            if not part.isdigit():
                chart.simplified = True
                part = part.translate(str.maketrans("ABCFG", "34000"))
            replay.append(part)
            for char in part:
                # A kusudama may repeat 9 until the final 8. The intermediate
                # markers extend the same balloon and consume no new target.
                if pending and pending.kind == 9 and char == "9":
                    char = "0"
                if pending and char != "0":
                    if time > pending.time:
                        chart.notes.append(
                            Note(
                                pending.time,
                                pending.kind,
                                pending.speed,
                                time,
                                pending.target,
                                pending.gogo,
                            )
                        )
                    pending = None
                if char in "1234":
                    chart.notes.append(Note(time, int(char), speed, time, gogo=gogo))
                elif char in "5679":
                    target = next(targets, 5) if char in "79" else 0
                    pending = Note(time, int(char), speed, time, target, gogo)
                time += step
                if not -120 <= time <= MAX_SECONDS or len(chart.notes) > 30000:
                    raise Problem("演奏最多支持 600 秒和 30000 个音符。")
        # A directive following the last digit must not absorb the bar delimiter.
        if replay[-1].startswith("#"):
            replay.append(",")
        else:
            replay[-1] += ","
    if pending and time > pending.time:
        chart.notes.append(
            Note(
                pending.time,
                pending.kind,
                pending.speed,
                time,
                pending.target,
                pending.gogo,
            )
        )
    if not chart.notes:
        raise Problem("所选谱面没有可演奏的音符。")
    # Keep game time relative to #START. The mixer alone applies audio OFFSET.
    targets = ",".join(str(n.target) for n in chart.notes if n.balloon)
    chart.replay = "\n".join(
        [
            "TITLE:AI",
            f"BPM:{chart.bpm}",
            "OFFSET:0",
            f"COURSE:{chart.course}",
            f"LEVEL:{int(chart.stars)}",
            f"BALLOON:{targets}",
            "#START",
            *replay,
            "#END",
            "",
        ]
    )
    chart.notes.sort(key=lambda n: n.time)
    chart.bars.sort()
    chart.tempo.sort(key=lambda event: event[0])
    chart.fever.sort(key=lambda event: event[0])
    chart.duration = max(0, time, max(n.end for n in chart.notes))
    if sum(n.end - n.time for n in chart.notes) > MAX_SECONDS + 1:
        raise Problem("长音总时长超限。")
    return chart
