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

验证：grep -a -o -E "Memoria.exe|HoshiMemoFontFix.exe" `<Steam目录>/appcache/appinfo.vdf`，或解析 appinfo.vdf 中 appid 715580 的 `config.launch` 段（`default` / `option1` 两个键）。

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

**关键事实**：英文语言环境备份目录里的 `Memoria.exe` 与 `HoshiMemo_HD.exe` **字节完全相同** （都是 `81a156e0…a687bb`，625664 字节）。也就是说 base depot 原本给 `Memoria.exe` 放的就是 HD 引擎，而**简体中文 depot 把 `Memoria.exe` 换成了 2009 年的 SD 老构建**。

验证：
```python
import hashlib
# 两份目录由 tool/paths.py 解析：GAME_DIR（简中）与 GAME_DIR_EN（英文）
import sys; sys.path.insert(0, "tool")
import paths
p = paths.GAME_DIR_EN
assert open(p + r"\Memoria.exe", "rb").read() == open(p + r"\HoshiMemo_HD.exe", "rb").read()
```

这就是「游戏目录同时存在 HD 和非 HD 版本」的机制来源：语言切换把**默认启动项** 换成了 SD 引擎，同时额外投放了 SD 专用资源。

## 3. 语言切换带来的文件差异

`script/scan_lang_diff.py` 对两个目录做全量顶层对比（含 SHA-256），结论：
| 状态 | 文件 |
|---|---|
| **仅简中版有** | `Memoria.hcb`(3.87 MB)、`graph.bin`(618 MB) |
| **仅英文版有** | 无 |
| **同名内容不同** | `Memoria.exe`、`graph_vis.bin`、`bgm.bin`、`voice.bin`、`voice2.bin`、`graph/`、`graph_bs/`、`movie/` |
| **同名内容相同** | `HoshiMemo_HD.exe`、`Hoshimemo_HD.hcb`(8.61 MB)、`graph_bg.bin`、`graph_vis1.bin`、`graph_vis2.bin`、`se*.bin`、`cursor*.ani`、`FontFix.exe`、`fontfix/` |

要点：
1. **简中 depot 只多给两个文件**：`Memoria.hcb`（SD 版脚本）和 `graph.bin` （SD 时代的图像容器：实测 1509 张 `hzc1`，宽 17~1180，**宽 ≥1900 的 0 张**）。其余大体积差异都是**同一格式的不同内容**（`graph_vis.bin`/`bgm.bin`/`voice*.bin` 是含中文字幕 CG、语音语种差异）。
2. `Hoshimemo_HD.hcb`（英文 HD 脚本，8.61 MB）在两种语言下**完全一样**—— 简中版并没有 HD 版中文脚本，官方从来没做过。
3. `graph/`、`graph_bs/` 在简中版体积更大、文件更多（1077 vs 1060、717 vs 609）：简中版额外投放了 SD 版用到的界面图/立绘。它们与同名 `.bin` 并存。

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
- `HoshiMemo_HD.exe`：**没有** `Memoria.hcb` 字面量，只有 `*.hcb`（`0x5c5b4`， VA `0x45dbb4`），被 `0x382f1` 处的代码引用，配合 `FindFirstFileA` 使用。

⇒ HD 引擎靠**目录里第一个匹配 `*.hcb` 的文件**决定加载哪个脚本。 NTFS 目录枚举按大小写不敏感的字典序返回，`.`(0x2E) 排在所有字母之前。

本机 `<第三方方案>/`正是利用这一点：随包提供一个名为 **`.Hoshimemo_HD.hcb`**（前导点，4.79 MB）的文件，让 HD 引擎优先命中它。

