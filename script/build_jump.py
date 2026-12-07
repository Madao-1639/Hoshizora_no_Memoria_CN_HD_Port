"""从稳定的 scn.hcb 派生「文本回跳」版本，输出 payload/scn.hcb.jump。

这是什么
--------
可选功能：让历史记录（backlog）里的台词可以点回去，回到那一句继续游戏。

    左键点台词行首的角色头像 / 扩音器图标 → 重播这一句的语音
    左键点这一行的其他位置                 → 回到这一句
    仅悬停 / 移入移出                       → 无反应

默认不启用。用户想用时，从包内的「可选功能-文本回跳/」里复制 scn.hcb
覆盖到游戏目录。

为什么是「派生」而不是独立维护
------------------------------
稳定脚本 `payload/scn.hcb` 本身是流水线产物：

    resource/source/cn_script_orig.hcb
      → script/fix_script_spte.py   拼写修正
      → script/fix_font_demo.py     字体预览演示句
      → payload/scn.hcb             稳定产物
      → script/build_jump.py        ← 本脚本，再派生出回跳版
      → payload/scn.hcb.jump        可选功能产物

每次重建都从**当次**的 `payload/scn.hcb` 出发，所以稳定版一改，回跳版
自动跟上，不存在两份需要手工对齐的 HCB。

为什么补丁点要严格校验
----------------------
`METADATA.json` 只记录「文件有没有被改过」，可以过期；下面三条断言的是
「要改的位置对不对」。稳定脚本将来改动这几处时必须**构建失败**，
而不是悄悄改错地方生成一份静默损坏的 HCB。

用法
----
    python script/build_jump.py             # 生成 payload/scn.hcb.jump
    python script/build_jump.py --check     # 只校验现有产物是否与稳定版同源
    python script/build_jump.py --dry-run   # 只打印计划，不写文件
"""

import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tool"))
import hcb  # noqa: E402

PAYLOAD = os.path.join(ROOT, "payload")
BASE_HCB = os.path.join(PAYLOAD, "scn.hcb")
OUT_HCB = os.path.join(PAYLOAD, "scn.hcb.jump")
META = os.path.join(PAYLOAD, "METADATA.json")

# ---- 接入点 ------------------------------------------------------------
#
# 为什么挂在 0x802DC 而不是 0x808F6
#   0x8074D 内部有 guard：0x8085C 要求 1 <= g976 <= 5 才继续，
#   而这只有在「点中行底板」时才成立。点图标时行底板不命中、g976 不被
#   更新，guard 会直接跳过 —— 放在 0x808F6 的检测是死代码。
#   0x802DC 的 call 0x8074D 是每帧无条件执行，且是函数边界。
CALL_AT = 0x0802DC
NATIVE_FN = 0x08074D
CALL_ORIG = bytes([0x02]) + struct.pack("<I", NATIVE_FN)   # call 0x8074D

HOOK_AT = 0x0808F6
HOOK_ORIG = bytes([0x0F]) + struct.pack("<H", 976) + bytes([0x0C, 0x01])  # push_global 976 ; push_i8 1

JUMPBACK = 0x490F3F          # A 段回跳代码（A 判据落空分支）
VOICE_RESUME = 0x0808FB      # 原生语音链续点

# ---- 引擎常量 ----------------------------------------------------------
#
# 图标槽位不是固定图元，而是动态映射的（见 0x80883）：
#     图标 prim = 2510 + g987[历史行]
# 三组图元都按同样偏移挂进行组（+r → 2530+r）：
#     2539..2543  行内文字
#     2551..2555  角色头像
#     2510..2514  扩音器
# `g987` 在 0x80D32 逐项写入，是「历史行 → 行组槽位」的映射，滚动后会错位。
# 硬编码 2551+行 而不查表，就会飘到上一行。
ICON_SETS = (2510, 2551)
ICON_ROWS = 5
G_TABLE_ICON = 987
G976 = 976
GFLAG = 1632                 # 空闲 volatile 全局，只在本补丁的块 A/B 间传递

SYSCALL_PRIM_HIT = 76
SYSCALL_INPUT_GET_DOWN = 31
BIT_LEFT_CLICK = 2           # KeyCode::LeftClick = 2，bit_for = 1 << 2

OP_INIT_STACK = 0x01
OP_CALL = 0x02
OP_SYSCALL = 0x03
OP_RETV = 0x05
OP_JMP = 0x06
OP_JZ = 0x07
OP_PUSH_NIL = 0x08
OP_PUSH_TRUE = 0x09
OP_PUSH_I16 = 0x0B
OP_PUSH_I8 = 0x0C
OP_PUSH_GLOBAL = 0x0F
OP_PUSH_GLOBAL_TABLE = 0x11
OP_PUSH_RETURN = 0x14
OP_POP_GLOBAL = 0x15
OP_ADD = 0x1A
OP_BIT_TEST = 0x1F
OP_EQ = 0x22


