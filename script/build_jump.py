"""从稳定脚本派生「文本回跳」版本。

结构完整复刻自上游（12 处接入 + 4 个辅助函数 + 64 位环形位图），
**只替换触发方式**：上游按 `cursor_x < 960` 切左右半屏，
这里改为「点图标区 → 语音，点行内其他位置 → 回跳」。

状态变量
--------
    g_gen      1490   代次计数器（0..63 环形）
    g_pending  1492   待写槽的代次
    g_rowgen   1493   当前历史行所属代次
    g_phase    1494   状态机：nil 空闲 / 1 待捕获 / 2 已捕获
    g_have     1460   本轮是否已快照
    g_load     1615   待读档槽号
    g_total    3062   绝对代次（不取模）
    t_bitmap   1459   代次位图（64 项）
    g_bm0/1/2  2590/2591/2598  三段位图（24+24+16）

接入点
------
    0x4F43E  历史写入路径1（+ 0x4FA28）
    0x4F531  历史写入路径2（+ 0x4F6C2）
    0x3782C  快照前
    0x3784E  快照后
    0x4FC67  快照返回
    0x4FD48  输入检查
    0x4FCA4  离开前
    0x4FE89  二次快照
    0x802B9  状态清理
    0x808F6  点击判定  ← 触发方式改这里

用法
----
    python script/build_jump.py [--check] [--dry-run]
"""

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

# ---- 状态槽位：构建时从脚本的空闲全局里动态分配 ----------------------
#
# 换脚本后原来写死的 1490/1492/... 可能被新脚本占用，因此不硬编码。
# 按用途分两类（与上游同策略）：
#   PERSIST 需要跨存档保留（写进 non_volatile 区）
#   VOLATILE 只是帧内/本次会话的状态（写进 volatile 区）
#
# NEED_PERSIST / NEED_VOLATILE 声明「需要几个」，具体编号在 build 时定。
NEED_PERSIST = 9      # gen, pending, rowgen, phase, have, load, total,
                      # bitmap, bm0/bm1/bm2 之中需要保留的部分
NEED_VOLATILE = 4     # flag, tmp, 加余量

# 具体编号，由 resolve_globals() 填充
G_GEN = G_PENDING = G_ROWGEN = G_PHASE = G_HAVE = G_LOAD = G_TOTAL = 0
T_BITMAP = G_BM0 = G_BM1 = G_BM2 = 0
G_FLAG = G_TMP = 0
G_NOOP = 0            # clean 里清的那个槽（原 g119 是脚本自用的，不能碰）

G976 = 976
T_SLOT = 987
T_AGE = 984
SLOT_BASE = 600
SLOT_CNT = 64



# ---- 图标区（触发方式的唯一改动）--------------------------------------
ICON_SETS = (2510, 2551)
ICON_ROWS = 5
G_FLAG = 1632
G_ICON = 2599
G_TMP = 1635

SC_PRIM_HIT = 76
SC_INPUT_GET_DOWN = 31
SC_HISTORY_SET = 26
SC_HISTORY_GET = 25
SC_SAVE_WRITE = 96
SC_SAVE_DATA = 95
SC_LOAD = 40
SC_THREAD_NEXT = 133
SC_INPUT_STATE = 34
SC_CONTROL_PULSE = 9
BIT_LEFT_CLICK = 2

O_INIT = 0x01
O_CALL = 0x02
O_SC = 0x03
O_RET0 = 0x04
O_RETV = 0x05
O_JMP = 0x06
O_JZ = 0x07
O_NIL = 0x08
O_TRUE = 0x09
O_I16 = 0x0B
O_I8 = 0x0C
O_G = 0x0F
O_ST = 0x10
O_GT = 0x11
O_RET = 0x14
O_GP = 0x15
O_LC = 0x16
O_GTP = 0x17
O_ADD = 0x1A
O_SUB = 0x1B
O_MUL = 0x1C
O_MOD = 0x1E
O_BIT = 0x1F
O_GE = 0x25
O_LT = 0x26
O_GT_ = 0x24
O_EQ = 0x22
O_NEQ = 0x23


# ---- 返回目标：全部相对注入点表达，注入点平移时自动跟随 ----------------
#
# 语法：REL[目标名] = (注入点名, 相对偏移)
# 每个偏移都已在当前脚本上核对落在指令边界。
INJ = {
    "hist1":  0x4F43E,
    "hist1b": 0x4FA28,
    "hist2":  0x4F531,
    "hist2b": 0x4F6C2,
    "pre":    0x3782C,
    "post":   0x3784E,
    "ret":    0x4FC67,
    "inchk":  0x4FD48,
    "leave":  0x4FCA4,
    "snap2":  0x4FE89,
    "clean":  0x802B9,
    "blkA":   0x802DC,
    "click":  0x808F6,
}

