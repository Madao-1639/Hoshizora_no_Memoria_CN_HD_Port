# 05 · 补丁设计与验收

> 本文是最终交付形态的权威说明。引擎机制的推导过程见 `03-engine-mechanics.md`，
> 踩过的坑见 `04-lessons-learned.md`。

## 1. 交付物

分两层：**二进制层（新增 2 个文件，不修改任何官方文件）**与**素材层（不新增文件，只替换本机已有图像）**。

### 1.1 二进制层 —— `payload/` 顶层 2 个文件

| 文件 | 大小 | 性质 |
|---|---|---|
| `Memoria.exe` | 53248 B | **32 位触发器**：挂起启动官方 HD 引擎，运行期改 2 处立即数 |
| `.cn.hcb` | 4787586 B | GBK 简体中文脚本（第三方 CN 脚本 + 2 处 selector 拼写修正，见 `doc/03` §4.9.4） |

另有 `payload/assets/`（638 个 HD 素材，见 §1.2）与 `payload/METADATA.json`（校验元数据）。

**不需要任何 DLL**，不分发任何系统 DLL，不修改 Steam 启动项，**不修改官方 exe 的任何一个字节**。

- `HoshiMemo_HD.exe`、`Hoshimemo_HD.hcb`、`Memoria.hcb`、`cursor*.ani` 全部保持原样（`script/selftest.py` 断言其 SHA-256 未变）。 `HoshiMemo_HD.exe` 尤其重要：触发器要靠它启动，且要靠它的原始字节做补丁点校验。
- 安装 = 复制这 2 个文件；卸载 = 删除这 2 个文件，或 Steam「验证文件完整性」。
- **脚本用前导点命名 `.cn.hcb`**，靠 `FindFirstFileA("*.hcb")` 的字典序抢先（`.` = 0x2E 排在所有字母前），因此**不需要改 exe 的脚本选择逻辑**。机制与实验见 `doc/03` §2。

#### 为什么是触发器，而不是存一份改过的引擎副本

| | 存副本（旧形态） | 触发器（现形态） |
|---|---|---|
| payload 体积 | 625664 B | **53248 B** |
| 官方 exe | 被覆盖 | **逐字节不动** |
| 想玩原版 | 需先卸载 | 直接启动 `HoshiMemo_HD.exe` |
| Steam 验证完整性 | 还原 exe 后需重装 | 只影响 `Memoria.exe`，重装即可 |
| 加新补丁点 | 重做整份副本 | 加一行 `{rva, expect, patch}` |

触发器做的事和「改副本」完全等价：改的仍是那 2 个官方立即数，改完引擎走完全正常的代码路径，无 hook、无 DLL 注入。区别只在于改动落在内存而非磁盘。

#### 触发器的工作流程

```
Memoria.exe (触发器, i386, 53 KB)
  ├ CreateProcessW("HoshiMemo_HD.exe", CREATE_SUSPENDED)
  ├ NtQueryInformationProcess(ProcessBasicInformation) → 子进程 PEB
  ├ ReadProcessMemory(PEB+0x08) → ImageBase
  ├ 逐点校验原值 → VirtualProtectEx + WriteProcessMemory
  └ ResumeThread → 立即退出（不驻留）
```

**任一补丁点原值不匹配就中止启动并弹窗**，绝不「改一半继续跑」——那样只会得到满屏 `?`，比明确报错更难排查。诊断日志写 `%TEMP%\HoshiMemoTrigger.log`。

#### 为什么触发器是 32 位

与目标 exe 同架构（官方 HD 引擎是 i386/PE32），不依赖任何 64 位组件。

| 项 | 值 |
|---|---|
| 架构 | i386（`Machine 0x014c`） |
| 子系统版本 | **4.0**（比游戏本身的 5.0 更宽松） |
| 导入 DLL | `KERNEL32` / `msvcrt` / `USER32` |
| 构建工具链 | winlibs i686-w64-mingw32，**msvcrt** 版 |

