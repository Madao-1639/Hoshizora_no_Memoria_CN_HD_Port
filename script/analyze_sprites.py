"""按引擎的执行方式求出脚本能构造的立绘名。

不靠正则猜模式 —— 实现一个针对「名字构造函数」的栈式解释器，
按 .hcb 的指令语义（opcode 见 doc/02-hcb-format.md）真正执行，
从而得到与引擎一致的拼接结果。

解释器范围
----------
只覆盖名字构造函数用到的指令子集：

    0x0E pushstring   压入字符串常量
    0x0C pushint8     压入 int8
    0x0B pushint16    压入 int16
    0x10 pushstack N  压入槽 N
    0x16 copystack N  弹出并写入槽 N
    0x0F pushglobal N 压入全局 N
    0x1A add          弹出两值相加（字符串拼接 / 整数加法）
    0x22 eq           相等比较
    0x20 logand       逻辑与
    0x26 lt           小于
    0x07 jmpcond T    条件跳转（弹栈，真则跳）
    0x06 jmp T        无条件跳转
    0x02 call T       函数调用（名字构造函数内部无嵌套调用时忽略）

变量取值
--------
构造名字时三个参数由调用方给定：s[242]=角色, s[243]=表情, s[244]=服装,
s[246]=变体；s[1] 决定是否追加 `_表情`；g[891] 决定吹出方向。
本脚本枚举这些取值的组合，逐个执行解释器，收集产出的字符串。

用法
----
    python script/analyze_sprites.py            # 报告
    python script/analyze_sprites.py --write    # 刷新 resource/baseline/sprite_calls.json
"""
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import hcb  # noqa: E402
import paths  # noqa: E402

OUT = os.path.join(HERE, "resource", "baseline", "sprite_calls.json")
EN = os.path.join(paths.GAME_DIR_EN, "graph_bs")
CN = os.path.join(paths.GAME_DIR, "graph_bs")


# `push_true` / `push_false` 在 VM 里是**独立于整数**的布尔值。
# 不能用 1 / 0 表示：Python 里 `1 == True`，会把「表情 ID = 1」误判成
# 「参数未给出（true）」，从而走错分支。这里用哨兵对象区分。
class _Bool:
    __slots__ = ("v",)

    def __init__(self, v):
        self.v = v

    def __repr__(self):
        return "TRUE" if self.v else "FALSE"


TRUE, FALSE = _Bool(True), _Bool(False)


def _truth(x):
    """VM 真值判定：哨兵按自身，其它按 Python 真值。"""
    if isinstance(x, _Bool):
        return x.v
    return bool(x)