REL = {
    "hist1_ret":   ("hist1", 5),     # push_global g110
    "hist1b_ret":  ("hist1b", 5),    # push_nil
    "pre_ret":     ("pre", 5),       # call 0x37423
    "post_cb":     ("post", 5),      # call 0x378DA 快照回调
    "post_exit":   ("post", 10),     # ret0
    "ret_a":       ("ret", 8),       # call 0x37829
    "ret_b":       ("ret", 13),      # push_nil
    "inchk_ret":   ("inchk", 6),     # push_true
    "leave_ret":   ("leave", 6),     # bit_test
    "snap2_ret":   ("snap2", 6),     # push_stack
    "blkA_ret":    ("blkA", 5),      # push_return
    "click_voice": ("click", 5),     # sub（语音链）
}


def rel(name):
    """取「注入点 + 相对偏移」的目标地址。"""
    base_name, off = REL[name]
    return INJ[base_name] + off


def hcb_global_layout(data):
    """读出脚本的全局分区与已用集合。"""
    sdo = struct.unpack_from("<I", data, 0)[0]
    nv = struct.unpack_from("<H", data, sdo + 4)[0]
    vol = struct.unpack_from("<H", data, sdo + 6)[0]
    return nv, vol


def used_globals(h):
    """扫描全脚本，收集被引用的全局/表编号。"""
    used = set()
    for a, op, arg in h.iter_ops():
        if op in (0x0F, 0x15, 0x11, 0x17, 0x12, 0x18) and len(arg) == 2:
            used.add(struct.unpack("<H", arg)[0])
    return used


def resolve_globals(data, h):
    """从空闲全局里分配本补丁需要的槽位。

    换脚本后写死的编号可能已被占用，所以每次构建都重新挑。
    失败即中止 —— 宁可不动，也不能和脚本自己的全局撞车。
    """
    global G_GEN, G_PENDING, G_ROWGEN, G_PHASE, G_HAVE, G_LOAD, G_TOTAL
    global T_BITMAP, G_BM0, G_BM1, G_BM2, G_FLAG, G_TMP, G_NOOP

    nv, vol = hcb_global_layout(data)
    used = used_globals(h)

    # 与上游一致：从 256 起找，避开低索引（引擎/脚本惯用区）
    free_nv = [x for x in range(256, nv) if x not in used]
    free_vol = [x for x in range(nv, nv + vol) if x not in used]

    if len(free_nv) < NEED_PERSIST or len(free_vol) < NEED_VOLATILE:
        raise SystemExit(
            "[失败] 空闲全局不足：persistent 需 %d 有 %d，volatile 需 %d 有 %d"
            % (NEED_PERSIST, len(free_nv), NEED_VOLATILE, len(free_vol)))

    it = iter(free_nv)
    G_GEN = next(it)
    G_PENDING = next(it)
    G_ROWGEN = next(it)
    G_PHASE = next(it)
    G_HAVE = next(it)
    G_LOAD = next(it)
    G_TOTAL = next(it)
    T_BITMAP = next(it)
    G_BM0 = next(it)

    # 位图剩下的两段从剩余 persistent 里取；不够就用 volatile 的持久替代
    rest_nv = [x for x in free_nv if x > G_BM0]
    spare = rest_nv + [x for x in free_vol if x not in
                       (G_GEN, G_PENDING, G_ROWGEN, G_PHASE, G_HAVE,
                        G_LOAD, G_TOTAL, T_BITMAP, G_BM0)]
    G_BM1 = spare[0]
    G_BM2 = spare[1]
    G_NOOP = spare[2]

    it2 = iter(x for x in free_vol if x not in
               (G_BM1, G_BM2, G_NOOP))
    G_FLAG = next(it2)
    G_TMP = next(it2)

    return {
        "gen": G_GEN, "pending": G_PENDING, "rowgen": G_ROWGEN,
        "phase": G_PHASE, "have": G_HAVE, "load": G_LOAD,
        "total": G_TOTAL, "bitmap": T_BITMAP,
        "bm0": G_BM0, "bm1": G_BM1, "bm2": G_BM2,
        "flag": G_FLAG, "tmp": G_TMP, "noop": G_NOOP,
    }


def g(x):
    return bytes([O_G]) + struct.pack("<H", x)


def gp(x):
    return bytes([O_GP]) + struct.pack("<H", x)


def gt(x):
    return bytes([O_GT]) + struct.pack("<H", x)


def gtp(x):
    return bytes([O_GTP]) + struct.pack("<H", x)


def st(n):
    return bytes([O_ST, n & 0xFF])


def lc(n):
    return bytes([O_LC, n & 0xFF])


def i8(v):
    return bytes([O_I8, v & 0xFF])


def i16(v):
    return bytes([O_I16]) + struct.pack("<H", v)


def sc(n):
    return bytes([O_SC]) + struct.pack("<H", n)


def call(a):
    return bytes([O_CALL]) + struct.pack("<I", a)


def jmp(a):
    return bytes([O_JMP]) + struct.pack("<I", a)


def jz(a):
    return bytes([O_JZ]) + struct.pack("<I", a)


