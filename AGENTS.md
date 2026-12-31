# 星空的记忆 简中 HD 移植补丁 · 工程约定

## 项目目的

让 Steam 版《星空的记忆 -Wish upon a shooting star HD-》（appid 715580）的**简体中文语言环境** 在 **HD 引擎 + 1920×1080** 下正常游玩：中文可读、UI 对齐、不再 800×600 裁切，并且**素材全部使用原生 HD**。

交付分两层，彼此独立：

- **二进制层（新增 2 个文件，不改官方文件）**：`Memoria.exe` = **32 位触发器** （挂起启动官方 HD 引擎，运行期改 **5 处**等长区段 + 1 个 `.rdata` 数据点；存在 `plugin/*.plugin.dll` 时提供可选插件宿主）；`scn.hcb` = GBK 中文脚本。核心交付不携带 DLL、不分发系统 DLL、不改 Steam 启动项、不改官方 exe 任何字节。 `HoshiMemo_HD.exe`、`Hoshimemo_HD.hcb`、`Memoria.hcb`、`cursor*.ani` 保持原样。
- **素材层（不新增文件，只替换本机已有图像）**：用本机英文语言环境的原生 HD 素材覆盖简中 depot 的 SD 素材，UI 图形（内嵌文字）不动。零放大，可完整还原。

详见 `doc/05-patch-design.md`。

**不在范围**：非简中语种、剧情译文质量、CG/立绘重绘、OP 字幕。核心不内建文本回跳；扩展功能以用户自备插件提供，核心不携带、不校验、不审核插件。

## 技术背景（结论速查）

细节与证据见 `doc/`：`01-baseline.md`（depot 与文件差异）、`02-hcb-format.md`（容器格式）、 `03-engine-mechanics.md`（脚本选择/编码/素材）、`04-lessons-learned.md`（踩坑）、 `05-patch-design.md`（补丁形态与验收）。

| 项 | 结论 |
|---|---|
| Steam 启动项 | `default = Memoria.exe`、`option1 = HoshiMemoFontFix.exe`；不含 HD 入口 |
| 简中 depot 的 `Memoria.exe` | 2009 SD 构建（548864 B） |
| 英文 depot 的 `Memoria.exe` | 与 `HoshiMemo_HD.exe` **字节完全相同** ⇒ 官方默认本该是 HD |
| HD 引擎选脚本 | `FindFirstFileA("*.hcb")` 取**字典序第一个**；**无 `FindNextFileA`**，不遍历、不回退 |
| 脚本选择 | 触发器把 `*.hcb` 改写成 `scn.hcb`（8 字节等长）⇒ 经触发器读中文，直启 `HoshiMemo_HD.exe` 仍取 `*.hcb` 第一个 `Hoshimemo_HD.hcb`（英文） |
| SD 引擎选脚本 | 硬编码字面量 `Memoria.hcb`（VA `0x45ebc8`），改名无效 |
| 必须改的常量 | `0x4c4df`（代码页 932→936）+ `0x2c62e`（`CreateFontA` charset `0x80`→`0x86`）；缺一不可 |
| 字体枚举 charset | `0x43764`（`EnumFontFamiliesExA` 的 `lfCharSet` `0x80`→`0x86`），只扩大候选集，不影响渲染 |
| 字体枚举过滤 | `0x42f3a` + 数据点 `0x7cf68`：回调只收 `elfScript == 「日本語」` 的族，改 charset 后该条件恒不成立、入表数为 **0**；把比较串换成 `CHINESE_GB2312` 后入表 **61** |
| 字体界面素材 | `graph/opt_023` / `opt_parts`（`1500×885`）/ `opt_sheet1` 带「文本字体设置」那一行，三张必须一起换；另 `graph/opt_011` 补齐首行「效果音音量」缺失的「量」字（见 `doc/05` §1.3）|
| 换字体为何立即生效 | 正文记录用 `0xFFFF` 哨兵读全局 `[G+0x6A6B1C]`；`TextFontSet` 写的就是它。改 `0x45d5ac` 那串日文名无效（只服务 `-1`…`-5` 分支）|
  文件偏移→RVA 换算：`0x4d0df` / `0x2d22e`（触发器按 RVA 定位）|