选 msvcrt 而非 ucrt：msvcrt 从 Windows 95 起就有，ucrt 要 Win10 自带的 Universal CRT，会抬高老系统门槛。

工具链装在 conda 环境内（`<环境>/mingw32/`），安装脚本 `script/install_i686_toolchain.py`。本机 conda 自带的 m2w64 **不能**用于 32 位目标，原因见 `doc/04` §37。

#### 存活策略：放行后立即退出

实测依据（`<Steam>/logs/console_log.txt`）：Steam 的会话跟踪沿进程链跟到子进程，`Game process removed` 报的是**子进程 PID**；触发器提前退出不会让 Steam 判定游戏结束。

```
Game process added : AppID 715580 "...\Memoria.exe", ProcID 20172   ← 触发器
Game process removed: AppID 715580 "...\Memoria.exe", ProcID 9068    ← 子进程！
GameOverlay: started 'gameoverlayui64.exe' for game process 9068
```

因此无须让一个几十 KB 的进程在任务管理器里陪跑。`--wait` 可切回「陪跑到游戏结束」，仅供排查「谁先退出」这类问题；`--selftest` 打完补丁后 4 秒杀掉子进程并回显结果，用于安装后自检。

### 1.2 素材层 —— 补丁包自带 638 个原生 HD

简中 depot 的 `graph_bs/`（立绘）是 SD 尺寸，HD 引擎按 HD 坐标绘制会缩在左上角。

**素材层只保证完备性，不做画质加工：**

| 情形 | 处理 |
|---|---|
| 英文语言环境有同名文件 | 取其**原生 HD**，共 638 个 |
| 英文语言环境没有同名文件 | **不动**，保持简中原文件（110 个）|
| 内嵌文字的 UI 图形 | **不动**（跨语言替换会变成英文）|

**不做像素放大。** 放大品是插值出来的假细节，信息量不增反降，既不是原生 HD，也谈不上"质量更高"。英文版没有的素材说明本作不需要它—— 英文版能完整通关即为证据。

#### 素材随包分发

| 项 | 数量 | 体积 |
|---|---|---|
| `payload/assets/graph_bs/` | 608 | 619.7 MB |
| `payload/assets/graph/` | 30 | 17.5 MB |
| 合计 | **638** | **637.3 MB** |

为什么必须自带：**Steam 同一 appid 同时只能装一种语言**。用户装简中版就没有英文版文件，「从本机英文版读取」对绝大多数用户不成立。

`payload/*` 已在 `.gitignore` 中忽略，只有 `METADATA.json` 入库。

#### 不重压缩

素材一律**逐字节复制**，保持原 hzc1 + zlib 结构。hzc1 的通道数由 `u32@4 / (w*h)` 反推，帧数由解压后长度推断，重打包会改变这些推断的前提，引发新的读取 bug。xz 虽能再省约 40%，但不值得为此冒险。

#### 两条安装路径

| 命令 | 源 | 适用 |
|---|---|---|
| `--apply` | 本机英文语言环境 | 同时装有英文版 |
| `--apply-from-payload` | `payload/assets/` | **只有简中版（常规）** |
| `--export` | 本机英文版 → `payload/assets/` | 打包时用 |

原文件先备份到 `backup/asset_restore/`（748 个），`--restore` 可完整还原。

判据来源：「哪些名字会被脚本请求」由 `script/analyze_sprites.py` 静态求出，引擎侧规则见 `doc/03` §4.4。

### 1.3 素材该取哪一份：实测数据

两个 depot 是同一批美术资源的不同分辨率版本。**立绘与 CG 是纯画面、与语言无关**，可以直接用英文 depot 的原生 HD 覆盖；**UI 图形依赖语言**（内嵌该语言文字），不能混用。

#### 立绘 `graph_bs/`（两 depot 同名 608 个）

| 项 | 数量 |
|---|---|
| 同名 | 608 |
| └ 逐字节相同 | **0**（简中全是 SD）|
| └ 不同 | **608** |
| 简中独有（英文没有） | **108** |

宽度比中位数 **1.797 ≈ 1080/600** → 简中立绘是 SD 尺寸。

