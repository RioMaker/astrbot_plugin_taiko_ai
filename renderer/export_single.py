"""Bake the single-player geometry and clocks from a local OurTaikoPlay checkout.

Build tool only (PyYAML). Read the serialized text as data. No editor, game,
managed assemblies or LFS objects are needed to refresh the bundled snapshot.
"""

import argparse
import csv
import json
import re
import subprocess
from pathlib import Path

import yaml

OUTPUT = Path(__file__).resolve().parents[1] / "assets/open_ui/single.json"
VIEW = "Canvas/Viewport1920x1080/"
PAGE = VIEW + "Stage/ScorePage/"
LANE = "NoteLane/LaneForeground/"
HUD = "LaneHud/SoulGauge/"


def rects(path):
    """Resolve nested top-left UI anchors and pivots in half-size screen pixels."""
    objects, nodes = {}, {}
    for kind, ident, text in re.findall(
        r"--- !u!(1|224) &(\d+)\n(.*?)(?=--- !u!|\Z)",
        path.read_text("utf-8"),
        re.DOTALL,
    ):
        if kind == "1":
            objects[int(ident)] = re.search(r"  m_Name: (.+)", text)[1]
        else:
            nodes[int(ident)] = yaml.safe_load(text)["RectTransform"]

    def place(node):
        if node not in nodes:
            return "", (0, 0, 960, 540)
        row = nodes[node]
        name = objects[row["m_GameObject"]["fileID"]]
        parent, (x, y, w, h) = place(row["m_Father"]["fileID"])
        if name in ("Canvas", "Viewport1920x1080"):
            return parent + name + "/", (0, 0, 960, 540)
        pos, size, pivot, scale, low, high = (
            row["m_" + key]
            for key in (
                "AnchoredPosition",
                "SizeDelta",
                "Pivot",
                "LocalScale",
                "AnchorMin",
                "AnchorMax",
            )
        )
        width = (w * (high["x"] - low["x"]) + size["x"] / 2) * scale["x"]
        height = (h * (high["y"] - low["y"]) + size["y"] / 2) * scale["y"]
        left = x + low["x"] * w + (pos["x"] - pivot["x"] * size["x"] * scale["x"]) / 2
        top = (
            y
            + (1 - high["y"]) * h
            - (pos["y"] + (1 - pivot["y"]) * size["y"] * scale["y"]) / 2
        )
        return parent + name + "/", tuple(
            round(v, 4) for v in (left, top, width, height)
        )

    return {name.rstrip("/"): box for name, box in map(place, nodes)}


def layout(assets):
    generated = assets / "OurTaiko/Generated"
    play = rects(assets / "Scenes/Play/Play.Single.unity")
    lane = rects(generated / "NoteLane.prefab")
    hud = rects(generated / "LaneHud.prefab")
    result = rects(assets / "Scenes/Result/Result.Enso.unity")
    return {
        "play": {
            **{
                k: play[VIEW + k]
                for k in ("SongTitle", "SongSubtitle", "StageLower", "StageUpper")
            },
            **{
                k: lane["NoteLane/" + k]
                for k in ("JudgeCircle", "LaneBackground", "LaneClip")
            },
            **{
                k: lane[LANE + k]
                for k in (
                    "PlayerCover",
                    "Difficulty",
                    "Drum",
                    "Combo/Caption",
                    "Combo/Digits",
                    "Judgment",
                    "TimingFeedback",
                    "ScoreCounter/Cover",
                    "ScoreCounter/PlayScoreRank",
                )
            },
            "JudgeCounter": hud["LaneHud/JudgeCounter"],
            **{k: hud[HUD + k] for k in ("Fill", "Soul", "CellFade")},
        },
        "result": {
            **{
                k: result[PAGE + k]
                for k in (
                    "Board",
                    "DonBack",
                    "Bar",
                    "Soul",
                    "Crown",
                    "Message",
                    "ScoreLabel",
                    "ScoreFill0",
                    "ScoreFill1",
                    *(f"Judge{i}_0" for i in range(5)),
                    "Judge0_1",
                )
            },
            "SongTitle": result[VIEW + "Stage/SongTitle"],
            "Fuji": result[VIEW + "Stage/Background/Fuji"],
        },
    }


def curve(clip, path, attr):
    scale = attr.startswith("scale.")
    for track in clip["m_ScaleCurves" if scale else "m_FloatCurves"]:
        if (track["path"] or "") != path or not scale and track["attribute"] != attr:
            continue
        points = []
        for key in track["curve"]["m_Curve"]:
            v = key["value"]
            v = v[attr[-1]] if scale else v
            pair = [key["time"], v]
            if len(points) > 1 and points[-2][1] == points[-1][1] == v:
                points.pop()
            points.append(pair)
        return points
    raise ValueError((path, attr))


def unity_clips(ot):
    for clip, channels in {
        "ComboAnnounce": {"combo": "m_Alpha"},
        "TextStretch": {"stretch": "value"},
        "ScoreAddition": {
            "add_x": "horizontalOffset",
            "add_y": "verticalOffset",
            "add_alpha": "m_Alpha",
        },
        "GaugeHitEffect": {
            "burst_size": "Burst/m_SizeDelta.x",
            "burst_alpha": "Burst/m_Color.a",
        },
        "DrumSqueeze": {"squeeze": "scale.x"},
        "DrumrollCounter": {"roll": "m_Alpha"},
        "BalloonPop": {"pop": "m_Alpha"},
        "JudgmentFade": {"judge_alpha": "m_Color.a", "judge_scale": "scale.y"},
        "PlayScoreRank": {
            "rank_alpha": "ScoreRank/m_Alpha",
            "rank_y": "ScoreRank/m_AnchoredPosition.y",
        },
        "GogoEntry": {"fire": "Fire/scale.x"},
    }.items():
        text = (ot / "Generated/Clips" / (clip + ".anim")).read_text("utf-8")
        data = yaml.safe_load(text[text.index("AnimationClip:") :])["AnimationClip"]
        for name, spec in channels.items():
            path, _, attr = spec.rpartition("/")
            yield name, curve(data, path, attr)


