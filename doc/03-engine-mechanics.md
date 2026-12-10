# 03 · FVP 引擎机制（Steam 版《星空的记忆》）

> 结论均来自静态反汇编与真机复跑，可用 `tool/disasm.py`、`tool/pe.py` 复核。

## 1. 启动链路

| 环节 | 事实 | 验证 |
|---|---|---|
| Steam 启动项 `default` | `Memoria.exe` | `appcache/appinfo.vdf` 中 appid 715580 的 `config.launch.default` |
| Steam 启动项 `option1` | `HoshiMemoFontFix.exe` | 同上 `option1` |
| 简中 depot 的 `Memoria.exe` | 2009 SD 构建（548864 B，FileVersion 1.0.0.2） | PE 版本资源 + `TimeDateStamp 1236200155` |
| 英文 depot 的 `Memoria.exe` | **与 `HoshiMemo_HD.exe` 字节完全相同**（625664 B，1.0.0.95） | 两文件 SHA-256 都是 `81a156e0…a687bb` |

⇒ 官方本来是「默认启动项 = HD 引擎」，简中 depot 把它降级回了 SD 引擎，同时额外投放 `Memoria.hcb` + `graph.bin`（SD 素材）。**这就是「两个版本混在一起」的 depot 层来源。**

### 1.1 Steam 如何跟踪一个「启动器 → 游戏」的两级进程

补丁形态改成触发器后，Steam 看到的启动进程（`Memoria.exe`）会立即退出，真正的游戏是它的子进程（`HoshiMemo_HD.exe`）。Steam 会不会因此判定游戏已结束？

**不会。Steam 的会话跟踪沿进程链跟到子进程。** `<Steam>/logs/console_log.txt` 原文：

```
Game process added  : AppID 715580 "...\Memoria.exe", ProcID 20172   ← 启动的是触发器
Game process removed: AppID 715580 "...\Memoria.exe", ProcID 9068    ← 结束的是子进程
GameOverlay: started 'gameoverlayui64.exe' for game process 9068
```

注意 `removed` 那一行的 PID 是 **9068（子进程）**，不是 20172（触发器）。路径字符串仍写 `Memoria.exe`（Steam 记的是它当初启动的那个），但 PID 跟着子进程。

反向验证（可复跑）：
| 操作 | Steam 日志反应 |
|---|---|
| `taskkill` 掉触发器（父） | **无任何反应**，Overlay 仍在游戏上 |
| `taskkill` 掉 HD 引擎（子） | 出现 `Game process removed` |

模块枚举也证实 Steam 向两个进程都注入了 overlay：触发器（64 位或 32 位）拿到 `gameoverlayrenderer64.dll` / `gameoverlayrenderer.dll`，引擎拿到 32 位那份。

⇒ 触发器**不需要驻留**，放行后即可退出。

## 2. 脚本（`.hcb`）的选择规则

### 2.1 SD 引擎（`Memoria.exe`）

**硬编码字面量 `Memoria.hcb`**（`.rdata` 文件偏移 `0x5ebc8`，VA `0x45ebc8`）。引用点：文件偏移 `0x29fb`、`0x37731`、`0x5c070`。其中 `0x4029f8` 是 `mov dword ptr [edi+0x18], 0x45ebc8`（初始化默认脚本名）， `0x437730` 是 `push 0x45ebc8` 后调 `CreateFileA`。

⇒ SD 引擎**只认 `Memoria.hcb`**，改名无效。这是 SD 的规则，与 HD 无关。

### 2.2 HD 引擎（`HoshiMemo_HD.exe`）：`FindFirstFileA("*.hcb")` 取第一个

HD 引擎的 `.rdata` 里**没有**任何具体脚本名（没有 `Hoshimemo_HD.hcb` 字面量），只有一个通配符：
| 项 | 值 |
|---|---|
| `*.hcb` 字面量 | 文件偏移 `0x5c5b4`，VA `0x45dbb4` |
| 引用它的指令 | 文件偏移 `0x382f1`（`push` 立即数） |
| 目录扫描 API | `FindFirstFileA`（IAT RVA `0x5d0bc`） |
| 是否循环 | **没有 `FindNextFileA`**（导入表里不存在） |

⇒ **只取目录里第一个匹配 `*.hcb` 的文件，不遍历、不排序、不回退。** 没有「指定文件名」，也没有「第二个候选」。

### 2.3 优先级 = 文件系统的枚举顺序

因为只取第一个，「谁算第一个」由 NTFS 目录枚举顺序决定：**大小写不敏感的字典序**。

当前游戏目录的实测顺序（`python tool/winsort.py <游戏目录>`）：

```
 0  Hoshimemo_HD.hcb
 1  Memoria.hcb
 2  scn.hcb

FindFirstFileA('*.hcb') -> 'Hoshimemo_HD.hcb'
```

注意第一个是 **`Hoshimemo_HD.hcb`（官方英文 HD 脚本）**，不是 `Memoria.hcb`（`H` = 0x48 < `M` = 0x4d）。

这个顺序是本方案的基础：直启官方 exe 时拿到英文脚本；中文脚本 `scn.hcb`（`s` = 0x73）排在它之后，不会抢先。

### 2.4 本方案：把 `*.hcb` 改写成 `scn.hcb`

触发器在目标进程入口前把 `.rdata` 里的模式串原地改写 8 字节：

```
0x5DBB4  RVA，文件 0x5C5B4，节 .rdata
  原值  "*.hcb\0\0\0"    2A 2E 68 63 62 00 00 00
  新值  "scn.hcb\0"      73 63 6E 2E 68 63 62 00
```

两串等长，不需要扩节，也不需要重定位。改写后两种启动路径自然分流：

| 启动方式 | 引擎看到的 pattern | 加载的脚本 | 结果 |
|---|---|---|---|
| 经 `Memoria.exe`（触发器）| `scn.hcb` | `scn.hcb` | 中文正文 + 中文 UI |
| 直启 `HoshiMemo_HD.exe`（官方原样）| `*.hcb` | `Hoshimemo_HD.hcb` | **英文正文** + 中文 UI |

实测（窗口标题取自 `GetWindowTextW`，客户区取自 `GetClientRect`）：

```
经触发器  → title='星空的记忆-Wish upon a shooting star- HD Edition'          client=1920x1080
直启官方  → title='Hoshizora no Memoria -Wish upon a shooting star- HD Edition'  client=1920x1080
```

不用前导点命名的理由：

1. 前导点的优先级依赖目录里没有别的 `.hcb`；随便丢进一个 `Aaa.hcb` 就会顶掉中文脚本。改 pattern 后是精确匹配，无关文件进不来。
2. 直启即英文原版，不需要用户手动删除或改名中文脚本。
3. `scn.hcb` 是普通文件名，资源管理器可见，卸载时不会漏。