#### CG 与 UI `graph/`（两 depot 同名 1060 个）

| 项 | 数量 |
|---|---|
| 逐字节相同（本来就一致，无需处理） | **1025** |
| 不同 | **35** |
| 简中独有 | **17** |

那 35 个**全部是内嵌文字的 UI 图形**，跨语言替换会变成英文：
| 文件名 | 简中 | 英文 | 性质 |
|---|---|---|---|
| `fc_*_help`（11 个） | 75×17 | 217×25 | 操作提示条，内嵌「存档/读取」等 |
| `menu_*`（13 个） | 113×26 ~ 339×108 | 185×32 ~ 1161×1064 | 菜单文字与确认框 |
| `opt_*`（6 个） | 696×336 / 800×600 | 1500×580 / 1920×1080 | 设置面板 |
| `help_sys`、`slf_load_bg`、`opt_sheet1/2` | 674×505 / 800×600 | 1847×1080 / 1920×1080 | 整屏说明与存档背景 |
| `sidewindow`、`title_logo1/3`、`x禁止` | — | — | 标题 Logo（含中文）与装饰 |

⇒ **`graph/` 没有任何可安全替换的纯画面 CG**，全部不动。

#### 简中独有的 125 个（`graph/` 17 + `graph_bs/` 108）

英文没有对应物，保持简中原样。

#### 立绘名的构造规则

立绘名不是静态字符串，而是**运行时按参数拼接**：
```
graph_bs/CHR_<角色>  +  <表情片段>  +  <服装片段>  [+ L|S|LL]  [+ _表情]
```

名字构造函数（`.hcb` 内单函数，含 19 角色 switch）的调用约定：
| 参数 | 落到 | 含义 |
|---|---|---|
| arg0 | `s[242]` | 角色 ID（switch 分派，取值 1..17/19/21） |
| arg1 | `s[243]` | 表情 ID（`_基`/`_喜`/`_悲`/`_専`/`_幼少`/`_凍`） |
| arg2 | `s[244]` | 服装 ID |
| arg3 | `s[246]` | 变体：`0→L`、`1→无`、`2→S`、`-1→无` |

朝向（吹出）**不是参数**，读全局 `g[891]`：`1` → 服装片段取 `服装ID+10`（`…_吹出L`）， `2` → `+20`（`…_吹出R`）。该全局的设置点实参只有常量 1 / 2，取值集合封闭。

每次调用都会加载**两个**文件：`s[0]`（立绘本）与 `s[1] = s[0] + "_表情"`（表情图）。

角色 ID 与名字的对应：
| arg0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| 角色 | メア | 明日歩 | こもも | こさめ | 衣鈴 | 千波 | 雪菜 | 夢 | 詩乃 | 万夜花 |

| arg0 | 11 | 12 | 13 | 14 | 15 | 16 | 17 | 19 | 21 |
|---|---|---|---|---|---|---|---|---|---|
| 角色 | 鈴葉 | 飛鳥 | 岡泉 | 総一朗 | かーくん | レン | 大河 | 伊麻 | 看護婦 |

复跑：`python script/analyze_sprites.py --write`

#### 两版脚本请求的立绘完全相同

| | CN-SD (`Memoria.hcb`) | EN-HD (`Hoshimemo_HD.hcb`) |
|---|---|---|
| 调用点 | 3189 | 3189 |
| 唯一参数组合 | 3188 | 3188 |
| 参数集合差 | **0** | |

19 个角色块的顺序也逐一相同 ⇒ 差异只在磁盘提供哪些文件。

#### 素材对账（解释器求出的可构造集合 vs 磁盘）

| 项 | 数量 |
|---|---|
| 解释器可构造的文件名（含 L/S/LL/`_表情` 变体） | 1433 |
| EN 磁盘立绘 | 608 |
| └ 可构造 | **604** |
| └ 不可构造 | **4** |
| CN 磁盘立绘 | 716 |
| └ 简中独有（EN 无同名） | 108 |
| └ 其中可构造 | **100** |
| └ 其中不可构造 | **8** |