# ---- 接入点定义 -------------------------------------------------------
HOOKS = [
    # (偏移, 原生字节, 替换后剩余字节的填充, 说明)
    # 上游对 8 字节位点补 04 04 04（jmp + 三个 ret0），
    # 对 6 字节位点补 00 04，保证剩余字节成为合法指令而不是游离垃圾。
    (0x4F43E, bytes.fromhex("0fe4001600"), b"", "历史写入1"),
    (0x4FA28, bytes.fromhex("0808031a00"), b"", "历史写入1b"),
    (0x4F531, bytes.fromhex("0c020f1401031a00"), bytes.fromhex("040404"), "历史写入2"),
    (0x4F6C2, bytes.fromhex("0c020f1401031a00"), bytes.fromhex("040404"), "历史写入2b"),
    (0x3782C, bytes.fromhex("0bf6000c00"), b"", "快照前"),
    (0x3784E, bytes.fromhex("0758780300"), b"", "快照后"),
    (0x4FC67, bytes.fromhex("0674fc0400"), b"", "快照返回"),
    (0x4FD48, bytes.fromhex("08160f0fc300"), bytes.fromhex("04"), "输入检查"),
    (0x4FCA4, bytes.fromhex("032200140c01"), bytes.fromhex("04"), "离开前"),
    (0x4FE89, bytes.fromhex("038500141613"), bytes.fromhex("04"), "二次快照"),
    (0x802B9, bytes.fromhex("060b030800"), b"", "状态清理"),
    (0x802DC, bytes.fromhex("024d070800"), b"", "诊断A"),
    (0x808F6, bytes.fromhex("0fd0030c01"), b"", "点击判定"),
]


# ======================================================================
# 辅助块
# ======================================================================
def emit_alloc(base):
    """分配槽：位图满则清空，返回前确保 g_gen/g_rowgen 有初值。"""
    o = bytearray()
    o += bytes([O_INIT, 0x00, 0x00])
    o += i8(SLOT_CNT)
    o += gt(T_BITMAP)
    o += jz(0)
    jz_have = len(o) - 4
    o += bytes([O_RET0])
    struct.pack_into("<I", o, jz_have, base + len(o))
    o += i8(SLOT_CNT)
    o += i8(1)
    o += gtp(T_BITMAP)
    o += bytes([O_NIL])
    o += gp(G_GEN)
    o += bytes([O_NIL])
    o += gp(G_ROWGEN)
    o += bytes([O_RET0])
    return bytes(o)


def emit_mark_done(base, alloc_at):
    """标记已写完：分配槽 + 状态机置 1 + 写语音字段。"""
    o = bytearray()
    o += bytes([O_INIT, 0x00, 0x00])
    o += call(alloc_at)
    o += i8(1)
    o += gp(G_PHASE)
    o += i8(2)
    o += g(276)
    o += sc(SC_HISTORY_SET)
    o += bytes([O_RET0])
    return bytes(o)


def emit_bitmap(base):
    """位图读写：f(gen, value) -> 旧值；value 为 nil 时只查询。"""
    o = bytearray()
    o += bytes([O_INIT, 0x02, 0x05])
    o += st(-3)
    o += i8(SLOT_CNT)
    o += bytes([O_MOD])
    o += lc(0)

    o += st(0)
    o += i8(24)
    o += bytes([O_LT])
    o += jz(0)
    jz0 = len(o) - 4
    o += g(G_BM0)
    o += jmp(0)
    jmp0 = len(o) - 4
    struct.pack_into("<I", o, jz0, base + len(o))

    o += st(0)
    o += i8(48)
    o += bytes([O_LT])
    o += jz(0)
    jz1 = len(o) - 4
    o += g(G_BM1)
    o += jmp(0)
    jmp1 = len(o) - 4
    struct.pack_into("<I", o, jz1, base + len(o))

    o += g(G_BM2)
    here = base + len(o)
    struct.pack_into("<I", o, jmp0, here)
    struct.pack_into("<I", o, jmp1, here)
    o += lc(1)

    o += st(1)
    o += bytes([O_NIL])
    o += bytes([O_EQ])
    o += jz(0)
    jz_n = len(o) - 4
    o += i8(0)
    o += lc(1)
    struct.pack_into("<I", o, jz_n, base + len(o))

    o += i8(1)
    o += lc(2)
    o += st(0)
    o += i8(24)
    o += bytes([O_MOD])
    o += lc(3)

    # 计算第 idx 位的权重
    loop_top = len(o)
    o += st(3)
    o += i8(0)
    o += bytes([O_GT_])
    o += jz(0)
    jz_loop = len(o) - 4
    o += st(2)
    o += i8(2)
    o += bytes([O_MUL])
    o += lc(2)
    o += st(3)
    o += i8(1)
    o += bytes([O_SUB])
    o += lc(3)
    o += jmp(base + loop_top)
    struct.pack_into("<I", o, jz_loop, base + len(o))

    o += st(1)
    o += st(2)
    o += i8(2)
    o += bytes([O_MUL])
    o += bytes([O_MOD])
    o += st(2)
    o += bytes([O_GE])
    o += jz(0)
    jz_b = len(o) - 4
    o += i8(1)
    o += jmp(0)
    jmp_b = len(o) - 4
    struct.pack_into("<I", o, jz_b, base + len(o))
    o += i8(0)
    struct.pack_into("<I", o, jmp_b, base + len(o))
    o += lc(4)

    # value 为 nil → 返回旧位
    o += st(-2)
    o += bytes([O_NIL])
    o += bytes([O_EQ])
    o += jz(0)
    jz_v = len(o) - 4
    o += st(4)
    o += bytes([O_RETV])
    struct.pack_into("<I", o, jz_v, base + len(o))

    # 更新位
    o += st(1)
    o += st(-2)
    o += st(4)
    o += bytes([O_SUB])
    o += st(2)
    o += bytes([O_MUL])
    o += bytes([O_ADD])
    o += lc(1)

    o += st(0)
    o += i8(24)
    o += bytes([O_LT])
    o += jz(0)
    jz_w0 = len(o) - 4
    o += st(1)
    o += gp(G_BM0)
    o += bytes([O_RET0])
    struct.pack_into("<I", o, jz_w0, base + len(o))

    o += st(0)
    o += i8(48)
    o += bytes([O_LT])
    o += jz(0)
    jz_w1 = len(o) - 4
    o += st(1)
    o += gp(G_BM1)
    o += bytes([O_RET0])
    struct.pack_into("<I", o, jz_w1, base + len(o))

    o += st(1)
    o += gp(G_BM2)
    o += bytes([O_RET0])
    return bytes(o)