exe 补丁共 **5 处 + 1 个数据点**（2 处编码 + 1 处字体枚举 charset + 1 处枚举过滤 + 1 处目录模式 + 1 处 `.rdata` 写入），全部等长，官方 `HoshiMemo_HD.exe` 落盘字节不变。详见 `doc/05-patch-design.md` §3。

## 3. 文本编码（中文乱码的根因）

### 3.1 脚本不自描述编码
`.hcb` 里的 `pushstring` 是裸字节流，没有编码声明。实际编码：
| 文件 | 字符串数 | 编码 |
|---|---|---|
| `Memoria.hcb` | 55,479 | GBK |
| `Hoshimemo_HD.hcb` | 107,334 | 英文 ASCII 为主，少量 CP932（`M+ 1c` 等） |

### 3.2 解码由 exe 决定

经完整追踪（见 §3.5），**文本解码不走 `MultiByteToWideChar`**，而是 exe 内部的 `GetGlyphOutlineA` 逐字取轮廓路径，字符切分按 Shift-JIS 前导字节规则做。

因此真正需要改的代码页常量是**内部 getter 一处**（`0x4c4df`），配合字体 charset 一处（`0x2c62e`）：
| 文件偏移 | 指令 | 作用 | 本补丁是否改 |
|---|---|---|---|
| `0x4c4df` | `mov eax, 0x3a4` → `0x3a8` | **内部「取当前代码页」getter**，文本字符切分走这条 | **改** |
| `0x2c62e` | `push 0x80` → `push 0x86` | `CreateFontA` charset `SHIFTJIS` → `GB2312` | **改** |
| `0x5b94d` | `push 0x3a4` | 文件名/路径转换的 `MultiByteToWideChar` 实参 | **刻意不改**（见下） |

`0x5b94d` 必须保持 932：脚本里的资源名一律是 SJIS 字节（官方中文 SD 版也如此），改成 936 会让引擎按 GBK 解释这些字节，拼出磁盘上不存在的文件名 → 转场报「打开 `graph_bs/CHR_夢_幼少` 失败」。官方中文 SD 的分工正是「内部 getter = 936（文本）/ 文件名转换 = 932」。

#### 影响面边界（四个变体的 A/B）

为确认这两处常量到底影响什么，做了单变量 A/B（保持脚本注册名不变）：
| 变体 | 改动 | 正文显示 |
|---|---|---|
| R | 只改脚本注册名 | `ホィハマ…` CP932 乱码 |
| A | 只改 charset `0x86` | 乱码 |
| B | 只改 getter `0x3a8` | `メイカン…` 仍是 CP932 乱码 |
| C | charset + getter | **中文正常** |

⇒ 两处**缺一不可**，且合起来即已充分 —— 编码侧没有第三处冗余常量。

编码改动的作用面仅限「字节↔字符码」的解析与字体字符集，**不触及数值**：脚本里的坐标是 `pushint16`／`pushint32` 的二进制立即数，不经过任何代码页转换，因此坐标不可能被编码补丁破坏（立绘位置异常另有原因，见 §4.3）。

第二处是从 `<日版汉化参考>/Hoshimemo_HD_GBK.exe` 与原版逐字节 diff 得出的：那个能正常显示中文的 exe 把 `0x4c4de` 的 `mov eax,0x3a4` 换成了 `call [GetACP]`。

```
0x0045c541  push 0x100
0x0045c546  push eax
0x0045c547  push -1
0x0045c549  push ecx
0x0045c54a  push 0
0x0045c54c  push 0x3a4          ; <- 932 = Shift-JIS（文件名转换用）
0x0045c551  call [0x45d064]     ; MultiByteToWideChar
```

### 3.3 字体 charset：两个 `push 0x80` 各管一段

引擎里与字体字符集相关的硬编码立即数有**两处**，作用面完全不同，不可混为一谈。

#### 两个 API 各只有一个调用点

| API | IAT | 调用点数 | 调用点 |
|---|---|---|---|
| `GDI32!CreateFontA` | `0x45d014` | **1** | `0x42d24d` |
| `GDI32!EnumFontFamiliesExA` | `0x45d040` | **1** | `0x443c0d` |

后者包在 `0x443bc0` 里，而 `0x443bc0` 本身也只有一个调用点（`0x44436a`）。

#### 两处 `push 0x80` 的身份

| 文件偏移 | VA | 立即数所在位置 | 所属 API | 作用面 |
|---|---|---|---|---|
| `0x2c62e` | `0x42d22e` | `push` 的立即数 | `CreateFontA` 的 `lfCharSet` | 文本渲染的字体对象 |
| `0x43764` | `0x444364` | `push` 的立即数 | `EnumFontFamiliesExA` 的 `lfCharSet` | 字体名表的候选集 |

两处都是 `68 80 00 00 00` = `push 0x80`，操作码 `0x68` 在 VA 前一字节（`0x42d22d` / `0x444363`），立即数在**操作码后一字节**——与 `AGENTS.md`「改字节的规则」那条一致。「改字节的规则」那条一致。

`0x444363` 处的指令流：

```asm
0x00444363  68 80 00 00 00   push 0x80          ; ← 立即数在 0x444364
0x00444368  8b cf            mov  ecx, edi
0x0044436a  e8 51 f8 ff ff   call 0x443bc0      ; EnumFontFamiliesExA 包装
```

`0x443bc0` 函数体确认它就是字体枚举：

```asm
0x00443bd4  call dword ptr [0x45d210]   ; USER32!GetDC
0x00443be5  call 0x447b70               ; 初始化 LOGFONTA
0x00443bff  mov  byte ptr [esp+0x33], cl    ; lfCharSet 来自参数
0x00443c0d  call dword ptr [0x45d040]   ; GDI32!EnumFontFamiliesExA
0x00443c16  call dword ptr [0x45d1fc]   ; USER32!ReleaseDC
```

#### `EnumFontFamiliesExA` 的 charset 决定的是什么

它**不参与文本渲染**——`GetGlyphOutlineA` 直接用字符码取轮廓，不看 charset。它决定的是**候选字体族的集合**，而这个集合还要再过一道硬编码过滤，那道过滤才是「选择器里有没有条目」的真正开关（§3.4）。

所以两处 charset 必须一起改，且比分两步走：

1. `0x43764` 改成 `0x86` → 候选集从 61 个 SHIFTJIS 族变成 109 个 GB2312 族
2. 但过滤条件 `strcmp(elfScript, "日本語")` 在 `0x86` 下恒不成立 → 入表数仍是 **0**
3. 补上 §3.4 那处补丁 → 入表数变成 **61**