**EN 是完备的 HD 包**：608 个文件里 604 个可由脚本构造，缺口 4 个源于脚本自身的拼写错误：
```
CHR_明日歩_{基,喜}_冬私服_吹出L(+_表情)
```

原因：`明日歩` 段的 selector 里，`s[244]=4`（冬私服）的 `+10` / `+20` 分支被写成了 `_夏私服_吹出L` / `_夏私服_吹出R`（原始字节 `5f89c4…` = 夏私服，正确应为 `5f937e…` = 冬私服）。 **这是官方脚本自身的复制粘贴错误**，因此这四个名字永远不会被加载，磁盘上也不存在。本补丁已修正（`script/fix_script_spte.py`）。

1433 与 608 的差额：解释器枚举了 `g[891] ∈ {0,1,2}` 与各变体的全部组合，而剧情实际只走其中一部分（例如 EN 磁盘上一个 `S` / `LL` 变体都没有）。

#### 应用与还原

备份在 `backup/asset_restore/`（748 个）。幂等判据必须是**真实内容**，不能用「备份是否存在」「宽度是否达标」「是否在计划里」：
| 错误判据 | 后果 |
|---|---|
| 备份文件存在 | `--restore` 后备份仍在 → 再 `--apply` 被误判成"已处理"，什么都不做 |
| 当前宽度 ≥1000 | 表情小图放大后仍 <1000 → 反复放大 |
| 在计划列表里 | `--restore` 只遍历计划 → 漏还原 |

正确判据：**当前文件内容 ≠ 源内容**。`--restore` 遍历备份目录逐字节回拷。

### 1.4 与目标描述的差异（在 doc 记录）

1. **素材层**：目标 Constraints 原写「其它官方文件一律不动」。素材层经批准后新增，它不新增文件、不分发文件。
2. **补丁处数**：目标写「6 处」，实际 **2 处**。`0x5b94d`（文件名转换代码页）经实机验证必须保持 932；脚本选择改用前导点命名，无需改 exe。
3. **可复现校验和**：目标写的旧值与当前产物不同；当前值以 `payload/METADATA.json` 为准，不在文档里硬编码。
4. **二进制层形态**：由「替换 `Memoria.exe` 为打过补丁的引擎副本」改为「`Memoria.exe` 是触发器，官方引擎逐字节不动」。补丁点与改后行为完全相同。

## 2. 为什么必须接管 `Memoria.exe`

三个事实叠加，结论是唯一解：
1. **Steam 启动项按文件名启动 `Memoria.exe`**，且简中 depot 的启动项不可改。
2. 简中 depot 的 `Memoria.exe` 是 **2009 年 SD 构建**（548864 B），而英文 depot 的 `Memoria.exe` **与 `HoshiMemo_HD.exe` 字节完全相同** （都是 `81a156e0…a687bb`）——说明官方原本就是「`Memoria.exe` = HD 引擎」，简中 depot 把它降级才是异常。
3. 编码常量是 exe 内的**硬编码立即数**，纯数据无法改变（`03` §3.4）。

因此：**`Memoria.exe` 必须由本补丁接管**。接管方式选「触发器」而非「改过的副本」，理由见 §1.1。两者都恢复官方本意，且都不需要碰 Steam 启动项。

### Steam 集成不受影响
- 两个 exe 都**没有** `steam_api.dll` / `SteamAPI_Init` 导入（无成就 API 调用）
- Steam 时长统计沿进程链跟到子进程，与 `Memoria.exe` 是否驻留无关（§1.1 实测）
- 云存档按 appid 同步 `save/` 目录，与 exe 文件名无关

## 3. 2 处字节补丁

全部是**等长替换**，不改变任何指令长度，因此不需要修正重定位表。触发器按 **RVA** 定位（相对 ImageBase），不是文件偏移。

