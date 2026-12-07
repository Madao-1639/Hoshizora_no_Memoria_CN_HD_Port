# 05 · 补丁设计与验收

> 本文是最终交付形态的权威说明。引擎机制的推导过程见 `03-engine-mechanics.md`，踩过的坑见 `04-lessons-learned.md`。

## 1. 交付物

分两层：**二进制层（新增 2 个文件，不修改任何官方文件）**与**素材层（不新增文件，只替换本机已有图像）**。

### 1.1 二进制层 —— `payload/` 顶层 2 个文件

| 文件 | 大小 | 性质 |
|---|---|---|
| `Memoria.exe` | 55296 B | **32 位触发器**：挂起启动官方 HD 引擎，运行期改 5 处立即数与 1 处数据 |
| `scn.hcb` | 4787586 B | GBK 简体中文脚本（沿用官方 HD 脚本的坐标与导入表，2 处 selector 拼写修正见 `doc/03` §4.9.4） |

另有 `payload/assets/`（按 CN / EN 两个基线分段的上游素材）与 `payload/METADATA.json`（校验元数据）；分发给用户的成品在 `release/{cn,en}/`，结构镜像游戏目录（见 §1.2）。

**不需要任何 DLL**，不分发任何系统 DLL，不修改 Steam 启动项，**不修改官方 exe 的任何一个字节**。

- `HoshiMemo_HD.exe`、`Hoshimemo_HD.hcb`、`Memoria.hcb`、`cursor*.ani` 全部保持原样（`script/selftest.py` 断言其 SHA-256 未变）。 `HoshiMemo_HD.exe` 尤其重要：触发器要靠它启动，且要靠它的原始字节做补丁点校验。
- 安装 = 复制这 2 个文件；卸载 = 删除这 2 个文件，或 Steam「验证文件完整性」。
- **脚本选择靠改写 pattern**：触发器把 exe 里的 `*.hcb` 原地改写成 `scn.hcb`（8 字节等长），因此经触发器只匹配中文脚本；直启官方 exe 时 pattern 仍是 `*.hcb`，取到 `Hoshimemo_HD.hcb`（英文）。机制与实验见 `doc/03` §2。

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

工具链装在 conda 环境内（`<环境>/mingw/x86/`），需 **i686-w64-mingw32** 交叉编译器。x86_64 的 `-m32` **不能**用于 32 位目标，原因见 `doc/04` §37。查找顺序：环境变量 `HOSHIMEMO_I686_GCC` → `paths.local.json` 的 `i686_gcc` → conda 环境的 `mingw/x86/bin/`（见 `script/build_trigger.py`）。

#### 存活策略：放行后立即退出

实测依据（`<Steam>/logs/console_log.txt`）：Steam 的会话跟踪沿进程链跟到子进程，`Game process removed` 报的是**子进程 PID**；触发器提前退出不会让 Steam 判定游戏结束。

```
Game process added : AppID 715580 "...\Memoria.exe", ProcID 20172   ← 触发器
Game process removed: AppID 715580 "...\Memoria.exe", ProcID 9068    ← 子进程！
GameOverlay: started 'gameoverlayui64.exe' for game process 9068
```

因此无须让一个几十 KB 的进程在任务管理器里陪跑。`--wait` 可切回「陪跑到游戏结束」，仅供排查「谁先退出」这类问题；`--selftest` 打完补丁后 4 秒杀掉子进程并回显结果，用于安装后自检。

### 1.2 素材层 —— 补丁包自带原生 HD

简中 depot 的 `graph_bs/`（立绘）与 `graph_vis/`（CG）是 SD 尺寸，HD 引擎按 HD 坐标绘制会缩在左上角。

**素材层只保证完备性，不做画质加工。** 语言与分辨率是两条正交轴，判据分开：

