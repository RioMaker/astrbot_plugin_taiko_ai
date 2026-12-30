"""Build a single-scene Unity player inside a local, user-supplied OurTaikoPlay project."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
RUNTIME = Path("Assets/OurTaiko/Runtime/Play")
SCENE = Path("Assets/Scenes/Play/Play.Single.unity")
TARGETS = {
    "macOS": ("OSXUniversal", ".app"),
    "Windows": ("Win64", ".exe"),
    "Linux": ("Linux64", ""),
}


def inspect_project(project):
    base = project / "Assets/OurTaiko"
    for name in (
        SCENE,
        Path("Assets/Scenes/Result/Result.Enso.unity"),
        RUNTIME / "PlayScene.cs",
        RUNTIME / "PlayerLane.cs",
    ):
        if not (project / name).is_file():
            raise SystemExit(f"请提供含 {name} 的 OurTaikoPlay Unity 工程。")
    for root in (base / "DefaultSkin/Graphics", base / "Art"):
        if all(
            (root / name).is_file() and (root / name).stat().st_size > 150
            for name in ("game/lane/drum.png", "game/notes/notes_atlas.png")
        ):
            return root
    raise SystemExit(
        "演奏资源不完整，请检查 DefaultSkin/Graphics 或 Art 下的 "
        "game/lane/drum.png、game/notes/notes_atlas.png 和 Git LFS 文件。"
    )


@contextmanager
def scripts(project):
    # Add only new source files. Never overwrite a project script or its GUID.
    files = {
        RUNTIME / name: SOURCE / name
        for name in (
            "CaptureClock.cs",
            "TaikoReplay.cs",
            "OurTaikoCapture.cs",
            "CaptureWardrobe.cs",
            "CapturePreview.cs",
            "CaptureSound.cs",
        )
    }
    files[Path("Assets/OurTaiko/Editor/BuildOurTaikoCapture.cs")] = (
        SOURCE / "Editor/BuildOurTaikoCapture.cs"
    )
    created = []
    try:
        for name, original in files.items():
            dest = project / name
            meta = Path(str(dest) + ".meta")
            if not dest.parent.is_dir() or dest.exists() or meta.exists():
                raise SystemExit(f"无法临时添加 {name}，请使用无同名脚本的独立工程。")
            with dest.open("xb") as f:
                created.extend([dest, meta])
                f.write(original.read_bytes())
        yield
    finally:
        for f in created:
            f.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", type=Path, required=True, help="OurTaikoPlay 工程根目录"
    )
    parser.add_argument(
        "--unity", type=Path, required=True, help="Unity 编辑器可执行文件"
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="新建录制程序输出目录"
    )
    parser.add_argument(
        "--target",
        choices=TARGETS,
        default={"darwin": "macOS", "win32": "Windows"}.get(sys.platform, "Linux"),
    )
    args = parser.parse_args()
    project = args.project.expanduser().resolve()
    editor = args.unity.expanduser().resolve()
    output = args.output.expanduser().resolve()
    inspect_project(project)
    if not editor.is_file():
        parser.error("请指定 Unity 编辑器可执行文件。")
    if output.exists() or output.is_relative_to(project):
        parser.error("请指定工程外尚不存在的输出目录。")
    target, suffix = TARGETS[args.target]
    with scripts(project):
        log = output.parent / (output.name + ".build.log")
        if log.exists():
            parser.error(f"日志已存在，请更换输出路径，避免覆盖 {log}")
        output.mkdir(parents=True)
        result = subprocess.run(
            [
                str(editor),
                "-batchmode",
                "-quit",
                "-projectPath",
                str(project),
                "-buildTarget",
                target,
                "-executeMethod",
                "AstrBotTaiko.BuildOurTaikoCapture.Run",
                "-logFile",
                str(log),
            ],
            env={**os.environ, "TAIKO_CAPTURE_OUTPUT": str(output)},
            check=False,
        )
    binary = output / ("OurTaikoCapture" + suffix)
    if result.returncode or not binary.exists():
        raise SystemExit(f"录制程序构建失败，请查看 {log}")
    print(f"构建完成。请在插件中将 ourtaiko_player 设为 {binary}")


if __name__ == "__main__":
    main()
