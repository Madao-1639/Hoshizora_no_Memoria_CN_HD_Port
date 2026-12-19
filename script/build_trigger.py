"""构建零 DLL 触发器 payload/Memoria.exe，并刷新 payload/METADATA.json。

做法
----
1. 由 `backup/cn/HoshiMemo_HD.exe` 校验两处补丁点的原始字节。
2. 把「文件偏移」换算成「RVA」（相对 ImageBase）。这一步必须机器算，
   手算极易错：`.text` 的 `PointerToRawData=0x400` 与 `VirtualAddress=0x1000`
   差 0xC00，直接拿文件偏移当 RVA 会写到错误位置（实测踩过，见 tmp/ 记录）。
3. 生成 `tool/trigger_patches.h`，把补丁表编译进触发器 —— 补丁点不在 C 源码里硬编码。
4. 用 mingw-w64 编译 `tool/trigger.c`，产出 `payload/Memoria.exe`。
5. 刷新 `payload/METADATA.json`：触发器哈希、目标 exe 期望哈希、补丁点表。

为什么触发器是 32 位
--------------------
与目标同架构（官方 `HoshiMemo_HD.exe` 是 i386/PE32），因此不需要跨架构读
WOW64 PEB，直接用 `GetModuleHandleW(NULL)` 取自身基址。

本机 conda 的 m2w64 工具链只有 x86_64 目标，其 32 位通路不可用
（`dlltool -m i386` 产出错误的 amd64 哨兵成员，`ld -m i386pe` 拒绝整份归档）。
因此需要独立的 i686 工具链，放在 conda 环境的 `mingw/x86/`。
选 msvcrt 版而非 ucrt 版：msvcrt 从 Windows 95 起就有，ucrt 要 Win10 的
Universal CRT，会抬高老系统的门槛。

用法
----
    python script/build_trigger.py              # 生成头文件 + stub + 编译 + 刷新 METADATA
    python script/build_trigger.py --check      # 只校验 payload 与 METADATA 是否一致

编译器定位顺序：
    环境变量 HOSHIMEMO_I686_GCC
    → 工程根 paths.local.json 的 `i686_gcc`
    → 常见 conda 环境下的 mingw/x86/bin
"""

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402
import pe  # noqa: E402

SRC_EXE = os.path.join(paths.BACKUP, "HoshiMemo_HD.exe")
TARGET_EXE = "HoshiMemo_HD.exe"
C_SRC = os.path.join(HERE, "tool", "trigger.c")
H_OUT = os.path.join(HERE, "tool", "trigger_patches.h")
STUB_SRC = os.path.join(HERE, "tool", "plugin_stub.c")
STUB_LD = os.path.join(HERE, "tool", "plugin_stub.ld")
STUB_H_OUT = os.path.join(HERE, "tool", "plugin_stub_blob.h")
STUB_OBJ = os.path.join(paths.TMP, "build", "plugin_stub.o")
STUB_EXE = os.path.join(paths.TMP, "build", "plugin_stub.exe")
OUT_EXE = os.path.join(paths.PAYLOAD, "Memoria.exe")
META = os.path.join(paths.PAYLOAD, "METADATA.json")
CACHE = os.path.join(paths.TMP, "build")

TRIGGER_NAME = "HoshiMemo CN HD Port"
TRIGGER_VERSION = "1.2"

# 中文脚本在游戏目录里的文件名。
# 不能带前导点：触发器把 `*.hcb` 改写成这个确切名字后，引擎精确匹配它。
# 必须排在 `Hoshimemo_HD.hcb` 之后（`s` > `H`），直启官方 exe 时才不会抢先把中文脚本喂给英文引擎。
SCRIPT_NAME = "scn.hcb"