| # | 文件偏移 | RVA | 原值 → 新值 | 作用 |
|---|---|---|---|---|
| 1 | `0x4c4df` | `0x4d0df` | `a4` → `a8` | 内部代码页 getter `mov eax,0x3a4` → `0x3a8`（**文本字符切分走这条**）|
| 2 | `0x2c62e` | `0x2d22e` | `80` → `86` | `CreateFontA` charset `SHIFTJIS_CHARSET` → `GB2312_CHARSET` |

文件偏移与 RVA 的换算由 `script/build_trigger.py` 用 `tool/pe.py` 做，不手算：`.text` 的 `PointerToRawData=0x400` 与 `VirtualAddress=0x1000` 差 `0xC00`，直接拿文件偏移当 RVA 会写到错误位置（`doc/04` §36 记录了这次失误）。

换算结果写进 `tool/trigger_patches.h`（自动生成），补丁点**不在 C 源码里硬编码**。

### 3.1 为什么这两处缺一不可

引擎的文本渲染不走 `MultiByteToWideChar`，而是按 **Shift-JIS 前导字节规则**切分字节后逐字调 `GetGlyphOutlineA`。GBK 汉字首字节大量落在 `0xA1-0xDF`（SJIS 的单字节半角片假名区），于是被拆成两个无效字节 → 满屏 `?`。

A/B 四变体实验（详见 `doc/03` §3.2）证明两处缺一不可：
| 变体 | 改动 | 结果 |
|---|---|---|
| R | 只换脚本（前导点） | CP932 乱码 |
| A | 只改 charset `0x86` | 乱码 |
| B | 只改 getter `0x3a8` | 乱码 |
| **C** | **charset + getter** | **中文正常** |

修好第 2 处后，`GetGlyphOutlineA` 收到的字符码从 `00a1 / 00be / 00b9 …`（单字节）变成 `b0df / b5c4 / b2a3 …`（标准 GBK 双字节）。字体**不需要**替换。

### 3.2 刻意不改的一处：`0x5b94d` 必须保持 932

`0x5b94d` 是文件名 / 资源路径转换的 `MultiByteToWideChar` 代码页（`0x68` 是操作码，立即数在其后一字节）。脚本里的资源名一律是 SJIS 字节（**官方中文 SD 版也如此**），改成 936 会让引擎按 GBK 解释这些字节，拼出磁盘上不存在的文件名 → 转场时报「打开 `graph_bs/CHR_夢_幼少` 失败」。

官方中文 SD 的 `Memoria.exe` 正是这样分工：内部 getter = 936（文本），文件名转换仍是 932。见 `doc/03` §3.6。

## 4. 校验与复现

```powershell
# 一键跑全部关键断言（审计入口，rc=0 即全绿）
python script/selftest.py

# 或分开跑
python script/build_trigger.py              # 由官方 HD 引擎校验补丁点 + 编译 32 位触发器
python script/build_trigger.py --check      # 不重编，只校验 payload 与 METADATA 一致
python script/patch_ctl.py install --with-assets   # 二进制层 + 素材层
python script/patch_ctl.py verify           # 补丁校验和 + 官方文件未变 + 脚本选择 + 无 DLL
python script/soak_test.py 400              # 稳定性记录 -> resource/evidence/soak_last.json
python script/patch_ctl.py uninstall --with-assets  # 卸载并还原素材
```

首次构建需先装 i686 工具链（只需一次，需管理员权限）：

```powershell
python script/install_i686_toolchain.py --zip <winlibs-i686-msvcrt.zip>
python script/install_i686_toolchain.py --check
```

校验和**不在任何脚本或文档里硬编码**：`payload/METADATA.json` 记录补丁源哈希、每处补丁的偏移与原值/新值、payload 内每个文件的大小与 SHA-256， `patch_ctl.py` 与 `selftest.py` 一律从它读取。官方文件未改动的判定是「与 `backup/original/` 逐字节比对」。

