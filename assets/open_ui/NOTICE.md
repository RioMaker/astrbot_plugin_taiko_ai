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

## 重新生成

开发者在 macOS 插件根目录执行以下命令即可重新生成本目录中的 PNG。运行插件时只读取 PNG，无需执行脚本或访问网络。

```sh
swift assets/open_ui/generate.swift assets/open_ui
```