# 补丁点：文件偏移 + 期望原值 + 新值。
# 三处：前两处缺一不可（doc/03-engine-mechanics.md 3.2）；
# 第三处只影响字体枚举，不影响文本渲染，但不改的话字体选择器里看不到中文字体。
# 刻意不含 0x5b94d（文件名转换代码页必须保持 932）。
PATCH_POINTS = [
    (0x4C4DF, b"\xA4", b"\xA8",
     "codepage getter 932->936"),
    (0x2C62E, b"\x80", b"\x86",
     "CreateFontA charset -> GB2312"),
    (0x43764, b"\x80", b"\x86",
     "EnumFontFamiliesExA lfCharSet -> GB2312"),
    # 目录模式：通配符 -> 精确名。两串等长 8 字节（"*.hcb" + 3 个 NUL），
    # 原地改写不扩节。改后直启官方 exe 仍取 *.hcb 的第一个（Hoshimemo_HD.hcb
    # 排在 scn.hcb 之前），经触发器则只匹配 scn.hcb。见 doc/03 §2.2 / §2.4。
    (0x5C5B4, b"*.hcb\x00\x00\x00", b"scn.hcb\x00",
     "script pattern *.hcb -> scn.hcb"),
    # 字体枚举过滤：回调 sub_443B20 只有 `strcmp(elfScript, "日本語")==0` 才把字体
    # 收进名表（0x443B39 → 0x443B45 的比较）。lfCharSet 改成 0x86 后 GDI 回报的
    # elfScript 变成 "CHINESE_GB2312"，该条件恒不成立 ⇒ 名表永远为空，
    # TextFontCount() 返回 0，TextFontSet 拿不到索引。
    #
    # 改法：保留原比较逻辑，把比较字符串换成 "CHINESE_GB2312"。
    #   · 只改 `mov ecx, imm32` 的 4 字节立即数，指令长度不变
    #   · 新串写进 .rdata 尾部零填充区（VA 0x47E568，152 B 全零、无任何引用）
    # 实测与「jmp 跳过比较」等价，两种改法都得 61 个字体族。
    # 见 doc/03 §3.4。
    (0x42F3A, b"\x60\xE5\x45\x00", b"\x68\xE5\x47\x00",
     "enum font filter: compare CHINESE_GB2312"),
]

# 额外写入的常量字符串：文件偏移 <- (偏移, 内容)。
# 只允许写进节内零填充区，且该区必须无任何引用；写入后文件长度不变。
DATA_POINTS = [
    (0x7CF68, b"CHINESE_GB2312\x00",
     ".rdata 零填充区：字体枚举比较串 CHINESE_GB2312"),
]

# 插件宿主 PostInit 触发点：游戏帧函数里的渲染帧 call rel32。
# 这里只改 4 字节位移，调用目标指向注入 stub 的 render_hook；触发一次后恢复。
POSTINIT_CALL_RVA = 0x3F795
POSTINIT_DISP_RVA = POSTINIT_CALL_RVA + 1
POSTINIT_TARGET_RVA = 0x38D20

# 脚本关键区段（半开区间，表内相对 payload/scn.hcb 文件偏移）。
# 与原上游 FVP HD 脚本布局一致：对话、历史窗口、元数据。
# 插件可自行用 SHA-256 比对这些区段；核心承诺只改译文与区段外内容。
SCRIPT_REGIONS = (
    ("dialogue", 0x4F43E, 0x4FD68),
    ("history", 0x80279, 0x80976),
    ("metadata", 0x467156, 0x467972),
)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_i686_gcc():
    """定位 i686 交叉编译器。显式传入，不依赖 PATH。

    必须是真正的 i686 工具链：conda 的 m2w64 只有 x86_64 目标，
    其 32 位通路不可用（见模块文档）。
    """
    cands = []
    env = os.environ.get("HOSHIMEMO_I686_GCC")
    if env:
        cands.append(env)
    local = paths._LOCAL.get("i686_gcc")           # noqa: SLF001 同工程内的路径约定
    if local:
        cands.append(local)
    for envroot in _conda_env_roots():
        # winlibs 布局：<env>/mingw/x86/bin/
        cands.append(os.path.join(envroot, "mingw", "x86", "bin",
                                  "i686-w64-mingw32-gcc.exe"))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    raise RuntimeError(
        "找不到 i686 交叉编译器 i686-w64-mingw32-gcc.exe。\n"
        "  方式一：设环境变量 HOSHIMEMO_I686_GCC=<完整路径>\n"
        "  方式二：在 paths.local.json 里写 {\"i686_gcc\": \"<完整路径>\"}\n"
        "  方式三：把 winlibs i686-w64-mingw32(msvcrt) 解压到 <conda 环境>/mingw/x86/\n"
        "  本机取值见 AGENTS.local.md（不入库）"
    )