`patch_ctl.py verify` 断言：
1. `Memoria.exe`（触发器）与 `.cn.hcb` 校验和符合 METADATA
2. **官方 `HoshiMemo_HD.exe` 原样存在，且哈希符合 METADATA 的 `target`** —— 触发器靠它的原始字节做补丁点校验，被改过就必须拒绝
3. 官方文件（`HoshiMemo_HD.exe` / `Hoshimemo_HD.hcb` / `Memoria.hcb` / `cursor*.ani`）与 `backup/original/` 一致
4. 脚本选择：`.cn.hcb` 是字典序第一个
5. UI 素材仍是简中原尺寸（`fc_load_help` 75×17、`menu_bg` 339×108、`sys_load_M` 556×16）
6. 游戏目录内没有本补丁引入的 DLL

`script/selftest.py` 额外断言触发器本身：架构是 i386、体积远小于 625 KB（即 payload 不含引擎副本）。

## 5. 已知限制

### 5.0 资源完备性（以英文语言环境为 HD 基准）

简中 depot 的图像资源分三类。判据：同一名字在英文语言环境能取到且尺寸不劣于简中版。

| 族 | 已就绪 | 仍 SD（有 HD 源） | 无 HD 源（真缺） | 缺的体量 |
|---|---|---|---|---|
| `graph` | 2411 | 64（1.4 MB）| 122（9.4 MB）|
| `graph_bs` | 608 | 0 | **108（60.0 MB）** |
| `graph_vis` | 655 | 0 | 1（1.9 MB）|
| `graph_bg` / `graph_vis1` / `graph_vis2` | 892 | 0 | 0 |
| **合计** | **4566** | **64（1.4 MB）** | **231（71.2 MB）** |

音频七类（`bgm` / `bgm2` / `se` / `se_env` / `se_sys` / `voice` / `voice2`）
条目数与英文逐族完全相等，**CN 独有 0**，无需互补。音频不涉及缩放，引擎直接可放。

**仍为 SD 但可补的 64 个（1.4 MB）**：`diss11/14/15/25/26/33`、`eyecatch_frame_A`
（CN 800×600 → EN 1920×1080），以及 `fc_*` 存读档图标。
这些是**内嵌英文文字的 UI**，换上去会把中文按钮变英文，因此**刻意不换**。

**无 HD 源的 231 个（71.2 MB）**，按性质分：

| 类别 | 数量 | 说明 |
|---|---|---|
| 立绘 `graph_bs` | 108（60.0 MB）| 按角色：千波 22 / こもも 20 / 衣鈴 20 / 明日歩 20 / メア 10 / こさめ 6 / 飛鳥 4 / 鈴葉・夢・総一朗 各 2。是简中特有的表情/服装组合，英文 depot 没有这些命名变体 |
| 系统 UI `sys_*` | 34 | 内嵌中文的按钮底图，英文版是英文图 |
| 标题画面 | 30 | 简中特有布局 |
| 选项 UI `opt_*` | 16 | 同上 |
| 菜单/宣传 `a_*` | 11 | 系统菜单图 |
| 角色介绍图 | 8 | `isuzu` / `komomo` / `mare` 等，580×440 宣传图，源自 `graph.bin` |
| 特效 `EF_*` | 6 | 全屏闪光/渐变，800×600 |
| 其它 | 18 | 杂项 |

⇒ **这些不是「遗漏」，是英文 depot 本来就没有的素材**。
要补齐只能重绘，而「CG/立绘重绘」明确不在本项目范围。
其中 108 个立绘里可静态构造的 100 个、不可构造的 8 个，
详见 `resource/baseline/sprite_calls.json`。

复跑口径：`tmp/_report.py`（一次性脚本，产物 `tmp/_resource_report.txt`）。

### 5.1 其它限制

