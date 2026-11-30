# 05 · 补丁设计与验收

> 本文是最终交付形态的权威说明。引擎机制的推导过程见 `03-engine-mechanics.md`，
> 踩过的坑见 `04-lessons-learned.md`。

## 1. 交付物

分两层：**二进制层（新增 2 个文件）**与**素材层（不新增文件，只替换本机已有图像）**。

### 1.1 二进制层 —— `payload/` 只有 2 个文件

| 文件 | 大小 | 性质 |
|---|---|---|
| `Memoria.exe` | 625664 B | 官方 HD 引擎 + **2 处**等长字节补丁 |
| `.cn.hcb` | 4787586 B | GBK 简体中文脚本（第三方 CN 脚本 + 2 处 selector 拼写修正，见 `doc/03` §4.4.4） |

**不需要任何 DLL**，不分发任何系统 DLL，不修改 Steam 启动项。

- `HoshiMemo_HD.exe`、`Hoshimemo_HD.hcb`、`Memoria.hcb`、`cursor*.ani`
  全部保持原样（`script/selftest.py` 断言其 SHA-256 未变）。
- 安装 = 复制这 2 个文件；卸载 = 删除这 2 个文件，或 Steam「验证文件完整性」。
- **脚本用前导点命名 `.cn.hcb`**，靠 `FindFirstFileA("*.hcb")` 的字典序抢先
  （`.` = 0x2E 排在所有字母前），因此**不需要改 exe 的脚本选择逻辑**。
  机制与实验见 `doc/03` §2。

### 1.2 素材层 —— 用本机英文 depot 的 HD 素材覆盖 SD 版（零放大）

简中 depot 是「SD/HD 混装」：背景/事件已是 HD，但 `graph_bs/`（立绘）
与 `graph/` 的 CG 层仍是 SD。HD 引擎按 HD 坐标绘制，SD 立绘就会缩在左上角。

立绘与 CG 是纯画面、**与语言无关**，两个 depot 是同一批美术的不同分辨率版本；
而 UI 图形内嵌了该语言文字，**不能混用**。

| 类别 | 判据 | 数量 | 处理 |
|---|---|---|---|
| 立绘·同名 | 英文有同名 | 608 | 复制英文原生 HD |
| 立绘·变体 | 英文无同名，但去掉变体后缀的 **base** 存在 | 108 | 复制 base 对应的英文原生 HD |
| 语言无关 CG | `graph/` 里 `cut_` / `a_cg_` / `a_snd_` / `a_bu_` / `eyecatch*` / `a_mem_` / `a_sndt_` | 30 | 复制英文原生 HD |
| UI 图形 | `graph/` 其余 | 827 | **不动**（内嵌简中文字） |

**全部为原生 HD 字节，无一个放大品。** 约 637 MB，全部读自本机已安装的英文 depot。
**不进 `payload/`、不分发任何文件**；脚本先把原文件备份到 `backup/asset_restore/`
（748 个），`--restore` 可完整还原。素材层与 exe 补丁相互独立，可分开做。

映射判据与数据见 `doc/03` §4.4。

### 1.3 与目标描述的差异（在 doc 记录）

1. **素材层**：目标 Constraints 原写「其它官方文件一律不动」。素材层经批准后新增，
   它不新增文件、不分发文件。
2. **补丁处数**：目标写「6 处」，实际 **2 处**。`0x5b94d`（文件名转换代码页）
   经实机验证必须保持 932；脚本选择改用前导点命名，无需改 exe。
3. **可复现校验和**：目标写的旧值与当前产物不同；当前值以
   `payload/METADATA.json` 为准，不在文档里硬编码。

## 2. 为什么必须替换 `Memoria.exe`

三个事实叠加，结论是唯一解：

