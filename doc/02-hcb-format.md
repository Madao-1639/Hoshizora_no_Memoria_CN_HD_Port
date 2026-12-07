# 02 · `.hcb` 脚本容器格式

> 全部结论已用官方两份脚本做**逐字节零改动往返**验证：
> `python tool/hcb.py backup/cn/Memoria.hcb backup/cn/Hoshimemo_HD.hcb`
> → `线性扫描对齐 + 往返一致: True`（两份都是 True）

## 1. 整体布局

```
偏移 0                : u32 code_size          // code 区结束位置（也是 header 起始）
偏移 4 .. code_size   : code 区（指令流）
偏移 code_size .. EOF : header
```

header 结构：

| 字段 | 类型 | 说明 |
|---|---|---|
| entry_offset | u32 | 程序入口在 code 区内的偏移 |
| unknown6 | 6 字节 | 两版取值不同，**必须原样保留** |
| title | pascal 串（1 字节长度） | 工程标题，**就是窗口标题**（末尾常带 `\0`） |
| import_count | u16 | 系统导入函数个数 |
| imports[] | import_count × pascal 串 | 系统调用名表 |
| terminator | u16 = 0x0000 | 结束标记 |

实测：

| 文件 | code_size | entry | unknown6 | imports | header_end | 剩余 |
|---|---|---|---|---|---|---|
| `Memoria.hcb`（SD 简中） | `0x3b0946` | `0x35e9e` | `130556040100` | 144 | `0x3b1132` | 0 |
| `Hoshimemo_HD.hcb`（HD 英文） | `0x8369bc` | `0x368fb` | `4d06b0050e00` | 148 | `0x8371df` | 0 |
| `scn.hcb`（本补丁中文脚本） | `0x467156` | `0x36a93` | `4b06b0050e00` | 148 | `0x467972` | 168976（**非标准**） |

> `scn.hcb` 在 header 之后追加了 168976 字节（`\x00\x0e\x0b\xa1\xa1\xc4\xd0...`，是被外移的超长字符串），这使它的 code 区线性扫描在 `0x113f` 处失配（见 §2.1）。**官方两份文件都没有这种尾部数据**；本补丁的中文脚本基于官方 HD 脚本，因此只继承了这一处非标准结构。

## 2. 指令编码（28 个 opcode）

每条指令 = 1 字节 opcode + 定长/变长参数。`pushstring` 是唯一的变长：

| opcode | 名字 | 参数 |
|---|---|---|
| 0x00 / 0x04 / 0x05 | nop / ret / ret2 | 无 |
| 0x01 | initstack | i8 i8 |
| 0x02 | call | u32（目标文件偏移） |
| 0x03 | syscall | u16（imports 下标） |
| 0x06 / 0x07 | jmp / jmpcond | u32（目标文件偏移） |
| 0x08 / 0x09 | push_nil / push_true | 无 |
| 0x0A / 0x0B / 0x0C | pushint32 / pushint16 / pushint8 | 4 / 2 / 1 |
| 0x0D | pushfloat | f32 |
| **0x0E** | **pushstring** | **u8 长度 + 内容（变长）** |
| 0x0F / 0x15 | pushglobal / popglobal | u16 |
| 0x10 / 0x16 | pushstack / copystack | i8 |
| 0x19..0x27 | neg/add/sub/mul/div/mod/test/logand/logor/eq/neq/gt/le/lt/ge | 无 |

`tool/hcb.py:OPCODES` 是完整表；`iter_ops()` 线性扫全表， `verify_roundtrip()` 用「opcode + 长度字节 + 内容」重编码，与 `data[4:code_size]` 比对。

### 2.0 `0x08` 是 `push_nil`，`0x09` 是 `push_true`

`0x08` 占全库 `push` 类指令的绝大多数（`Hoshimemo_HD.hcb` 为 693970 次），它推入的是 `nil`，不是布尔值。任意脚本里 `变量 == nil` 的空值判断都靠它。

三个来源交叉一致：

| 来源 | `0x08` | `0x09` |
|---|---|---|
| `lua2hcb_compiler/src/asm.rs:opcode()` | `PushNil` | `PushTrue` |
| `hcb2lua_decompiler/src/lua.rs` | 输出 `nil` | 输出 `true` |
| `rfvp/src/script/opcode.rs` 枚举顺序 | `PushNil = 8` | `PushTrue = 9` |

字节层可复跑验证：`f_00051DA2` 的 8 个实参逐位对齐反编译文本 `f_00051DA2(240, 96, 32, 600, nil, nil, true, nil)`：

```
pushint16 f000   240
pushint8  60      96
pushint8  20      32
pushint16 5802    600
0x08              nil
0x08              nil
0x09              true
0x08              nil
```

同法抽样 6 个调用（含 10 参数与 3 参数）零例外。

## 2.1 附加代码区与 trampoline

`.hcb` 允许在 header 之后追加**附加代码区**（`header_end < len(data)` 即成立）。 `scn.hcb` 就是这样：`code_size` = 4,616,534，文件长 4,787,586，多出 168,976 B，header 结束于 `0x467972`。

