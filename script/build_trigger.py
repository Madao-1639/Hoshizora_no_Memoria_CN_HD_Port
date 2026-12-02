"""构建零 DLL 触发器 payload/Memoria.exe，并刷新 payload/METADATA.json。

做法
----
1. 由 `backup/original/HoshiMemo_HD.exe` 校验两处补丁点的原始字节。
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
因此需要独立的 i686 工具链，由 `script/install_i686_toolchain.py` 装进 conda 环境。
选 msvcrt 版而非 ucrt 版：msvcrt 从 Windows 95 起就有，ucrt 要 Win10 的
Universal CRT，会抬高老系统的门槛。

用法
----
    python script/build_trigger.py              # 生成头文件 + 编译 + 刷新 METADATA
    python script/build_trigger.py --check      # 只校验 payload 与 METADATA 是否一致

编译器定位顺序：
    环境变量 HOSHIMEMO_MINGW_BIN
    → 工程根 paths.local.json 的 `mingw_bin`
    → 常见 conda 环境下的 Library/mingw-w64/bin
"""

import hashlib
import json
import os
import shutil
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
OUT_EXE = os.path.join(paths.PAYLOAD, "Memoria.exe")
META = os.path.join(paths.PAYLOAD, "METADATA.json")
CACHE = os.path.join(paths.TMP, "build")

TRIGGER_NAME = "HoshiMemo HD CN Trigger"
TRIGGER_VERSION = "1.0"

# 补丁点：文件偏移 + 期望原值 + 新值。
# 三处：前两处缺一不可（doc/03-engine-mechanics.md 3.2）；
# 第三处只影响字体枚举，不影响文本渲染，但不改的话字体选择器里看不到中文字体。
# 刻意不含 0x5b94d（文件名转换代码页必须保持 932）。
PATCH_POINTS = [
    (0x4C4DF, 0xA4, 0xA8,
     "codepage getter 932->936"),
    (0x2C62E, 0x80, 0x86,
     "CreateFontA charset -> GB2312"),
    (0x43764, 0x80, 0x86,
     "EnumFontFamiliesExA lfCharSet -> GB2312"),
]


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
        # winlibs 布局：<env>/mingw32/bin/
        cands.append(os.path.join(envroot, "mingw32", "bin", "i686-w64-mingw32-gcc.exe"))
        # 标准 mingw-w64 布局
        cands.append(os.path.join(envroot, "Library", "mingw-w64", "bin",
                                  "i686-w64-mingw32-gcc.exe"))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    raise RuntimeError(
        "找不到 i686 交叉编译器 i686-w64-mingw32-gcc.exe。\n"
        "  方式一：设环境变量 HOSHIMEMO_I686_GCC=<完整路径>\n"
        "  方式二：在 paths.local.json 里写 {\"i686_gcc\": \"<完整路径>\"}\n"
        "  方式三：python script/install_i686_toolchain.py --zip <winlibs-i686-msvcrt.zip>\n"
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


def collect_patches():
    """校验源 exe 并换算 RVA，返回补丁表。"""
    e = pe.Exe(SRC_EXE)
    data = e.data
    out = []
    for off, expect, patch, desc in PATCH_POINTS:
        cur = data[off]
        if cur != expect:
            raise RuntimeError(
                f"补丁源不符：文件偏移 {off:#x} 期望 {expect:#02X}，实际 {cur:#02X}\n"
                f"  源: {SRC_EXE}\n"
                f"  该文件必须是官方 HD 引擎原样（backup/original/）"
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
            "desc": desc,
            "section": e.section_of(va),
        })
    return out, e


def write_header(patches):
    lines = [
        "/* 由 script/build_trigger.py 自动生成，请勿手改。",
        " *",
        " * 补丁点来自 backup/original/HoshiMemo_HD.exe 校验 + 文件偏移到 RVA 换算；",
        " * 两处缺一不可，见 doc/03-engine-mechanics.md 3.2。",
        " */",
        "#ifndef TRIGGER_PATCHES_H",
        "#define TRIGGER_PATCHES_H",
        "",
        f'#define TRIGGER_NAME    "{TRIGGER_NAME}"',
        f'#define TRIGGER_VERSION "{TRIGGER_VERSION}"',
        f'#define TARGET_EXE      "{TARGET_EXE}"',
        f'#define TARGET_EXE_W    L"{TARGET_EXE}"',
        "",
        "typedef struct {",
        "    unsigned long rva;      /* 相对 ImageBase */",
        "    unsigned char expect;   /* 原始字节，不匹配即中止 */",
        "    unsigned char patch;    /* 替换字节（等长） */",
        "    const char   *desc;",
        "} TriggerPatch;",
        "",
        "static const TriggerPatch PATCH_TABLE[] = {",
    ]
    for p in patches:
        lines.append(
            f'    {{0x{p["rva"]:X}UL, 0x{p["expect"]:02X}, 0x{p["patch"]:02X}, '
            f'"{p["desc"]}"}},   /* 文件 0x{p["file_offset"]:X} */'
        )
    lines += [
        "};",
        "",
        "#define NPATCH ((int)(sizeof(PATCH_TABLE) / sizeof(PATCH_TABLE[0])))",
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

    # -l 必须在源文件之后；-s 去符号表，交付物更小
    cmd = [gcc, "-m32", "-mwindows", "-O2", "-s", "-Wall", "-Wextra",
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


def write_meta(patches, src_sha, trigger_sha, trigger_size):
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
                "expect": f"{p['expect']:02x}",
                "patch": f"{p['patch']:02x}",
                "section": p["section"],
                "desc": p["desc"],
            }
            for p in patches
        ],
        "files": {
            "Memoria.exe": {"size": trigger_size, "sha256": trigger_sha},
        },
    }
    scripts = ".cn.hcb"
    if os.path.isfile(os.path.join(paths.PAYLOAD, scripts)):
        meta["files"][scripts] = {
            "size": os.path.getsize(os.path.join(paths.PAYLOAD, scripts)),
            "sha256": sha256_file(os.path.join(paths.PAYLOAD, scripts)),
        }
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
                and f"{p['expect']:02x}" == m["expect"]
                and f"{p['patch']:02x}" == m["patch"])
        print(f"  [{'OK' if good else '失败'}] RVA {m['rva']:>8} "
              f"文件 {m['file_offset']:>8}  {m['expect']}->{m['patch']}  {m['desc']}")
        ok = ok and good

    # 3. 目标 exe 期望哈希与备份一致
    got = sha256_file(SRC_EXE)
    good = got == meta["target"]["sha256"]
    print(f"  [{'OK' if good else '失败'}] 目标 {TARGET_EXE} 期望哈希 {got[:16]}")
    ok = ok and good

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
              f"{p['expect']:02X}→{p['patch']:02X}  {p['desc']}")
    print()

    write_header(patches)
    print(f"已生成 {H_OUT}")
    print()

    compile_trigger()

    trigger_sha = sha256_file(OUT_EXE)
    trigger_size = os.path.getsize(OUT_EXE)
    print()
    print(f"输出: {OUT_EXE}")
    print(f"  大小 {trigger_size} B  SHA-256 {trigger_sha[:32]}…")
    print()

    meta = write_meta(patches, src_sha, trigger_sha, trigger_size)
    print(f"METADATA: {META}")
    print(f"  记录 payload {len(meta['files'])} 个文件、{len(meta['patches'])} 个补丁点")
    print()
    print("payload 里只有触发器，不含引擎副本 —— 引擎用游戏目录里的官方原文件。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
