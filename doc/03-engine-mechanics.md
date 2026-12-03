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

1. 前导点的优先级依赖目录里没有别的 `.hcb`；第三方补丁丢进一个 `Aaa.hcb` 就会顶掉中文脚本。改 pattern 后是精确匹配，无关文件进不来。
2. 直启即英文原版，不需要用户手动删除或改名中文脚本。
3. `scn.hcb` 是普通文件名，资源管理器可见，卸载时不会漏。

exe 补丁共 **4 处**（3 处编码 + 1 处目录模式），全部等长字节替换，官方 `HoshiMemo_HD.exe` 落盘字节不变。详见 `doc/05-patch-design.md` §3。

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

### 3.3 字体 charset

引擎里与字体字符集相关的硬编码立即数有**两处**，但它们的作用面完全不同，不可混为一谈。

#### 事实：两个 API 各只有一个调用点

| API | IAT | 调用点数 | 调用点 |
|---|---|---|---|
| `GDI32!CreateFontA` | `0x45d014` | **1** | `0x42d24d` |
| `GDI32!EnumFontFamiliesExA` | `0x45d040` | **1** | `0x443c0d` |

后者包在 `0x443bc0` 里，而 `0x443bc0` 本身也只有一个调用点（`0x44436a`）。

#### 两处 `push 0x80` 的真实身份

| 文件偏移 | VA | 立即数所在位置 | 所属 API | 作用面 |
|---|---|---|---|---|
| `0x2c62e` | `0x42d22e` | `push` 的立即数 | `CreateFontA` 的 `lfCharSet` | **文本渲染**（必须改）|
| `0x43764` | `0x444364` | `push` 的立即数 | `EnumFontFamiliesExA` 的 `lfCharSet` | **仅字体枚举** |

两处都是 `68 80 00 00 00` = `push 0x80`，操作码 `0x68` 在 VA 前一字节（`0x42d22d` / `0x444363`），立即数在**操作码后一字节**——这与 `AGENTS.md` 里「改字节的规则」那条一致。

`0x444363` 处的真实指令流：

```asm
0x00444363  68 80 00 00 00   push 0x80          ; ← 立即数在 0x444364
0x00444368  8b cf            mov  ecx, edi
0x0044436a  e8 51 f8 ff ff   call 0x443bc0      ; EnumFontFamiliesExA 包装
```

而 `0x443bc0` 函数体确认它就是字体枚举：

```asm
0x00443bd4  call dword ptr [0x45d210]   ; USER32!GetDC
0x00443be5  call 0x447b70               ; 初始化 LOGFONTA
0x00443bff  mov  byte ptr [esp+0x33], cl    ; lfCharSet 来自参数
0x00443c0d  call dword ptr [0x45d040]   ; GDI32!EnumFontFamiliesExA
0x00443c16  call dword ptr [0x45d1fc]   ; USER32!ReleaseDC
```

#### 为什么第二处也要改

它**不影响文本渲染**（`GetGlyphOutlineA` 直接用字符码取轮廓，不看 charset），但不改的话，设置菜单的字体选择器里看不到中文字体。客观对比（`EnumFontFamiliesExA` 直接调用，可复跑）：

| `lfCharSet` | 枚举到的字体数 | 典型中文字体 |
|---|---|---|
| `0x80` `SHIFTJIS_CHARSET` | 61 | 只有 微软雅黑 / 宋体 / 新宋体 |
| `0x86` `GB2312_CHARSET` | **117** | + 楷体 / 黑体 / 仿宋 / 幼圆 / 华文全系 / 苹方 / 等线 |

`0x86` 相对 `0x80` **新增 62 个字体族**，只少掉 6 个 `Yu Gothic` 日文字体字重。

因此最终补丁集是 **3 处**常量。

### 3.4 纯数据方案在 HD 上渲染中文失败
用**未修改的原版 `HoshiMemo_HD.exe`** + 第三方中文脚本（`<第三方方案>/.Hoshimemo_HD.hcb`，以 `.Hoshimemo_HD.hcb` 投放抢占）启动：
- 能进 HD 主菜单，`client 1920×1080`，标题被改成 SJIS 乱码 `惎嬻偺儊儌儕傾`
- 能进正文，但台词显示为 `ヒロヤホ㌢チスミケデサモケロウロオ。` —— 典型的「GBK 字节按 CP932 解」结果