### 3.4 字体枚举：回调只收 elfScript == 「日本語」的字体族

`0x443bc0` 的枚举最终由回调 `sub_443B20` 逐族过滤。除了 `TRUETYPE_FONTTYPE`和排除 `@` 前缀，还有一条硬编码判断（`0x443B39`）：

```asm
443b39  mov  ecx, offset byte_45E560   ; "日本語"（SJIS 93 FA 96 7B 8C EA）
443b3e  add  eax, 9Ch                  ; eax -> elfScript
443b43  mov  dl, [eax]                 ; strcmp(elfScript, "日本語")
...
443b63  sbb  eax, eax                  ; 不相等 -> eax = 1
443b6a  jnz  short loc_443BAB          ; 跳过该字体，不收进名表
```

`elfScript` 是 GDI 报的书写系统名。原版 `lfCharSet = 0x80` 时它正好是「日本語」，所以正常；改成 `0x86` 后 GDI 报 `CHINESE_GB2312`，条件**恒不成立**。

客观实测（`EnumFontFamiliesExA` + 与回调完全相同的过滤条件，可复跑）：

| `lfCharSet` | TRUETYPE 族数 | 排除 `@` 后 | 再排除 script 不等 | **最终入表** |
|---|---|---|---|---|
| `0x80` | 61 | 37 | 37 | **0** |
| `0x86` | 109 | 61 | 61 | **0** |

也就是说，**改了 charset 之后字体名表是空的**，`TextFontCount()` 返回 0，设置菜单的字体选择器里一个条目都没有。

`0x86` 下 61 个候选字的 `elfScript` 只有一种取值（`CHINESE_GB2312`），所以把比较串换成它即可让条件恒成立。

#### 补丁：`0x42F3A`（4 字节等长）

```
60 E5 45 00  →  68 E5 47 00
```

改的是 `mov ecx, imm32` 的立即数（`0x443B39` 操作码后一字节），指向新串 `"CHINESE_GB2312"`；新串写进 `.rdata` 尾部零填充区`0x47E568`（152 字节全零、无任何引用），不扩节、不重定位。

效果：字体名表 `n = 0 → 61`，选择器立刻有内容。

> 为什么不直接改 `0x45E560` 处的字符串：`日本語` 是 6 字节，
> `CHINESE_GB2312` 是 15 字节，原地放不下；而该串后面紧邻别的字符串，
> 扩写要挪动整片 `.rdata`。改立即数只需 4 字节。

### 3.5 纯数据方案在 HD 上渲染中文失败
用**未修改的原版 `HoshiMemo_HD.exe`** + 一份只换了文本编码、没动 exe 常量表的中文脚本启动：
- 能进 HD 主菜单，`client 1920×1080`，标题被改成 SJIS 乱码 `惎嬻偺儊儌儕傾`
- 能进正文，但台词显示为 `ヒロヤホ㌢チスミケデサモケロウロオ。` —— 典型的「GBK 字节按 CP932 解」结果

⇒ **仅靠数据文件不可能让 HD 引擎渲染中文**，必须改 exe 的代码页/charset 常量。

### 3.6 根因：引擎按 SJIS 前导字节规则切分字符

用代理 DLL 钩 `GetGlyphOutlineA` 记录引擎真正送进 GDI 的字符码，得到决定性证据：
```
（修好代码页之前）
GGO ch=00a1  ch=00be  ch=00b9  ch=00dc  ch=00c8  ch=00c7  ch=00b7  …
（修好之后）
GGO ch=b0df  ch=b5c4  ch=b2a3  ch=c1a7  ch=d2bb  ch=d1f9  ch=d5e2 …   ← 标准 GBK 双字节
```

`0xA1-0xDF` 在 Shift-JIS 里是**单字节半角片假名区**。GBK 汉字首字节大量落在这个区间（而 GBK 真实前导字节是 `0x81-0xFE`），于是被引擎当成单字节切开—— 两个无效字节拼不出字形，就成了满屏 `?`。

⇒ 这就是「有些汉字能显、其余全是 `?`」的真正原因（能显的是首字节不在 `0xA1-0xDF` 的字）。

### 3.7 最终补丁集

共 **4 处**常量 + 1 处数据写入，全部等长：

| 文件偏移 | RVA | 原值 → 新值 | 作用 |
|---|---|---|---|
| `0x4c4df` | `0x4d0df` | `0xa4` → `0xa8` | `?getSystemCP@@YAHH@Z` 在 `esi == -3` 时返回的代码页，932 → 936 |
| `0x2c62e` | `0x2d22e` | `0x80` → `0x86` | `CreateFontA` 的 charset，SJIS → GB2312（文本渲染）|
| `0x43764` | `0x44364` | `0x80` → `0x86` | `EnumFontFamiliesExA` 的 `lfCharSet`（字体枚举）|
| `0x42f3a` | `0x43b3a` | `60 e5 45 00` → `68 e5 47 00` | 字体枚举回调的比较串改指向 `CHINESE_GB2312`（§3.4）|
| `0x7cf68` | `0x7e568` | 全零区 → `"CHINESE_GB2312 "` | 上一条要用的新比较串 |

前三处的关系：前两处缺一不可（§3.2 的 A/B/C/D 四变体实验）；第三处单独改没有意义——它把 `lfCharSet` 改成 `0x86`，而回调那条硬编码比较会让字体名表变成空的（§3.4），必须配合第四处一起改，选择器才有条目。

`0x5b94d`（文件名代码页）**必须保持 932**：脚本资源名是 SJIS 字节，改成 936 会拼出不存在的文件名。详见 `doc/05-patch-design.md` §3。

字体文件不需要替换：系统字体 fallback 已足够，强制换字体后画面逐像素不变。换字体只在内存里改全局字体名并置 dirty，不落盘、不改官方文件（见 §4.4）。

#### 官方中文 SD 版用的就是这两处

`backup/cn/Memoria.exe`（CN SD，548864 B）里：

| 项 | CN SD 官方 | 本补丁（HD）|
|---|---|---|
| `getSystemCP` 返回值 | `mov eax, 0x3a8` @ `0x447613` | `mov eax, 0x3a8` @ `0x44d0de` |
| 用途 | 喂给 `_setmbcp`（CRT 多字节代码页）| 同 |
| 路径转换代码页 | `push 0x3a4` @ `0x456792`（硬编码 CP932）| `push 0x3a4` @ `0x45c54c` |

⇒ **官方中文版的做法与本补丁完全一致**：文本走 936，文件名/路径始终走 932。本补丁不是发明新机制，而是把这套官方已用的组合移植到 HD 引擎上。