| 情形 | 处理 |
|---|---|
| 外部中文源与英文版**不同** | 取中文源，**一律采纳**（语言有增益）|
| 中文源 == 英文版（无语言增益） | 简中仍是 SD 则按分辨率换 HD；已是 HD 则不动 |
| 简中已是中文、中文源画布却略小 | 仍取中文源（语言优先于分辨率；仅 `menu_undo_mes` 高 32→31）|
| 英文语言环境没有、中文源也没有 | **不动**，保持简中原文件（108 项 `_吹出L/R` 立绘）|
| 内嵌文字的 UI 图形 | 取中文源的中文重绘版；**简中已是中文时严禁取英文源** |

逐项依据与哈希在 `resource/baseline/asset_source_map.json`（按 CN / EN 两个基线分段），本地化事实（不入包的 52 项）在 `asset_localization.json`。

**不做像素放大。** 放大品是插值出来的假细节，信息量不增反降，既不是原生 HD，也谈不上"质量更高"。英文版没有的素材说明本作不需要它—— 英文版能完整通关即为证据。

#### 素材随包分发

两个基线各成独立包（`release/cn/`、`release/en/`），素材集合不同：

| 基线 | 族 | 数量 | 体积 |
|---|---|---|---|
| CN | `graph` | 269 | 37.2 MB |
| CN | `graph_bg` | 2 | 5.2 MB |
| CN | `graph_bs` + `graph_bs_add` | 608 | 619.8 MB |
| CN | `graph_vis` | 325 | 1886.7 MB |
| **CN 合计** | | **1204** | **2548.9 MB** |
| EN | `graph` | 269 | 37.2 MB |
| EN | `graph_bg` | 2 | 5.2 MB |
| **EN 合计** | | **271** | **42.4 MB** |

EN 包不带 `graph_bs` / `graph_vis`：英文 depot 自己的 `graph_bs` 已是 HD，`graph_vis` 本来就没暴露给英文脚本的那批产物。两个包的 `graph` 都取中文重绘版（英文脚本调用的 UI 在两边都要是中文）。

为什么必须自带：**Steam 同一 appid 同时只能装一种语言**。用户装简中版就没有英文版文件，「从本机英文版读取」对绝大多数用户不成立。

`payload/` 与 `release/*/asset/` 均被 `.gitignore` 忽略（由脚本重建）；入库的只有 `release/<基线>/version/<版本>/METADATA.json`，它记录该版本发了哪些文件与各自的 SHA-256。

#### 分发结构：`asset/` 镜像游戏目录，元数据按版本分目录

```
release/<基线>/
├── README.txt                    安装说明
├── asset/                        补丁载荷：结构与游戏目录同构
│   ├── Memoria.exe               触发器（覆盖那个 2009 年的 SD 版）
│   ├── scn.hcb                   GBK 简体中文脚本（新增）
│   ├── graph/…                   界面与文字图
│   ├── graph_bs/…                立绘
│   ├── graph_vis/…               CG 与背景（原本只在 .bin 归档里）
│   └── graph_bg/…                背景（原本只在 .bin 归档里）
└── version/<版本>/
    └── METADATA.json             该版本的校验元数据
```

**载荷全在 `asset/` 里，且 `asset/` 内部就是游戏目录的样子。** 安装 = 把 `asset/` 里的内容拖进游戏目录、同名覆盖：`asset/graph/a_cg_cp2` 落到 `<游戏目录>/graph/a_cg_cp2`。引擎按 `<游戏目录>/<族>/<名>` 找松散文件（`doc/03` §4.0），所以这层镜像不能省，也不能在中间再插一层——插了引擎就找不到文件。

**说明与元数据不进 `asset/`。** 它们放在包根与 `version/` 下，否则会被一起拖进游戏目录，变成两个与游戏无关的文件。

**版本独立成目录。** 同一基线可并存多个版本（热修、回滚），`version/0.1.0/`、`version/0.1.1/` 各带一份完整清单，用于事后核对某个具体版本发了哪些文件。