# ======================================================================
# 12 个接入块
# ======================================================================
def emit_hist1(base, alloc_at):
    """0x4F43E：历史写入路径1。

    原生被扣掉：push_global g228 ; local_copy 0
    """
    o = bytearray()
    o += bytes([O_NIL])
    o += gp(G_PENDING)
    o += bytes([O_NIL])
    o += gp(G_PHASE)
    o += bytes([O_NIL])
    o += gp(G_HAVE)
    o += g(228)
    o += lc(0)
    o += jmp(rel("hist1_ret"))
    return bytes(o)


def emit_hist1b(base, alloc_at):
    """0x4FA28：历史写入路径1 的另一入口。

    原生被扣掉：push_nil ; push_nil ; HistorySet
    """
    o = bytearray()
    o += bytes([O_NIL])
    o += bytes([O_NIL])
    o += sc(SC_HISTORY_SET)
    o += call(alloc_at)

    o += g(G_GEN)
    o += bytes([O_NIL])
    o += bytes([O_EQ])
    o += jz(0)
    jz_n = len(o) - 4
    o += i8(0)
    o += gp(G_GEN)
    struct.pack_into("<I", o, jz_n, base + len(o))

    o += g(G_GEN)
    o += i8(1)
    o += bytes([O_ADD])
    o += gp(G_GEN)

    # 位图清零该代次
    o += g(G_GEN)
    o += i8(SLOT_CNT)
    o += bytes([O_MOD])
    o += g(G_ROWGEN)
    o += gtp(T_BITMAP)
    o += bytes([O_NIL])
    o += gp(G_ROWGEN)
    o += jmp(rel("hist1b_ret"))
    return bytes(o)


def emit_hist2(base, mark_at, resume):
    """0x4F531 / 0x4F6C2：历史写入路径2。

    原生被扣掉：i8 2 ; g276 ; HistorySet
    """
    o = bytearray()
    o += call(mark_at)
    o += jmp(resume)
    return bytes(o)


def emit_snap_pre(base, alloc_at, bitmap_at):
    """0x3782C：快照前决定待写代次。

    原生被扣掉：i16 246 ; i8 0
    """
    o = bytearray()

    o += g(G_PHASE)
    o += jz(0)
    jz_idle = len(o) - 4

    o += g(G_HAVE)
    o += jz(0)
    jz_nohave = len(o) - 4
    o += bytes([O_NIL])
    o += gp(G_PHASE)
    o += jmp(0)
    jmp_after = len(o) - 4
    struct.pack_into("<I", o, jz_nohave, base + len(o))

    o += g(G_PHASE)
    o += i8(1)
    o += bytes([O_EQ])
    o += jz(0)
    jz_not1 = len(o) - 4
    o += i8(2)
    o += gp(G_PHASE)
    struct.pack_into("<I", o, jz_not1, base + len(o))
    struct.pack_into("<I", o, jmp_after, base + len(o))

    # 有 g_rowgen 就直接用，否则分配新代次
    o += g(G_ROWGEN)
    o += jz(0)
    jz_norow = len(o) - 4
    o += g(G_ROWGEN)
    o += gp(G_PENDING)
    o += jmp(0)
    jmp_got = len(o) - 4
    struct.pack_into("<I", o, jz_norow, base + len(o))

    o += call(alloc_at)
    o += g(G_TOTAL)
    o += bytes([O_NIL])
    o += bytes([O_EQ])
    o += jz(0)
    jz_tot = len(o) - 4
    o += i8(0)
    o += gp(G_TOTAL)
    struct.pack_into("<I", o, jz_tot, base + len(o))

    o += g(G_TOTAL)
    o += i8(1)
    o += bytes([O_ADD])
    o += gp(G_TOTAL)
    o += g(G_TOTAL)
    o += gp(G_ROWGEN)
    o += g(G_TOTAL)
    o += gp(G_PENDING)
    struct.pack_into("<I", o, jmp_got, base + len(o))

    # 位图标记该代次「已分配但未写」，值 0
    o += g(G_PENDING)
    o += i8(0)
    o += call(bitmap_at)

    struct.pack_into("<I", o, jz_idle, base + len(o))
    # 补回原生
    o += i16(246)
    o += i8(0)
    o += jmp(rel("pre_ret"))
    return bytes(o)


