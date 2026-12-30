"""Compile the open-source OurTaikoPlay scripts for an installed macOS Unity Player.

The generated local application reads the matching player's resources in place.
It never packages a song library, art, scores or a login with the plugin.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

VERSION = "1.0.4-780"
REVISION = "433179a681286d4b55deee01ee8177a4b70b57bb"
SCRIPTS = Path(__file__).resolve().parent
DEFINES = (
    "TAIKO_OFFLINE_CLOCK",
    "UNITY_6000_6_OR_NEWER",
    "UNITY_6000_0_OR_NEWER",
    "UNITY_2023_1_OR_NEWER",
    "UNITY_2022_3_OR_NEWER",
    "UNITY_2021_3_OR_NEWER",
    "ENABLE_LEGACY_INPUT_MANAGER",
    "ENABLE_INPUT_SYSTEM",
    "ENABLE_MONO",
    "UNITY_STANDALONE",
    "UNITY_STANDALONE_OSX",
    "UNITY_64",
    "PLATFORM_ARCH_64",
)


def compiler(dotnet):
    sdks = subprocess.check_output([dotnet, "--list-sdks"], text=True)
    for entry in reversed(sdks.splitlines()):
        number, _, folder = entry.partition(" [")
        candidate = Path(folder.rstrip("]")) / number / "Roslyn/bincore/csc.dll"
        if number.startswith("8.") and candidate.is_file():
            return candidate
    raise SystemExit("需要 .NET 8 SDK，未找到 Roslyn 编译器。")


def offline_sources(core, work):
    """Use a private build directory. The player's source checkout stays pristine."""
    changes = {
        # Effects use the frame clock independently from the note/session clock.
        "GameTimeline.cs": ("frameTime = Realtime;", "frameTime = Time.timeAsDouble;"),
        # Keep the player's normal settings and score files outside the renderer.
        "GamePaths.cs": (
            'string beside = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));',
            """var args = Environment.GetCommandLineArgs();
            int index = Array.IndexOf(args, "-taikoJob");
            string beside = index > 0 && index + 1 < args.Length
                ? Path.GetDirectoryName(Path.GetFullPath(args[index + 1])) : Application.persistentDataPath;""",
        ),
    }
    paths = sorted(core.rglob("*.cs"))
    for name, (old, new) in changes.items():
        original = core / name
        text = original.read_text(encoding="utf-8-sig")
        if text.count(old) != 1:
            raise SystemExit(f"{name} 接口不匹配，请使用 OurTaikoPlay v1.0.4。")
        staged = work / name
        staged.write_text(text.replace(old, new), encoding="utf-8")
        paths[paths.index(original)] = staged
    return paths


def compile_game(src, managed, work, dotnet):
    csc = compiler(dotnet)
    core = src / "Core"
    libs = [
        f
        for f in sorted(managed.glob("*.dll"))
        if f.stem
        not in (
            "OurTaiko.Core",
            "OurTaiko.Runtime",
            "OurTaiko.Series.EnsoBattle",
            "Assembly-CSharp",
        )
    ]
    common = [
        dotnet,
        csc,
        "-nologo",
        "-noconfig",
        "-nostdlib",
        "-target:library",
        "-optimize+",
        "-deterministic",
        "-define:" + ",".join(DEFINES),
    ]
    runtime_scripts = [
        p for p in sorted(src.rglob("*.cs")) if not p.is_relative_to(core)
    ]
    runtime_scripts.extend(
        SCRIPTS / name
        for name in (
            "CaptureClock.cs",
            "TaikoReplay.cs",
            "OurTaikoCapture.cs",
            "CaptureWardrobe.cs",
            "CapturePreview.cs",
            "CaptureSound.cs",
        )
    )
    for name, files in (
        ("OurTaiko.Core", offline_sources(core, work)),
        ("OurTaiko.Runtime", runtime_scripts),
    ):
        dll = work / (name + ".dll")
        print(f"正在编译 {name}，共 {len(files)} 份源码", flush=True)
        subprocess.run(
            [*common, "-out:" + str(dll), *("-r:" + str(f) for f in libs), *files],
            check=True,
        )
        libs.append(dll)