验证：
```python
# HD exe 中 "*.hcb" 字面量的 VA 与被引用位置
d = open("backup/cn/HoshiMemo_HD.exe", "rb").read()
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

**本方案与它的区别**：不使用启动器、不替换 `HoshiMemo_HD.exe`、不依赖注入 DLL。只保留 `Memoria.exe`（32 位触发器，运行期改官方 HD 引擎的 4 处等长区段），中文脚本 `scn.hcb` 由触发器把 exe 里的 `*.hcb` 改写为确切名后命中；直启官方 exe 仍走 `Hoshimemo_HD.hcb`（英文），机制见 `03-engine-mechanics.md` §2。

## 7. `<R18 补丁>/` 的内容

该目录只有两个文件。

### 7.1 `graph.bin`（617 MB）：SD 素材合集，对 HD 补丁无增量

**名字级**：1511 个条目名在简中里**全部存在**（0 条独有名字）。

**按引擎实际取到的那一份比**（松散文件优先，见 `doc/03-engine-mechanics.md` §4.0）：

| 结果 | 条数 |
|---|---|
| 完全相同 | 559 |
| 面积相等 | 610 |
| **简中更好**（R18 是 SD，简中已 HD）| **878** |
| **R18 更好** | **23** |

那 23 条全部是**内嵌文字的 UI**：`title*_start/end/album/option/continue`、 `title2_*`、`title3_*`、`icon_play_frame`、`icon_skip`、`icon_autoskip`、 `icon_play_bar`、`fc_wincls_1/2`、`prompt1`、`main_window`。 **非 UI 美术资源增量：0 条。**

`a_mem_cp1..7` 是与简中内容不同的 7 条，但简中**松散 `graph/`** 里存的是 1160×680 的 HD 版，`graph.bin` 里那份 580×440 是占位图（7 个名字共用同一个 105200 B 的 blob）。引擎取松散文件，R18 那份永远取不到。

量级对照：R18 `BG070_000` 1180×650 vs 简中 2832×1560； R18 `BG068_020` 975×1500 vs 简中 2340×3568。

⇒ R18 的 `graph.bin` **不提供任何可用的 HD 素材**。比简中清晰的 23 条都是 UI，本项目明确不动 UI 图形（换上去会把中文按钮变日文）。

### 7.2 `Memoria.hcb`（5,596,734 B）：英文 SD 脚本

| 项 | 值 |
|---|---|
| `code_size` | 5,594,706 |
| imports | **144**（SD 表，缺 `PrimSetSnow` / `Snow` / `SnowStart` / `SnowStop`）|
| 全角空格字节 | 0x81 0x40（SJIS）|
| 角色名 | `Mea` / `Mare` / `Komomo`（罗马字）|
| GBK 中文串 | **0 条** |

⇒ 是**英文 SD 构建**，不是 R18 汉化版。在 HD 引擎下无法运行（sysimport 表不匹配，见 §5）。

### 7.3 与 `scn.hcb` 的剧情关系：场景级等价

`scn.hcb` 覆盖 R18 版**全部剧情场景**，两者是同一剧本的不同语言版本。

**函数级对齐**（以 `initstack` 切函数，按 `syscall` 名字序列做 `difflib` 锚点）：

| 对比 | 函数数 | 配对数 | 相似度 |
|---|---|---|---|
| `scn.hcb` vs R18 | 4982 / 4895 | 4661 | 0.944 |
| `scn.hcb` vs EN HD | 4982 / 4983 | 4980 | **0.9995** |
| R18 vs EN HD | 4895 / 4983 | 4622 | 0.936 |

⇒ `scn.hcb` 与 EN HD 是**逐函数同构**的不同语言版本（差 2 个函数）； R18 是另一条构建路线，与 CN 有 234/321 个未配对函数，但那些全是 **资源名表**（`MARE_e01a`、`BG061_000`、`opt_sheet1` 等）与 **UI 提示文案** （`Opens the save interface.`），不含剧情正文。

**主线大文件的 `pushstring` 条数逐一对齐**（条数是语言无关量，不受中英文长度影响）：

| `scn.hcb` | 条数 | R18 | 条数 | 差 |
|---|---|---|---|---|
| 4953 | 8148 | 4866 | 8156 | −8 |
| 4955 | 7517 | 4868 | 7519 | −2 |
| 4956 | 6717 | 4869 | 6720 | −3 |
| 4961 | 6584 | 4874 | 6585 | −1 |
| 4966 | 5159 | 4879 | 5159 | **0** |
| 4960 | 4230 | 4873 | 4231 | −1 |
| 4967 | 3869 | 4880 | 3869 | **0** |
| 4965 | 3183 | 4878 | 3185 | −2 |
| 4949 | 3091 | 4862 | 3102 | −11 |
| 4959 | 1247 | 4872 | 1248 | −1 |

差 0~11 条来自「中文两句并作一条」与「R18 每句存 `~` 与非 `~` 两版」（R18 归一化后自身重复 1712 条，占 3.2%），不是剧情删减。

**H 场景文件条数全部一致**（13/13 逐条相同，0 差异）：

| `scn.hcb` | 条数 | R18 | 条数 |
|---|---|---|---|
| 4969 | 346 | 4882 | 346 |
| 4970 | 258 | 4883 | 258 |
| 4971 | 364 | 4884 | 364 |
| 4972 | 242 | 4885 | 242 |
| 4973 | 357 | 4886 | 357 |
| 4974 | 371 | 4887 | 371 |
| 4975 | 254 | 4888 | 254 |
| 4976 | 495 | 4889 | 495 |
| 4977 | 469 | 4890 | 469 |
| 4978 | 350 | 4891 | 350 |
| 4979 | 318 | 4892 | 318 |
| 4980 | 273 | 4893 | 273 |
| 4981 | 506 | 4894 | 506 |

对位抽样（`CN[4981]` / `R18[4894]`，同一场景）：

```
CN  : 洋……君…… / 梦抬头看着我，瞳孔在颤抖着。/ 不可以的哦……洋君…… / ……即使如此，还是想做呢
R18 : You...kun... / Yume looks up at me with trembling eyes. / We can't be doing this... / ...Well, I still want to.
```

⇒ `scn.hcb` **达标**，可直接作为「含 R18 内容、剧情完整」的依据。 `<R18 补丁>/Memoria.hcb` 对本补丁无增量价值（且 144 imports，HD 引擎下无法运行）。

### 7.4 `scn.hcb` 的容器结构：附加区 trampoline

`scn.hcb`（4,787,586 B）比 `code_size`（4,616,534）多出 168,976 B。 header 结束于 `0x467972`，其后是**附加代码区**：长句被迁出原位，原地留 `jmp <附加区>`，附加区为 `pushstring … ; jmp <回原位后续>`。

全文件共 **4306 处** trampoline。原地被搬空的旧字符串成为垃圾字节，线性扫描会在那里撞上未知 opcode（首个在 `0x113f`）。

⇒ 必须**跟随 trampoline** 扫描，遇到未知 opcode 不能中断也不能 `p += 1` 硬跳。参考实现：`tmp/verify_cn_coverage_once.py` 的 `scan()`；`tool/hcb.py` 的 `iter_ops()` 对这个文件不适用。

## 8. 英文 HD 脚本不含 R18 内容

`Hoshimemo_HD.hcb`（8.61 MB，148 imports）与 R18 版 `Memoria.hcb` （5.60 MB，144 imports）是**两份不同的英文翻译**，不是同一剧本的不同包装。

### 规模对比

| | EN HD | R18 |
|---|---|---|
| `code_size` | 8,612,284 | 5,594,706 |
| imports | 148（HD 表）| 144（SD 表）|
| pushstring 总数 | 107,334 | 59,587 |
| 其中含 `~` 换行符 | **67%** | 少量 |
| 归一化去重后 | 40,761 | 39,613 |
| 与对方交集 | 20,866 | 20,866 |

EN HD 对每句存两个版本（带 `~` 与不带），所以文本总量虚高。去重后两份规模接近，但**只有一半内容重合**。

### R18 独有的内容

R18 有 8,543 条（占其去重后 21.6%）在 EN HD 里找不到。其中包括 H 场景：

| | H 场景描写条数 | 连续段簇 |
|---|---|---|
| **R18** | **260** | **22 个**（最长连续 3 条）|
| EN HD | 21（多为误匹配）| 10 个（最长 2 条）|

R18 里的连续 H 段落，在 EN HD 中**命中 0 条**。样例：

```
I pull my penis back, then penetrate her again and hit her womb once more.
Her vagina clamps down much more and her vaginal fluids overflow.
Fluid pours out of her vagina, melts my abdomen, and flows down Asuho's thighs.
```

```
I-It's so, it's so, aaaah! Aaaaaahn! Your penis is hitting me, so deep inside...!!
Asuho's vaginal pressure increases.
It is demanding that I hurry and give it my semen.
```

⇒ **EN HD 是删减版**。它扩充了日常对话（EN 独有 11,347 条），但删掉了 H 场景。

### 对补丁的影响

「以含 R18 内容的脚本为剧情完备依据」这一目标，**不能靠英文 HD 脚本达成**，已由 `scn.hcb` 达成——它覆盖 R18 版全部剧情场景，逐条核对见 §7.3。补丁直接使用 `scn.hcb`，无需从 EN HD 或 R18 脚本补充剧情文本。

## 9. 备份

改动前的关键文件备份在 `backup/cn/`（简中基线）与 `backup/en/`（英文基线），均不纳入版本控制；由 `tool/depot.py` 统一取用：
| 文件 | SHA-256 |
|---|---|
| `Memoria.exe` | `9188e65775b8ce3b4cfa703cec771e10b3e9b142e405d6875d6d40edf3dbf177` |
| `HoshiMemo_HD.exe` | `81a156e0a76b140b7f1aa4d97e363882a3c1bd5699d297c9e21c807104a687bb` |
| `Memoria.hcb` | `7757fea248f482b38285521ff412255a8bd3fefffe084dfc9f5fe357aa525343` |
| `Hoshimemo_HD.hcb` | `b03f11bde70c91145765c1371005a0b6386f6c9f6d9f1fb6770d9cab502e84d6` |
| `cursor1.ani` / `cursor2.ani` | 见 `backup/cn/` |
| `steam_settings/` | 整目录（含 `installscript.vdf`），见 `backup/cn/` |

体积大的 `.bin` 资源不做备份，需要还原时用 Steam「验证文件完整性」。