def _conda_env_roots():
    roots = []
    if os.environ.get("CONDA_PREFIX"):
        roots.append(os.environ["CONDA_PREFIX"])
    for base in (r"D:\miniforge3", r"C:\miniforge3", os.path.expanduser("~/miniforge3")):
        envs = os.path.join(base, "envs")
        if os.path.isdir(envs):
            roots.extend(os.path.join(envs, n) for n in sorted(os.listdir(envs)))
    return roots


def find_toolchain_tool(gcc, names):
    """在 i686 gcc 所在目录找 ld/nm 等工具。"""
    d = os.path.dirname(gcc)
    for n in names:
        p = os.path.join(d, n)
        if os.path.isfile(p):
            return p
    raise RuntimeError(f"找不到工具：{' / '.join(names)}（目录 {d}）")


def build_plugin_stub_header():
    """编译注入目标进程的宿主 stub，并生成内嵌 C 头文件。"""
    gcc = find_i686_gcc()
    ld = find_toolchain_tool(gcc, ("i686-w64-mingw32-ld.exe", "ld.exe"))
    nm = find_toolchain_tool(gcc, ("i686-w64-mingw32-nm.exe", "nm.exe"))
    os.makedirs(os.path.dirname(STUB_OBJ), exist_ok=True)
    inc = os.path.join(HERE, "include")
    tool = os.path.join(HERE, "tool")

    compile_cmd = [
        gcc, "-m32", "-O2", "-fPIC", "-ffreestanding",
        "-fno-stack-protector", "-fno-asynchronous-unwind-tables",
        "-fno-exceptions", "-fno-builtin", "-Wall", "-Wextra",
        "-Wno-cast-function-type",
        "-I", inc, "-I", tool, "-c", STUB_SRC, "-o", STUB_OBJ,
    ]
    r = subprocess.run(compile_cmd, capture_output=True, text=True)
    if r.stdout.strip():
        print(r.stdout.strip())
    if r.stderr.strip():
        print(r.stderr.strip())
    if r.returncode != 0:
        raise RuntimeError(f"编译 plugin_stub.c 失败（rc={r.returncode}）")

    link_cmd = [
        ld, "-m", "i386pe", "-e", "_stub_entry", "-nostdlib",
        "--image-base", "0", "--section-alignment", "0x1000",
        "--file-alignment", "0x200", "-T", STUB_LD, "-o", STUB_EXE, STUB_OBJ,
    ]
    r = subprocess.run(link_cmd, capture_output=True, text=True)
    if r.stdout.strip():
        print(r.stdout.strip())
    if r.stderr.strip():
        print(r.stderr.strip())
    if r.returncode != 0 or not os.path.isfile(STUB_EXE):
        raise RuntimeError(f"链接 plugin_stub 失败（rc={r.returncode}）")

    raw = open(STUB_EXE, "rb").read()
    if raw[:2] != b"MZ":
        raise RuntimeError("plugin_stub 产物不是 PE")
    pe_off = struct.unpack_from("<I", raw, 0x3C)[0]
    if raw[pe_off:pe_off + 4] != b"PE\0\0":
        raise RuntimeError("plugin_stub 产物 PE 签名不符")
    coff = pe_off + 4
    nsec = struct.unpack_from("<H", raw, coff + 2)[0]
    opt_size = struct.unpack_from("<H", raw, coff + 16)[0]
    sec_off = pe_off + 24 + opt_size
    base = 0x1000
    secs = {}
    max_end = base
    for i in range(nsec):
        sh = sec_off + 40 * i
        name = raw[sh:sh + 8].split(b"\0", 1)[0].decode("ascii", "replace")
        vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", raw, sh + 8)
        secs[name] = (vsize, vaddr, rawsize, rawptr)
        if name in (".text", ".rdata", ".data", ".bss"):
            if vaddr < base:
                raise RuntimeError(f"plugin_stub 节 {name} 低于链接基址")
            end = vaddr + (vsize if vsize else rawsize)
            max_end = max(max_end, end)
    image_size = max_end - base
    image = bytearray(image_size)
    for name in (".text", ".rdata", ".data"):
        if name not in secs:
            continue
        vsize, vaddr, rawsize, rawptr = secs[name]
        if not rawptr or not rawsize:
            continue
        n = min(vsize if vsize else rawsize, rawsize)
        image[vaddr - base:vaddr - base + n] = raw[rawptr:rawptr + n]
    if ".bss" not in secs:
        raise RuntimeError("plugin_stub 缺少 .bss")

    # 基址重定位：PE .reloc 里的 HIGHLOW 项即运行时需要加基址的 32 位字。
    if ".reloc" not in secs:
        raise RuntimeError("plugin_stub 缺少 .reloc")
    rv, rva, rsize, rptr = secs[".reloc"]
    loc = raw[rptr:rptr + rsize]
    fixups = []
    pos = 0
    while pos + 8 <= len(loc):
        page, block = struct.unpack_from("<II", loc, pos)
        if block < 8 or pos + block > len(loc):
            break
        for j in range((block - 8) // 2):
            ent = struct.unpack_from("<H", loc, pos + 8 + 2 * j)[0]
            typ, off = ent >> 12, ent & 0xFFF
            if typ == 3:
                rel = page + off - base
                if not 0 <= rel <= image_size - 4:
                    raise RuntimeError(f"plugin_stub 重定位越界：{page + off:#x}")
                fixups.append(rel)
        pos += block
    fixups = sorted(set(fixups))

    r = subprocess.run([nm, "-n", STUB_EXE], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "nm 失败")
    syms = {}
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        name = parts[2].lstrip("_")
        if name in ("stub_entry", "render_hook", "g_init"):
            syms[name] = int(parts[0], 16) - base
    for need in ("stub_entry", "render_hook", "g_init"):
        if need not in syms:
            raise RuntimeError(f"plugin_stub 缺符号 {need}")

    lines = [
        "/* 由 script/build_trigger.py 自动生成，请勿手改。 */",
        "#ifndef PLUGIN_STUB_BLOB_H",
        "#define PLUGIN_STUB_BLOB_H",
        "",
        f"#define STUB_VMA_BASE 0x{base:X}UL",
        f"#define STUB_IMAGE_SIZE 0x{image_size:X}UL",
        f"#define STUB_ENTRY_OFFSET 0x{syms['stub_entry']:X}UL",
        f"#define STUB_RENDER_HOOK_OFFSET 0x{syms['render_hook']:X}UL",
        f"#define STUB_G_INIT_OFFSET 0x{syms['g_init']:X}UL",
        f"#define NSTUB_RELOC {len(fixups)}",
        "",
        "static const unsigned char STUB_IMAGE[] = {",
    ]
    for i in range(0, len(image), 16):
        chunk = ", ".join(f"0x{b:02X}" for b in image[i:i + 16])
        lines.append(f"    {chunk},")
    lines += [
        "};",
        "",
        "static const unsigned long STUB_RELOC_OFFSETS[] = {",
    ]
    for i in range(0, len(fixups), 8):
        chunk = ", ".join(f"0x{x:X}UL" for x in fixups[i:i + 8])
        lines.append(f"    {chunk},")
    lines += [
        "};",
        "",
        "#endif /* PLUGIN_STUB_BLOB_H */",
        "",
    ]
    with open(STUB_H_OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))
    print(f"已生成 {os.path.relpath(STUB_H_OUT, HERE)}  "
          f"镜像 {image_size} B，重定位 {len(fixups)} 项，"
          f"entry={syms['stub_entry']:#x} hook={syms['render_hook']:#x}")
    return syms