**版本号唯一来源是工程根的 `VERSION`**（内容形如 `0.1.0`，不带 `v` 前缀）。`make_release.py` 读它作为目录名；`--version` 只覆盖本次产物的目录名，不回写 `VERSION`——热修包是临时打一份，仓库的当前版本不该跟着漂。`VERSION` 不带 `v` 是因为它直接成为目录名。`selftest.py` 断言它等于 `release/<基线>/version/` 下最大的那个目录名。

**触发器版本是另一个数。** `script/build_trigger.py` 的 `TRIGGER_VERSION` 编进 `Memoria.exe`，也写进 `METADATA.json` 的 `trigger.version`；它随补丁点集合演进，素材层迭代不推它，因此与 `VERSION` 各自独立。

`METADATA.json` 内嵌 `trigger` / `target` / `patches` / `files` 与全部素材的 `path`、`size`、`sha256`、`creates_new`，因此 `release/` 自包含：校验时不需要回头读 `resource/baseline/asset_source_map.json`。

**`creates_new` 是判定「原件 / 新增」的唯一依据**（CN 328 项、EN 2 项）。它来自 `asset_source_map.json`，由 `make_release.py` 抄进清单。不能用「装的时候游戏目录里有没有这个文件」去猜：重复安装时，补丁自己上一轮投放的文件也在目录里，猜法会把它们备份成「原件」，`--restore` 便只回写、不删除，可还原性失效。

#### 不重压缩

素材一律**逐字节复制**，保持原 hzc1 + zlib 结构。hzc1 的通道数由 `u32@4 / (w*h)` 反推，帧数由解压后长度推断，重打包会改变这些推断的前提，引发新的读取 bug。xz 虽能再省约 40%，但不值得为此冒险。

#### 两条安装路径

构建期（产出 `payload/assets/`）与分发期（落地到游戏目录）分开：

| 命令 | 角色 | 源 | 目标 |
|---|---|---|---|
| `apply_hd_assets.py --export` | 构建期 | 外部中文源 / 英文 depot / `resource/assets` | `payload/assets/<基线>/` |
| `apply_hd_assets.py --apply` | 构建期 | 同上，直接取源 | 游戏目录（开发调试用） |
| `make_release.py` | 构建期 | `payload/assets/` | `release/<基线>/{asset,version/<版本>}/` |

`apply_hd_assets.py` 是唯一知道「某个文件从哪来」的地方。用户侧的安装就是手工拖目录，本项目不提供安装器：分发物里不含 `script/`，多一个工具只会多一份与手工操作不等价的代码。

`apply_hd_assets.py --restore` 回写的是**安装前**的文件。素材层若绕过本脚本被手工 `cp` 覆盖，`backup/cn/` 不含素材原图，就只能靠 Steam「验证游戏文件完整性」重下——它不负责凭空恢复简中原版 SD 图。

安装期的原件由 `_install_one()` 在覆盖前留底到 `backup/asset_restore/<基线>/`，判据同样是清单的 `creates_new`：为真的项不备份（装前不存在），还原时删除；其余备份，还原时回写。

**`--baseline` 是必选维度**：两个包的替换集合不同（1204 vs 271 项），装错基线会把 EN 包的中文 UI 与 HD 立绘漏掉。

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
| 逐字节相同（英文没有语言或画质增益，保持简中） | **791** |
| 需替换（取中文源的中文重绘版） | **269** |
| 简中独有 | **17** |

那 269 项按来源分两类：

| 类别 | 数量 | 判据 |
|---|---|---|
| 尺寸与简中相同（`SAME_SIZE`）| 204 | 中文源是中文，简中也是中文，但中文源画布更大或内容更完整 |
| 尺寸不同（`DIFFERENT` / `UNIFORM_SCALE`）| 65 | 中文源是 HD 重绘 |

按名字族分布：