def emit_snap_post(base, bitmap_at):
    """0x3784E：快照后写槽。

    原生：jz 0x37858 ; call 0x378DA
    """
    o = bytearray()
    o += jz(0)
    jz_skip = len(o) - 4
    o += bytes([O_NIL])
    o += gp(G_PENDING)
    o += jmp(rel("post_cb"))
    struct.pack_into("<I", o, jz_skip, base + len(o))

    o += g(G_PENDING)
    o += jz(0)
    jz_none = len(o) - 4

    o += g(G_PENDING)
    o += i8(SLOT_CNT)
    o += bytes([O_MOD])
    o += i16(SLOT_BASE)
    o += bytes([O_ADD])
    o += sc(SC_SAVE_WRITE)
    o += sc(SC_THREAD_NEXT)

    o += g(G_PENDING)
    o += i8(1)
    o += call(bitmap_at)
    o += bytes([O_NIL])
    o += gp(G_PENDING)

    struct.pack_into("<I", o, jz_none, base + len(o))
    o += jmp(rel("post_exit"))
    return bytes(o)


def emit_snap_ret(base):
    """0x4FC67：快照返回。"""
    o = bytearray()
    o += g(G_PHASE)
    o += jz(0)
    jz_idle = len(o) - 4
    o += jmp(rel("ret_a"))
    struct.pack_into("<I", o, jz_idle, base + len(o))
    o += jmp(rel("ret_b"))
    return bytes(o)


def emit_input_chk(base):
    """0x4FD48：输入检查。"""
    o = bytearray()
    o += bytes([O_TRUE])
    o += gp(G_HAVE)
    o += bytes([O_NIL])
    o += lc(15)
    o += g(195)
    o += jmp(rel("inchk_ret"))
    return bytes(o)


def emit_leave(base, clean_at):
    """0x4FCA4：离开前。"""
    o = bytearray()
    o += g(G_LOAD)
    o += jz(0)
    jz_no = len(o) - 4
    o += call(clean_at)
    o += jmp(INJ["inchk"])
    struct.pack_into("<I", o, jz_no, base + len(o))
    o += sc(SC_INPUT_STATE)
    o += bytes([O_RET])
    o += i8(1)
    o += jmp(rel("leave_ret"))
    return bytes(o)


def emit_snap2(base, clean_at):
    """0x4FE89：二次快照。"""
    o = bytearray()
    o += g(G_LOAD)
    o += jz(0)
    jz_no = len(o) - 4
    o += call(clean_at)
    struct.pack_into("<I", o, jz_no, base + len(o))
    o += sc(SC_THREAD_NEXT)
    o += bytes([O_RET])
    o += lc(19)
    o += jmp(rel("snap2_ret"))
    return bytes(o)


def emit_clean(base, load_at):
    """0x802B9：读档前等待（对齐上游 0x491023）。

    进入时若 g_load 为 nil（没有待读档请求）就立刻走原生退出 0x8030B。
    有请求则等按键释放后 Load，再走 0x8030B。

    返回 (clean, after, fixups)：
      clean   —— 状态清理函数（被 leave/snap2 调用）
      after   —— 本段，挂在 0x802B9
      fixups  —— after 内需要回填的 (占位, 相对偏移)
    """
    clean = bytearray()
    clean += bytes([O_INIT, 0x00, 0x00])
    clean += bytes([O_NIL])
    clean += gp(G_LOAD)
    clean += bytes([O_NIL])
    clean += gp(G_PENDING)
    clean += bytes([O_NIL])
    clean += gp(G_PHASE)
    clean += bytes([O_NIL])
    clean += gp(G_NOOP)
    clean += sc(SC_CONTROL_PULSE)
    clean += bytes([O_RET0])

    after = bytearray()
    after += g(G_LOAD)
    after += jz(0)
    jz_no = len(after) - 4                 # 无请求 -> 直接退出

    wait = len(after)
    after += sc(SC_INPUT_STATE)
    after += bytes([O_RET])
    after += i8(1)
    after += bytes([O_BIT])
    after += jz(0)
    jz_done = len(after) - 4               # 已松开 -> 执行 Load
    after += sc(SC_THREAD_NEXT)
    after += jmp(0)
    jmp_back = len(after) - 4              # 回到 wait

    load_here = len(after)
    after += g(G_LOAD)
    after += bytes([O_TRUE])
    after += gp(G_LOAD)
    after += sc(SC_LOAD)
    after += sc(SC_THREAD_NEXT)
    after += bytes([O_NIL])
    after += gp(G_LOAD)
    after += jmp(0x8030B)   # 函数内出口，不在 hook 之间

    exit_here = len(after)                # 无请求时的出口
    after += jmp(0x8030B)   # 函数内出口，不在 hook 之间

    fixups = [(jz_no, exit_here), (jmp_back, wait), (jz_done, load_here)]
    return bytes(clean), bytes(after), fixups