差异：CN SD 用 `lstrcmpA`（14 处调用），HD 用 `lstrcmpiA`（2 处）。对 SJIS 数据实测两者逆序数相同，大小写敏感与否不影响结果。


### 3.8 字体选择器与字体切换

#### 3.8.1 选择器是脚本原生的

设置菜单里的字体下拉列表（列表、上下滚动、逐项文字、确认）**全部由`scn.hcb` 自己绘制**，不是补丁新增的。它依赖两个前提：

1. 界面素材在（`graph/opt_023`、`graph/opt_parts`、`graph/opt_sheet1`，见 `doc/05` §1.3）
2. `TextFontCount()` 返回非零 —— 也就是 §3.4 那处补丁

素材缺失时这一行不存在；枚举为空时这一行在但列表是空的。两者都补齐后，界面即可正常使用。

#### 3.8.2 选中即改正文，不重启

```
选项菜单点选字体
   ↓
TextFontSet(index)          sub_43DBD0，ecx = dword_481368 + 0x45C
   ↓
sub_432C60 写 [G+0x6A6B1C]  全局「当前字体名」
   ↓
正文排版 sub_432B60（0x432C6D）读同一字段
```

正文记录里字体 id 为 `0xFFFF` 的项走这一支（`0x432C6D` 的 `mov eax,[eax+6A6B1Ch]`），所以改这个字段立刻影响正文，不需要重载脚本或重启进程。

同一个 `sub_432B60` 另外两条分支：

| 记录里的 id | 名字来源 |
|---|---|
| `0xFFFF` | 全局字体名 `[G+0x6A6B1C]`（选中的字体）|
| `-1` … `-5` | 静态指针表 `0x47F07C / 0x47F0D0` 的前 4 项（`ＭＳ ゴシック` 等）|
| `>= 0` | 枚举名表 `[G+0x94]` 的第 id 项 |

因此 **改 `0x45D5AC` 那一串日文字体名不会影响正文**：它只服务 `-1`…`-5` 分支（注音、角色名一类），正文用的是 `0xFFFF` 分支。

#### 3.8.3 换字体还要置 dirty

`0x42D1F0` 才是真正调 `CreateFontA` 的地方，而它只在字体槽的 `+0x24`（dirty）非零时才被调用：

```asm
0x432775  cmp  byte ptr [ebp+0x24], 0
0x43277d  je   short loc_43278A     ; 不脏就跳过
0x432781  call sub_42D1F0           ; 重建 HFONT
0x432786  mov  byte ptr [ebp+0x24], 0
```

所以「改全局字体名」和「置槽 dirty」两件事必须一起做，缺一不可。走正常菜单路径时这两步由引擎自己完成；手工改内存才需要自己置位。

#### 3.8.4 字体名的持久化

选中的字体跨启动保留，落点是存档目录下的 `save.bin`。存档目录由引擎拼出（路径串存在 `[G+0x6A7E64]`），不在游戏安装目录：`<文档>/FAVORITE/Hoshizora no Memoria HD/save/save.bin`。

`<文档>` 是 Windows 的「文档」文件夹，属 Known Folder，可被重定向到别的盘符。引擎通过 `SHGetFolderPathA(CSIDL_PERSONAL)` 向系统要这个目录（调用点 `0x4392F5`），`CSIDL_PERSONAL` 即资源管理器左侧的「文档」；脚本侧用同一 API 取，见 `tool/paths.py` 的 `SAVE_DIR`。

`save.bin` 尾部最后一项是当前字体，三段构成：

| 相对偏移 | 类型 | 内容 |
|---|---|---|
| `+0` | `u32` | 字体 id（字体名表下标）|
| `+4` | `u16` | 名字字节数 + 1 |
| `+6` | `n-1` 字节 | 字体名，GBK 编码 |
| `+6+n-1` | `u8` | `0x00` 结束符 |

**决定字体的是名字，id 不参与判断。** 读取时用名字反查名表下标再把 id 写回内存（`0x440FB2` → `0x43D250` → `0x440FCB`），文件里那个 id 只是上一轮写下的残留；改字体只需改名字，`u16` 长度与结束符跟着改对。名字不在名表内时回落内置默认 `ＭＳ ゴシック`。

**从来没有过 `save.bin` 时，落盘的是乱码形态。** 实测（删掉 `save.bin` 后启动一次）：新写入的字体名是 `俵俽 僑僔僢僋`（`ＭＳ ゴシック` 的每个字节被当成 GBK 读了一遍再写回），`id` 记 `0`。界面不看这个 `id`，反查失败后取名表第 0 项——本机是 `Ebrima`。所以「首次安装、没选过字体」时选择器显示的是列表第一项，不是 `ＭＳ ゴシック`；但两者都不影响中文显示（渲染走的是 GDI 的字形回退，见 §3.3）。

#### 3.8.5 启动时读回字体的调用链

界面对象的 `this` 是 `G + 0x45C`（`0x4443D4` 处 `lea ebp,[esi+0x45c]` 后转入 `0x440E60`），所以该函数里的 `[esi+0x6A66C0]` 与正文侧的 `[G+0x6A6B1C]` 是同一个字段（`0x6A66C0 + 0x45C = 0x6A6B1C`）。

启动顺序：`0x440F73` 调 `0x439220` 从 `save.bin` 读字体名 → 取到则按名反查下标写 id（`0x440FB2` → `0x440FCB`），取不到则写内置默认 `ＭＳ ゴシック`（`0x440F87` → `0x440F8E`）。`0x439220` 的读取路径为 `mmioOpenW` 打开 `<存档目录>/save/save.bin` → `mmioRead` 读整块 → `0x439576` 把前 `0x100000` 字节 `memcpy` 到 `[G+0xFDC]`（脚本全局区）→ 取出字体名。

## 4. 资源查找：松散文件优先，失败后回退到 `.bin` 归档

### 4.0 结论

资源定位是**两级尝试**，都在函数 `0x441f60` 内：
```
1. 松散文件：基础目录 + "/" + 脚本给的相对路径（如 graph_bs/CHR_夢_幼少）
2. 失败则回退到归档：拆出目录部分拼 ".bin"，打开该归档，在索引里二分查找
```

**松散文件优先，归档是后备。** 这是引擎原生能力，不需要任何补丁。

### 4.1 `0x441f60` 完整流程（反汇编解出）