| 族 | 数量 | 性质 |
|---|---|---|
| `eyecatch_*` | 81 | 过场标题卡，内嵌日期/章节名，中文源已改成中文 |
| `a_*`（CG / 立绘 CG / 声音菜单）| 63 | 事件 CG，简中是 650×400 SD，中文源 1425×800 |
| `opt_*` | 49 | 设置面板，简中 696×336 / 800×600，中文源 1500×580 / 1920×1080 |
| `cut_*` | 18 | 分镜画，简中 800×357，中文源 1920×630 |
| `menu_*` | 12 | 菜单文字与确认框 |
| `fc_*` | 11 | 操作提示条，75×17 → 217×25 |
| `sys_*` / `title*` / 其它 | 35 | 系统提示、标题 Logo、`sidewindow`、`x禁止` |

**未取英文版的原因**：这 269 项里凡是内嵌文字的，英文版会把中文变成英文；凡是纯画面的（如 `a_cg_cp2`），中文源的分辨率与英文版相同，取中文源既得 HD 又不丢语言。

#### 简中独有的 125 个（`graph/` 17 + `graph_bs/` 108）

英文没有对应物，保持简中原样。

#### 立绘名的构造规则

立绘名不是静态字符串，而是运行时按「角色 + 表情 + 服装 + 朝向 + 变体」拼接，每次加载本体与 `_表情` 两个文件。构造机制见 `doc/03` §5，角色表与 `a3` 后缀表见 `resource/baseline/sprite_roles.json`，全部 3188 个请求组合见 `sprite_requests.json`。

复跑：`python script/analyze_sprites.py --write`

#### 两版脚本请求的立绘完全相同

简中与英文脚本的立绘请求集合一致（3189 个调用点、3188 个唯一组合、差集为 0，19 个角色块顺序也相同）⇒ 换脚本不需要改素材，差异只在磁盘提供哪些文件。

#### 脚本请求的立绘 vs 磁盘

脚本参数由包装函数硬编码、逐层转传，自行推演不可靠（会漏掉真实会请求的文件）。以反编译 Lua 的字面量为准，3188 个唯一组合及其分布见 `resource/baseline/sprite_requests.json`。

其中 `_吹出L` 有 1206 个调用点、`_吹出R` 有 610 个 ⇒ 它们是**脚本硬编码的请求**，不是可选项。

**两处官方脚本 bug**（同一角色段内 `a3` 的基础值与 `+10/+20` 分支后缀不一致）：

| 角色 | 基础值 | `+10/+20` 实际写出 | 应为 | 后果 |
|---|---|---|---|---|
| `明日歩` | `a3=4` → `_冬私服` | `_夏私服_吹出L/R` | `_冬私服_吹出L/R` | 穿冬私服侧身时显示夏私服 |
| `衣鈴` | `a3=7` → `_夏制服望遠鏡` | `_n夏制服望遠鏡_吹出L/R`（多了 `n`）| `_夏制服望遠鏡_吹出L/R` | 请求不存在的文件名 |

**`明日歩` 那处本补丁已修**（`script/fix_script_spte.py`，等长替换 `89c4`→`937e`）；**`衣鈴` 那处未修**，属已知限制。

#### 应用与还原

幂等判据必须是**真实内容**，不能用「宽度是否达标」「是否在计划里」：
| 错误判据 | 后果 |
|---|---|
| 当前宽度 ≥1000 | 表情小图放大后仍 <1000 → 反复放大 |
| 在计划列表里 | `--restore` 只遍历计划 → 漏还原 |

正确判据：**当前文件内容 ≠ 源内容**。`--restore` 遍历备份目录逐字节回拷。

#### 字体设置界面的三张 `opt_*` 素材

设置菜单里的字体选择器是**脚本原生**的（见 `doc/03` §3.8），但简中 depot 的三张界面素材缺少「文本字体设置」这一行的图形。本项目采用一份带这一行图形的中文版本。

| 文件 | 原始（CN 简中）| 原始（EN 英文）| 采用版 | 与原始版的差异 |
|---|---|---|---|---|
| `opt_sheet1` | 800×600 | 1920×1080 | **1920×1080** | 在 `(980,620)-(1099,640)`（119×20 像素）有「文本字体设置」六字；其余像素与 EN 版一致 |
| `opt_parts` | 1500×885 | 1500×885 | **1500×855 + 尾随 1500×30** | 尾部 30 行是新增按钮条（字体选择按钮、上下箭头、勾选框）|
| `opt_023` | 409×48 | 409×48 | **503×46** | 「文本字体设置 / 字体选择 / 选择并更改文本字体样式」说明文字 |