def collect_postinit_source():
    """从官方 exe 校验 PostInit 触发点 call rel32。"""
    e = pe.Exe(SRC_EXE)
    va = e.base + POSTINIT_CALL_RVA
    off = e.off_of(va)
    raw = e.data[off:off + 5] if off is not None else b""
    if len(raw) != 5 or raw[0] != 0xE8:
        raise RuntimeError(f"PostInit 触发点不是 call rel32：{raw.hex()}")
    disp = struct.unpack_from("<i", raw, 1)[0]
    target = POSTINIT_CALL_RVA + 5 + disp
    if target != POSTINIT_TARGET_RVA:
        raise RuntimeError(f"PostInit 调用目标漂移：{target:#x} != {POSTINIT_TARGET_RVA:#x}")
    return {
        "call_rva": POSTINIT_CALL_RVA,
        "disp_rva": POSTINIT_DISP_RVA,
        "orig_disp": struct.unpack_from("<I", raw, 1)[0],
        "target_rva": POSTINIT_TARGET_RVA,
        "expect": raw,
    }


def collect_script_regions(path):
    if not os.path.isfile(path):
        return None
    raw = open(path, "rb").read()
    regions = {}
    for name, start, end in SCRIPT_REGIONS:
        if end > len(raw) or start >= end:
            raise RuntimeError(f"脚本区段越界：{name} {start:#x}..{end:#x} / {len(raw):#x}")
        regions[name] = {
            "start": f"0x{start:X}",
            "end": f"0x{end:X}",
            "sha256": sha256_bytes(raw[start:end]),
        }
    return {
        "file": SCRIPT_NAME,
        "algorithm": "sha256",
        "regions": regions,
    }