def emit_block_a(base):
    """每帧调用的入口块。

    必须在 0x802DC，因为它是「每帧无条件执行」且栈帧干净的边界。
    悬停保护靠 InputGetDown：PrimHit 只判断光标在矩形内，与按不按键无关，
    不加这道检查就会一移进图标就重播。
    """
    out = bytearray()
    out += bytes([OP_INIT_STACK, 0x01, 0x03])       # args=1 locals=3，与 0x8074D 同签名

    # 清标志
    out += bytes([OP_PUSH_NIL])
    out += bytes([OP_POP_GLOBAL]) + struct.pack("<H", GFLAG)

    # 只有左键按下才检测
    out += bytes([OP_SYSCALL]) + struct.pack("<H", SYSCALL_INPUT_GET_DOWN)
    out += bytes([OP_PUSH_RETURN])
    out += bytes([OP_PUSH_I8, BIT_LEFT_CLICK])
    out += bytes([OP_BIT_TEST])
    out += bytes([OP_JZ]) + struct.pack("<I", 0)
    no_click_slot = len(out) - 4

    starts, miss_slots, hit_slots = [], [], []
    for row in range(ICON_ROWS):
        for base_prim in ICON_SETS:
            starts.append(len(out))
            # prim = base_prim + g987[row]
            out += bytes([OP_PUSH_I16]) + struct.pack("<H", base_prim)
            out += bytes([OP_PUSH_I8, row])
            out += bytes([OP_PUSH_GLOBAL_TABLE]) + struct.pack("<H", G_TABLE_ICON)
            out += bytes([OP_ADD])
            out += bytes([OP_PUSH_TRUE])            # flag=true：跳过自身 draw_flag
            out += bytes([OP_SYSCALL]) + struct.pack("<H", SYSCALL_PRIM_HIT)
            out += bytes([OP_PUSH_RETURN])
            out += bytes([OP_PUSH_TRUE])
            out += bytes([OP_EQ])
            out += bytes([OP_JZ]) + struct.pack("<I", 0)
            miss_slots.append(len(out) - 4)
            # 命中：g976 = row+1。自己写，不读旧值 —— 点图标时行底板不命中，
            # g976 还是上一次点击的残留。
            out += bytes([OP_PUSH_I8, row + 1])
            out += bytes([OP_POP_GLOBAL]) + struct.pack("<H", G976)
            out += bytes([OP_PUSH_TRUE])
            out += bytes([OP_POP_GLOBAL]) + struct.pack("<H", GFLAG)
            out += bytes([OP_JMP]) + struct.pack("<I", 0)
            hit_slots.append(len(out) - 4)

    forward = len(out)
    struct.pack_into("<I", out, no_click_slot, base + forward)
    for i, off in enumerate(miss_slots):
        nxt = starts[i + 1] if i + 1 < len(starts) else forward
        struct.pack_into("<I", out, off, base + nxt)
    for off in hit_slots:
        struct.pack_into("<I", out, off, base + forward)

    # 走原生流程，返回值原样交还调用方
    out += bytes([OP_PUSH_TRUE])
    out += bytes([OP_CALL]) + struct.pack("<I", NATIVE_FN)
    out += bytes([OP_PUSH_RETURN])
    out += bytes([OP_RETV])
    return bytes(out)


def emit_block_b(base):
    """0x808F6 接入：按标志决定语音还是回跳。

    此处仅点击可达 —— 0x808F1 的 jz 会在无按键时跳过整段。
    """
    voice = bytearray()
    voice += bytes([OP_PUSH_GLOBAL]) + struct.pack("<H", G976)
    voice += bytes([OP_PUSH_I8, 1])                 # 补回被覆盖的两条指令
    voice += bytes([OP_JMP]) + struct.pack("<I", VOICE_RESUME)

    out = bytearray()
    out += bytes([OP_PUSH_GLOBAL]) + struct.pack("<H", GFLAG)
    out += bytes([OP_PUSH_TRUE])
    out += bytes([OP_EQ])
    out += bytes([OP_JZ]) + struct.pack("<I", base + 10 + len(voice))
    out += voice
    out += bytes([OP_JMP]) + struct.pack("<I", JUMPBACK)
    return bytes(out)


def sha256_bytes(b):
    import hashlib
    return hashlib.sha256(b).hexdigest()


def sha256_file(p):
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def check_patch_points(data):
    """严格校验接入点。这是「要改的位置对不对」，不能降级为警告。"""
    if data[CALL_AT:CALL_AT + 5] != CALL_ORIG:
        raise SystemExit(
            f"[失败] {CALL_AT:#x} 期望 {CALL_ORIG.hex(' ')}（call {NATIVE_FN:#x}），"
            f"实际 {data[CALL_AT:CALL_AT + 5].hex(' ')}\n"
            "       稳定脚本在这附近的指令变了，回跳补丁需要重新确认接入点。")
    if data[HOOK_AT:HOOK_AT + 5] != HOOK_ORIG:
        raise SystemExit(
            f"[失败] {HOOK_AT:#x} 期望 {HOOK_ORIG.hex(' ')}"
            f"（push_global 976 ; push_i8 1），实际 {data[HOOK_AT:HOOK_AT + 5].hex(' ')}")