三张是一组，必须一起换：采用版 `opt_parts` 的 855+30 布局与其 `opt_sheet1`、脚本绘制坐标配套，单换一张会错位。

这三个文件的 `source` 统一为 `cn`，实体放 `resource/assets/graph/`，`resource/baseline/asset_source_map.json` 与 `PLAN_*.json` 已同步。

### 1.4 可选功能：文本回跳

**默认不启用**，不属于核心交付物。它在包里是一个独立子目录，用户想用时手动覆盖。

| 位置 | 内容 |
|---|---|
| `payload/scn.hcb.jump` | 构建期产物，由 `script/build_jump.py` 从 `payload/scn.hcb` 派生 |
| 包内 `可选功能-文本回跳/scn.hcb` | 同名，用户复制到游戏目录即为覆盖 |
| 包内 `可选功能-文本回跳/README.txt` | 功能说明、安装与回退步骤 |

行为：backlog 里点台词行首的角色头像或扩音器图标 → 重播该行语音；点这一行的其他位置 → 回到那一句。机制见 `doc/03` §6。

**为什么不由 `patch_ctl.py` 安装**：`scn.hcb.jump` 不进 `METADATA.files`，
所以安装流程不会把它放进游戏目录（否则用户会看到两个脚本，不知道用哪个）。它只存在于发行包的子目录里，装与不装完全由用户决定。卸载时 `patch_ctl.py` 会连 `可选功能-文本回跳/` 目录一并清理。

**为什么放进包内而不是单独发附件**：它是从当次 `payload/scn.hcb` 派生的，
稳定脚本一改就必须重新派生。随包发布让「同步」由构建顺序保证：`fix_script_spte` → `fix_font_demo` → `build_jump`，不存在需要手工对齐的两份 HCB。单独发包则会引入「稳定版更新了、实验附件还是旧的」这类维护负担。

**为什么不需要新版本号**：它没有独立发布节奏，也没有跨版本兼容承诺。
版本随主包，`release/<基线>/version/<版本>/METADATA.json` 的 `optional.text_jump` 段记录它的哈希与 `base_sha256`（所基于的稳定脚本），供事后核对。

**构建与校验**：

```
python script/build_jump.py            # 生成 payload/scn.hcb.jump
python script/build_jump.py --check    # 校验产物结构完好
python script/make_release.py --7z     # 打进两个包
```

`build_jump.py` 对 **13 个接入点**做严格字节断言，不符即构建失败并列出「偏移 / 角色 / 期望字节 / 实际字节」，指明是哪一处漂移。这些接入点覆盖历史写入、快照前后、backlog 清理、图标检测与点击分流，分布见 `doc/03` §6.8。

全局槽（代次计数、位图、标志等 13 个）**不写死编号**：构建时扫描脚本的`used_globals`，从 256 起的空闲区分配。换脚本后原编号可能已被占用，动态分配避开这个风险；空闲不足则中止。

`selftest.py` 的断言更严：产物的代码区除这 13 处覆盖范围外必须与稳定版
**逐字节相同**，否则报「需重跑 build_jump.py」——这是防止稳定脚本更新后
实验版静默过期的门禁。

**已知限制**（三条，都是设计使然，不是缺陷）：

*安装前已经看过的剧情不能回跳。* 回跳依赖补丁自己维护的「代次 + 位图 + 回跳槽」，这三样只在装上补丁之后、每推进一句台词时才产生。安装前已经发生的对话没有这些记录，点那些行不会跳转（也不会出错，校验会静默拦下）。往前推进若干句之后，新进的这部分就能正常回跳了。旧存档本身不受影响，可以照常读。

*跳转回某一句之后，该句语音不一定重新播放。* 回跳的实现是读回那一刻的存档，读档会重置音频状态；是否紧接着重放该句语音由引擎决定，补丁不介入。

