# 星空的记忆 HD 中文修复

为 Steam 版[《星空的记忆 -Wish upon a shooting star- HD-》](https://store.steampowered.com/app/715580)新增**简体中文 HD 支持**，保持**轻量精简**，同时提供**完整内容**。

> 本仓库只包含实现所需的分析与工具，不含游戏本体与官方文件；补丁仅供已购买正版的用户使用。

![Banner](https://shared.steamstatic.com/store_item_assets/steam/apps/715580/library_hero.jpg?t=1690829360)

---

## 问题描述

Steam 版《星空的记忆》在后续更新中追加了 HD 支持，但官方**仅制作了英文版**。在简体中文环境下，游戏目录中混杂着 SD（标清）与 HD 两套文件，导致两种启动方式均无法正常游玩：

1. **Steam 默认启动项**：运行的是 2009 年的 SD 引擎（800×600 窗口），加载的却是 HD 规格的画面。画面只能显示左上角区域，主菜单的「Game Start」等按钮被直接裁出视野，强行用键盘操作还会报错退出。
2. **HD 原生程序（`HoshiMemo_HD.exe`）**：虽然以 1920×1080 分辨率运行，但脚本是英文，且调用的仍是简中环境里那套 SD 分辨率的素材。

官方对此并未提供实质修复，简中玩家无法以正常方式游玩。

## 安装 / 卸载

两种发行包，任选其一，效果相同，启动后都是中文版：

| 发行包 | 体积 | 说明 |
|---|---|---|
| `CN.HoshiMemo_CN_HD_Port_X.X.X.7z` | ≈ 2.5 GB | Steam 语言为**简体中文**，包含 HD 素材，体积大，安装简单 |
| `EN.HoshiMemo_CN_HD_Port_X.X.X.7z` | < 50 MB | Steam 语言为**英文**，游戏目录自带 HD 素材，体积小，需要切换 Steam 语言 |

**安装**：解压后把里面的文件全部拖进游戏目录，覆盖同名文件，然后从 Steam 启动。

**卸载**：删掉 `scn.hcb`，然后在 Steam 里【验证游戏文件完整性】即可。若用过旧版文本回跳，请一并删除游戏目录里的 `scn.hcb.jump` 或 `可选功能-文本回跳/`。

补丁不改动官方的 `HoshiMemo_HD.exe`、`Hoshimemo_HD.hcb`、`Memoria.hcb`，也不碰 Steam 的任何接口，所以从 Steam 启动、时长统计、云存档全部照常。唯一被替换的官方文件是 `Memoria.exe`——它是 Steam 的默认启动项，必须从这里接管。

## 附加功能

### 字体

游戏设置菜单里新增了「文本字体设置」，点击「字体选择」后即可在下拉字体列表中选择字体，选中即时生效。列表里是本机安装的所有中文字体，可以通过**安装系统字体**来新增可用字体。

### 中英文脚本隔离

补丁允许用户通过游戏目录的 `HoshiMemo_HD.exe` 启动，阅读英文文本。

- 界面仍是中文，只有剧情文字变成英文。
- 中英文存档共用槽位，但**互相读不了**——在另一种语言里读取会报错。
- 英文脚本为官方原生全年龄内容，如需完整内容请自行搭配官方对应补丁。

### 插件扩展（可选）

补丁支持通过插件扩展功能。本体不附带插件，想给游戏增加额外功能（例如文本回跳）时自行安装第三方插件即可；不装插件不影响正常游玩，删掉插件后游戏恢复原样。

#### 安装方式

所有插件都按同样的方式安装：从插件发布页取插件本体，放进 `<游戏目录>/plugin/` 即可；具体文件结构以插件自身说明为准。

启动游戏时会自动加载插件；日志写入 `<游戏目录>/hoshi_plugin.log`；删除插件文件（或整个 `plugin/` 目录）即可移除。

#### 支持列表

- [FVP-Text-Jump](https://github.com/NovaJack-debug/fvp-text-jump)：为历史记录提供文本回跳功能。

#### 插件开发

补丁的 Host（插件宿主）也允许加载其他遵循接口的插件。接口、线程约定、构建要求与示例分别见：

- 接口文档：[doc/06-plugin-host.md](doc/06-plugin-host.md)
- 头文件：[include/hoshi_plugin.h](include/hoshi_plugin.h)
- 最小示例：[examples/plugin-hello/](examples/plugin-hello/)

开发时请将插件 pin 到具体 release tag；接口变更会递增 `abi_version`。

---

## 实现原理

### 启动链路接管与进程触发器

Steam 的默认启动项固定为 `Memoria.exe`。在英文 depot 下该文件与 `HoshiMemo_HD.exe` 逐字节一致，证明官方设计本意即由该入口拉起 HD 引擎；但在简体中文 depot 下，官方仍在使用 SD 引擎。

为了在不侵入官方二进制文件的前提下完成修复，本补丁提供了一个轻量级的 32 位触发器程序替换 `Memoria.exe`：
- **无缝对接 Steam**：以挂起状态（`CREATE_SUSPENDED`）拉起官方的 `HoshiMemo_HD.exe`，Steam 的进程跟踪链得以延续，时长统计与云存档完全不受影响。
- **纯内存补丁**：触发器通过 PEB 定位游戏模块基址，仅在内存中原地改写关键字节，完成注入后立即恢复线程并退出，不驻留后台，官方 `HoshiMemo_HD.exe` 在磁盘上保持原样。
- **可选插件宿主**：若游戏目录存在 `plugin/*.plugin.dll`，触发器才注入小型宿主 stub，按约定调用插件 Init/PostInit；无插件时不产生额外行为。核心交付不携带任何 DLL。

### 内存注入点与中文支持

官方 HD 引擎硬编码了 Shift-JIS 相关逻辑，直接替换中文字体或文本文件会导致乱码。触发器在内存中对以下关键点进行了等长修补：
1. **编码与字体字符集**：将文本解码代码页从日文 932（Shift-JIS）修改为中文 936（GBK），并将字体创建（`CreateFontA`）的字符集参数从日文字符集修改为简体中文字符集（`GB2312_CHARSET`）。
2. **字体枚举与选择**：修改字体枚举过滤条件，使设置菜单的字体下拉列表中能正确识别并列出本机的全部中文字体。
3. **中文脚本路由**：HD 引擎启动时默认使用 `FindFirstFileA("*.hcb")` 匹配字典序第一个脚本文件。触发器在内存中将搜索模式原地替换为精准匹配 `scn.hcb`，从而使 Steam 启动时自动加载 GBK 中文脚本。直接双击 `HoshiMemo_HD.exe` 时搜索模式仍保持 `*.hcb`，仍会按默认逻辑读取英文原版 `Hoshimemo_HD.hcb`，实现双语环境隔离。

### 素材层处理

引擎在加载图像资源时遵循“松散文件优先于打包归档”的规则。补丁通过在 `graph_bs/` 等目录中放置原生 HD 规格素材，直接覆盖简中环境下被错置的 SD 尺寸素材，解决立绘与 CG 在 1080P 下坐标错位缩在左上角的问题。

### 项目结构

```
doc/       技术文档（depot 差异、脚本格式、引擎行为、补丁设计、插件接口及踩坑记录）
include/   插件宿主公开头文件 hoshi_plugin.h
tool/      核心工具库（hcb 读写、PE 解析、路径配置）及触发器/宿主 C 源码
script/    构建、校验与稳定性测试自动化脚本
examples/  插件示例（仅源码与构建命令，不放二进制）
tests/     selftest 预置测试桩 DLL（不进发布物）
payload/   补丁构建输出（触发器二进制、中文脚本及素材产物）
resource/  基线对账表、素材映射清单与测试证据记录
```

## 反馈

遇到问题请提交 [Issue](../../issues)，附上：

- 补丁版本
- 出现问题的具体场景（角色线 + 大致进度；最好附上存档文件，位置在 `<文档>\FAVORITE\Hoshizora no Memoria HD\save`）
- 游戏弹出的错误日志（如有）
- 问题的具体表现

## 致谢

- HD 汉化思路与 UI 素材：[贴吧@萧桀79](https://tieba.baidu.com/p/8944876485)
- 中文脚本：[B站@正月和小陨石Moon-Mare](https://www.bilibili.com/video/BV1kc8b6FEgG)
- 字体选择：[FVPLoader](https://github.com/xmoezzz/FVPLoader)
- 文本回跳与插件接口参考：[fvp-text-jump](https://github.com/NovaJack-debug/fvp-text-jump)
