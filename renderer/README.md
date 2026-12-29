# 用 OurTaikoPlay 录制演奏

插件通过独立的 `OurTaikoCapture` 进程录制游戏自己的 `Play.Single` 场景。音符、判定、鼓面反馈、连击、魂条和背景由该场景绘制。片尾用场景自带的文字面板展示本局成绩，停留 4 秒。它没有进入独立的游戏结算场景。

## 准备录制程序

已经有录制程序时可直接进入下一节。普通 OurTaikoPlay 游玩版没有插件所需的录制入口。单张截图和单独的皮肤包也无法运行 Unity 场景。

1. 准备一份你有权使用、可单独构建的完整 OurTaikoPlay Unity 工程。接入基于 [该版工程](https://github.com/OurTaiko/OurTaikoPlay/tree/433179a681286d4b55deee01ee8177a4b70b57bb)，编辑器版本为 Unity 6000.6.8f1。其他版本以工程中的 `ProjectSettings/ProjectVersion.txt` 为准，游戏接口的变化可能需要调整录制脚本。使用与目标系统匹配的桌面构建模块及原工程依赖。
2. 在 Unity 中确认工程能正常加载、原版单人演奏可以显示，再关闭编辑器。工程需包含 `Assets/Scenes/Play/Play.Single.unity`、`Assets/OurTaiko/Runtime/Play` 和对应的演奏资源。构建工具会检查 `Assets/OurTaiko/Art` 或 `Assets/OurTaiko/DefaultSkin/Graphics` 下的鼓面与音符图集。参见上游的[皮肤说明](https://github.com/OurTaiko/OurTaikoPlay/blob/main/Documentation/SkinPacks.md)和[素材声明](https://github.com/OurTaiko/OurTaikoPlay/blob/main/NOTICE)。
3. 在插件根目录运行构建工具。下面是 macOS 示例，工程路径需指向本地独立工作副本，输出目录必须尚未创建。

```sh
python3 renderer/build_player.py \
  --project "$HOME/Projects/OurTaikoPlay" \
  --unity "/Applications/Unity/Hub/Editor/6000.6.8f1/Unity.app/Contents/MacOS/Unity" \
  --output "$HOME/OurTaikoCaptureBuild" \
  --target macOS
```

Windows 和 Linux 可选择 `--target Windows` 或 `--target Linux`，实际支持取决于原工程是否配齐该平台的依赖。脚本临时加入本目录的 C# 文件，调用 [Unity 命令行构建](https://docs.unity3d.com/6000.0/Documentation/Manual/EditorCommandLineArguments.html)，结束后清理这些脚本和对应的 .meta 文件。编辑器仍可能更新工程缓存和配置。构建日志位于输出目录旁的同名 .build.log 文件。

## 在 AstrBot 配置

1. 将构建产物完整放在运行 AstrBot 的机器上，保留播放器依赖和数据目录。服务器需要可用的图形会话和 1280 × 720 窗口。录制时会出现游戏窗口，不能使用 `-nographics`。无图形环境的容器无法直接录制。
2. 将插件齿轮中的「演奏界面」设为 OurTaikoPlay，并将「OurTaikoCapture 录制程序」设为绝对路径。macOS 示例为 `/Users/你的用户名/OurTaikoCaptureBuild/OurTaikoCapture.app`。Windows 选择 `OurTaikoCapture.exe`，Linux 选择 `OurTaikoCapture`。也可将产物放到 `data/plugin_data/astrbot_plugin_taiko_ai/player/` 并留空路径。只配置可信的本机程序，保持该目录由管理员管理。
3. 重载插件并刷新管理页，确认标题下显示 OurTaikoPlay 和 1280 × 720。选择示例，段位填 9.5，黄条 25，气球 30，种子 411。也可以发送 `/太鼓演奏 示例 段位=9.5 黄条=25 气球=30 种子=411`。
4. 检查第一颗音符、连打、气球和结尾面板。参考游戏核心在示例谱上得到 34 良、15 可、5 不可、772,830 分。不同版本游戏的规则可能影响结果。遇到缺少程序、连接中断或成绩校验失败时，插件停止任务并报告原因。

## 数据和验证范围

- 插件只把选定难度、轨道和分支的谱面、AI 击打和录制参数交给本机程序。谱面从零秒开始，配乐偏移由插件混音时处理一次。歌词、WAVE 路径、原始附件和登录凭据都不传给录制程序。
- [录制组件](OurTaikoCapture.cs)用原版 `PlayerLane` 和 `ReplayFeed` 驱动单人场景。通过带一次性校验值的本机回环连接把逐帧 RGB 和 [PlaySession 成绩](TaikoReplay.cs)交给插件。FFmpeg 同步编码画面、鼓声和可选配乐。录制过程不提交排行榜成绩。
- 本地已针对 OurTaikoPlay v1.0.4 的游戏核心验证谱面解析、回放和成绩。独立的传输测试使用测试色块。完整 Unity 构建、游戏窗口实录及目标机器上的图形兼容性仍需在有原工程和编辑器的环境验收。