*注入点地址是固定的绝对偏移。* 等长编辑（如 `fix_script_spte` 的拼写修正）不影响；在代码区中间插入或删除指令会让其后地址整体平移，此时构建会在字节断言处失败并报出是哪一处漂移，而不是生成一份静默损坏的脚本。若将来需要支持大幅改动，需要引入函数形状签名定位。

### 1.5 交付形态的边界

- **字节补丁共 5 处 + 1 个数据点**：`0x4c4df`（代码页 932→936）、`0x2c62e`（`CreateFontA` charset）、`0x43764`（`EnumFontFamiliesExA` 的 `lfCharSet`）、`0x42f3a`（字体枚举回调的比较串）、`0x5c5b4`（`.rdata` 的 `*.hcb` → `scn.hcb`），以及 `.rdata` 零填充区 `0x7cf68` 写入的新比较串 `CHINESE_GB2312`。`0x5b94d`（文件名转换代码页）保持 **932**，因为脚本里的资源名是 SJIS 字节。
- **脚本选择靠改写 pattern**：`*.hcb` → `scn.hcb`，直启时仍为 `*.hcb`（见 `doc/03` §2）。
- **二进制层是触发器**：`Memoria.exe` 在运行期改写子进程内存，官方 `HoshiMemo_HD.exe` 逐字节不动。
- **素材层不新增文件**：只覆盖 depot 已有的同名图像。UI 一般不动（内嵌文字语言相关），唯一例外是字体设置界面的三张 `opt_*`，见 §1.3。
- **校验值以 `payload/METADATA.json` 为准**，不在文档里硬编码。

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

## 3. 各处字节补丁

全部是**等长替换**，不改变任何指令长度，因此不需要修正重定位表。触发器按 **RVA** 定位（相对 ImageBase），不是文件偏移。

| # | 文件偏移 | RVA | 原值 → 新值 | 作用 |
|---|---|---|---|---|
| 1 | `0x4c4df` | `0x4d0df` | `a4` → `a8` | 内部代码页 getter `mov eax,0x3a4` → `0x3a8`（**文本字符切分走这条**）|
| 2 | `0x2c62e` | `0x2d22e` | `80` → `86` | `CreateFontA` charset `SHIFTJIS_CHARSET` → `GB2312_CHARSET`（**文本渲染**）|
| 3 | `0x43764` | `0x44364` | `80` → `86` | `EnumFontFamiliesExA` 的 `lfCharSet`（**字体枚举**，不影响渲染）|
| 4 | `0x42f3a` | `0x43b3a` | `60 e5 45 00` → `68 e5 47 00` | 字体枚举回调的比较串改指向 `CHINESE_GB2312`（**决定选择器有无条目**）|
| — | `0x7cf68` | `0x7e568` | 全零区 → `"CHINESE_GB2312 "` | 第 4 处要用的新比较串 |

第 3 处把候选集从 61 个 SHIFTJIS 族变成 109 个 GB2312 族，但回调里那条 `strcmp(elfScript, "日本語")` 在 `0x86` 下恒不成立，入表数仍是 **0**。第 4 处补齐后才变成 **61**。两处必须一起改，详见 `doc/03` §3.3 / §3.4。

文件偏移与 RVA 的换算由 `script/build_trigger.py` 用 `tool/pe.py` 做，不手算：`.text` 的 `PointerToRawData=0x400` 与 `VirtualAddress=0x1000` 差 `0xC00`，直接拿文件偏移当 RVA 会写到错误位置（`doc/04` §36 记录了这次失误）。

换算结果写进 `tool/trigger_patches.h`（自动生成），补丁点**不在 C 源码里硬编码**。

### 3.1 为什么这两处缺一不可

引擎的文本渲染不走 `MultiByteToWideChar`，而是按 **Shift-JIS 前导字节规则**切分字节后逐字调 `GetGlyphOutlineA`。GBK 汉字首字节大量落在 `0xA1-0xDF`（SJIS 的单字节半角片假名区），于是被拆成两个无效字节 → 满屏 `?`。