⇒ **仅靠数据文件不可能让 HD 引擎渲染中文**，必须改 exe 的代码页/charset 常量。

### 3.5 根因：引擎按 SJIS 前导字节规则切分字符

用代理 DLL 钩 `GetGlyphOutlineA` 记录引擎真正送进 GDI 的字符码，得到决定性证据：
```
（修好代码页之前）
GGO ch=00a1  ch=00be  ch=00b9  ch=00dc  ch=00c8  ch=00c7  ch=00b7  …
（修好之后）
GGO ch=b0df  ch=b5c4  ch=b2a3  ch=c1a7  ch=d2bb  ch=d1f9  ch=d5e2 …   ← 标准 GBK 双字节
```

`0xA1-0xDF` 在 Shift-JIS 里是**单字节半角片假名区**。GBK 汉字首字节大量落在这个区间（而 GBK 真实前导字节是 `0x81-0xFE`），于是被引擎当成单字节切开—— 两个无效字节拼不出字形，就成了满屏 `?`。

⇒ 这就是「有些汉字能显、其余全是 `?`」的真正原因（能显的是首字节不在 `0xA1-0xDF` 的字）。

### 3.6 最终补丁集

共 **3 处**常量，全部等长替换：

| 文件偏移 | RVA | 原值 → 新值 | 作用 |
|---|---|---|---|
| `0x4c4df` | `0x4d0df` | `0xa4` → `0xa8` | `?getSystemCP@@YAHH@Z` 在 `esi == -3` 时返回的代码页，932 → 936 |
| `0x2c62e` | `0x2d22e` | `0x80` → `0x86` | `CreateFontA` 的 charset，SJIS → GB2312（文本渲染）|
| `0x43764` | `0x44364` | `0x80` → `0x86` | `EnumFontFamiliesExA` 的 `lfCharSet`（字体枚举）|

前两处缺一不可（§3.2 的 A/B/C/D 四变体实验）；第三处只影响字体选择器能看到多少中文字体，不影响文本渲染。

`0x5b94d`（文件名代码页）**必须保持 932**：脚本资源名是 SJIS 字节，改成 936 会拼出不存在的文件名。详见 `doc/05-patch-design.md` §3。

字体文件不需要替换：系统字体 fallback 已足够，强制换字体后画面逐像素不变。

#### 官方中文 SD 版用的就是这两处

`backup/cn/Memoria.exe`（CN SD，548864 B）里：

| 项 | CN SD 官方 | 本补丁（HD）|
|---|---|---|
| `getSystemCP` 返回值 | `mov eax, 0x3a8` @ `0x447613` | `mov eax, 0x3a8` @ `0x44d0de` |
| 用途 | 喂给 `_setmbcp`（CRT 多字节代码页）| 同 |
| 路径转换代码页 | `push 0x3a4` @ `0x456792`（硬编码 CP932）| `push 0x3a4` @ `0x45c54c` |

⇒ **官方中文版的做法与本补丁完全一致**：文本走 936，文件名/路径始终走 932。本补丁不是发明新机制，而是把这套官方已用的组合移植到 HD 引擎上。

差异：CN SD 用 `lstrcmpA`（14 处调用），HD 用 `lstrcmpiA`（2 处）。对 SJIS 数据实测两者逆序数相同，大小写敏感与否不影响结果。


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

### 4.5 归档名字表必须按 `lstrcmpiA` 有序，否则二分查找失效

归档分支命中后按名字二分查找条目（`0x4421E6`）。

**前提：名字表必须按 `lstrcmpiA` 升序排列。** 这个函数的比较规则是「当前 ANSI 代码页 + 大小写不敏感」的语言学排序，中文系统下即 CP936。

#### 根因：归档在日文环境打包，任何非日文 locale 都失效

`lstrcmpiA` 的编码取 `GetACP()`（系统 ANSI 代码页），**不受引擎内部任何代码页设置影响**。它把 SJIS 字节按当前代码页解读，同一个字节对在不同代码页里是不同字符：

| 字节 | CP932（日文）| CP936（中文）|
|---|---|---|
| `82 A9` | `か` | `偐` |
| `82 B1` | `こ` | `偙` |

`か < こ` 成立，但 `偐 > 偙`。整个名字表的相对次序因此被打乱。

用 `MultiByteToWideChar` + `CompareStringW` 按不同代码页实测：

