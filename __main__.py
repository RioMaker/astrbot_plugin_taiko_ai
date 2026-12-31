"""Offline command line. Invoke from the directory containing the plugin."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from .chart import MAX_TJA, Problem, parse
from .library import paired_audio
from .media import format_elapsed, render
from .performance import ASSETS, Profile, perform
from .theme import Theme


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="用本地谱面生成单人演奏和结算视频，无需 AstrBot 或 Unity。"
    )
    parser.add_argument(
        "chart",
        nargs="?",
        type=Path,
        default=ASSETS / "demo.tja",
        help="TJA 路径，省略时演奏《灯火练习场》",
    )
    parser.add_argument(
        "-o", "--output", type=Path, required=True, help="输出 MP4 路径"
    )
    music = parser.add_mutually_exclusive_group()
    music.add_argument(
        "--audio", type=Path, help="指定配乐，默认自动匹配同目录同名音频"
    )
    music.add_argument("--no-audio", action="store_true", help="仅保留鼓声和主题音效")
    parser.add_argument("--blank", action="store_true", help="使用白底并隐藏鼓手和伴舞")
    parser.add_argument("--show-ms", action="store_true", help="显示提前或偏晚的毫秒数")
    parser.add_argument(
        "--theme", type=Path, help="本地主题目录或 OurTaikoPlay 源码工程"
    )
    parser.add_argument(
        "--tja-assets",
        type=Path,
        help="太鼓谱面生成器目录或其 assets，可与 --theme 共用",
    )
    parser.add_argument("--course", default="auto", help="难度，默认优先鬼")
    parser.add_argument(
        "--side", choices=("auto", "P1", "P2"), default="auto", help="谱面轨道"
    )
    parser.add_argument(
        "--branch", choices=("N", "E", "M"), help="分支，默认按段位选择"
    )
    parser.add_argument(
        "--level",
        type=float,
        default=Profile.level,
        help="AI 段位，默认 %(default)s（八段）",
    )
    parser.add_argument("--seed", type=int, default=411, help="随机种子，默认 411")
    parser.add_argument("--roll", type=float, help="黄条每秒击打数")
    parser.add_argument("--balloon", type=float, help="气球每秒击打数")
    parser.add_argument("--fps", type=int, choices=(20, 30, 60), default=30)
    parser.add_argument(
        "--full-result", action="store_true", help="按原速逐项结算，默认压缩至 4 秒"
    )
    args = parser.parse_args(argv)
    started_at = time.monotonic()
    try:
        if not args.audio and not args.no_audio and args.chart != ASSETS / "demo.tja":
            args.audio = paired_audio(args.chart)
            if args.audio:
                print(f"已自动匹配配乐 · {args.audio.name}")
        if args.output.suffix.lower() != ".mp4" or args.output.resolve() in (
            args.chart.resolve(),
            args.audio.resolve() if args.audio else None,
        ):
            raise Problem("请为视频指定独立的 .mp4 输出路径。")
        profile = Profile.read({k: v for k, v in vars(args).items() if v is not None})
        with args.chart.open("rb") as file:
            chart = parse(
                file.read(MAX_TJA + 1),
                args.course,
                args.branch or profile.route,
                args.side,
            )
        theme = Theme.read(
            {
                key: str(path.expanduser().resolve())
                for key, path in (
                    ("theme_dir", args.theme),
                    ("tja_assets_dir", args.tja_assets),
                )
                if path
            }
        )
        theme.blank = args.blank
        if args.theme and not theme.paths:
            print("源码目录中没有可用的主题素材，将使用随包的单人布局与内置画面。")
        take = perform(chart, profile, arcade=True)
        duration = render(
            take,
            args.output,
            args.audio,
            fps=args.fps,
            theme=theme,
            matched=bool(args.audio),
            full_result=args.full_result,
            show_timing_ms=args.show_ms,
        )
    except (Problem, OSError) as exc:
        parser.error(str(exc))
    elapsed = format_elapsed(time.monotonic() - started_at)
    print(take.describe())
    print(
        f"{args.output} · 视频时长 {duration:.2f} 秒 · {args.fps} FPS · {theme.sound}"
    )
    print(f"生成用时 {elapsed}")


if __name__ == "__main__":
    main()