A/B 四变体实验（详见 `doc/03` §3.2）证明两处缺一不可：
| 变体 | 改动 | 结果 |
|---|---|---|
| R | 只换脚本 | CP932 乱码 |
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

首次构建需先备好 i686 工具链（winlibs i686-w64-mingw32，**msvcrt** 版）：解压到 conda 环境的 `mingw/x86/`（该目录对普通用户只读，需管理员操作），或用环境变量 `HOSHIMEMO_I686_GCC` 指向 `i686-w64-mingw32-gcc.exe`。

校验和**不在任何脚本或文档里硬编码**：`payload/METADATA.json` 记录补丁源哈希、每处补丁的偏移与原值/新值、payload 内每个文件的大小与 SHA-256， `patch_ctl.py` 与 `selftest.py` 一律从它读取。官方文件未改动的判定是「与 `backup/cn/` 逐字节比对」。

`patch_ctl.py verify` 断言：
1. `Memoria.exe`（触发器）与 `scn.hcb` 校验和符合 METADATA
2. **官方 `HoshiMemo_HD.exe` 原样存在，且哈希符合 METADATA 的 `target`** —— 触发器靠它的原始字节做补丁点校验，被改过就必须拒绝
3. 官方文件（`HoshiMemo_HD.exe` / `Hoshimemo_HD.hcb` / `Memoria.hcb` / `cursor*.ani`）与 `backup/cn/` 一致
4. 脚本选择：`scn.hcb` 是字典序第一个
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

音频七类（`bgm` / `bgm2` / `se` / `se_env` / `se_sys` / `voice` / `voice2`）条目数与英文逐族完全相等，**CN 独有 0**，无需互补。音频不涉及缩放，引擎直接可放。

**仍为 SD 但可补的 64 个（1.4 MB）**：`diss11/14/15/25/26/33`、`eyecatch_frame_A` （CN 800×600 → EN 1920×1080），以及 `fc_*` 存读档图标。这些是**内嵌英文文字的 UI**，换上去会把中文按钮变英文，因此**刻意不换**。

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

⇒ 这 231 个**不是「遗漏」，是英文 depot 本来就没有的素材**，要补齐只能重绘，而「CG/立绘重绘」明确不在本项目范围。

**但「无 HD 源」不等于「已经是 HD」。** 那 108 个立绘是简中原生尺寸，仍然是 SD，只是没有现成的 HD 版可换。判据（三重一致）：

| 判据 | 缺口 108 个 | 已替换 608 个 |
|---|---|---|
| 与 `backup/cn/graph_bs/` 的同名原图**逐字节相同** | — | 0 |
| 当前高度 == 同款 `吹出R` 的 SD 原始高度 | **108** | 0 |

实例（`CHR_こさめ_基_夏制服`）：

| 名字 | 原始 SD | 当前 | 结论 |
|---|---|---|---|
| 本体 | 496×1182 | 893×2128 | 已换 HD |
| `_吹出R` | 516×1335 | 926×1146 | 已换 HD |
| `_吹出L` | —（英文无此名）| **579×1335** | **仍是 SD**（高 1335 = R 的 SD 高度）|

所以完整结论分两层：

1. **能补的都已补完** —— 素材层 608 个立绘 + 30 个 CG 全部替换，无遗漏。
2. **补不了的仍是 SD** —— 108 个立绘 + 123 个 `graph` 条目（UI/宣传图/标题）共 231 个，约 71.2 MB。它们在 HD 坐标下会按原尺寸绘制（偏小），不是「已完备」。

这 108 个都是 `_吹出L` / `_吹出R` 变体（角色特写头像，构造机制见 `doc/03` §5），简中磁盘已有，中文补丁不缺文件；只是尺寸为 SD，在 1920×1080 下按原尺寸绘制会偏小。

无 HD 来源：英文 depot 与所有外部中文源都没有这些名字。按既定口径**接受 SD**，不重绘、不镜像。