class Interp:
    """名字构造函数的最小解释器。"""

    def __init__(self, ops, index):
        self.ops = ops
        self.index = index          # 文件偏移 -> op 列表下标
        self.slots = {}
        self.globals = {}
        self.stack = []
        self.out = []               # 记录 syscall 前 s[0] 的值（最终名字）
        self.steps = 0

    def run(self, start, slots, globals_, max_steps=200000):
        self.slots = dict(slots)
        self.globals = dict(globals_)
        self.stack = []
        pc = start
        while pc is not None and self.steps < max_steps:
            self.steps += 1
            op, a = self.ops[pc][1], self.ops[pc][2]
            pc = self.step(pc, op, a)
        return self.out

    def step(self, pc, op, a):
        nxt = pc + 1
        if op == 0x08:                                  # push_true
            self.stack.append(TRUE)
        elif op == 0x09:                                # push_false
            self.stack.append(FALSE)
        elif op == 0x0E:                                  # pushstring
            self.stack.append(a.split(b"\x00")[0].decode("cp932", "replace"))
        elif op == 0x0C:                                # pushint8
            self.stack.append(a[0])
        elif op == 0x0B:                                # pushint16
            v = int.from_bytes(a, "little")
            self.stack.append(v - 65536 if v >= 32768 else v)
        elif op == 0x10:                                # pushstack
            self.stack.append(self.slots.get(a[0], 0) or 0)
        elif op == 0x16:                                # copystack
            v = self.stack.pop() if self.stack else 0
            self.slots[a[0]] = v
            if isinstance(v, str) and v.startswith("graph_bs/CHR_"):
                self.out.append(v)
        elif op == 0x0F:                                # pushglobal
            self.stack.append(self.globals.get(int.from_bytes(a, "little"), 0) or 0)
        elif op == 0x1A:                                # add
            b = self.stack.pop() if self.stack else 0
            x = self.stack.pop() if self.stack else 0
            if isinstance(x, _Bool) or isinstance(b, _Bool):
                self.stack.append(TRUE if (_truth(x) or _truth(b)) else FALSE)
            elif isinstance(x, str) or isinstance(b, str):
                self.stack.append(f"{x if x is not None else ''}"
                                  f"{b if b is not None else ''}")
            else:
                self.stack.append((x or 0) + (b or 0))
        elif op == 0x22:                                # eq
            b = self.stack.pop() if self.stack else 0
            x = self.stack.pop() if self.stack else 0
            if isinstance(x, _Bool) or isinstance(b, _Bool):
                same = isinstance(x, _Bool) and isinstance(b, _Bool) and x.v == b.v
            else:
                same = x == b
            self.stack.append(TRUE if same else FALSE)
        elif op == 0x23:                                # neq
            b = self.stack.pop() if self.stack else 0
            x = self.stack.pop() if self.stack else 0
            if isinstance(x, _Bool) or isinstance(b, _Bool):
                same = isinstance(x, _Bool) and isinstance(b, _Bool) and x.v == b.v
            else:
                same = x == b
            self.stack.append(FALSE if same else TRUE)
        elif op == 0x21:                                # logor
            b = self.stack.pop() if self.stack else FALSE
            x = self.stack.pop() if self.stack else FALSE
            self.stack.append(TRUE if (_truth(x) or _truth(b)) else FALSE)
        elif op == 0x24:                                # gt
            b = self.stack.pop() if self.stack else 0
            x = self.stack.pop() if self.stack else 0
            self.stack.append(TRUE if (x or 0) > (b or 0) else FALSE)
        elif op == 0x25:                                # le
            b = self.stack.pop() if self.stack else 0
            x = self.stack.pop() if self.stack else 0
            self.stack.append(TRUE if (x or 0) <= (b or 0) else FALSE)
        elif op == 0x27:                                # ge
            b = self.stack.pop() if self.stack else 0
            x = self.stack.pop() if self.stack else 0
            self.stack.append(TRUE if (x or 0) >= (b or 0) else FALSE)
        elif op == 0x20:                                # logand
            b = self.stack.pop() if self.stack else 0
            x = self.stack.pop() if self.stack else 0
            self.stack.append(TRUE if (_truth(x) and _truth(b)) else FALSE)
        elif op == 0x26:                                # lt
            b = self.stack.pop() if self.stack else 0
            x = self.stack.pop() if self.stack else 0
            self.stack.append(TRUE if (x or 0) < (b or 0) else FALSE)
        elif op == 0x07:                                # jmpcond：**条件为假时跳转**
            t = int.from_bytes(a, "little")
            cond = self.stack.pop() if self.stack else FALSE
            if not _truth(cond):
                nxt = self.index.get(t, nxt)
        elif op == 0x06:                                # jmp
            nxt = self.index.get(int.from_bytes(a, "little"), nxt)
        elif op == 0x04 or op == 0x05:                  # ret
            return None
        elif op == 0x03:                                # syscall：记录待加载的名字
            # 靠近 0x5d969/0x5d970 的两个 syscall 分别加载 s[0]（立绘本）
            # 与 s[1]（同名 + "_表情" 的表情图）。
            for slot in (0, 1):
                name = self.slots.get(slot)
                if isinstance(name, str) and name.startswith("graph_bs/CHR_"):
                    self.out.append(name)
        return nxt


def build_index(ops):
    return {off: i for i, (off, _, _) in enumerate(ops)}


def find_func(ops):
    """名字构造函数起点：首个 graph_bs/CHR_ 之前的 initstack。"""
    idx = next(i for i, (o, op, a) in enumerate(ops)
               if op == 0x0E
               and a.decode("cp932", "replace").rstrip("\x00").startswith("graph_bs/CHR_"))
    fs = next(j for j in range(idx, 0, -1) if ops[j][1] == 0x01)
    return fs


