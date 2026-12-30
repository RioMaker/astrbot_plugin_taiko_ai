# OurTaikoPlay 原版演奏录制

[录制组件](OurTaikoCapture.cs)在游戏的 `Play.Single` 场景中将 AI 击打交给 `ReplayFeed` 和 `PlayerLane`。音符、判定、鼓面反馈、连击、魂条和舞台都由游戏绘制。演奏结束后进入 `Result.Enso`，跳过漫长的逐行计分，保留 4 秒动态成绩画面。成绩页稳定后，录制端关闭独立的翻页导航、返回选曲和自由游玩提示。分数、评级、称号与背景动画保持原样。

## 已安装录制程序

从 0.18.0 起，录制任务默认隐藏提前和偏晚的毫秒数。需要显示时，在插件齿轮配置里开启「显示击打时差（ms）」。旧版 OurTaikoCapture 需要用本版源码重新构建才能读取该开关。开关只影响这次录制，不修改游戏的存档设置。

1. 只有需要 Unity 原版录制时，才在 AstrBot 齿轮配置中选择「OurTaikoPlay 录制」。默认轻量主题无需此程序。默认查找插件数据目录 `player/` 下的 OurTaikoCapture。macOS 还会查找当前用户的 `~/Applications/OurTaikoCapture.app`。可以直接填写受信任的录制程序绝对路径。
2. 重载插件，管理页标题下应显示 OurTaikoPlay 和 1280 × 720。发送 `/太鼓演奏 示例 段位=9.5 黄条=25 气球=30 种子=411`。这份练习谱可离线运行。
3. 验收时核对第一颗音符、连打、气球和结尾成绩。参考值是 34 良、15 可、5 不可、772,830 分。改为 15.5 段时应有 54 良、0 可、0 不可、1,003,080 分。成绩页的 84 击由 55 次黄条和 29 次气球击打组成。

## 装扮、音效与版本兼容

- 升级后请用配套源码重建录制程序。新版插件会核对录制程序是否支持逐帧传输原版音效。使用旧程序时会提示重建，避免生成缺少音效的视频。
- 插件按[公开装扮目录与游客权限](../cloud_looks.py)及本机已有装扮核验选中的编号。录制端的[装扮加载器](CaptureWardrobe.cs)使用游戏的 `Distribution` 和 `ObjectCache`，按需加载所选部件、称号及必要的共用图层，校验资源摘要。原游玩版缓存只读，新增对象存入插件数据目录的 `wardrobe/objects`。可在「小咚装扮」中重新读取目录。
- [试穿进程](CapturePreview.cs)用游戏的 `DonView` 在固定姿势下绘制 384 × 384 透明 PNG。浏览器只接收预览图和公开选项。录制时使用 `DonDownloads.LookFrom`、`DonView` 和 `NameplateView.Pin` 把装扮和称号应用到演奏及结算画面。
- [音效录制](CaptureSound.cs)在单独的录制进程中使用原版 `AudioEngine`、`PlayerLane` 和 BASS 混音器，按回放时间推进，不占用扬声器或麦克风。每帧传输画面及对应的 44.1 kHz 双声道音频，插件再与用户配乐合成 AAC。录制程序只传输本次演奏的混音，不导出单个音效。升级游戏版本时需要复核音频引擎接口及场景兼容性。

## macOS 本机构建