| 归档 | 含非 ASCII 名字 | CP936（中文）| CP932（日文）| CP1252（西文）|
|---|---|---|---|---|
| **`graph_bs.bin`** | **608 / 608** | **无序** | **有序** | 无序 |
| `graph_bg.bin` | 0 | 有序 | 有序 | 有序 |
| `graph_vis.bin` | 0 | 有序 | 有序 | 有序 |
| `graph.bin` | 1（`x禁止`）| 有序 | 有序 | 有序 |

引擎实际调的是 `lstrcmpiA`，以它为准（本机 `GetACP()` = 936）：

| 归档 | 条目 | 含非 ASCII 名字 | `lstrcmpiA` 逆序 | 二分命中 |
|---|---|---|---|---|
| **`graph_bs.bin`** | 608 | **608** | **92** | **8 / 608** |
| `graph.bin` | 1520 | 1 | 0 | 1520 / 1520 |
| `graph_bg.bin` | 480 | 0 | 0 | 480 / 480 |
| `graph_vis.bin` | 656 | 0 | 0 | 656 / 656 |

⇒ `graph_bs.bin` 的排序是在**日文环境（CP932）**下做的。在中文（CP936）、西文（CP1252）等任何非日文 locale 下都必然失效。其余归档名字全 ASCII，任何代码页下排序相同，从不出问题。

**与本工程的编码补丁无关。** 补丁 `0x4c4df` 改的是 `?getSystemCP@@YAHH@Z`，它的唯一用途是喂给 CRT 的 `_setmbcp`（MSVC 多字节代码页）。而引擎里唯一的名字比较是 Win32 的 `KERNEL32!lstrcmpiA`（调用点 `0x44203d` / `0x44220b`），它用 `GetACP()`，看不到 CRT 的 `__mbcinfo`。

实机验证：用**官方原版 `HoshiMemo_HD.exe`（零补丁）** + 原生 `graph_bs.bin` + 中文脚本，450 次点击后同样报 `graph_bs/CHR_夢_幼少のオープンに失敗しました`。

#### 为什么松散文件不受影响

两条路径对「名字」的处理根本不同：

| | 查找方式 | 依赖排序 | 名字解码 |
|---|---|---|---|
| **松散文件** | 交给 NTFS 按文件名精确匹配 | 不需要 | `0x3a4` 硬编码 CP932 |
| **归档条目** | 二分查找（`0x44220b`）| **强依赖** | `lstrcmpiA` → `GetACP()` |

松散文件的路径转换在 `0x45c541`：

```asm
0x45c54c  push 0x3a4                  ; 硬编码 CP932，不是调 getSystemCP
0x45c551  call MultiByteToWideChar    ; ANSI 路径 → UTF-16
0x45c57f  call mmioOpenW              ; 交给系统打开
```

SJIS 字节始终按 CP932 正确解码成 `CHR_夢_幼少`，NTFS 是 Unicode 文件系统，精确匹配文件名，不涉及任何 locale 排序。所以裸目录从来没有这个问题。

归档则必须先把「名字」映射到「第几个条目」，而 608 个条目只能二分，二分要求有序 —— 排序规则由 `lstrcmpiA` 决定，于是踩中代码页问题。

旁证：`0x44203d` 的线性查找（比较**归档名**如 `graph_bs.bin`）用的是同一个 `lstrcmpiA`，却从不出错 —— 因为归档名全 ASCII，任何 locale 下排序相同。只有 `0x44220b`（比较**含日文的资源名**）才会失效。

#### 后果

| 归档 | 608 个名字的二分命中率 |
|---|---|
| 原生 `graph_bs.bin` | **8 / 608（1.3%）** |
| 按当前系统 `lstrcmpiA` 重排后 | **608 / 608（100%）** |

报错现象：`graph_bs/CHR_夢_幼少のオープンに失敗しました`。此时归档已成功打开、索引已读入、归档已登记（`[this+0x1188]` 里能看到 `graph_bs.bin`），只是二分查不到名字。

#### 修复方式

用真实 `kernel32!lstrcmpiA` 作比较键重写条目表的 `name_off` 与名字表内容，**数据区不动、文件大小不变**。重排后相邻项无「比较相等但字节不同」的情况，排序稳定。

全部 24 个归档（简中 + 英文）只有 `graph_bs.bin` 需要重排。

本补丁不走归档路线（见 `doc/05` §5），立绘以松散文件提供，因此这个重排不参与交付。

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
