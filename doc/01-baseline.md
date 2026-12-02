# 01 · 基线：Steam 版《星空的记忆》的版本与文件布局

> 本文只记录**已验证**的事实。每条结论后面给出可复跑的验证方式。
> 复跑入口：`python script/scan_lang_diff.py`、`python script/dump_baseline.py`

## 1. 安装与启动项

| 项 | 值 |
|---|---|
| Steam appid | 715580（depot 715581 = base，715582 = 语言包） |
| 安装目录 | `<游戏目录>`（本机取值见不入库的 `AGENTS.local.md`） |
| 安装内 buildid | 11842552 |
| Steam 启动项 `default` | `Memoria.exe` |
| Steam 启动项 `option1` | `HoshiMemoFontFix.exe`（字体修复辅助程序，见 `fontfix/`） |
| InstallScript | 安装时运行 `FontFix.exe`（`steam_settings/installscript.vdf`） |

验证：grep -a -o -E "Memoria.exe|HoshiMemoFontFix.exe" `<Steam目录>/appcache/appinfo.vdf`，
或解析 appinfo.vdf 中 appid 715580 的 `config.launch` 段（`default` / `option1` 两个键）。

启动项**不含** `HoshiMemo_HD.exe`：HD 版在 Steam 界面里没有独立入口。

## 2. 两个 exe 的身份

| | `Memoria.exe`（简中环境） | `HoshiMemo_HD.exe` |
|---|---|---|
| PE 时间戳 | 2009-03（`TimeDateStamp 1236200155`） | 2014-05（`TimeDateStamp 1399348278`） |
| FileVersion | 1.0.0.2 | 1.0.0.95 |
| FileDescription | 星空のメモリア プログラムファイル（CP932） | Hoshizora no Memoria HD Edition |
| SizeOfImage | `0x87187` | `0x9e000` |
| d3dx9 | `d3dx9_29.dll` | `d3dx9_31.dll` |
| GDI 导出 | 11 个 | 14 个（多 `GetGlyphOutlineA`/`GetTextMetricsA`） |
| SHA-256 | `9188e657…dbf177` | `81a156e0…a687bb` |

**关键事实**：英文语言环境备份目录里的 `Memoria.exe` 与 `HoshiMemo_HD.exe` **字节完全相同**
（都是 `81a156e0…a687bb`，625664 字节）。也就是说 base depot 原本给 `Memoria.exe`
放的就是 HD 引擎，而**简体中文 depot 把 `Memoria.exe` 换成了 2009 年的 SD 老构建**。

验证：
```python
import hashlib
# 两份目录由 tool/paths.py 解析：GAME_DIR（简中）与 GAME_DIR_EN（英文）
import sys; sys.path.insert(0, "tool")
import paths
p = paths.GAME_DIR_EN
assert open(p + r"\Memoria.exe", "rb").read() == open(p + r"\HoshiMemo_HD.exe", "rb").read()
```

这就是「游戏目录同时存在 HD 和非 HD 版本」的机制来源：语言切换把**默认启动项**
换成了 SD 引擎，同时额外投放了 SD 专用资源。

## 3. 语言切换带来的文件差异

`script/scan_lang_diff.py` 对两个目录做全量顶层对比（含 SHA-256），结论：
| 状态 | 文件 |
|---|---|
| **仅简中版有** | `Memoria.hcb`(3.87 MB)、`graph.bin`(618 MB) |
| **仅英文版有** | 无 |
| **同名内容不同** | `Memoria.exe`、`graph_vis.bin`、`bgm.bin`、`voice.bin`、`voice2.bin`、`graph/`、`graph_bs/`、`movie/` |
| **同名内容相同** | `HoshiMemo_HD.exe`、`Hoshimemo_HD.hcb`(8.61 MB)、`graph_bg.bin`、`graph_vis1.bin`、`graph_vis2.bin`、`se*.bin`、`cursor*.ani`、`FontFix.exe`、`fontfix/` |