def c_escape(bs):
    """把字节串转成 C 字符串字面量内容（不含两侧引号）。

    紧跟在 `\\xHH` 后面的字符不能是十六进制数字：C 会把 `"\\xe5" "E"`
    拼成 `\\xe5E` 读成一个越界转义（GCC 报 hex escape sequence out of range）。
    因此下一位是 [0-9a-fA-F] 时，一律把该字节也写成 `\\xNN` 形式。
    """
    hexdigits = set("0123456789abcdefABCDEF")
    out = []
    for b in bs:
        if b == 0x5C:
            out.append("\\\\")
        elif b == 0x22:
            out.append('\\"')
        elif 0x20 <= b < 0x7F and chr(b) not in hexdigits:
            out.append(chr(b))
        else:
            out.append("\\x%02x" % b)
    return "".join(out)


def collect_patches():
    """校验源 exe 并换算 RVA，返回补丁表。"""
    e = pe.Exe(SRC_EXE)
    data = e.data
    out = []
    for off, expect, patch, desc in PATCH_POINTS:
        if len(expect) != len(patch):
            raise RuntimeError(
                f"补丁点 {off:#x} 长度不等：expect {len(expect)} B / patch {len(patch)} B"
            )
        cur = bytes(data[off:off + len(expect)])
        if cur != expect:
            raise RuntimeError(
                f"补丁源不符：文件偏移 {off:#x} 期望 {expect.hex()}，实际 {cur.hex()}\n"
                f"  源: {SRC_EXE}\n"
                f"  该文件必须是官方 HD 引擎原样（backup/cn/）"
            )
        va = e.va_of(off)
        if va is None:
            raise RuntimeError(f"文件偏移 {off:#x} 不在任何节内")
        out.append({
            "file_offset": off,
            "rva": va - e.base,
            "va": va,
            "expect": expect,
            "patch": patch,
            "len": len(expect),
            "expect_c": c_escape(expect),
            "patch_c": c_escape(patch),
            "desc": desc,
            "section": e.section_of(va),
        })
    return out, e


def collect_data():
    """校验并返回常量数据写入点。只允许写进节内零填充区。"""
    e = pe.Exe(SRC_EXE)
    data = e.data
    out = []
    for off, blob, desc in DATA_POINTS:
        cur = bytes(data[off:off + len(blob)])
        if any(cur):
            raise RuntimeError(
                f"数据点 {off:#x} 所在区不是全零（实际 {cur.hex()}）"
                f"  只允许写进节内零填充区，避免破坏已有数据"
            )
        va = e.va_of(off)
        if va is None:
            raise RuntimeError(f"文件偏移 {off:#x} 不在任何节内")
        out.append({
            "file_offset": off,
            "va": va,
            "rva": va - e.base,
            "blob": blob,
            "len": len(blob),
            "section": e.section_of(va),
            "desc": desc,
        })
    return out