```
【1】试松散文件
0x441f92  edx = [全局对象 + 0x6a7e60]        ; 基础目录（游戏安装路径）
0x441fa1  lstrcpyA(buf, 基础目录)
0x441fad  lstrcatA(buf, "/")                 ; 串 "0x45dc18" = "/"
0x441fb6  lstrcatA(buf, 脚本给的名字)         ; → "…\graph_bs/CHR_夢_幼少"
0x441fbe  call 0x45c558                      ; mmioOpenW(buf)
0x441fc6  je 0x441fe1                         ; 打开失败 → 转归档分支
0x441fd6  mmioClose(fd)                       ; 成功也关掉，交给上层重新开

【2】拆路径，拼归档名
0x441fe1  逐字符拷贝到 '/' 为止               ; "graph_bs"
0x442001  lstrcatA(szDir, "0x45e4d4" = ".bin")  ; → "graph_bs.bin"
0x442009  inc esi                             ; 跳过 '/'
0x442013  lstrcpyA(szName, 剩余部分)          ; "CHR_夢_幼少"

【3】在已登记的归档表里线性查
0x442019  cmp [this+0x1188], 0                ; 已登记归档数
0x44203d  lstrcmpiA(条目名, szDir)            ; 逐条比较（大小写不敏感）

【4】未命中 → 按需登记新归档
0x4420ac  edx = count * 0x118                 ; 每条约 0x118 字节
0x4420b2  esi = this + 8 + edx                ; 新槽位
0x4420c5  lstrcpyA(&[esi+0x10], "graph_bs.bin")
0x4420f2  mmioOpenW(基础目录 + "/graph_bs.bin")

【5】打开成功后读索引
0x44215d  mmioRead(fd, &[esi+4], 4)           ; u32 file_count
0x44216d  count * 12                          ; 条目表字节数
0x442177  malloc(count*12) → [esi+0xc]        ; 条目表
0x442183  malloc(namesz)   → [esi+0x114]      ; 名字表
0x44219e  mmioRead(fd, 条目表, count*12)
0x4421b1  mmioRead(fd, 名字表, namesz)
0x4421bc  mmioClose(fd)
0x4421c2  inc [this+0x1188]                   ; 登记成功

【6】在归档内二分查找
0x4421e6  二分：lo/hi 收敛
0x44220b  lstrcmpiA(名字表 + mid, szName)
0x442234  命中 → 条目指针
0x442294  lstrcatA(路径, 归档内名字)
0x44229a  [edi+4] → offset 存 [this+0x1294]
0x4422a6  [edi+8] → size   存 [this+0x1298]
```

调用关系：`0x4422d0` → `0x441f60` → `0x434660`（按 offset/size 读取）。 `0x4422d0` 是全引擎唯一的资源打开入口。

### 4.2 归档文件格式

```
u32 file_count               @0
u32 filename_table_size      @4
entry[file_count]            @8   每条 12 字节
    u32 name_off             相对名字表起点的偏移
    u32 data_off             相对文件起点的偏移
    u32 data_size            该条目字节数
names[filename_table_size]   紧跟条目表，NUL 分隔的 SJIS 名字
data[]                       data_off 指向的数据，多为 hzc1
```

例（`graph_bg.bin`）：`file_count=480`、`filename_table_size=5041`、首条 `BG001_000` 在 `data_off=0x2a39`、`data_size=3865020`。

### 4.3 相关导入

| IAT | 函数 | 用途 |
|---|---|---|
| `0x45d2e8` | `WINMM!mmioOpenW` | 打开资源文件（松散与归档共用） |
| `0x45d2e0` | `WINMM!mmioRead` | 读内容 |
| `0x45d2e4` | `WINMM!mmioSeek` | 定位 |
| `0x45d2dc` | `WINMM!mmioClose` | 关闭 |
| `0x45d070` | `KERNEL32!CreateFileW` | 另一路文件打开（存档等） |
| `0x45d0bc` | `KERNEL32!FindFirstFileA` | 目录枚举，**无 `FindNextFileA`** |

`0x45c558` 是 `mmioOpenW` 的包装：入参 SJIS 窄串 → `0x45c541` （`MultiByteToWideChar`，代码页 `0x3a4`）→ 宽字符 → `mmioOpenW`。

### 4.4 引擎确实读 `.bin`

| 实验 | 操作 | 结果 |
|---|---|---|
| 全部 12 个 `.bin` 改名 | 启动并进场景 | 报错 `BGM2/02のオープンに失敗しました` |

`bgm2` 是归档内目录名（脚本写 `bgm2/02`），该报错证明引擎从 `bgm2.bin` 取音频。

`graph_bg.bin` 移除后背景仍正常，是因为 `graph.bin` 里也有同名 SD 版本（`BG001_000` 在两处都有：`graph.bin` 850×650，`graph_bg.bin` 2040×1560）， `graph.bin` 仍能被归档回退命中。

### 4.5 归档查找的两道门：路径在根目录，且名字表按 `lstrcmpiA` 有序

归档分支有两个**互相独立**的前提，缺任一条都读不到条目。

#### 门一：归档文件必须放在基础目录（根目录）

`0x441fe1` 开始拼归档路径：

```asm
0x441fe7  cmp  cl, 0x2f              ; 找 '/'，把目录部分拷进 [esp+0x18]
0x441ff0..  inc esi / mov [eax], cl  ; 逐字节拷贝，遇到 '/' 停
0x441ffb  mov  edi, [0x45d0d8]       ; edi = KERNEL32!lstrcpyA
0x442001  push 0x45e4d4              ; ".bin"
0x442007  call edi                   ; 拼成 "graph_bs.bin"
0x442009  inc  esi                   ; 跳过 '/'
0x44200b  lea  eax, [esp+0x120]      ; 资源名剩余部分
0x442013  call edi                   ; 拼出完整路径
```

拼接结果是 **`<基础目录>/graph_bs.bin`**，即根目录；`esi` 之后的资源名另起一段。因此 `graph_bs/graph_bs.bin`（子目录）**不在**查找路径上。

`0x45e4d4` 处字节为 `.bin\0`；`0x45d0d8` 的 IAT 项是 `KERNEL32.dll!lstrcpyA`。

#### 门二：名字表必须按 `lstrcmpiA` 升序

归档打开后按名字二分查找条目（`0x4421E6`）。比较用 `KERNEL32!lstrcmpiA`（调用点 `0x44203d` / `0x44220b`），它取 `GetACP()`，是「当前 ANSI 代码页 + 大小写不敏感」的语言学排序。

名字表在日文环境（CP932）打包，在中文系统（CP936）下同一字节对是不同字符：

| 字节 | CP932（日文）| CP936（中文）|
|---|---|---|
| `82 A9` | `か` | `偐` |
| `82 B1` | `こ` | `偙` |

`か < こ` 成立，但 `偐 > 偙`。整个名字表的相对次序因此被打乱。

`MultiByteToWideChar` + `CompareStringW` 实测：