def emit_block_a(base):
    """0x802DC：图标检测。发现结论：此处 PrimHit 能命中，0x808F6 处不能。

    位于 `0x801E3` 函数体内（init_stack 0,4）：

      - 绝不写 init_stack（会改写当前帧的 locals）
      - 绝不用 ret/retv（会让 0x801E3 提前返回，与快照/清理 hook 冲突）
      - 进入时栈上是 `0x802DB` 压好的 push_true（call 0x8074D 的实参），
        因此检测过程必须栈净零，末尾照原样 call 0x8074D 再 jmp 0x802E1

    检测到图标命中时写 g976 = 行+1 并置 g_flag，供 0x808F6 分流。
    """
    o = bytearray()
    o += bytes([O_NIL])
    o += gp(G_FLAG)

    # 仅左键按下时检测
    o += sc(SC_INPUT_GET_DOWN)
    o += bytes([O_RET])
    o += i8(BIT_LEFT_CLICK)
    o += bytes([O_BIT])
    o += jz(0)
    no_click = len(o) - 4

    starts, miss, hits = [], [], []
    idx = 0
    for row in range(ICON_ROWS):
        for bp in ICON_SETS:
            starts.append(len(o))
            o += i16(bp)
            o += i8(row)
            o += gt(T_SLOT)
            o += bytes([O_ADD])
            o += bytes([O_TRUE])
            o += sc(SC_PRIM_HIT)
            o += bytes([O_RET])
            o += bytes([O_TRUE])
            o += bytes([O_EQ])
            o += jz(0)
            miss.append(len(o) - 4)
            o += i8(row + 1)
            o += gp(G976)
            o += bytes([O_TRUE])
            o += gp(G_FLAG)
            o += jmp(0)
            hits.append(len(o) - 4)
            idx += 1

    forward = len(o)
    struct.pack_into("<I", o, no_click, base + forward)
    for k, off in enumerate(miss):
        nxt = starts[k + 1] if k + 1 < len(starts) else forward
        struct.pack_into("<I", o, off, base + nxt)
    for off in hits:
        struct.pack_into("<I", o, off, base + forward)

    # 实参已由 0x802DB 压好；不 push 任何东西
    o += call(0x8074D)
    o += jmp(rel("blkA_ret"))
    return bytes(o)


def emit_click(base, bitmap_at):
    """0x808F6：触发方式（与上游唯一的差别）。

    上游：cursor_x < 960 → 语音，否则回跳。
    这里：点图标区 → 语音，点行内其他位置 → 回跳。

    回跳判定完全沿用上游的校验链（位图 / 范围 / SaveData / 正文一致性）。
    """
    o = bytearray()

    # ---- g_flag 由块 A 写入：图标命中则走语音 ----
    o += g(G_FLAG)
    o += jz(0)
    jz_noflag = len(o) - 4
    o += g(G976)
    o += i8(1)
    o += jmp(rel("click_voice"))
    struct.pack_into("<I", o, jz_noflag, base + len(o))

    # ---- 回跳（沿用上游校验链）----
    o += g(G976)
    o += i8(1)
    o += bytes([O_SUB])
    o += gt(T_SLOT)
    o += gt(T_AGE)
    o += lc(0)

    o += st(0)
    o += i8(0)
    o += bytes([O_GE])
    o += jz(0)
    jz1 = len(o) - 4
    o += st(0)
    o += i8(SLOT_CNT)
    o += bytes([O_LT])
    o += jz(0)
    jz2 = len(o) - 4
    o += i8(SLOT_CNT)
    o += gt(T_BITMAP)
    o += jz(0)
    jz3 = len(o) - 4

    # local1 = 代次
    o += st(0)
    o += lc(1)
    o += g(G_ROWGEN)
    o += jz(0)
    jz_norow = len(o) - 4
    o += st(0)
    o += i8(0)
    o += bytes([O_EQ])
    o += jz(0)
    jz_ne0 = len(o) - 4
    o += g(G_ROWGEN)
    o += lc(2)
    o += jmp(0)
    jmp_c2 = len(o) - 4
    struct.pack_into("<I", o, jz_ne0, base + len(o))
    o += st(0)
    o += i8(1)
    o += bytes([O_SUB])
    o += lc(1)
    struct.pack_into("<I", o, jz_norow, base + len(o))

    o += g(G_GEN)
    o += st(1)
    o += bytes([O_GT_])
    o += jz(0)
    jz4 = len(o) - 4
    o += g(G_GEN)
    o += st(1)
    o += bytes([O_SUB])
    o += i8(SLOT_CNT)
    o += bytes([O_MOD])
    o += gt(T_BITMAP)
    o += lc(2)
    struct.pack_into("<I", o, jmp_c2, base + len(o))

    o += st(2)
    o += jz(0)
    jz5 = len(o) - 4
    o += g(G_TOTAL)
    o += st(2)
    o += bytes([O_SUB])
    o += lc(1)
    o += st(1)
    o += i8(0)
    o += bytes([O_GE])
    o += jz(0)
    jz6 = len(o) - 4
    o += st(1)
    o += i8(SLOT_CNT)
    o += bytes([O_LT])
    o += jz(0)
    jz7 = len(o) - 4

    # 位图必须已置位
    o += st(2)
    o += bytes([O_NIL])
    o += call(bitmap_at)
    o += bytes([O_RET])
    o += i8(1)
    o += bytes([O_EQ])
    o += jz(0)
    jz8 = len(o) - 4

    # slot = 600 + 代次 mod 64
    o += st(2)
    o += i8(SLOT_CNT)
    o += bytes([O_MOD])
    o += i16(SLOT_BASE)
    o += bytes([O_ADD])
    o += lc(2)

    o += i8(1)
    o += st(2)
    o += bytes([O_NIL])
    o += sc(SC_SAVE_DATA)
    o += bytes([O_RET])
    o += jz(0)
    jz9 = len(o) - 4

    # 正文一致性
    o += i8(1)
    o += st(0)
    o += sc(SC_HISTORY_GET)
    o += bytes([O_RET])
    o += lc(0)
    o += st(0)
    o += jz(0)
    jz10 = len(o) - 4
    o += st(0)
    o += i8(6)
    o += st(2)
    o += bytes([O_NIL])
    o += sc(SC_SAVE_DATA)
    o += bytes([O_RET])
    o += bytes([O_EQ])
    o += jz(0)
    jz11 = len(o) - 4

    # 成功：记下待读槽，返回 9999
    o += st(2)
    o += gp(G_LOAD)
    o += i16(9999)
    o += bytes([O_RETV])

    # 失败：提示音 + 原生出口
    here = base + len(o)
    for off in (jz1, jz2, jz3, jz4, jz5, jz6, jz7, jz8, jz9, jz10, jz11):
        struct.pack_into("<I", o, off, here)
    o += i8(5)
    o += bytes([O_NIL])
    o += bytes([O_NIL])
    o += call(0x56616)
    o += jmp(0x80917)
    return bytes(o)