def write_header(patches, datas, postinfo):
    lines = [
        "/* 由 script/build_trigger.py 自动生成，请勿手改。",
        " *",
        " * 补丁点来自 backup/cn/HoshiMemo_HD.exe 校验 + 文件偏移到 RVA 换算；",
        " * 前两处缺一不可，见 doc/03-engine-mechanics.md 3.2；PostInit 挂点见 doc/06。",
        " */",
        "#ifndef TRIGGER_PATCHES_H",
        "#define TRIGGER_PATCHES_H",
        "",
        f'#define TRIGGER_NAME    "{TRIGGER_NAME}"',
        f'#define TRIGGER_VERSION "{TRIGGER_VERSION}"',
        f'#define TARGET_EXE      "{TARGET_EXE}"',
        f'#define TARGET_EXE_W    L"{TARGET_EXE}"',
        f'#define POSTINIT_CALL_RVA    0x{postinfo["call_rva"]:X}UL',
        f'#define POSTINIT_DISP_RVA    0x{postinfo["disp_rva"]:X}UL',
        f'#define POSTINIT_ORIG_DISP   0x{postinfo["orig_disp"]:X}UL',
        f'#define POSTINIT_TARGET_RVA  0x{postinfo["target_rva"]:X}UL',
        "",
        "typedef struct {",
        "    unsigned long rva;      /* 相对 ImageBase */",
        "    const unsigned char *expect;  /* 原始字节，不匹配即中止 */",
        "    const unsigned char *patch;   /* 替换字节（与 expect 等长） */",
        "    int len;                /* 字节数 */",
        "    const char   *desc;",
        "} TriggerPatch;",
        "",
        "static const TriggerPatch PATCH_TABLE[] = {",
    ]
    for p in patches:
        lines.append(
            f'    {{0x{p["rva"]:X}UL, (const unsigned char *)"{p["expect_c"]}", '
            f'(const unsigned char *)"{p["patch_c"]}", {p["len"]}, '
            f'"{p["desc"]}"}},   /* 文件 0x{p["file_offset"]:X} */'
        )
    lines += [
        "};",
        "",
        "#define NPATCH ((int)(sizeof(PATCH_TABLE) / sizeof(PATCH_TABLE[0])))",
        "",
        "/* 常量数据：写进节内零填充区，expect 必须全零（构建期已校验） */",
        "typedef struct {",
        "    unsigned long rva;      /* 相对 ImageBase */",
        "    const unsigned char *blob;    /* 写入内容（含结尾 NUL） */",
        "    int len;                /* 字节数 */",
        "    const char   *desc;",
        "} TriggerData;",
        "",
        "static const TriggerData DATA_TABLE[] = {",
    ]
    for x in datas:
        lines.append(
            f'    {{0x{x["rva"]:X}UL, (const unsigned char *)"{c_escape(x["blob"])}", '
            f'{x["len"]}, "{x["desc"]}"}},   /* 文件 0x{x["file_offset"]:X} */'
        )
    if not datas:
        lines.append("    {0UL, (const unsigned char *)\"\", 0, \"(none)\"},")
    lines += [
        "};",
        "",
        "#define NDATA ((int)(sizeof(DATA_TABLE) / sizeof(DATA_TABLE[0])))",
        "",
        "#endif /* TRIGGER_PATCHES_H */",
        "",
    ]
    os.makedirs(os.path.dirname(H_OUT), exist_ok=True)
    with open(H_OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))