def verify_product(path, base_sha):
    """产物自检：能被反解析、补丁点已生效、追加块结构完好。

    `stray`（无法解析的字节）不能要求为 0：官方 CN 脚本本身在代码区末尾就有
    49 字节非指令尾巴（外移长句的残留，见 doc/02），补丁不会改动它。
    正确判据是「与基线一致」，不是「归零」。
    """
    h = hcb.Hcb.from_file(path)
    list(h.iter_ops())

    base = hcb.Hcb.from_file(BASE_HCB)
    list(base.iter_ops())
    if len(h.stray_bytes) != len(base.stray_bytes):
        return (f"stray 数量变了：基线 {len(base.stray_bytes)}，"
                f"产物 {len(h.stray_bytes)}")

    data = h.data
    if data[CALL_AT] != OP_CALL:
        return f"{CALL_AT:#x} 不是 call"
    if data[HOOK_AT] != OP_JMP:
        return f"{HOOK_AT:#x} 不是 jmp"
    if not list(h.trailer_ops()):
        return "追加块为空"
    return None


def do_check():
    if not os.path.isfile(OUT_HCB):
        print(f"[失败] {os.path.relpath(OUT_HCB, ROOT)} 不存在，先跑一次 build_jump.py")
        return 1
    if not os.path.isfile(BASE_HCB):
        print(f"[失败] {os.path.relpath(BASE_HCB, ROOT)} 不存在")
        return 1
    base_sha = sha256_file(BASE_HCB)
    out_sha = sha256_file(OUT_HCB)
    err = verify_product(OUT_HCB, base_sha)
    if err:
        print(f"[失败] {os.path.relpath(OUT_HCB, ROOT)}: {err}")
        return 1
    print(f"稳定脚本  {os.path.relpath(BASE_HCB, ROOT)}  {base_sha[:16]}…")
    print(f"回跳脚本  {os.path.relpath(OUT_HCB, ROOT)}  {out_sha[:16]}…")
    print("结论：产物结构完好（同源性请跑 script/selftest.py 核对）")
    return 0


def main(argv):
    if "--check" in argv:
        return do_check()
    dry = "--dry-run" in argv

    if not os.path.isfile(BASE_HCB):
        print(f"[失败] {os.path.relpath(BASE_HCB, ROOT)} 不存在")
        print("       先跑 script/fix_script_spte.py 与 script/fix_font_demo.py")
        return 1

    src = bytearray(open(BASE_HCB, "rb").read())
    base_sha = sha256_bytes(bytes(src))

    # 基线一致性：METADATA 有记录就核对，没有就只提示（不中断）。
    # 理由：调回跳参数时不想被迫重跑 build_trigger.py。
    if os.path.isfile(META):
        try:
            meta = json.load(open(META, encoding="utf-8"))
            rec = (meta.get("files") or {}).get("scn.hcb")
        except (OSError, ValueError):
            rec = None
        if rec is None:
            print("[提示] METADATA.json 未记录 scn.hcb，跳过基线核对")
        elif rec.get("sha256") != base_sha:
            print(f"[提示] scn.hcb 与 METADATA 记录不符")
            print(f"       METADATA {rec.get('sha256')[:16]}…  实际 {base_sha[:16]}…")
            print("       可能刚改过脚本、还没重跑 build_trigger.py；继续构建")
        else:
            print(f"[OK] 基线与 METADATA 一致（{base_sha[:16]}…）")

    check_patch_points(bytes(src))

    base_a = len(src)
    block_a = emit_block_a(base_a)
    base_b = base_a + len(block_a)
    block_b = emit_block_b(base_b)

    out = bytearray(src)
    out += block_a
    out += block_b
    struct.pack_into("<I", out, CALL_AT + 1, base_a)
    out[HOOK_AT] = OP_JMP
    struct.pack_into("<I", out, HOOK_AT + 1, base_b)

    print()
    print(f"稳定脚本    {os.path.relpath(BASE_HCB, ROOT)}  {len(src)} B  {base_sha[:16]}…")
    print(f"块 A        {base_a:#x}  {len(block_a)} B   （{CALL_AT:#x} 每帧接入）")
    print(f"块 B        {base_b:#x}  {len(block_b)} B   （{HOOK_AT:#x} 仅点击可达）")
    print(f"检测图元    " + " / ".join(f"{b}+t{G_TABLE_ICON}[行]" for b in ICON_SETS))
    print(f"标志全局    g{GFLAG}")
    print(f"产物大小    {len(out)} B（新增 {len(out) - len(src)} B）")

    if dry:
        print()
        print("--dry-run：未写文件")
        return 0

    open(OUT_HCB, "wb").write(bytes(out))
    out_sha = sha256_bytes(bytes(out))

    err = verify_product(OUT_HCB, base_sha)
    if err:
        os.remove(OUT_HCB)
        print(f"[失败] 产物自检未通过：{err}")
        return 1

    print(f"产物        {os.path.relpath(OUT_HCB, ROOT)}  {out_sha[:16]}…")
    print()
    print("完成。下一步：python script/make_release.py --7z 把可选功能打进两个包。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