def assemble(original, target, compiled, info):
    # The game's own runtime and assets stay local. The application is tied to
    # the path of that installation, and is not a portable distribution.
    contents = target / "Contents"
    data = contents / "Resources/Data"
    binaries = data / "Managed"
    binaries.mkdir(parents=True)
    (contents / "MacOS").mkdir()
    for name in ("Frameworks", "MonoBleedingEdge", "PlugIns"):
        (contents / name).symlink_to(original / name, target_is_directory=True)
    for relative, owned in (
        ("Resources", {"Data"}),
        ("Resources/Data", {"Managed", "RuntimeInitializeOnLoads.json", "app.info"}),
        ("Resources/Data/Managed", {"OurTaiko.Core.dll", "OurTaiko.Runtime.dll"}),
    ):
        for source in (original / relative).iterdir():
            if source.name not in owned and not source.name.startswith("."):
                (contents / relative / source.name).symlink_to(
                    source, target_is_directory=source.is_dir()
                )
    for name in ("OurTaiko.Core.dll", "OurTaiko.Runtime.dll"):
        shutil.copyfile(compiled / name, binaries / name)

    # Retain Unity's scene registrations and include the new BeforeSceneLoad entry
    # compiled into OurTaiko.Runtime. No game installation files are modified.
    table = "RuntimeInitializeOnLoads.json"
    metadata = json.loads((original / "Resources/Data" / table).read_bytes())
    metadata["root"].append(
        {
            "assemblyName": "OurTaiko.Runtime",
            "nameSpace": "OurTaiko",
            "className": "OurTaikoCapture",
            "methodName": "Register",
            "loadTypes": 1,
            "isUnityClass": True,
        }
    )
    # Boot the engine's headless audio device before any scene opens.
    metadata["root"].append(
        {
            "assemblyName": "OurTaiko.Runtime",
            "nameSpace": "OurTaiko",
            "className": "CaptureSound",
            "methodName": "SilentDevice",
            "loadTypes": 4,
            "isUnityClass": False,
        }
    )
    (data / table).write_text(json.dumps(metadata), encoding="utf-8")
    (data / "app.info").write_text("AstrBot\nOurTaikoCapture", encoding="utf-8")
    (contents / "Resources/TaikoCapture.batch").write_text(
        REVISION + "\n", encoding="ascii"
    )
    shutil.copy2(original / "MacOS/OurTaikoPlay", contents / "MacOS/OurTaikoCapture")
    info.update(
        CFBundleIdentifier="local.AstrBot.OurTaikoCapture",
        CFBundleExecutable="OurTaikoCapture",
        CFBundleName="OurTaikoCapture",
        LSUIElement=True,
    )
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", target], check=True)
    subprocess.run(["/usr/bin/codesign", "--verify", target], check=True)


def main():
    apps = Path.home() / "Applications"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", type=Path, required=True, help="OurTaikoPlay v1.0.4 Git 工作副本"
    )
    parser.add_argument("--game", type=Path, default=apps / "OurTaikoPlay.app")
    parser.add_argument("--output", type=Path, default=apps / "OurTaikoCapture.app")
    parser.add_argument("--dotnet", default="dotnet", help="含 .NET 8 SDK 的 dotnet")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("此工具只适用于 macOS 游玩版。")
    project = args.project.expanduser().resolve()
    game = args.game.expanduser().resolve()
    original = game / "Contents"
    out = args.output.expanduser().absolute()
    if out.name != "OurTaikoCapture.app" or out.exists() or out.is_symlink():
        parser.error("请使用新路径 OurTaikoCapture.app，已有应用不会被覆盖。")
    if out.resolve().is_relative_to(game) or out.resolve().is_relative_to(project):
        parser.error("请把应用输出到游玩版和源码目录之外。")
    if (
        not (original / "Info.plist").is_file()
        or not (original / "Resources/Data/data.unity3d").is_file()
    ):
        parser.error("找不到游玩版，请用 --game 指定 OurTaikoPlay.app 的实际位置。")
    info = plistlib.loads((original / "Info.plist").read_bytes())
    if (
        info.get("CFBundleShortVersionString") != VERSION
        or info.get("CFBundleExecutable") != "OurTaikoPlay"
    ):
        parser.error(f"需要 macOS 游玩版 {VERSION}。")
    if (
        not (project / ".git").exists()
        or subprocess.check_output(
            ["git", "-C", project, "rev-parse", "HEAD"], text=True
        ).strip()
        != REVISION
    ):
        parser.error(f"需要 OurTaikoPlay v1.0.4 工程，提交 {REVISION}。")
    dotnet = shutil.which(os.path.expanduser(args.dotnet))
    if not dotnet:
        parser.error("请安装 .NET 8 SDK 或通过 --dotnet 指定可执行文件。")
    out.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp)
        target = work / out.name
        compile_game(
            project / "Assets/OurTaiko/Runtime",
            original / "Resources/Data/Managed",
            work,
            dotnet,
        )
        assemble(original, target, work, info)
        target.rename(out)
    print(f"已生成 {out}，保持 {game} 在原路径即可使用。")


if __name__ == "__main__":
    main()