| 归档 | 含非 ASCII 名字 | CP936 | CP932 | CP1252 |
|---|---|---|---|---|
| **`graph_bs.bin`** | **608 / 608** | **无序** | **有序** | 无序 |
| `graph_bg.bin` | 0 | 有序 | 有序 | 有序 |
| `graph_vis.bin` | 0 | 有序 | 有序 | 有序 |
| `graph.bin` | 1（`x禁止`）| 有序 | 有序 | 有序 |

#### 四组实验分离两个前提

存档位置与排序各自独立，缺一不可：

| # | `graph_bs.bin` 位置 | 名字表排序 | 结果 |
|---|---|---|---|
| 1 | `graph_bs/`（子目录，原始）| CP932 | 报错 |
| 2 | 根目录（原版字节）| CP932 | 报错 |
| 3 | **根目录** | **`lstrcmpiA` 重排** | **正常** |
| 4 | `graph_bs/`（子目录）| `lstrcmpiA` 重排 | 报错 |

⇒ 只改路径或只重排都不够。报错都是同一句 `graph_bs/CHR_夢_幼少のオープンに失敗しました`。

#### 二分命中率（在门一已满足的前提下）

| 归档 | 608 个名字的二分命中率 |
|---|---|
| 原生 `graph_bs.bin` | **8 / 608（1.3%）** |
| 按当前系统 `lstrcmpiA` 重排后 | **608 / 608（100%）** |

命中率这个数字是在**手工把归档放到引擎会查找的位置**（根目录）后测出的；若归档仍在子目录，引擎连文件都打不开，不会走到二分。

#### 重排的二进制代价

用真实 `kernel32!lstrcmpiA` 作比较键重写条目表的 `name_off` 与名字表内容，**数据区不动**：

```
文件 649869829 B
条目表 + 名字表 8 ~ 21478（21470 B）
差异 18440 B（18.0 KB），首 @0xc 末 @0x53df
文件大小不变
```

24 个归档（简中 + 英文）里只有 `graph_bs.bin` 含非 ASCII 名字，只有它需要重排。

#### 松散路径不受这两条约束

松散文件走 `0x45c541`：`0x45c54c` 是 `push 0x3a4`（硬编码 CP932）→ `MultiByteToWideChar` → `mmioOpenW`。**不读系统 ACP、不做排序比较**，交给 NTFS 精确匹配文件名。所以松散文件在任何 locale 下都正确。

#### 与本补丁的关系

本补丁的立绘走松散文件（`doc/05` §5），不依赖归档查找，因此上述两道门不参与交付路径。

`0x4c4df` 的编码补丁（`getSystemCP` → 936）与本节的排序问题无关：那个值只喂给 CRT 的 `_setmbcp`，而归档二分调的是 Win32 `lstrcmpiA`，看不到 CRT 的 `__mbcinfo`。实机验证：官方原版 `HoshiMemo_HD.exe`（零补丁）+ 原生归档 + 中文脚本，450 次点击后同样报这句错。

### 4.6 分辨率与素材尺寸不匹配时的绘制行为

HD 引擎按 HD 坐标绘制。喂给它 SD 尺寸的立绘时，立绘缩在屏幕左上角、比例也不对。

四组因子实验（脚本 × 立绘素材尺寸）分离「编码」与「素材」：
| 脚本 | `graph_bs/` 素材 | 立绘表现 |
|---|---|---|
| 官方 HD（英文） | 简中 depot 的 SD 尺寸 | 异常（缩左上角）|
| 中文脚本 | 简中 depot 的 SD 尺寸 | 异常 |
| 中文脚本 | HD 尺寸 | 正常 |
| 官方 HD（英文 depot）| HD 尺寸 | 正常 |

关键对照：**用未经任何修改的官方 `HoshiMemo_HD.exe` + 官方 HD 脚本、但拿简中 depot 的 `graph_bs/` 当素材，异常一样出现** ⇒ 这不是补丁引入的，也不受编码补丁影响，而是「HD 脚本坐标 × SD 尺寸立绘」不匹配。

素材该取哪一份，见 `doc/05-patch-design.md` §1.2。

#### 坐标系：HD 引擎在绘制原语之上加了一层缩放包装

HD 引擎比 SD 引擎多一组函数，签名是「收到参数就乘固定系数，再转发给原语」：

```lua
-- 0x48834（4 参数 2 局部）
a0 = FloatToInt(a3 * 2.4)      -- a3 非 nil 才乘
a1 = FloatToInt(a4 * 1.8)
PrimSetSprt(a1, a2, a0, a1)    -- 转发
```

| 常量 | 比值 |
|---|---|
| `2.4` | `1920 / 800` |
| `1.8` | `1080 / 600` |

即 SD 的 800×600 到 HD 的 1920×1080。可复跑：`pushfloat` 操作数 `9a991940` / `6666e63f`。

SD 引擎里这组函数**全部不存在**：

| 引擎 | 函数总数 | `pushfloat 2.4` | `pushfloat 1.8` |
|---|---|---|---|
| 英文 HD `Hoshimemo_HD.hcb` | 4983 | 18 | 16 |
| 简中 SD `Memoria.hcb` | 4893 | 0 | 0 |

共 **14 个包装函数**，一对一转发到绘制原语：

| 包装 | 转发到 | 被调用 |
|---|---|---|
| `0x48696` | `CursorMove` | 16 |
| `0x486b8` | `Dissolve` | 3 |
| `0x48788` | `MotionMove` | 643 |
| `0x48808` | `PrimSetOP` | 331 |
| `0x48834` | `PrimSetSprt` | 5 |
| `0x48882` | `PrimSetText` | 5 |
| `0x488d0` | `PrimSetTile` | 14 |
| `0x48960` | `PrimSetUV` | 0 |
| `0x48982` | `PrimSetWH` | 5 |
| `0x489a4` | `PrimSetXY` | 246 |
| `0x489e6` | `SaveThumbSize` | 0 |
| `0x48a06` | `TextBuff` | 10 |
| `0x48d52` | `V3DMotion` | 2 |
| `0x48d7f` | `V3DSet` | 2 |

脚本实际调用原语的路径：

| 原语 | 直接调用 | 经缩放包装 |
|---|---|---|
| `PrimSetXY` | 57 | 1 |
| `PrimSetSprt` | 31 | 1 |
| `PrimSetWH` | 17 | 1 |
| `PrimSetText` | 12 | 1 |

名字构造函数 `f_000594D9` 在 `0x5d977`~`0x5d978` 处压入两个 `0x08`（`push_nil`，见 `doc/02` §2.0），随后 `0x5d979` `call 0x48834`，即：