def tracks(ot, name):
    # The Lumen tables are a declarative subset. Never evaluate Lua.
    text = (ot / "Animations" / (name + ".txt")).read_text("utf-8")
    return {
        key: [
            list(map(float, row.split(",")))
            for row in re.findall(r"\{ ([\d., -]+) \}", body)
        ]
        for key, body in re.findall(
            r'\["([^"]+)"\] = \{\n(.*?)\n    \},', text, re.DOTALL
        )
    }


def rank_frames(ot, kiwami):
    """Retain medal positions and opacities, without the additive particle layers."""
    name = "rank_result_kiwami" if kiwami else "rank_result"
    text = (ot / "Animations" / (name + ".txt")).read_text("utf-8")
    frames = []
    for line in text.split("  frames = {", 1)[1].strip().splitlines()[:120]:
        medals = []
        for row in re.findall(r"\{([0-9.,-]+)\}", line):
            values = list(map(float, row.split(",")))
            if len(values) == 7 and values[0] in range(74, 87, 2):
                _, x, y, scale, _, _, alpha = values
                medals.append([x / 2, y / 2, scale, alpha])
        frames.append(medals)
    if len(frames) != 120 or len(frames[-1]) != 1:
        raise ValueError(name)
    while len(frames) > 2 and frames[-2] == frames[-3]:
        frames.pop(-2)
    return frames


def clocks(ot):
    """Read only literal constants, rejecting unknown C# expressions."""
    core = ot / "Runtime/Core"
    arc = (core / "NoteArcPath.cs").read_text("utf-8")
    sequence = (core / "ResultSequence.cs").read_text("utf-8")
    rank = (core / "ScoreRankUtil.cs").read_text("utf-8")

    def literal(text, name):
        match = re.search(rf"\b{name} = ([0-9.]+)( \* Frame)?[,;]", text)
        if not match:
            raise ValueError(name)
        return float(match[1]) * (1000 / 120 if match[2] else 1)

    return {
        "pivot": [literal(arc, k) for k in ("PivotX", "PivotY")],
        "arc": literal(arc, "FrameSeconds") * literal(arc, "DurationFrames"),
        "ranks": [
            int(p)
            for p in re.search(r"Percents = \{ ([0-9, ]+) \}", rank)[1].split(",")
        ]
        + [100],
        "clock": {
            k: literal(sequence, k + "Ms") / 1000
            for k in (
                "FadeInDelay",
                "FadeIn",
                "WaitGauge",
                "GaugeCell",
                "WaitScore",
                "Row",
                "Score",
                "ScoreToCrown",
                "RankDuration",
                "CrownToAction",
            )
        },
    }


def export(root):
    assets = root / "Assets"
    ot = assets / "OurTaiko"
    data = layout(assets)
    data["revision"] = subprocess.check_output(
        ["git", "-C", root, "rev-parse", "HEAD"], text=True
    ).strip()
    data.update(clocks(ot))
    data["medals"] = [rank_frames(ot, kiwami) for kiwami in (False, True)]
    data["curves"] = dict(unity_clips(ot))
    ending = (ot / "Runtime/Play/EndingView.cs").read_text("utf-8")
    hop = ending.split("[] Hop =", 1)[1].split("};", 1)[0]
    data["curves"]["hop"] = [
        list(map(float, row.split(","))) for row in re.findall(r"\(([0-9., ]+)\)", hop)
    ]
    for name, key in (
        ("digit_judge", "#147@0"),
        ("digit_score", "#225@0"),
        ("msg", "#277@0"),
        ("bg_success", "crear_1P_l"),
        ("bg_fuji", "huji_1p_l_mc/#84@0"),
    ):
        data["curves"][name] = tracks(ot, "result_" + name)[key]
    crown = tracks(ot, "crown_mc")["crown"]
    data["curves"]["crown"] = [
        [frame, scale, alpha] for frame, _, _, scale, alpha in crown
    ]
    background = (ot / "Runtime/Scenes/ResultBackground.cs").read_text("utf-8")
    clouds = tracks(ot, "result_bg")
    data["clouds"] = [
        [int(index), float(y) / 2, float(scale), mirror == "true", clouds[track]]
        for index, y, scale, mirror, track in re.findall(
            r'\((\d), ([-.\d]+)f, ([.\d]+)f, (true|false), "([^"]+)"', background
        )
    ]
    with (ot / "Localization/Strings/Result.csv").open(encoding="utf-8-sig") as f:
        data["messages"] = {
            row["key"].split(".")[-1]: row["zh-Hans"].replace("\\n", "")
            for row in csv.DictReader(f)
            if row["key"].startswith("result.message.")
        }
    if (
        len(data["clouds"]) != 11
        or not all(data["curves"].values())
        or len(data["messages"]) != 4
    ):
        raise ValueError("Unexpected OurTaikoPlay single-player layout or tracks")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    args = parser.parse_args()
    snapshot = export(args.checkout)
    args.out.write_text(
        json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print(snapshot["revision"], args.out, args.out.stat().st_size)