| 项目 | 说明 |
|---|---|
| **依赖官方 HD 引擎存在** | 触发器不携带引擎副本。`HoshiMemo_HD.exe` 若缺失或被改，安装与启动都会明确报错。这是「不改官方文件」的代价。 |
| **窗口置顶** | HD 引擎固有行为（官方 `HoshiMemo_HD.exe` 未打补丁也是 `WS_EX_TOPMOST`，exstyle `0x8`），非本补丁引入。 |
| **Backlog 等 UI 上的日文标签** | 引擎内绘制、未本地化的日文原文，不影响阅读。 |
| **脚本线性解析** | `.cn.hcb` 在 `0x113f` 处有非标准结构（4306 处 trampoline，长句外移到 header 之后的附加区），`tool/hcb.py` 的线性扫描会失败；扫描必须跟随 trampoline，改字节只能用字节模式定位（`script/fix_script_spte.py` 即按 selector 字节形态搜索）。见 `doc/02-hcb-format.md` §2.1。 |
| **R18 内容** | 不在本次范围。`.cn.hcb` 已覆盖 R18 版全部剧情场景（场景级等价，H 场景 13 个文件逐条 0 差异），见 `doc/01-baseline.md` §7.3。 |
| **Steam 验证完整性** | 会把 `Memoria.exe` 还原成官方 SD 构建，需重新 `install`。素材层若被还原，用 `install --with-assets` 一步补齐。`HoshiMemo_HD.exe` 不受影响（本就未改）。 |
| **补丁包体积** | `payload/assets/` 含 638 个原生 HD 素材，约 637 MB。已在 `.gitignore` 中忽略，只有 `METADATA.json` 入库。 |
| **`.bin` 归档不可用** | 引擎确实支持 `.bin` 归档回退（§4 已证），但 `graph_bs.bin` 打不开（`doc/03` §4.5）。因此 608 张立绘只能以松散文件提供，无法靠归档省掉体积。 |
| **`.cn.hcb` 在资源管理器不可见** | 前导点命名是为「补丁面最小」付出的代价；卸载即删该文件。 |
| **杀软误报可能** | 触发器会 `WriteProcessMemory` 到子进程，这是注入行为的通用特征；虽不落盘任何 DLL，仍可能被启发式判为可疑。行为可由日志（`%TEMP%\HoshiMemoTrigger.log`）完整审计：只写 2 个字节。 |

## 6. 修复前后对比

| | 修复前 | 修复后 |
|---|---|---|
| 引擎 | Steam → `Memoria.exe` = SD 2009 构建 | Steam → `Memoria.exe` = 触发器 → 官方 HD 引擎 |
| 窗口 | 800×600，HD 素材按原尺寸画 → 只看到左上角 | 1920×1080，完整显示 |
| 文本 | 中文乱码 / 满屏 `?` | 简体中文正常 |
| 窗口标题 | SJIS 乱码 | `星空的记忆-Wish upon a shooting star- HD Edition` |
| 立绘 | SD 尺寸配 HD 坐标 → 缩在左上角 | 原生 HD，位置与比例正常 |

### 6.1 复核方式（不保留截图，只留可复跑步骤）

本仓库**不保存截图证据**，只保留能复跑的验证步骤。三个状态的定义与复现：
| 状态 | 构造方法 | 期望观察 |
|---|---|---|
| 修复前：SD 裁切 | 把 `Memoria.exe` 换回 `backup/original/Memoria.exe`，并移走 `.cn.hcb` | 客户区 800×600（`GetClientRect`），HD 标题图只显示左上角 |
| 修复前：HD 中文错位 | 保留补丁，跑 `script/apply_hd_assets.py --restore` 把素材退回 SD | 客户区 1920×1080，立绘缩在左上角、比例异常 |
| 修复后 | `script/patch_ctl.py install` + `script/apply_hd_assets.py --apply` | 客户区 1920×1080，中文可读，立绘位置比例正常 |

客观断言（不需要人眼判读）：
- **客户区尺寸**：`GetClientRect` 应为 `1920×1080`
- **窗口标题**：`GetWindowTextW` 应为 `星空的记忆-Wish upon a shooting star- HD Edition`
- **稳定性**：`python script/soak_test.py 400` → `resource/evidence/soak_last.json` 记录 `dialogs: []`、`process_alive_at_end: true`、`client_size: [1920,1080]`
- **素材是否 HD**：`CHR_夢_幼少` 的 hzc1 头部宽高应为 `1158×1723`（SD 是 `644×958`）