| 刻意不改 | `0x5b94d`（文件名转换代码页）必须保持 **932**，否则资源名拼错 |
| 字体需换吗 | **不需要**。强制换字体后画面逐像素不变 |
| UI 坐标需适配吗 | **不需要**。CN 脚本已是 HD 坐标基准 |
| 脚本互换 | **禁止**。sysimport 表位置相关，SD 144 项 / HD 148 项，从 index 84 分叉 |
| HD 资源查找 | **无归档优先级、无任何回退**：脚本给路径 → 直接开松散文件，缺了就报错 |
| `graph_bs.bin` 能否当素材源 | **不能**。包内确有 608 张 HD 立绘，但引擎读不到（五组实验验证） |
| 立绘为何错位 | 简中 `graph_bs/` 是 SD 尺寸（宽比中位 1.797 ≈ 1080/600），HD 坐标下缩左上角 |
| 立绘错位是编码引起吗 | **不是**。官方未改 HD 引擎配 SD 立绘同样错位 |
| HD 立绘来源 | 只有英文语言环境；外部中文源没有可用立绘 |
| 素材如何分区 | 立绘 + CG **语言无关可混用**；UI（`menu_*`/`sys_*`/`fc_*_help`/`opt_*_pts`）内嵌文字**不动** |
| 能否代理 DLL | 可代理导入项全是系统组件，需再分发系统 DLL ⇒ **不做** |
| 触发器如何施加补丁 | 挂起子进程 → `NtQueryInformationProcess` 取 PEB → 改 5 处立即数/字节 + 1 个数据点 → 放行 |
| 插件宿主 | 仅当 `<游戏目录>/plugin/*.plugin.dll` 存在：按文件名排序加载，全部 Init 后在主线程调用 PostInit；缺失/失败只记日志；接口见 `doc/06-plugin-host.md` |
| PostInit 挂点 | RVA `0x3F795` 的 `call rel32` -> `0x38D20`；首次命中先恢复原位移再调用 PostInit |
| 脚本区段指纹 | `METADATA.json` 的 `script_regions`：对话 `0x4F43E..0x4FD68`、历史窗口 `0x80279..0x80976`、元数据 `0x467156..0x467972` 的 SHA-256 |
| 脚本层文本回跳 | 已撤回；删除 `build_jump.py`、`scn.hcb.jump` 与 `可选功能-文本回跳/` |
| 触发器为何 32 位 | 与目标同架构（官方 HD 引擎是 i386）；子系统 4.0，msvcrt 依赖 |
| 触发器要驻留吗 | **不要**。Steam 沿进程链跟到子进程，`Game process removed` 报子进程 PID |
| 官方 HD 引擎能否被改 | **不能**。触发器靠它的原始字节做补丁点校验，改过即报错中止 |

## 工程约定

### 1. 文档同步要求

任何结论性修改都必须落到 `doc/`，不能只留在对话里：

| 改动 | 必须更新 |
|---|---|
| depot / 启动项 / 文件级差异 | `doc/01-baseline.md` |
| `.hcb` 容器格式、指令编码 | `doc/02-hcb-format.md` |
| 引擎行为（脚本选择、编码、字体、资源查找、坐标） | `doc/03-engine-mechanics.md` |
| 踩坑与返工教训 | `doc/04-lessons-learned.md` |
| 补丁形态、字节改动表、验收方式 | `doc/05-patch-design.md` |

**文档写法**：只写**当前成立的最新结论**与可复跑步骤；**不写过程叙述，不保留废弃方案**。过程证据放 `tmp/`（不提交），唯一例外是 `doc/04-lessons-learned.md`。 **不保留截图证据**：客观断言用可复跑命令（`GetClientRect`、`GetWindowTextW`、 `soak_test.py` 的记录、素材头部宽高），不用人眼判读的图片。

### 2. 目录与脚本组织