1. **Steam 启动项按文件名启动 `Memoria.exe`**，且简中 depot 的启动项不可改。
2. 简中 depot 的 `Memoria.exe` 是 **2009 年 SD 构建**（548864 B），
   而英文 depot 的 `Memoria.exe` **与 `HoshiMemo_HD.exe` 字节完全相同**
   （都是 `81a156e0…a687bb`）——说明官方原本就是「`Memoria.exe` = HD 引擎」，
   简中 depot 把它降级才是异常。
3. 编码常量是 exe 内的**硬编码立即数**，纯数据无法改变（`03` §3.4）。

因此：**把 `Memoria.exe` 换成打过补丁的官方 HD 引擎**，既恢复官方本意，
又不需要碰启动项。

### Steam 集成不受影响
- 两个 exe 都**没有** `steam_api.dll` / `SteamAPI_Init` 导入（无成就 API 调用）
- Steam 时长统计针对「它启动的进程」，与 exe 内容无关
- 云存档按 appid 同步 `save/` 目录，与 exe 文件名无关

## 3. 2 处字节补丁

全部是**等长替换**，不改变任何指令长度，因此不需要修正重定位表。

| # | 文件偏移 | 原值 → 新值 | 作用 |
|---|---|---|---|
| 1 | `0x4c4df` | `a4` → `a8` | 内部代码页 getter `mov eax,0x3a4` → `0x3a8`（**文本字符切分走这条**）|
| 2 | `0x2c62e` | `80` → `86` | `CreateFontA` charset `SHIFTJIS_CHARSET` → `GB2312_CHARSET` |

### 3.1 为什么这两处缺一不可

引擎的文本渲染不走 `MultiByteToWideChar`，而是按 **Shift-JIS 前导字节规则**
切分字节后逐字调 `GetGlyphOutlineA`。GBK 汉字首字节大量落在 `0xA1-0xDF`
（SJIS 的单字节半角片假名区），于是被拆成两个无效字节 → 满屏 `?`。

A/B 四变体实验（详见 `doc/03` §3.2）证明两处缺一不可：

| 变体 | 改动 | 结果 |
|---|---|---|
| R | 只换脚本（前导点） | CP932 乱码 |
| A | 只改 charset `0x86` | 乱码 |
| B | 只改 getter `0x3a8` | 乱码 |
| **C** | **charset + getter** | **中文正常** |

修好第 2 处后，`GetGlyphOutlineA` 收到的字符码从 `00a1 / 00be / 00b9 …`（单字节）
变成 `b0df / b5c4 / b2a3 …`（标准 GBK 双字节）。字体**不需要**替换。

### 3.2 不再需要的三处（曾计划改动，已废弃）

早期方案打算把 `FindFirstFileA("*.hcb")` 改成 `FindFirstFileA("patch*.hcb")`，
需要三处配合：

| 曾计划 | 偏移 | 作用 |
|---|---|---|
| pattern 指针 | `0x382f1` | `push 0x45dbb4` → 指向新字符串 |
| 写入 pattern | `0x7cf68` | 在 `.rdata` 尾部写 `patch*.hcb` |
| 扩 VirtualSize | `0x228` | `0x2155a` → `0x21600`，否则那 16 字节不被加载 |

**改用前导点 `.cn.hcb` 后这三处全部不需要**：引擎只调 `FindFirstFileA`
（无 `FindNextFileA`），取字典序第一个匹配；`.` = 0x2E 排在所有字母之前，
所以 `.cn.hcb` 必然先被命中。`[实测]` 端到端验证：未打任何 pattern 补丁的
官方 HD 引擎 + 只放 `.cn.hcb` → 标题 GBK 中文、客户区 1920×1080、正文中文正常。

取舍：`.` 开头文件在资源管理器里默认不可见、易被清理工具删除。
这是为「补丁面最小」付出的代价，机制与对照见 `doc/03` §2.4。

### 3.3 刻意不改的一处：`0x5b94d` 必须保持 932