**电影不进 HD 判定**：`movie/01.wmv` 与英文逐字节相同；简中多一个 `movie/01.mpg`（142.7 MB，旧格式），脚本两种扩展名都拼。视频不做分辨率替换，不在本项判定内。

复跑口径：`tmp/_report.py`（一次性脚本，产物 `tmp/_resource_report.txt`）。

### 5.1 其它限制

| 项目 | 说明 |
|---|---|
| **依赖官方 HD 引擎存在** | 触发器不携带引擎副本。`HoshiMemo_HD.exe` 若缺失或被改，安装与启动都会明确报错。这是「不改官方文件」的代价。 |
| **窗口置顶** | HD 引擎固有行为（官方 `HoshiMemo_HD.exe` 未打补丁也是 `WS_EX_TOPMOST`，exstyle `0x8`），非本补丁引入。 |
| **Backlog 等 UI 上的日文标签** | 引擎内绘制、未本地化的日文原文，不影响阅读。 |
| **脚本线性解析** | `scn.hcb` 在 `0x113f` 处有非标准结构（4306 处 trampoline，长句外移到 header 之后的附加区），`tool/hcb.py` 的线性扫描会失败；扫描必须跟随 trampoline，改字节只能用字节模式定位（`script/fix_script_spte.py` 即按 selector 字节形态搜索）。见 `doc/02-hcb-format.md` §2.1。 |
| **R18 内容** | 不在本次范围。 |
| **Steam 验证完整性** | 会把 `Memoria.exe` 还原成官方 SD 构建，需重新 `install`。素材层若被还原，用 `install --with-assets` 一步补齐。`HoshiMemo_HD.exe` 不受影响（本就未改）。 |
| **补丁包体积** | `release/cn/` 约 2.55 GB（1204 项素材）、`release/en/` 约 47 MB（271 项）。`payload/` 与 `release/*/asset/` 在 `.gitignore` 中忽略，入库的只有 `release/<基线>/version/<版本>/METADATA.json`。 |
| **`.bin` 归档不可用** | 引擎确实支持 `.bin` 归档回退（§4 已证），但 `graph_bs.bin` 打不开（`doc/03` §4.5）。因此 608 张立绘只能以松散文件提供，无法靠归档省掉体积。 |
| **`scn.hcb` 与触发器必须同时存在** | 少了触发器，引擎按 `*.hcb` 走英文原版；少了 `scn.hcb`，触发器启动后报脚本缺失。卸载即删这两个文件。 |
| **杀软误报可能** | 触发器会 `WriteProcessMemory` 到子进程，这是注入行为的通用特征；虽不落盘任何 DLL，仍可能被启发式判为可疑。行为可由日志（`%TEMP%\HoshiMemoTrigger.log`）完整审计：5 处补丁、共 15 个字节。 |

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
| 修复前：SD 裁切 | 把 `Memoria.exe` 换回 `backup/cn/Memoria.exe`，并移走 `scn.hcb` | 客户区 800×600（`GetClientRect`），HD 标题图只显示左上角 |
| 修复前：HD 中文错位 | 保留补丁，跑 `script/apply_hd_assets.py --restore` 把素材退回 SD | 客户区 1920×1080，立绘缩在左上角、比例异常 |
| 修复后 | `script/patch_ctl.py install` + `script/apply_hd_assets.py --apply` | 客户区 1920×1080，中文可读，立绘位置比例正常 |

客观断言（不需要人眼判读）：
- **客户区尺寸**：`GetClientRect` 应为 `1920×1080`
- **窗口标题**：`GetWindowTextW` 应为 `星空的记忆-Wish upon a shooting star- HD Edition`
- **稳定性**：`python script/soak_test.py 400` → `resource/evidence/soak_last.json` 记录 `dialogs: []`、`process_alive_at_end: true`、`client_size: [1920,1080]`
- **素材是否 HD**：`CHR_夢_幼少` 的 hzc1 头部宽高应为 `1158×1723`（SD 是 `644×958`）

