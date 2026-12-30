# OurTaikoPlay 开源界面组件

本目录的[绘图源码](generate.swift)与生成的 PNG 以 [GNU GPL 第 3 版](COPYING)提供，不附带任何保证。上游为 [OurTaikoPlay](https://github.com/OurTaiko/OurTaikoPlay/tree/433179a681286d4b55deee01ee8177a4b70b57bb)，维护者为 OurTaiko。该项目基于 Yono（Yonokid）和贡献者开发的 [YataiDON](https://github.com/Yonokid/YataiDON)。原作者保留各自贡献的版权，参见[上游署名与许可说明](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/NOTICE)。

2026-12-30，太鼓 AI 演奏为 960 × 540 离线合成调整了绘图尺寸、配色、轮廓、布局和导出方式。下表列出随包文件和上游绘图来源。脚本仅使用 CoreGraphics 几何绘图。

| 文件 | 来源与改动 |
| --- | --- |
| `note_*.png`、`lantern.png` | 由[多人演奏绘图源码](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Documentation/multi-art.swift)的正面鼓图标和房间灯笼改制。四种鼓面由插件叠加表情。 |
| `judges.png`、`roll.png`、`combo.png`、`bubble.png`、`crown_*.png` | 使用同一脚本的形状、面板、缎带、对话框与皇冠，适配判定计数、连击公告和结算布局。参见[多人演奏素材许可](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Assets/OurTaiko/Art/multi/PROVENANCE.md)。 |
| `fire.png` | [幽灵对战绘图源码](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Documentation/ghost-art.swift)中的火苗改用暖色，由插件按 Go-Go 段落时间组成火圈。参见[素材许可](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Assets/OurTaiko/Art/ghost/PROVENANCE.md)。 |
| `rate_dot.png`、`rate_percent.png` | [良率符号绘图源码](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Tools/judge_counter_glyphs.swift)的小数点和百分号，调整描边颜色与输出目录。 |

[轻量渲染器](../../playback.py)参照 [JudgeCounterView](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Assets/OurTaiko/Runtime/Play/JudgeCounterView.cs) 的良率显示和 [ComboAnnounceView](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Assets/OurTaiko/Runtime/Play/ComboAnnounceView.cs) 的触发时机。数字使用插件的 [OFL 字体](../OFL.txt)。

上游[单人素材清单](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Documentation/ImportedAssets.json)另行列出了第三方来源。核对 [YataiDONNijiiro](https://ese.tjadataba.se/Yonokid/YataiDONNijiiro)（`bddda18d`）和 [PyTaikoGreen](https://ese.tjadataba.se/Yonokid/PyTaikoGreen)（`5ac992bb`）时，未找到允许复用其单人皮肤图集、伴舞及音效的开源许可。本目录不包含这两套皮肤的文件。

## 单人演奏与结算

2026-12-30，太鼓 AI 演奏从上述版本（`433179a6`）的源码工程导出[单人场景数据](single.json)，将场景坐标换算到 960 × 540，并把时钟、曲线、评级和评语整理成可离线读取的数据。该数据及对应的改编代码按 [GPL-3.0](COPYING) 提供。上游路径相对于 `Assets/`。

| 上游文件 | 在本插件中的用途 |
| --- | --- |
| `Scenes/Play/Play.Single.unity`、`Scenes/Result/Result.Enso.unity`、`OurTaiko/Generated/{NoteLane,LaneHud}.prefab` | [导出脚本](../../renderer/export_single.py)计算锚点、尺寸与偏移。[演奏界面](../../playback.py)和[计分区](../../hud.py)据此定位图层。 |
| `OurTaiko/Generated/Clips/*.anim`、`OurTaiko/Animations/*.txt`、`OurTaiko/Runtime/Play/EndingView.cs` | 采样判定、计分、结尾提示、奖牌、皇冠和评语等动画的关键帧。 |
| `OurTaiko/Runtime/Core/{NoteArcPath,ScoreRankUtil,ResultSequence}.cs` | [单人演奏逻辑](../../single.py)将音符飞弧、分数评级和结算时序改为可按时间直接查询的 Python 实现。 |
| `OurTaiko/Runtime/Scenes/ResultBackground.cs`、`OurTaiko/Localization/Strings/Result.csv` | [结算画面](../../result.py)使用云层位置、运动参数和简体中文评语。 |

[祭典舞台和二维角色](../../festival.py)由插件绘制。导出脚本不会复制第三方贴图、模型或音频。重新导出的方法见[开发验证](../../README.md#开发验证)。

## 从本机源码工程加载的可选图层

2026-12-30，轻量渲染器增加了对同一版本中项目自绘素材的支持。单人判定栏使用 `Art/game/judge_counter/` 中的面板、条形底图和良率符号。面板来源见[导入清单的说明](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Documentation/ImportedAssets.json)。[联机演奏](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Assets/OurTaiko/Art/multi/PROVENANCE.md)的房间背景、贴图表情、皇冠和[谱面评价](https://github.com/OurTaiko/OurTaikoPlay/blob/433179a681286d4b55deee01ee8177a4b70b57bb/Assets/OurTaiko/Art/rating/PROVENANCE.md)的表情按 GPL-3.0 提供，原绘图代码为上游的 `Documentation/multi-art.swift` 和 `Documentation/rating-art.swift`。插件将图层适配到单人画面，按节拍和击打时间计算二维动作。原文件从主题目录按需读取，不随标准安装包分发。

## 可选的 TJA 预览素材

2026-12-30，[轻量演奏适配代码](../../tja_art.py)对照 Rio 的[太鼓谱面生成器 0.22.4](https://github.com/RioMaker/astrbot_plugin_tja_generator)（本机提交 `22378af9`）的 `video.py`，将红蓝音符、判定圈、长条和难度牌用于单人演奏与结算。生成器的 `assets/ourtaiko-play/disc.png` 来自 [OurTaikoPlay 联机美术](https://github.com/OurTaiko/OurTaikoPlay/tree/676f0f76451932cdd5503e340f6b1f7e9138ab13/Assets/OurTaiko/Art/multi)，按 GPL-3.0 提供。资源圆体遵循 SIL OFL 1.1。图标与鼓声从本机读取，参见生成器随附的 `assets/ourtaiko-play/README.md`、`assets/resource-han-rounded/LICENSE.txt` 和 `assets/hit-sounds/README.md`。上述外部文件不随本插件打包。

从 0.18.0 起，[黄条](../../roll_art.py)、[气球和彩球](../../balloon_art.py)、[计数器](../../long_notes.py)及[击中特效](../../hit_effects.py)由插件按击打时间绘制，兼容挂载的本地主题图层。默认安装包不包含本地主题或街机画面。

从 0.18.1 起，[评价和皇冠适配代码](../../award_art.py)可读取用户主题或本机太鼓 RP 的 `ScoreRank.png`、`yinguan.png`、`jinguan.png` 和 `hongguan.png`。评价图集按行取帧，皇冠按透明边缘裁切并等比缩放。四张原图仅在本地读取，不随标准安装包分发。

## 重新生成

开发者在 macOS 插件根目录执行以下命令即可重新生成本目录中的 PNG。这些 PNG 可直接随插件加载，无需执行脚本或访问网络。

```sh
swift assets/open_ui/generate.swift assets/open_ui
```