```lua
__ret = f_00048834(a3, a4, nil, nil)
```

后两个实参为 nil，正对应 `0x48834` 两个乘法分支的守卫槽位 `-3`、`-2`（`pushstack fd` / `pushstack fe` 后接 `neq` + `jmpcond`，非 nil 才乘）。因此 `×2.4` / `×1.8` 在这条立绘绘制路径上不生效，其余注入 `pushstack` 实参的调用点才乘。

对照：`PrimSetWH` 等 3 参数包装（`0x48982`）无此类守卫，无条件乘。

## 5. 立绘名字的构造机制

> 依据：`hcb2lua_decompiler` 反编译 `Hoshimemo_HD.hcb` 得到的 Lua，函数 `f_000594D9`（名字构造函数，2020 个状态分支）与 3198 个包装函数。

### 1. 调用链

```
剧情脚本
  → 包装函数 f_0001Bxxx(a0..a8)         # 3198 个，硬编码前 4 个参数
      f_000594D9(角色, 表情, 服装, 变体, a1..a9)
  → 名字构造函数 f_000594D9(a0..a12)   # 2020 个分支，拼装文件名
      GraphLoad(句柄, "graph_bs/CHR_xxx")   # 立绘本体
      PartsLoad(句柄, "graph_bs/CHR_xxx_表情")  # 表情部件
```

### 2. 参数语义

| 参数 | 含义 | 取值 |
|---|---|---|
| `a0` | 角色 | 段内映射见 `sprite_roles.json` 的 `role_ids` |
| `a1` | 表情 ID | 1/2/3，另有 10（共 4 种；1 最常见）|
| `a2` | **服装** | 1~9（无 8）；nil 时取 `g388`~`g406`（按角色）|
| `a3` | **服装（含朝向偏移）** | 1~31；nil 时取 `g350`~`g368` |
| `a4` | 绘制句柄 | |
| `a5` | **变体/缩放标志** | `1`→`L`，`2`→`S`，`-1`→`LL` |
| `a6` | 位置 | nil 时取 `g464`~`g482` |
| `a7`/`a8` | 坐标 | nil 时取 `g542+`~`g614+` |
| `a12` | 是否为「新式调用」 | `true` 时抑制 `L/S/LL` 后缀 |

### 3. 吹出方向：全局变量 `g891`

构造函数在**每个表情分支**开头都做一次相同的偏移，共 9 处：

```lua
-- 对每个 a1（表情）分支重复：
if g891 == 1 then a3 = a3 + 10 end   -- → _xxx_吹出L
if g891 == 2 then a3 = a3 + 20 end   -- → _xxx_吹出R
```

`g891` 由一个 setter 函数写入，取值集合为 `{0, 1, 2}`：

| 写入值 | 效果 |
|---|---|
| 0 | 正常立绘（无偏移）|
| 1 | 服装 +10 → `_吹出L` |
| 2 | 服装 +20 → `_吹出R` |

### 4. 服装/朝向后缀

`a3 = 服装ID + 偏移`，偏移 `0` = 无朝向、`+10` = `_吹出L`、`+20` = `_吹出R`。每个角色段有各自独立的 `a3 → 后缀` 映射，同一数值在不同角色下含义不同；完整对照表见 `resource/baseline/sprite_roles.json` 的 `suffix_by_role`（由 `script/analyze_sprites.py --write` 生成）。

### 5. 变体后缀（`a5`）

```lua
if a5 == -1 then a0 = a0 + "LL" end
if a5 == 0 then a0 = a0 + "L" end
if a5 == 2 then a0 = a0 + "S" end
-- 以上仅在 a12 ~= true 时生效
```

### 6. 最终请求

```lua
a1 = a0 + "_表情"
GraphLoad(a4, a0)        -- 立绘本体（graph_bs/CHR_xxx）
PartsLoad(a4, a1)        -- 表情部件（graph_bs/CHR_xxx_表情）
```

⇒ 每个立绘组合会请求**两个**文件：本体 + `_表情` 部件。

角色清单、`a3` 后缀表、3188 个请求四元组及其分布是**脚本数据**，不属引擎机制，放在 `resource/baseline/sprite_roles.json` 与 `sprite_requests.json`。它们由 `hcb2lua_decompiler` 反编译 EN 原生脚本后静态提取，可复现。

## 6. 历史记录（backlog）的点击判定与文本回跳

可选功能「文本回跳」建立在以下机制上。**原生引擎没有「点台词回到那一句」的能力**，回跳是补丁自己实现的。

### 6.1 坐标空间

`cursor_x` / `cursor_y` 来自 `InputGetCursX`（syscall 29）/ `InputGetCursY`（30），是**虚拟游戏像素**，范围由 `game_mode` 决定（本作 `1920×1080`，`game_mode = 14`）。窗口缩放时输入被映射回这个空间，因此图元坐标与光标坐标始终同尺度。

### 6.2 命中判定的三层累加

`prim_hit` 的矩形不是「图元 x/y + 图元宽高」：

```
total_x = 祖先组偏移累加 + texture.offset_x + sprite.x
edge_x  = total_x + (attr & 1 ? sprite.w : texture.width)
```

`texture.offset_x` 来自 `hzc1` 头 `0x18`，**不是 0**（`bl_sheet` 为 282，`bl_megaphon` 为 220）。

`PrimHit(id, true)` 的第二参数为 `true` 时跳过**自身** `draw_flag`，但祖先链仍检查：祖先 `draw_flag = 0` 即返回 false。

### 6.3 backlog 的图元布局

五行（`row = 0..4`）各有三个图元，都按同一偏移挂进行组 `2530 + r`：

| 图元 | 素材 | 尺寸 | offset | 作用 |
|---|---|---|---|---|
| `2539..2543` | — | — | — | 行内文字（`PrimSetText`） |
| `2551..2555` | `bl_char` | 1900×950 | (0,0) | 角色头像 |
| `2510..2514` | `bl_megaphon` | 50×50 | (220,140) | 扩音器图标 |

图标由 `0x8089F` 调 `0x80FD0(目标, 源, t987[..], t985[..])` 配置；第四参数为 nil 或 0 时 `PrimSetDraw(prim, 0)` 隐藏。

### 6.4 `g976`：行槽位码

| 值 | 来源 prim | 含义 |
|---|---|---|
| `0` | — | 未命中 |
| `1..5` | `2516..2521`（`bl_sheet`，命中区 `x∈[282,1829)`） | 行底板 |
| `10/20/30/40` | `2525..2528`（屏幕右侧 `x≈1850`） | 翻页按钮 |
| `50` / `60` / `100` | `2523` / `2524` / `2522` | 面板 / 死路径 / 关闭 |