```
include/     插件宿主公开头文件 hoshi_plugin.h
tool/        长期复用的库（hcb 读写、反汇编、路径约定、depot 基线）
             + 触发器 C 源码 trigger.c
             + 宿主 stub C 源码 plugin_stub.c / 布局 plugin_stub.h / 链接脚本 plugin_stub.ld
             + hcb2lua/  hcb 反编译器的构建产物（见该目录 README）
script/      项目流程脚本（生成/安装/校验/稳定性）
payload/     补丁包内容（Memoria.exe 触发器 + scn.hcb + METADATA.json）
resource/    可复用的数据产物（基线差异清单、证据记录）
examples/    插件示例（只放源码与构建命令，不放二进制）
tests/       selftest 测试桩 DLL（不进发布物）
doc/         自包含的技术文档
backup/      改动游戏目录前的原始文件备份（不进版本控制）
tmp/         解包、一次性脚本、实验产物（不进版本控制）
VERSION      补丁分发版本号，唯一来源（触发器版本见 `build_trigger.py` 的 `TRIGGER_VERSION`）
```

- 路径统一走 `tool/paths.py`，不要硬编码盘符。解析顺序：环境变量 `HOSHIMEMO_GAME_DIR` / `HOSHIMEMO_GAME_DIR_EN` / `HOSHIMEMO_ENGINES` → 工程根的 `paths.local.json` → 报错并提示怎么配
- Python 脚本用 `python` 执行（禁止 `python3`），不写 shebang
- **一次性/探测脚本用后移入 `tmp/`**，不留在 `script/`

关键脚本：

| 脚本 | 作用 |
|---|---|
| `script/build_trigger.py` | 校验官方 HD 引擎补丁点与 PostInit 挂点 + 编译宿主 stub 并生成 `tool/plugin_stub_blob.h` + 编译 32 位触发器到 `payload/Memoria.exe`，刷新 `METADATA.json`（含 `script_regions`；`--check` 只校验）|
| `script/patch_ctl.py` | 二进制层 install / uninstall / status / verify（`--with-assets` 连素材层一起）|
| `script/apply_hd_assets.py` | 素材层**构建期**工具：按 `asset_source_map.json` 从各源取图，导出 `payload/assets/` 或直接装机（`--plan` / `--export` / `--apply` / `--apply-from-payload` / `--restore`，`--baseline cn\|en`）|
| `script/make_release.py` | 由 `payload/assets/` 打 `release/<基线>/asset/`（镜像游戏目录）+ `version/<版本>/METADATA.json`；版本取根 `VERSION`（`--baseline` / `--version` / `--7z`）。元数据包含 `script_regions` |
| `script/selftest.py` | **一键复跑全部关键断言**，审计入口；rc=0 即全绿（含临时目录插件宿主测试）|
| `script/soak_test.py` | 稳定性验收：连续推进 N 次，弹窗原文/客户区/存活写入 `resource/evidence/soak_last.json` |
| `script/verify_restore.py` | 区分官方原始 / 已安装补丁 / 有实验残留 |
| `script/verify_assets_integrity.py` | 校验素材层产物：magic / 通道数 / zlib / `0x24` 必须为 0 |
| `script/fix_script_spte.py` | 从 `resource/source/cn_script_orig.hcb` 生成 `payload/scn.hcb`，并修正官方脚本「冬私服吹出」被写成夏私服的 2 处 selector |
| `script/fix_opt_help.py` | 等长修正 `payload/scn.hcb` 设置页 P2 角色文本颜色设置 3 处 HELP 图引用（`opt_102` → `opt_101`）|
| `script/analyze_sprites.py` | 用 `tool/hcb2lua/` 把 EN 脚本反编译成 Lua，静态提取立绘调用数据（`--write` 刷新 `resource/baseline/sprite_roles.json` / `sprite_requests.json`）|

**按需工具，不进构建流程**：`script/verify_doc_claims.py` 复跑 doc/ 里引用的数字。文档中的数字是某一时刻的快照，会随素材选择变化，**不作为构建或验收的门禁**——构建与验收只看 `selftest.py`。想核对文档时手工跑它。

### 2.1 本机配置不入库

受控文件（`README.md`、`AGENTS.md`、`doc/`、脚本注释与示例）里，凡涉及本机取值一律用占位符：`<游戏目录>` / `<英文语言环境>` / `<外部中文源>` / `<环境名>`。