# ======================================================================
def sha256_bytes(b):
    import hashlib
    return hashlib.sha256(b).hexdigest()


def check_points(data):
    """核对 13 个接入点是否仍是指定的那条指令。

    失配说明脚本在这几点之前发生过插入/删除，地址已经漂移。
    宁可中止也不改错地方 —— 错位注入会生成一份静默损坏的脚本。
    """
    bad = []
    for off, orig, _fill, desc in HOOKS:
        got = data[off:off + len(orig)]
        if got != orig:
            bad.append((off, desc, orig, got))
    if bad:
        print("[失败] 接入点与预期不符（脚本可能已改动，地址漂移）：")
        print()
        print("  %-9s %-10s %-24s %s" % ("偏移", "角色", "期望字节", "实际字节"))
        for off, desc, want, got in bad:
            print("  %#09x %-10s %-24s %s"
                  % (off, desc, want.hex(" "), got.hex(" ")))
        print()
        print("  处理办法：确认这几处脚本结构是否变化。")
        print("  若变化在注入点之后，只需重算偏移；")
        print("  若变化覆盖了注入点本身，需要重新分析接入位置。")
        raise SystemExit(1)


def verify(path):
    h = hcb.Hcb.from_file(path)
    list(h.iter_ops())
    b = hcb.Hcb.from_file(BASE_HCB)
    list(b.iter_ops())
    if len(h.stray_bytes) != len(b.stray_bytes):
        return "stray 数量变了"
    d = h.data
    for a, op, arg in h.trailer_ops():
        if op in (O_JMP, O_JZ) and len(arg) == 4:
            t = struct.unpack("<I", arg)[0]
            if t >= len(d):
                return "%#x 跳转目标 %#x 越界（文件长 %#x）" % (a, t, len(d))
    return None