要点：
1. **简中 depot 只多给两个文件**：`Memoria.hcb`（SD 版脚本）和 `graph.bin`
   （SD 时代的图像容器：实测 1509 张 `hzc1`，宽 17~1180，**宽 ≥1900 的 0 张**）。
   其余大体积差异都是**同一格式的不同内容**（`graph_vis.bin`/`bgm.bin`/`voice*.bin` 是
   含中文字幕 CG、语音语种差异）。
2. `Hoshimemo_HD.hcb`（英文 HD 脚本，8.61 MB）在两种语言下**完全一样**——
   简中版并没有 HD 版中文脚本，官方从来没做过。
3. `graph/`、`graph_bs/` 在简中版体积更大、文件更多（1077 vs 1060、717 vs 609）：
   简中版额外投放了 SD 版用到的界面图/立绘。它们与同名 `.bin` 并存。

## 4. 三种「混合」的来源

| 文件 | 谁用 | 内容语言 | 分辨率归属 |
|---|---|---|---|
| `Memoria.hcb` | SD 引擎（简中默认启动项） | 简体中文 | 800×600 一代的坐标 |
| `Hoshimemo_HD.hcb` | HD 引擎 | 英文 | 1920×1080 一代的坐标 |
| `graph.bin` | SD 引擎 | 简体中文时代素材 | **SD**（1509 张，宽 17~1180，无一张 ≥1900）|
| `graph/` + `graph_bs/` | 两代都用，同名目录**优先于**同名 `.bin`（见 `engine-mechanics.md`） | 混合 | 混合 |
| `Hoshimemo_HD.exe` | 无 Steam 入口，只能手动启动 | — | 1920×1080 |

因此：
- 走默认启动项 → SD 引擎 + 简中脚本 + **同时存在的 HD 尺寸界面图** ⇒ 800×600 窗口里渲染大画面，左上角裁切。
- 手动开 `HoshiMemo_HD.exe` → HD 引擎 + 英文脚本（简中环境）或 SD 派生中文脚本 ⇒ 中文 UI 按旧坐标系摆放，错位。

## 5. `.hcb` 的选择机制（重要）

两个 exe 都**不硬编码**脚本文件名：
- `Memoria.exe`：`.rdata` 里有字面量 `Memoria.hcb`（`0x5ebc8`），同时也有 `*.hcb`（`0x57d04`）。
- `HoshiMemo_HD.exe`：**没有** `Memoria.hcb` 字面量，只有 `*.hcb`（`0x5c5b4`，
  VA `0x45dbb4`），被 `0x382f1` 处的代码引用，配合 `FindFirstFileA` 使用。

⇒ HD 引擎靠**目录里第一个匹配 `*.hcb` 的文件**决定加载哪个脚本。
NTFS 目录枚举按大小写不敏感的字典序返回，`.`(0x2E) 排在所有字母之前。

本机 `<第三方方案>/`正是利用这一点：随包提供一个名为
**`.Hoshimemo_HD.hcb`**（前导点，4.79 MB）的文件，让 HD 引擎优先命中它。

验证：
```python
# HD exe 中 "*.hcb" 字面量的 VA 与被引用位置
d = open("backup/original/HoshiMemo_HD.exe", "rb").read()
va = 0x400000 + 0x5d000 + (0x5c5b4 - 0x5ba00)   # 0x45dbb4
d.find(va.to_bytes(4, "little"))                 # -> 0x382f1
```

## 6. 第三方方案剖析（`<第三方方案>/`）

| 文件 | 大小 | 作用 |
|---|---|---|
| `Memoria.exe` | 40 KB | 一个**启动器**：`CreateProcess("FVPLoaderGui.exe Hoshimemo_HD.exe")` 后自己退出 |
| `FVPLoaderGui.exe` | 694 KB | X'moe 的 FVP 加载器（Qt5），设置代码页/字体后启动目标 |
| `FVPKernel.dll` | 101 KB | 注入用的引擎补丁内核 |
| `Hoshimemo_HD.exe` | 625 KB | 官方 HD exe 的**替换 exe**（改 `0x43764`：`0x80`→`0x86`，即 CreateFontA 的 charset 从 SJIS 改成 GBK） |
| `.Hoshimemo_HD.hcb` | 4.79 MB | 前导点命名的脚本，**HD 坐标基准**（sysimport 表与官方 HD 逐项相同，见 §5）|