写者是 `0x805C2` 的 `PrimHit` 链，**行底板优先且短路**。另有 `0x8021E..0x80239` 每帧扫 `t984[t987[i]]`，把 `g976` 改成「最后一个非空行」。

### 6.5 `t987` 与 `t984`：两张映射表

```
t987[行槽位]  →  图元槽位，由 0x80D32 重建，滚动后变化
t984[图元槽位] →  history 索引，由 0x80CCE 写入（值从 g979 起递增）
```

**`t984` 存的是 history 数组索引**（0 = 最新）。图标/语音的取用都经这两张表，所以不能假设「下标等于行号」。

### 6.6 三个接入点的可达性（实测结论）

| 位置 | 条件 | 能否承担图标检测 |
|---|---|---|
| `0x808F6` | 在 `0x8085C` 的 `1<=g976<=5` guard 之后 | **不能**：实测 10 次 `PrimHit` 全 false |
| `0x802DC` | `0x801E3` 内，每帧执行，在 `0x805C2` 之后 | **能**：实测可命中 |
| `0x808F6`（语音链） | 点击帧可达 | 用于分流，不做检测 |

推论：图标检测必须放 `0x802DC`，结论通过全局变量传给 `0x808F6`。

`0x802DC` 位于函数体内（`init_stack 0,4`），因此该块的约束是：

- 不写 `init_stack`（会改写当前帧的 `locals`）
- 不用 `ret`/`retv`（会让 `0x801E3` 提前返回，破坏快照与清理流程）
- 进入时栈上是 `0x802DB` 压好的 `push_true`，检测过程必须栈净零，
  末尾照原样 `call 0x8074D` 再 `jmp 0x802E1`

### 6.7 回跳的实现

回跳需要把「点击的行」对应回「那一刻的存档槽」。核心是一个 64 槽环形缓冲：

```
每写一句台词（0x4F531，紧跟 HistorySet(1, content) 之后）：
    g_gen += 1
    g_pending = g_gen

快照后（0x3784E）：
    SaveWrite(600 + g_pending mod 64)
    ThreadNext
    位图 t_bitmap[g_pending mod 64] = 1

点击行体（0x808F6）：
    代次 = g_gen - t984[t987[g976-1]]
    校验：位图已置位 / 代次在最近 64 句内 / SaveData(1,slot) 存在
         / HistoryGet(1,行) == SaveData(6,slot)  正文一致
    通过 → 记下待读槽，返回 9999 让 backlog 关闭
退出后（0x802B9 路径）→ Load(槽)
```

### 6.8 13 处接入点

| 位置 | 作用 | 覆盖的原生 |
|---|---|---|
| `0x4F43E` | 历史写入1 | `push_global g228 ; local_copy 0` |
| `0x4FA28` | 历史写入1b | `push_nil ; push_nil ; HistorySet` |
| `0x4F531` | 历史写入2（每句递增代次） | `i8 2 ; g276 ; HistorySet` |
| `0x4F6C2` | 历史写入2b | 同上 |
| `0x3782C` | 快照前 | `i16 246 ; i8 0` |
| `0x3784E` | 快照后写槽 | `jz 0x37858` |
| `0x4FC67` | 快照返回 | `jmp 0x4FC74` |
| `0x4FD48` | 输入检查 | `push_nil ; local_copy 15 ; push_global g195` |
| `0x4FCA4` | 离开前 | `syscall InputGetState ; push_return ; push_i8 1` |
| `0x4FE89` | 二次快照 | `syscall ThreadNext ; push_return ; local_copy 19` |
| `0x802B9` | 状态清理 / 读档前等待 | `jmp 0x8030B` |
| `0x802DC` | 图标检测 | `call 0x8074D` |
| `0x808F6` | 点击分流 | `push_global 976 ; push_i8 1` |

8 字节位点补 `04 04 04`、6 字节位点补 `00 04`，使剩余字节成为合法指令而不是游离垃圾（否则 `stray` 计数会变化）。

### 6.9 全局槽：构建时动态分配

补丁需要 14 个全局槽：代次计数、待写代次、当前行代次、状态机、已快照标记、待读槽、绝对代次、位图本体与另外两段、图标标志、暂存、以及清理时用的空槽。编号**不写死**：构建时扫描脚本的 `used_globals`，从 `256` 起的空闲区分配。换脚本后原来选中的编号可能已被占用，动态分配避开这个风险；空闲不足则中止构建。
## 7. 引擎层回跳的移植接口（开发参考）

稳定版中文脚本的历史窗口已提供行与图标判定。引擎适配可在运行中复用这些结果，让同一份 scn.hcb 继续承担剧情、历史显示与语音播放。以下是开发接口与静态检查，本节的代码尚未接入 Steam 启动器。

1. HistorySet 写入本句时先清除被复用的历史槽绑定，安排在 VM 下一次让出执行时捕获原生序列化结果。捕获成功后才发布回跳点编号。循环中的两次相同台词也各有自己的编号。
2. 在中文历史窗口的 InputGetDown 激活路径读取所选行。用 g976 的一基行号依次查显示槽表 g987 和年龄表 g984；原生历史槽为 (当前槽 − 年龄) mod 100。命中头像或扩音器时仍交给原有语音处理。鼠标停在同一行再单击，也应在激活路径处理。
3. 将选中编号的完整快照交给引擎读档队列。成功恢复之后才丢弃该点之后的分支；普通读档时应清理绑定或恢复该存档专属的绑定。保留原有普通存档槽、语言隔离和直接启动英文 EXE 的行为。

[可执行的内存存储示例](../tool/rewind_history.py)接收序列化字节，以 4 KiB 块共享重复内容；预算含数据与索引估算，不等于 Python 进程的内存上限。示例覆盖历史环复用、按行选择、快照重组和分支淘汰。生产实现中涉及的捕获时机与恢复回调见 [FVP 引擎适配源码](https://github.com/NovaJack-debug/fvp-text-jump/blob/1.10/engine-rewind/hoshimemo-engine-rewind/engine_rewind.c)。

### 复核方式

在仓库根目录执行：

```text
python script/test_rewind_history.py
python script/check_engine_rewind.py "<游戏目录>/HoshiMemo_HD.exe" "<发行包目录>/scn.hcb" release/en/version/0.1.2/METADATA.json
```

第二条只读核对发行清单中的引擎与基础中文脚本，以及五处原生调用、五个行命中点和点击激活位置。传入可选 HCB 回跳脚本会因摘要不符被拒绝。静态匹配无法验证原生状态在真实剧情中能否恢复；运行期适配仍需通过滚动后点击、Ctrl 快进、读档切换和直接启动英文版的回归验证。