def compile_trigger():
    gcc = find_i686_gcc()
    os.makedirs(os.path.dirname(OUT_EXE), exist_ok=True)
    os.makedirs(CACHE, exist_ok=True)

    # -l 必须在源文件之后；-s 去符号表，交付物更小。
    # --no-insert-timestamp：不写 PE 时间戳，否则同样的源码每次编译
    # 都产出不同哈希，selftest 的「已安装」断言会随重编而误报。
    cmd = [gcc, "-m32", "-mwindows", "-O2", "-s", "-Wall", "-Wextra",
           "-Wno-cast-function-type",
           "-I", os.path.join(HERE, "include"),
           "-I", os.path.join(HERE, "tool"),
           "-Wl,--no-insert-timestamp",
           "-o", OUT_EXE, C_SRC, "-luser32"]
    print("编译:")
    print("  " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    if r.stdout.strip():
        print(r.stdout.strip())
    if r.stderr.strip():
        print(r.stderr.strip())
    if r.returncode != 0:
        raise RuntimeError(f"编译失败（rc={r.returncode}）")
    if not os.path.isfile(OUT_EXE):
        raise RuntimeError("编译未产出 payload/Memoria.exe")


def write_meta(patches, src_sha, trigger_sha, trigger_size, datas):
    meta = {
        "generated_by": "script/build_trigger.py",
        "trigger": {
            "name": TRIGGER_NAME,
            "version": TRIGGER_VERSION,
            "arch": "x86 (i386)",
            "note": "运行期改写的目标 exe 与补丁点见下，payload 不含引擎副本",
        },
        "target": {
            "exe": TARGET_EXE,
            # 安装/校验脚本据此确认游戏目录里的官方 HD 引擎未被改动
            "sha256": src_sha,
            "size": os.path.getsize(SRC_EXE),
        },
        "patches": [
            {
                "rva": f"0x{p['rva']:X}",
                "file_offset": f"0x{p['file_offset']:X}",
                "va": f"0x{p['va']:X}",
                "expect": p["expect"].hex(),
                "patch": p["patch"].hex(),
                "len": p["len"],
                "section": p["section"],
                "desc": p["desc"],
            }
            for p in patches
        ],
        "data": [
            {
                "rva": f"0x{x['rva']:X}",
                "file_offset": f"0x{x['file_offset']:X}",
                "va": f"0x{x['va']:X}",
                "hex": x["blob"].hex(),
                "len": x["len"],
                "section": x["section"],
                "desc": x["desc"],
            }
            for x in datas
        ],
        "files": {
            "Memoria.exe": {"size": trigger_size, "sha256": trigger_sha},
        },
    }
    scripts = SCRIPT_NAME
    scn_path = os.path.join(paths.PAYLOAD, scripts)
    if os.path.isfile(scn_path):
        meta["files"][scripts] = {
            "size": os.path.getsize(scn_path),
            "sha256": sha256_file(scn_path),
        }
        regions = collect_script_regions(scn_path)
        if regions:
            meta["script_regions"] = regions
    with open(META, "w", encoding="utf-8") as f:
        f.write(json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
    return meta


def check():
    """校验 payload 与 METADATA 一致，且补丁点换算正确。"""
    if not os.path.isfile(META):
        print("[失败] 缺少 payload/METADATA.json")
        return 1
    meta = json.load(open(META, encoding="utf-8"))
    ok = True

    # 1. payload 文件哈希
    for name, info in meta["files"].items():
        p = os.path.join(paths.PAYLOAD, name)
        if not os.path.isfile(p):
            print(f"  [失败] payload 缺 {name}")
            ok = False
            continue
        got = sha256_file(p)
        good = got == info["sha256"] and os.path.getsize(p) == info["size"]
        print(f"  [{'OK' if good else '失败'}] {name:16} {info['size']:>9} B  {got[:16]}")
        ok = ok and good

    # 2. 补丁点仍能从官方源 exe 推导出来
    try:
        patches, _ = collect_patches()
    except RuntimeError as e:
        print(f"  [失败] {e}")
        return 1
    for p, m in zip(patches, meta["patches"]):
        good = (f"0x{p['rva']:X}" == m["rva"]
                and p["expect"].hex() == m["expect"]
                and p["patch"].hex() == m["patch"])
        print(f"  [{'OK' if good else '失败'}] RVA {m['rva']:>8} "
              f"文件 {m['file_offset']:>8}  {m['expect']}->{m['patch']}  {m['desc']}")
        ok = ok and good

    # 2b. 数据写入点仍能从官方源 exe 推导出来
    try:
        datas = collect_data()
    except RuntimeError as e:
        print(f"  [失败] {e}")
        return 1
    for x, m in zip(datas, meta.get("data", [])):
        good = (f"0x{x['rva']:X}" == m["rva"]
                and x["blob"].hex() == m["hex"])
        print(f"  [{'OK' if good else '失败'}] RVA {m['rva']:>8} "
              f"文件 {m['file_offset']:>8}  data {m['hex']}  {m['desc']}")
        ok = ok and good
    if len(datas) != len(meta.get("data", [])):
        print(f"  [失败] 数据点数量不符：推导 {len(datas)} / METADATA {len(meta.get('data', []))}")
        ok = False

    # 3. 目标 exe 期望哈希与备份一致
    got = sha256_file(SRC_EXE)
    good = got == meta["target"]["sha256"]
    print(f"  [{'OK' if good else '失败'}] 目标 {TARGET_EXE} 期望哈希 {got[:16]}")
    ok = ok and good

    # 4. PostInit 触发点仍能从官方 exe 推导出来
    try:
        postinfo = collect_postinit_source()
    except RuntimeError as e:
        print(f"  [失败] {e}")
        return 1
    print(f"  [OK] PostInit 触发点 RVA 0x{postinfo['call_rva']:X} -> "
          f"0x{postinfo['target_rva']:X}  disp=0x{postinfo['orig_disp']:08X}")

    # 5. 脚本关键区段指纹与当前 payload/scn.hcb 一致
    reg_meta = meta.get("script_regions")
    reg_now = collect_script_regions(os.path.join(paths.PAYLOAD, SCRIPT_NAME))
    if reg_meta and reg_now:
        same = (reg_meta.get("algorithm") == "sha256"
                and reg_meta.get("regions") == reg_now.get("regions"))
        print(f"  [{'OK' if same else '失败'}] script_regions 三区段指纹与 scn.hcb 一致")
        ok = ok and same
    else:
        print("  [失败] METADATA 缺 script_regions")
        ok = False

    print()
    print("结论：" + ("触发器与 METADATA 一致" if ok else "存在不一致"))
    return 0 if ok else 1


def main(argv):
    if len(argv) == 2 and argv[1] == "--check":
        return check()
    if len(argv) != 1:
        print(__doc__)
        return 2

    patches, e = collect_patches()
    print(f"补丁源: {SRC_EXE}")
    src_sha = sha256_bytes(e.data)
    print(f"  大小 {len(e.data)} B  SHA-256 {src_sha[:32]}…")
    print()

    print("补丁点（文件偏移 → RVA）:")
    for p in patches:
        print(f"  文件 0x{p['file_offset']:06X}  VA 0x{p['va']:06X}  "
              f"RVA 0x{p['rva']:06X}  {p['section']:6} "
              f"{p['expect'].hex()}→{p['patch'].hex()}  {p['desc']}")
    print()

    datas = collect_data()
    if datas:
        print("数据写入点（节内零填充区）:")
        for x in datas:
            print(f"  文件 0x{x['file_offset']:06X}  VA 0x{x['va']:06X}  "
                  f"RVA 0x{x['rva']:06X}  {x['section']:6} "
                  f"{x['blob'].hex()}  {x['desc']}")
        print()

    postinfo = collect_postinit_source()
    write_header(patches, datas, postinfo)
    print(f"已生成 {H_OUT}")
    print(f"PostInit 触发点 RVA 0x{postinfo['call_rva']:X} -> "
          f"0x{postinfo['target_rva']:X}  disp=0x{postinfo['orig_disp']:08X}")
    print()

    build_plugin_stub_header()
    print()
    compile_trigger()

    trigger_sha = sha256_file(OUT_EXE)
    trigger_size = os.path.getsize(OUT_EXE)
    print()
    print(f"输出: {OUT_EXE}")
    print(f"  大小 {trigger_size} B  SHA-256 {trigger_sha[:32]}…")
    print()

    meta = write_meta(patches, src_sha, trigger_sha, trigger_size, datas)
    print(f"METADATA: {META}")
    print(f"  记录 payload {len(meta['files'])} 个文件、{len(meta['patches'])} 个补丁点、{len(meta.get('data', []))} 个数据点")
    if meta.get("script_regions"):
        print("  script_regions: " + ", ".join(
            f"{k}={v['sha256'][:12]}" for k, v in meta["script_regions"]["regions"].items()))
    print()
    print("payload 里只有触发器，不含引擎副本 —— 引擎用游戏目录里的官方原文件。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