def call_args(ops, func_off, push_set):
    """调用点前 4 个常量参数：角色 / 表情 / 服装 / 变体。"""
    out = []
    for k, (o, op, a) in enumerate(ops):
        if op != 0x02 or int.from_bytes(a, "little") != func_off:
            continue
        args, j = [], k - 1
        while j >= 0 and ops[j][1] in push_set:
            opk, ak = ops[j][1], ops[j][2]
            if opk == 0x0C:
                args.append(ak[0])
            elif opk == 0x0B:
                v = int.from_bytes(ak, "little")
                args.append(v - 65536 if v >= 32768 else v)
            elif opk == 0x0A:
                args.append(int.from_bytes(ak, "little"))
            else:
                args.append(None)
            j -= 1
        args = list(reversed(args))
        if len(args) == 13 and all(isinstance(v, int) for v in args[:4]):
            out.append(tuple(args[:4]))
    return out


def main(argv):
    h = hcb.Hcb.from_file(os.path.join(paths.GAME_DIR, "Hoshimemo_HD.hcb"))
    ops = list(h.iter_ops())
    index = build_index(ops)
    fs = find_func(ops)
    func_off = ops[fs][0]
    PUSH = {0x0A, 0x0B, 0x0C, 0x08, 0x09, 0x0D, 0x0E, 0x0F, 0x10, 0x13, 0x14}
    calls = call_args(ops, func_off, PUSH)
    print(f"名字构造函数 {func_off:#x}（op 下标 {fs}）")
    print(f"调用点 {len(calls)}  唯一参数组合 {len(set(calls))}")

    it = Interp(ops, index)
    # 枚举：每个调用点的 (角色,表情,服装,变体) × 朝向(0/1/2) × 追加表情(0/1)
    produced = set()
    combos = 0
    for role, emo, wear, var in set(calls):
        for g891 in (0, 1, 2):
            for sfx in (0, 1):
                slots = {242: role, 243: emo, 244: wear, 246: var, 1: sfx,
                         0: "", 2: "", 3: "", 4: "", 5: "",
                         245: None, 247: None, 248: None, 249: None,
                         250: None, 251: None, 252: None, 253: None, 254: None}
                g = {891: g891}   # 其余全局按 0 处理
                combos += 1
                before = len(it.out)
                it.steps = 0
                it.run(fs + 1, slots, g)
                for name in it.out[before:]:
                    if name.startswith("graph_bs/CHR_"):
                        produced.add(name)

    print(f"枚举组合 {combos}  产出名字 {len(produced)}")
    # 去掉前缀，得到文件名
    files = {n[len("graph_bs/"):] for n in produced}
    en = set(os.listdir(EN)) - {"graph_bs.bin"}
    cn = set(n for n in os.listdir(CN) if not n.upper().endswith(".BIN"))
    print(f"\n解释器产出文件名 {len(files)}")
    print(f"  EN 磁盘 {len(en)}，其中解释器能产出的: {len(en & files)}")
    un = sorted(en - files)
    print(f"  EN 有但解释器产不出: {len(un)}")
    for n in un[:10]:
        print(f"    {n}")
    print(f"\nCN 独有 {len(cn - en)} 个（EN 是纯净 HD 包，这些是简中额外素材）")

    # 角色 ID → 角色名：用解释器实测（跑一次最小参数，看拼出哪个角色）
    id2role = {}
    for a0 in sorted({c[0] for c in calls}):
        probe = Interp(ops, index)
        probe.out, probe.steps = [], 0
        probe.run(fs + 1, {242: a0, 243: 1, 244: 1, 246: 1, 1: 0, 0: ""},
                  {891: 0}, max_steps=8000)
        ns = [n for n in probe.out if n.startswith("graph_bs/CHR_")]
        id2role[a0] = ns[-1][len("graph_bs/CHR_"):].split("_")[0] if ns else "?"
    print("角色映射:")
    for a0 in sorted(id2role):
        print(f"  {a0:2} → {id2role[a0]}")

    extra = sorted(cn - en)
    cons = sorted(set(extra) & files)
    if "--write" in argv:
        data = {
            "name_func": hex(func_off),
            "calls": len(calls),
            "unique_args": len(set(calls)),
            "arg_tuples": [list(t) for t in sorted(set(calls))],
            "role_ids": {str(k): v for k, v in id2role.items()},
            "constructible": len(files),
            "en_files": len(en),
            "cn_files": len(cn),
            "en_not_constructible": un,
            "cn_only_total": len(extra),
            "cn_only_constructible": cons,
            "cn_only_not_constructible": sorted(set(extra) - files),
        }
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print(f"\n已写出 {os.path.relpath(OUT, HERE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