附加区用于存放被**外移**的长字符串。原地与附加区的配对形式：

```
原位   : ... jmp <附加区>          # 0x06 + u32
<垃圾> : <被搬走的旧字符串字节>    # 不再被引用，但也没清零
附加区 : pushstring "<真内容>"
         jmp <回原位后续>          # 0x06 + u32，目标 < code_size
```

全文件共 **4306 处**。后果：

- 线性扫描会在原地残留的垃圾字节上撞到未知 opcode（首个在 `0x113f`）
- 「未知就 `p += 1`」的容错扫描能跑完，但会把垃圾当成指令， `code_size - 4` 与覆盖字节数相差 **−40,719**（正常应为 0）

正确的扫描必须**跟随 trampoline**：扫到 `jmp` 且目标落在附加区时，跟进去取 `pushstring`，再沿该处的 `jmp` 跳回原位。参考实现见 `tmp/verify_cn_coverage_once.py` 的 `scan()`；它把覆盖差做到 0 附近，剩余 49 字节是 code 区末尾的真实非指令尾巴。

`tool/hcb.py` 的 `iter_ops()` 跟随 trampoline；不跟随就只能跳过垃圾字节，把残留字符当成指令。`coverage()` 用来自查：返回 `covered` / `total` / `gaps` / `stray`，`gaps` 数等于外移长句数（`scn.hcb` 为 4307，含末尾那段 49 字节的真实非指令尾巴）。

## 3. 修改策略

**只做等长替换**。原因：`jmp` / `jmpcond` / `call` 的参数都是**绝对文件偏移**，任何长度变化都要重定位，而重定位无法区分「偏移」与「恰好等于该值的整数」。

```python
# 等长替换（推荐）
h = Hcb.from_file("Hoshimemo_HD.hcb")
old = h.data[off+2 : off+2+old_len]
assert len(new) <= old_len
h.data[off+2 : off+2+len(new)] = new            # 剩余补空格 0x20 或 0x00 截断
```

等长替换天然保持 code_size / entry / 所有跳转不变，**不需要重算任何偏移**。 `Hcb.set_string()`（会改长度）因此显式抛出 `NotImplementedError`。

### 3.1 追加块：要改的地方超过 5 字节时

等长替换只能放下与原指令同长的内容。新逻辑更长时，用**追加块**：把新代码写在文件末尾，
原地只改成一个跳转。

```
原位   : call <原目标>          # 5 字节，0x02 + u32
改写后 : call <追加块>          # 同样 5 字节
追加块 : <新逻辑>
         call <原目标>          # 保留原语义
         retv                   # 把返回值原样交还调用方
```

约束：

- 追加块写在 `len(data)` 之后，**不改 `code_size`** —— 因此不移动任何既有偏移，
  4306 处 trampoline 的目的一律不用重算
- 接管点必须是 5 字节的 `call` / `jmp`，否则容不下跳转指令本身
- `init_stack` 的参数个数必须与被替代的函数**一致**。它改的是当前栈帧的 `args`，
  写成 0 会让 `ret` 弹错的参数个数。块内若不需要局部变量，直接不写 `init_stack`
  更安全：两个出口都用 `jmp` 收尾，块内不残留栈内容，就完全不碰栈帧
- 追加块本身不会被 `iter_ops()` 误当成外移长句，它只认「`pushstring` + `jmp` 回
  代码区」两指令形态；追加块由 `trailer_ops()` 遍历

实例：文本回跳把 `0x802DC` 的 `call 0x8074D` 改指追加块，块内做图标命中检测后
再 `call 0x8074D` 并 `retv`。见 `doc/05` §1.4、`doc/03` §6。

## 4. 两套脚本不兼容（关键）

sysimport 表是**位置相关**的：`syscall` 的参数是下标，不是名字。

- SD（144 项）与 HD（148 项）从 **index 84** 起分叉
- HD 多出 4 个：`PrimSetSnow`(84) / `Snow`(97) / `SnowStart`(98) / `SnowStop`(99)
- 所以 index 84 之后，同一个下标在两套脚本里指向**不同函数**

实测后果：把 HD 脚本塞给 SD 引擎 → 弹窗报错

```
インポートラベル'Movie'の引数の数が違います
（导入标签 'Movie' 的参数个数不符）
```

⇒ **每个引擎必须加载与自身 sysimport 表匹配的脚本**，不能互换。`scn.hcb` 的 imports 与 HD 完全一致（148 项、逐个相同），所以它只能给 HD 引擎用——这也是它不能直接换给 SD 引擎的原因。

## 5. 文本编码

脚本内字符串是**原始单/双字节字节流**，没有编码声明：

| 文件 | 全串数 | 实际编码 |
|---|---|---|
| `Memoria.hcb` | 55,479 | GBK |
| `Hoshimemo_HD.hcb` | 107,334 | 英文为主，含少量 CP932 |

⇒ 编码由**引擎**决定（见 `03-engine-mechanics.md` §3），脚本本身不自描述。