**本方案与它的区别**：不使用启动器、不替换 `HoshiMemo_HD.exe`、不依赖注入 DLL。
只替换 `Memoria.exe`（官方 HD 引擎 + 2 处编码补丁），
中文脚本用前导点命名 `.cn.hcb` 抢占 `FindFirstFileA("*.hcb")` 的第一个结果
（`.` = 0x2E 排在字母前），机制见 `03-engine-mechanics.md` §2。

## 7. `<R18 补丁>/` 的内容

该目录只有两个文件。

### 7.1 `graph.bin`（617 MB）：与简中版字节级相同

| 项 | 数量 |
|---|---|
| 归档条目 | 1511（去重内容 1467）|
| 简中 `graph.bin` 条目 | 1520（去重 1464）|
| **内容与简中版相同** | **1464 / 1464（100%）** |
| R18 独有 | **3** |

那 3 个独有条目都是 580×440 的 2×2 宣传图集（CG 拼图 + `MEMORIA` 标题 Logo），
不是游戏内立绘，脚本不会请求。

⇒ 不提供任何 HD 素材，也不含简中缺失的文件。

### 7.2 `Memoria.hcb`（5,596,734 B）：英文 SD 脚本

| 项 | 值 |
|---|---|
| `code_size` | 5,594,706 |
| imports | **144**（SD 表，缺 `PrimSetSnow` / `Snow` / `SnowStart` / `SnowStop`）|
| 全角空格字节 | 0x81 0x40（SJIS）|
| 角色名 | `Mea` / `Mare` / `Komomo`（罗马字）|
| GBK 中文串 | **0 条** |

⇒ 是**英文 SD 构建**，不是 R18 汉化版。在 HD 引擎下无法运行
（sysimport 表不匹配，见 §5）。

### 7.3 与 `.cn.hcb` 的剧情关系

`.cn.hcb` 本身**已含成人内容**（第三方基于 HD 引擎做的完整汉化），
露骨文本约 88~137 条（`私处` / `精液` / `射精` / `乳房` 等）。
R18 那份英文脚本的露骨程度反而更低，`breasts` 多出现在搞笑语境。

开场逐句对应（同一段剧情）：
```
.cn.hcb : 我曾经喜欢过她。
          尽管如今那份回忆已经如同隔着一层污迹斑斑的玻璃一样这里那里的模糊不清了。
R18     : A non-romantic sort of love, yet all the same a love so true.
          Admittedly, though, the memories I have of the time we spent together ~are now blurred…
```

⇒ `.cn.hcb` 是内容更完整的 R18 汉化版，本目录对本补丁无增量价值。

## 8. 备份

改动游戏目录前的关键文件备份在 `backup/original/`（不纳入版本控制）：
| 文件 | SHA-256 |
|---|---|
| `Memoria.exe` | `9188e65775b8ce3b4cfa703cec771e10b3e9b142e405d6875d6d40edf3dbf177` |
| `HoshiMemo_HD.exe` | `81a156e0a76b140b7f1aa4d97e363882a3c1bd5699d297c9e21c807104a687bb` |
| `Memoria.hcb` | `7757fea248f482b38285521ff412255a8bd3fefffe084dfc9f5fe357aa525343` |
| `Hoshimemo_HD.hcb` | `b03f11bde70c91145765c1371005a0b6386f6c9f6d9f1fb6770d9cab502e84d6` |
| `cursor1.ani` / `cursor2.ani` | 见 `backup/original/` |
| `steam_settings/` | 整目录（含 `installscript.vdf`） |

体积大的 `.bin` 资源不做备份，需要还原时用 Steam「验证文件完整性」。