实际取值（绝对路径、conda 环境名、包版本）只记在**不入库**的 `AGENTS.local.md` 与 `paths.local.json`（`*.local.*` 已 gitignore）。

项目外的参考资产（外部中文源、攻略资料）**放在补丁目录之外**，只读引用，不纳入版本控制，也不复制进来。

需要反汇编时从 `tool/disasm.py` 导入，不要直接 `from capstone import …`。

### 3. 校验和来源

**不在脚本或文档里硬编码哈希。** `payload/METADATA.json` 由 `build_trigger.py` 生成并随 payload 分发，记录：触发器哈希、**目标 exe 的期望哈希**、每处补丁的 RVA/文件偏移与原值/新值、payload 内每个文件的大小与 SHA-256。安装与校验脚本一律从它读取。

### 4. 实验安全规则

1. 动手前确认要改的文件在基线里有备份（`backup/cn` / `backup/en`，`tool/depot.py` 统一取用）
2. **每次实验都从基线重新拷贝再改**，不在上次产物上叠加
3. 覆盖被占用文件前先 `taskkill` 对应进程（HD 引擎有单实例锁，残留进程会让新进程秒退）
4. 实验后立即还原，并逐个比对 SHA-256
5. 临时投放的文件必须显式删除并复查目录
6. 素材层备份必须与安装动作同源：装机走 `patch_ctl.py install` + `apply_hd_assets.py --apply-from-payload`，后者在覆盖前自动留底到 `backup/asset_restore/<基线>/`。**不要手工 `cp` 覆盖松散素材**——`backup/cn/` 不含 `graph/`、`graph_bs/`，手工覆盖后只能靠 Steam「验证文件完整性」重下才能退回
7. **测量前先做对照实验**：任何"引擎读了什么"的观测（如 atime）都要先证明观测手段本身不产生假阳性

### 5. 改字节的规则

- 改立即数前先打印目标位置前后 16 字节，确认指令边界
- `push imm32` 的立即数在**操作码后一字节**（`0x5b94c` 是 `0x68`，代码页在 `0x5b94d`）
- 改动只用**等长替换**（`jmp`/`call` 参数是绝对文件偏移，长度变化无法安全重定位）
- 反汇编确认是指令还是数据，再决定能否改/清
- 往节尾空白区写数据必须同时扩 `VirtualSize`，否则加载器只填零、不读文件内容

## 技术栈

- **语言**：Python（构建/校验脚本）+ C（触发器与插件宿主 stub）
- **编码**：Shift-JIS（脚本内资源名）、GBK（中文脚本正文）、UTF-8（文档）
- **脚本容器**：`.hcb`（u32 code_size + 指令流 + header，详见 `doc/02-hcb-format.md`）
- **图像容器**：`hzc1`（magic + u32 解压字节数 + 宽高 + zlib 流）
- **补丁方式**：等长字节替换；核心交付不携带 DLL，改动施加在内存（触发器），不落盘改官方文件；可选插件为 `plugin/*.plugin.dll`
- **触发器工具链**：i686 mingw-w64（msvcrt 版），装在 conda 环境内 `mingw/x86/`

> 本项目需要真正的 i686 目标工具链。x86_64 的 `-m32` 不能替代：
> `dlltool -m i386` 会产出错误的 amd64 哨兵成员，`ld` 直接拒绝整份归档。
> 实数踩坑见 `doc/04-lessons-learned.md`。

## 参考文档

| 主题 | 参考 |
|---|---|
| 引擎知识 | [akerou/fvp](https://github.com/akerou/fvp)、[xmoezzz/rfvp](https://github.com/xmoezzz/rfvp) |
| 工程结构 / 文档体系 | `../../If_My_Heart_Had_Wings_Flight_Diary/If_My_Heart_Had_Wings_Flight_Diary_Content_Restoration_Patch/` |
| hook 型补丁架构 | `../../MashiroiroSymphonyFHD/` |
| 触发器架构参考（同为启动器，但它走 DLL 注入） | `../../Aoi_Tori/` |
