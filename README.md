# The Lion’s Song（狮子之歌）汉化项目

玩家可从 [Releases 下载补丁](https://github.com/zfyu222/the-lions-song/releases/)。

## 游戏信息
- 原名：The Lion’s Song
- 中文名：狮子之歌
- 开发商：Mi’pu’mi Games GmbH（亦为发行商）
- 发行平台：Epic Games Store、Steam 等。本项目支持 Epic Windows Build 691 和 Steam Windows 游戏 Build 683（Steam BuildID 4624467）。
- 引擎：Molecule Engine，使用独立 .bundle 资源；具体版本待核实
- 原语言：以英语为提取源。Steam 资料另列德语、法语、意大利语、西班牙语、俄语与巴西葡萄牙语

## 游戏简介

这是一款以 20 世纪初奥地利为背景的分章点击式叙事冒险。四章各自讲述不同人物的创作与求索，并通过共同人物和玩家选择串成一段故事。

[游戏官网](https://www.lionssonggame.com/) · [Epic 商店](https://store.epicgames.com/p/the-lions-song?lang=en-US) · [Steam 支持语言](https://help.steampowered.com/en/wizard/HelpWithGameTechnicalIssue?appid=437160)

## 汉化目标
- 范围：四章剧情、界面及游戏图片中的可读文字
- 目标语言：简体中文
- 图片文字翻译：启用

## 图片文字流程
- 选择记录：`localization_project.json`；未决定时可先提取常规文本，不能默认启用图片步骤。
- 启用时：常规解包 → `game-image-extract` → `game-translate`（常规/图片数据集独立）→ `game-image-repack` → 引擎回填。

## 技术栈
| 环节 | 工具 | 版本 |
|------|------|------|
| 提取 | Python、lz4、Pillow | lz4 4.4.5 / Pillow 12.3.0 |
| 翻译 | StaticHanHua API 工作流、AINiee 客户端 | AINiee `c50570c1` |
| 回填 | Python、lz4、Pillow、fontTools、Noto Serif SC | Python 3.12.10 / fontTools 4.63.0 |

## 文本提取

- 提取所用安装包为 Epic Windows Build 691。游戏资材使用 Molecule Engine，依据基础包制作人员名单的引擎条目。
- 在项目目录运行 `python scripts/extract.py text`。脚本解压 bundle 的 LZ4 块并逐条读取 `GAME/TEXT` UTF-8 表。按包族、资源 ID、键 ID 及重复序号选择英文或基础包回退。
- 已提取 12,606 条，英文包 12,390 条，基础包回退 216 条。基础包有德文、署名及专名。单列 CSV、逐条哈希、映射与场景上下文校验通过。
- 已确认覆盖文本表。内嵌脚本、视频字幕及运行时拼接文字仍需验证。

## 图片文字提取

- 通过 `python scripts/extract.py images` 导出基包与英文包的 RGBA 普通贴图及索引色动画帧。游戏包、资源 ID 和帧序号保存在 `ImageText/provenance.json`。
- 导出 10,469 张，按可见像素去重后 8,632 张，清单无错误。抽样已确认菜单标题、章节名和德语报纸画面含字。
- `ImageText/policy.json` 对已看清的艺术字样本标记已知含字并指定拉丁文字路线。其他图片的字体族保持未知。
- PP-OCRv6 medium GPU 扫描 8,632 张并生成 13,823 个检测区域。510 张分流到本地 Qwen3-VL 8B，507 张获得有效模型结果。对话视觉复核共 500 张。
- 正式图片源文以确认子集导出，共 64 条、78 处位置。80 张仍有不可辨认或未能完整转写的内容，主要涉及动画黑板、信纸、图表及远处标牌。详情见 `ImageText/confirmation_summary.json` 和图片映射。

## 翻译

- 正文按项目配置的接口优先级执行 API 工作流。包含全文术语抽取与审校、150 条试译、正文翻译、独立润色、全量独立审校及定向裁决。图片文字沿用同一流程并独立保存任务状态。
- 已导出 `the-lions-song_text_translated.csv`，共 12,606 条，经结构、术语和语义审校验收。结果记录在 `TranslateFiles/reports/final_validation.json`。
- 配置保护 `<sine1>`、`<stress>`、`</>` 等游戏动效标签。方括号内的声音描述保留括号并翻译。统一了辅助字幕文案、第一章「寂静」和阿图尔·卡班的称呼。

## 图片文字合入

- 64 条确认源文以 API 路线完成术语审校、翻译、独立润色及独立审校。图片正式译文为 `the-lions-song_images_text_translated.csv`。
- 贴图使用 Noto Serif SC，极小标牌的局部文字用 Noto Sans SC。以老字笔画遮罩局部修补，再按顺序检查清字底图及加字成图。33 张贴图及 72 处译文静态通过，并完成引擎封包后重读校验。清单及校验摘要见 `ImageText/merge_summary.json`。
- 镜像窗字、报纸侧栏和片尾职能完成定向排版。保留原画署名、徽标和不必重画的字样。街景针线杂货招牌经出处核对后独立返修。[Duden](https://www.duden.de/rechtschreibung/Kurzwaren)

## 回填

- `scripts/repack.py` 将译文按资源映射重建为 LZ4 资源包，并为原有字库增补中文字形。进入最终构建前需提供正式验收的文本和图片载荷。
- 隔离样件校验全部 12,606 个原文定位，成功重读 8 个改动包，验证中文字符串、5 个字库及普通贴图、动画帧替换。字库核对保留原字形坐标、原像素、字距表和行高。
- 动画资源使用共享的 256 色调色盘。若实际成图超出容量，需单独处理其动画调色板并再次检查外观。
- 已使用 REA / Ghidra 12.1.4 检查 Epic 主程序及样本报纸内嵌脚本。报纸样本为原生 x86，字符串多为脚本状态键；完整脚本及视频显示文字仍待验证。主程序 SHA-256 为 `22293d70520138d8c7ff2e13979dc74e3643b66a1ca4dda860d4a19daf2f6cc7`。
- Ghidra 中的字形布局入口 `0x65acd0` 以半角空格、换行和动效标签确定单词边界。中文长句需在回填后针对窄对话框和菜单实测换行。
- 以正式译文验收报告和图片清单重建 99 个资源包，回读校验 12,606 条原文定位、5 个增补中文的字库和图片资源。
- 部署时逐个核对 99 个游戏内资源包、构建载荷和原件备份的 SHA-256。正式文件及原件哈希见 [Build 691 清单](TranslateFiles/reports/build691_install_manifest.json)。
- 初版由 `main_menu_global.base.bundle` 中字体资源 `0x1942d907` 扩至 4096×4096 触发启动崩溃，退出码为 `0xC0000005`。逐个替换主菜单字体重现故障。修正版重新排布增补字形，将图集限制在 2048×4096，保留原字形和完整字符覆盖。隔离副本和正式安装均启动通过，已在正式安装确认中文主菜单、四章标题贴图及菜单按钮显示。
- 通过 Epic 或原 `TLS.exe` 启动。汉化使用游戏的英语语言槽。若当前使用其他语言，可在游戏内切换至 English（英语）。
- Steam 第一章安装的 12,606 条原文、资源定位及图片清单的 59 个引用与 Epic 版一致。两个平台共用正文译文和 33 张已验收成图，分别按各自的原件生成差分。
- Steam 版已部署到本机 Steam 库，从 Steam 启动实测中文主菜单和章节标题。该账户仅拥有第一章，后续章节按 Steam 授权显示。原件备份位于 `Analysis/originals-steam683/`，见 [Steam Build 683 安装清单](TranslateFiles/reports/build683_install_manifest.json)。

## 已知问题

- 剧情对话框中文换行和其余场景贴图在实际游玩中的显示效果待实测。
- 80 张图片含太小或无法完整确认的文字，保留原样。内嵌脚本及视频中的文字覆盖范围仍待实测。

## 版本记录
- 2026-11-26 - 初始化汉化项目工作区（start-translate skill）
- 2026-11-27 - 正文和贴图通过验收，已部署 Epic Build 691 本机测试版。
- 2026-11-28 - 修复字库导致的启动崩溃，部署修正版并实测中文主菜单。
- 2026-11-28 - 复用 1.0 译文和图片，加入 Steam Build 683 适配并生成双平台 1.1。

## 对外发布

- [v1.1 双平台补丁](https://github.com/zfyu222/the-lions-song/releases/tag/v1.1) 适用于 Epic Windows Build 691 和 Steam Windows Build 683（Steam BuildID 4624467）。[v1.0](https://github.com/zfyu222/the-lions-song/releases/tag/v1.0) 适用于 Epic Windows Build 691。
- ZIP 使用 Xdelta 3.2.2 差分，附安装和卸载入口、校验表及玩家说明。两个平台各回填 99 个资源包。已在两版隔离副本验证新装、重复安装、卸载及错误原件拒绝，并用实际 v1.0 ZIP 回放 Epic 的覆盖升级。载荷基线见 [Epic 清单](TranslateFiles/reports/build691_install_manifest.json) 和 [Steam 清单](TranslateFiles/reports/build683_install_manifest.json)。
- [发布配置](Dispatch/release_config.json) 记录本游戏的下载说明。发布封面位于 [Dispatch/Artwork/title.jpg](Dispatch/Artwork/title.jpg)，参考 [Mi’pu’mi Games 官方合集宣传图](https://www.lionssonggame.com/wallpapers/wallpaper_season_th.jpg)。

## 重建与验证

- `狮子之歌_子非鱼汉化1.1.zip` 的安装入口根据 EXE 哈希选择 Epic 或 Steam 载荷，共用相同的差分。见 [1.1 双平台构建配置](Dispatch/release_config-v1.1.json)。

- 将本仓库检出到 [StaticHanHua](https://github.com/zfyu222/StaticHanHua) 的 `Projects/the-lions-song`。开发环境使用 Python 3.12、Pillow、lz4、fontTools，以及该工作区的 `Tools/localization` 和 `Tools/image_text`。准备 Epic Windows Build 691 原版副本和 [Noto Serif SC](https://github.com/notofonts/noto-cjk) 变体字体。
- [正文译文](the-lions-song_text_translated.csv)与[正文资源映射](the-lions-song_text.mapping.json)按同一行序维护。在项目目录以 `python scripts/extract.py --game <原版目录> text` 生成原文 CSV。对正式原文和译文，[文本导出验收](TranslateFiles/reports/final_validation.json)记录了 SHA-256。
- [图片译文](the-lions-song_images_text_translated.csv)及[图片定位](the-lions-song_images_text.mapping.json)记录图中文字和画面坐标。以 `python scripts/extract.py --game <原版目录> images` 导出原图，使用工作区的图片文字工具重新排版及验收。编辑重建需要自己的正式贴图清单及成图。公开仓库保存可编辑译文、定位以及 [回填脚本](scripts/repack.py)；初版成图的本地中间产物不随工程分发。
- 在项目目录用 `python scripts/repack.py --game <原版目录> --translated the-lions-song_text_translated.csv --validation TranslateFiles/reports/final_validation.json --font <字体路径> --image-manifest <已验收贴图清单> --out <新输出目录>` 重建。只检验正文时可省略 `--image-manifest`，该输出没有图片汉化。
- [发布构建脚本](scripts/build_release_delta.py)使用原件备份、已验收全量载荷、清单与官方 Xdelta 3.2.2。使用工作区翻译环境运行脚本的 `--help` 查看输入参数。下载的发布包可以直接用 [隔离验证脚本](scripts/verify_release_delta.py) 与自有原版验证，或用包内安装器在原版副本重建 99 个正式资源包。
- 双平台 ZIP 构建在 Epic 参数之外指定 `--steam-payload` 和 `--steam-originals`。用两版原 EXE 和各自的备份分别运行隔离验证脚本。