def main(argv):
    if "--check" in argv:
        if not os.path.isfile(OUT_HCB):
            print("[失败] 产物不存在")
            return 1
        err = verify(OUT_HCB)
        print("[失败] " + err if err else "结论：产物结构完好")
        return 1 if err else 0

    dry = "--dry-run" in argv
    if not os.path.isfile(BASE_HCB):
        print("[失败] %s 不存在" % BASE_HCB)
        return 1

    src = bytearray(open(BASE_HCB, "rb").read())
    base_sha = sha256_bytes(bytes(src))
    check_points(bytes(src))

    # 全局槽从当前脚本的空闲区分配，不写死编号
    lay = resolve_globals(bytes(src), hcb.Hcb.from_file(BASE_HCB))
    print("全局分配  " + "  ".join("%s=g%d" % (k, v) for k, v in lay.items()))
    print()

    pos = len(src)

    # 先占位分配各块地址（块内互调需要提前知道）
    # 顺序：alloc, mark, bitmap, 然后 12 个接入块
    alloc_at = pos
    blk_alloc = emit_alloc(alloc_at)
    pos += len(blk_alloc)

    mark_at = pos
    blk_mark = emit_mark_done(mark_at, alloc_at)
    pos += len(blk_mark)

    bitmap_at = pos
    blk_bitmap = emit_bitmap(bitmap_at)
    pos += len(blk_bitmap)

    h1_at = pos
    blk_h1 = emit_hist1(h1_at, alloc_at)
    pos += len(blk_h1)

    h1b_at = pos
    blk_h1b = emit_hist1b(h1b_at, alloc_at)
    pos += len(blk_h1b)

    h2_at = pos
    blk_h2 = emit_hist2(h2_at, mark_at, 0x4F539)
    pos += len(blk_h2)

    h2b_at = pos
    blk_h2b = emit_hist2(h2b_at, mark_at, 0x4F6CA)
    pos += len(blk_h2b)

    pre_at = pos
    blk_pre = emit_snap_pre(pre_at, alloc_at, bitmap_at)
    pos += len(blk_pre)

    post_at = pos
    blk_post = emit_snap_post(post_at, bitmap_at)
    pos += len(blk_post)

    ret_at = pos
    blk_ret = emit_snap_ret(ret_at)
    pos += len(blk_ret)

    inchk_at = pos
    blk_inchk = emit_input_chk(inchk_at)
    pos += len(blk_inchk)

    clean_at = pos
    blk_clean, blk_after, fixups = emit_clean(clean_at, 0)
    pos += len(blk_clean)
    after_at = pos
    pos += len(blk_after)

    leave_at = pos
    blk_leave = emit_leave(leave_at, clean_at)
    pos += len(blk_leave)

    snap2_at = pos
    blk_snap2 = emit_snap2(snap2_at, clean_at)
    pos += len(blk_snap2)

    diag_a_at = pos
    blk_diag_a = emit_block_a(diag_a_at)
    pos += len(blk_diag_a)

    click_at = pos
    blk_click = emit_click(click_at, bitmap_at)
    pos += len(blk_click)


    out = bytearray(src)
    out += (blk_alloc + blk_mark + blk_bitmap + blk_h1 + blk_h1b +
            blk_h2 + blk_h2b + blk_pre + blk_post + blk_ret +
            blk_inchk + blk_clean + blk_after + blk_leave + blk_snap2 +
            blk_diag_a + blk_click)

    # 回填 after 块内的自跳
    for slot, rel in fixups:
        struct.pack_into("<I", out, after_at + slot, after_at + rel)

    hook_targets = {
        0x4F43E: jmp(h1_at),
        0x4FA28: jmp(h1b_at),
        0x4F531: jmp(h2_at),
        0x4F6C2: jmp(h2b_at),
        0x3782C: jmp(pre_at),
        0x3784E: jmp(post_at),
        0x4FC67: jmp(ret_at),
        0x4FD48: jmp(inchk_at),
        0x4FCA4: jmp(leave_at),
        0x4FE89: jmp(snap2_at),
        0x802B9: jmp(after_at),
        0x802DC: jmp(diag_a_at),
        0x808F6: jmp(click_at),
    }
    fill_map = {off: fill for off, _o, fill, _d in HOOKS}
    for off, raw in hook_targets.items():
        out[off:off + len(raw)] = raw
        fill = fill_map.get(off, b"")
        if fill:
            out[off + len(raw):off + len(raw) + len(fill)] = fill

    print("稳定脚本  %s  %d B  %s…" %
          (os.path.relpath(BASE_HCB, ROOT), len(src), base_sha[:16]))
    print("分配槽    %#x  %d B" % (alloc_at, len(blk_alloc)))
    print("标记已写  %#x  %d B" % (mark_at, len(blk_mark)))
    print("位图函数  %#x  %d B" % (bitmap_at, len(blk_bitmap)))
    print("历史写入1 %#x  %d B" % (h1_at, len(blk_h1)))
    print("历史写入1b%#x  %d B" % (h1b_at, len(blk_h1b)))
    print("历史写入2 %#x  %d B" % (h2_at, len(blk_h2)))
    print("历史写入2b%#x  %d B" % (h2b_at, len(blk_h2b)))
    print("快照前    %#x  %d B" % (pre_at, len(blk_pre)))
    print("快照后    %#x  %d B" % (post_at, len(blk_post)))
    print("快照返回  %#x  %d B" % (ret_at, len(blk_ret)))
    print("输入检查  %#x  %d B" % (inchk_at, len(blk_inchk)))
    print("清理/等待 %#x  %d B + %d B" % (clean_at, len(blk_clean), len(blk_after)))
    print("离开前    %#x  %d B" % (leave_at, len(blk_leave)))
    print("二次快照  %#x  %d B" % (snap2_at, len(blk_snap2)))
    print("块A 图标  %#x  %d B" % (diag_a_at, len(blk_diag_a)))
    print("点击判定  %#x  %d B" % (click_at, len(blk_click)))
    print("产物      %d B（新增 %d）" % (len(out), len(out) - len(src)))

    if dry:
        print("\n--dry-run：未写文件")
        return 0

    open(OUT_HCB, "wb").write(bytes(out))
    err = verify(OUT_HCB)
    if err:
        os.remove(OUT_HCB)
        print("[失败] 自检未通过：" + err)
        return 1
    print("SHA-256   %s…" % sha256_bytes(bytes(out))[:16])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