`0x5b94d` 是文件名 / 资源路径转换的 `MultiByteToWideChar` 代码页（`0x68` 是操作码，
立即数在其后一字节）。脚本里的资源名一律是 SJIS 字节（**官方中文 SD 版也如此**），
改成 936 会让引擎按 GBK 解释这些字节，拼出磁盘上不存在的文件名 →
转场时报「打开 `graph_bs/CHR_夢_幼少` 失败」。

早期版本曾打过这一处，经实机验证回退。这与第 1 处并不矛盾：
官方中文 SD 的 `Memoria.exe` 正是这样分工——内部 getter = 936（文本），
文件名转换仍是 932。见 `doc/03` §3.2。

## 4. 校验与复现

```powershell
# 一键跑全部关键断言（审计入口，rc=0 即全绿）
python script/selftest.py

# 或分开跑
python script/patch_exe.py --apply          # 由官方 HD 引擎生成 exe，并刷新 payload/METADATA.json
python script/patch_ctl.py install --with-assets   # 二进制层 + 素材层
python script/patch_ctl.py verify           # 补丁校验和 + 官方文件未变 + 脚本选择 + 无 DLL
python script/soak_test.py 400              # 稳定性记录 -> resource/evidence/soak_last.json
python script/patch_ctl.py uninstall --with-assets  # 卸载并还原素材
```

校验和**不在任何脚本或文档里硬编码**：`payload/METADATA.json` 记录补丁源哈希、
每处补丁的偏移与原值/新值、payload 内每个文件的大小与 SHA-256，
`patch_ctl.py` 与 `selftest.py` 一律从它读取。官方文件未改动的判定是
「与 `backup/original/` 逐字节比对」。

`patch_ctl.py verify` 断言：

1. `Memoria.exe` 与 `.cn.hcb` 校验和符合 METADATA
2. 官方文件（`HoshiMemo_HD.exe` / `Hoshimemo_HD.hcb` / `Memoria.hcb` / `cursor*.ani`）
   与 `backup/original/` 一致
3. 脚本选择：`.cn.hcb` 是字典序第一个
4. UI 素材仍是简中原尺寸（`fc_load_help` 75×17、`menu_bg` 339×108、`sys_load_M` 556×16）
5. 游戏目录内没有本补丁引入的 DLL

## 5. 已知限制

| 项目 | 说明 |
|---|---|
| **窗口置顶** | HD 引擎固有行为（官方 `HoshiMemo_HD.exe` 未打补丁也是 `WS_EX_TOPMOST`，exstyle `0x8`），非本补丁引入。 |
| **Backlog 等 UI 上的日文标签** | 引擎内绘制、未本地化的日文原文，不影响阅读。 |
| **脚本线性解析** | `.cn.hcb` 在 `0x113f` 处有非标准结构，`tool/hcb.py` 的线性扫描会失败；对其改动只能用字节模式定位（`script/fix_script_spte.py` 即按 selector 字节形态搜索）。 |
| **R18 内容** | 不在本次范围。 |
| **Steam 验证完整性** | 会把 `Memoria.exe` 还原成官方 SD 构建，需重新 `install`。素材层若被还原，用 `install --with-assets` 一步补齐。 |
| **素材层需要英文语言环境** | 约 637 MB 的 HD 立绘/CG 从 `<英文语言环境>` 读，不在 payload 里。没装英文版时只能建 exe 层，立绘会继续错位。 |
| **`.cn.hcb` 在资源管理器不可见** | 前导点命名是为「补丁面最小」付出的代价；卸载即删该文件。 |

## 6. 修复前后对比

| | 修复前 | 修复后 |
|---|---|---|
| 引擎 | Steam → `Memoria.exe` = SD 2009 构建 | Steam → `Memoria.exe` = HD 引擎 |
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
- **稳定性**：`python script/soak_test.py 400` → `resource/evidence/soak_last.json`
  记录 `dialogs: []`、`process_alive_at_end: true`、`client_size: [1920,1080]`
- **素材是否 HD**：`CHR_夢_幼少` 的 hzc1 头部宽高应为 `1158×1723`（SD 是 `644×958`）