此方式需要同一台机器上已安装的 OurTaikoPlay 1.0.4-780 游玩版、[对应的 v1.0.4 源码](https://github.com/OurTaiko/OurTaikoPlay/tree/433179a681286d4b55deee01ee8177a4b70b57bb)、.NET 8 SDK、Python 3.10 以上版本及 macOS 命令行开发工具。构建脚本使用现有的 Unity Player 和 Metal，无需安装 Unity 编辑器。先关闭正在使用的工程，准备好源代码和游玩版。在插件根目录运行以下命令，将参数改成实际路径。

```sh
python3 renderer/build_macos.py \
  --project "$HOME/Projects/OurTaikoPlay" \
  --game "$HOME/Applications/OurTaikoPlay.app" \
  --output "$HOME/Applications/OurTaikoCapture.app"
```

如果 dotnet 未加入 PATH，可加 `--dotnet /实际路径/dotnet`。输出目录必须尚不存在。重建时先保留原录制程序，在新的父目录生成同名应用，测试通过后再更新插件路径。

- [构建脚本](build_macos.py)用原工程的 C# 源码与插件脚本编译游戏核心和运行时。只在临时构建目录调整舞台计时和数据路径。每个任务使用独立目录，分数、存档、账号和个人设置与游玩版分开。
- 录制应用通过本机符号链接读取匹配版本的 Unity 资源和运行库。请保留原游玩版的路径与版本。移动、替换或升级游玩版后应重新核对兼容性。构建完成后运行不需要源码目录或 .NET SDK。本机实测录制程序额外占用约 1.8 MiB，仍依赖安装的游玩版。应用包含指向游玩版的外部链接，只适用于本机。常规代码签名验证可通过，严格的独立分发签名检查会拒绝外部链接。
- 后台录制通过原场景摄像机输出 1280 × 720 帧，不抓取桌面，不需要屏幕录制权限。需要可用的图形设备。插件在本机启动一次性录制进程，使用带随机校验值的本机连接传送画面、音效和成绩。Mac 应用只供插件调用。
- [源工程](https://github.com/OurTaiko/OurTaikoPlay)使用 Git LFS。此构建方式只读取 C# 源码，演奏资源直接由本机已安装的游玩版提供。插件安装包不带游戏美术、歌曲和播放器。请遵守上游的[许可](https://github.com/OurTaiko/OurTaikoPlay/blob/v1.0.4/LICENSE)与[第三方素材声明](https://github.com/OurTaiko/OurTaikoPlay/blob/v1.0.4/NOTICE)。

## 其他桌面环境与 Unity 编辑器构建

有完整、可独立运行的 Unity 工程时，可在独立工作副本中使用 [Unity 构建工具](build_player.py)。参考版本为 Unity 6000.6.8f1。需要原工程对应的桌面构建模块、子模块、贴图、音效、原生依赖和两个场景。仅有 LFS 指针文件时此方式无法构建。

```sh
python3 renderer/build_player.py \
  --project "$HOME/Projects/OurTaikoPlay" \
  --unity "/Applications/Unity/Hub/Editor/6000.6.8f1/Unity.app/Contents/MacOS/Unity" \
  --output "$HOME/OurTaikoCaptureBuild" \
  --target macOS
```

脚本通过 [Unity 命令行](https://docs.unity3d.com/6000.0/Documentation/Manual/EditorCommandLineArguments.html)临时添加录制脚本，结束后清理，编辑器仍可能更新工程缓存和配置。构建日志在输出目录旁。Windows 和 Linux 可选 `--target Windows` 或 `--target Linux`，实际支持取决于上游依赖。此路径使用有图形会话的窗口录制，不能使用 `-nographics`。保留全部构建产物，配置对应的可执行文件或 .app 绝对路径。

## 数据与验证

- 插件把选定难度、轨道和分支的谱面、AI 击打、录制参数以及选中的装扮信息交给本机录制程序。需要本地部件时附带缓存目录与已选对象的校验信息。歌词、WAVE 路径、用户上传的原始音频和登录凭据均不传入。音乐偏移由插件混音时处理一次。结算使用不保存成绩的游戏入口，既不登录也不提交排行榜。
- 本次在 macOS 上用本机游玩版和源码实际录制了 30 和 60 帧视频。可设置 `OURTAIKO_PLAYER` 指向录制程序、`OURTAIKO_MANAGED` 指向游玩版的 Managed 目录，在插件测试中复查画面、音频和分数。Windows、Linux 与单独的 Unity 编辑器构建路径尚未实机验证。
