"""静态求出脚本请求的立绘名，并与两个 depot 对账。

不实机运行 —— 只反汇编 .hcb 的名字构造函数（见 doc/03 §4.4.2）。

调用约定（实测）
----------------
    名字构造函数，3189 个调用点，每点 13 个参数，前 4 个是常量：
        arg0 角色 ID（switch 到 graph_bs/CHR_<角色>）
        arg1 表情 ID（_基/_喜/_悲/_専/_幼少/_凍）
        arg2 服装 ID
        arg3 变体标志（0→L, 1→无, 2→S, -1→LL）

    朝向由全局 g[891] 决定，只有常量 1(吹出L)/2(吹出R)：
        服装片段 = 服装ID + 10（L） 或 + 20（R）

用法
----
    python script/analyze_sprites.py            # 报告
    python script/analyze_sprites.py --write    # 同时刷新 resource/baseline/sprite_calls.json

退出码：0 正常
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

PUSH = {0x0A, 0x0B, 0x0C, 0x08, 0x09, 0x0D, 0x0E, 0x0F, 0x10, 0x13, 0x14}
# selector 两种形态：
#   A: pushstack s ; pushint8 V ; eq ; jmpcond ; pushstack 0 ; pushstring F ; add
#   B: pushstack s ; pushint8 W ; pushint8 D ; add ; eq ; jmpcond ; pushstack 0 ; pushstring F ; add
PAT_A = (0x10, 0x0C, 0x22, 0x07, 0x10, 0x0E, 0x1A)
PAT_B = (0x10, 0x0C, 0x0C, 0x1A, 0x22, 0x07, 0x10, 0x0E, 0x1A)


def _const(ops, k):
    op, a = ops[k][1], ops[k][2]
    if op == 0x0C:
        return a[0]
    if op == 0x0B:
        return int.from_bytes(a, "little")
    if op == 0x0A:
        return int.from_bytes(a, "little")
    return None


def name_func_addr(ops):
    """名字构造函数的地址：首个 graph_bs/CHR_ 所在的 initstack 块。"""
    idx = next(i for i, (o, op, a) in enumerate(ops)
               if op == 0x0E
               and a.decode("cp932", "replace").rstrip("\x00").startswith("graph_bs/CHR_"))
    fs = next(j for j in range(idx, 0, -1) if ops[j][1] == 0x01)
    return ops[fs][0]


def call_args(ops, func):
    """收集所有调用点的前 4 个常量参数。"""
    out = []
    for k, (o, op, a) in enumerate(ops):
        if op != 0x02 or int.from_bytes(a, "little") != func:
            continue
        args, j = [], k - 1
        while j >= 0 and ops[j][1] in PUSH:
            args.append(_const(ops, j))
            j -= 1
        args = list(reversed(args))
        if len(args) == 13 and all(isinstance(v, int) for v in args[:4]):
            out.append(tuple(args[:4]))
    return out


def selector_table(ops):
    """角色 -> {表情片段集, 服装片段集}"""
    sels = []
    for i in range(len(ops) - 9):
        if all(ops[i + k][1] == PAT_A[k] for k in range(len(PAT_A))):
            sels.append((ops[i][0], ops[i][2][0], ops[i + 5][2].decode("cp932", "replace").rstrip("\x00")))
        if all(ops[i + k][1] == PAT_B[k] for k in range(len(PAT_B))):
            sels.append((ops[i][0], ops[i][2][0], ops[i + 7][2].decode("cp932", "replace").rstrip("\x00")))

    blocks = []
    for i, (o, op, a) in enumerate(ops):
        if op == 0x0E:
            s = a.decode("cp932", "replace").rstrip("\x00")
            if s.startswith("graph_bs/CHR_"):
                blocks.append((s[len("graph_bs/CHR_"):], ops[i][0]))

    table = {}
    for bi, (role, off) in enumerate(blocks):
        nxt = blocks[bi + 1][1] if bi + 1 < len(blocks) else 1 << 62
        mine = [s for s in sels if off <= s[0] < nxt]
        emo = sorted({f for _, sid, f in mine if sid == 243})
        wear = sorted({f for _, sid, f in mine if sid == 244})
        table[role] = {"emo": emo, "wear": wear}
    return table, blocks


def main(argv):
    h = hcb.Hcb.from_file(os.path.join(paths.GAME_DIR, "Hoshimemo_HD.hcb"))
    ops = list(h.iter_ops())
    func = name_func_addr(ops)
    calls = call_args(ops, func)
    table, blocks = selector_table(ops)

    print(f"名字构造函数 {func:#x}")
    print(f"调用点 {len(calls)}  唯一参数组合 {len(set(calls))}")
    print(f"角色块 {len(blocks)}：{[r for r, _ in blocks]}\n")

    print(f"{'角色':10} 表情数  服装数")
    for r, _ in blocks:
        t = table[r]
        print(f"{r:10} {len(t['emo']):5} {len(t['wear']):6}")

    # 对账：脚本能否构造某文件
    en = set(os.listdir(EN)) - {"graph_bs.bin"}
    cn = set(n for n in os.listdir(CN) if not n.upper().endswith(".BIN"))

    def constructible(name):
        body = name[:-3] if name.endswith("_表情") else name
        parts = body[4:].split("_")
        role = parts[0]
        if role not in table:
            return None
        rest = "_" + "_".join(parts[1:])
        for e in sorted(table[role]["emo"], key=len, reverse=True):
            if rest.startswith(e):
                tail = rest[len(e):]
                return tail in table[role]["wear"]
        return False

    extra = sorted(cn - en)
    c = collections.Counter()
    bad = []
    for n in extra:
        ok = constructible(n)
        if ok is True:
            c["脚本可构造"] += 1
        elif ok is False:
            c["脚本不可构造"] += 1
            bad.append(n)
        else:
            c["角色未知"] += 1
    print(f"\nCN 独有 {len(extra)} 个：")
    for k, v in c.most_common():
        print(f"  {v:4} {k}")
    if bad:
        print("  不可构造清单（前 12）:")
        for n in bad[:12]:
            print(f"    {n}")

    if "--write" in argv:
        data = {"name_func": hex(func), "calls": len(calls),
                "unique": len(set(calls)), "arg_tuples": sorted(set(calls)),
                "roles": table,
                "cn_only": {"total": len(extra), "constructible": c["脚本可构造"],
                            "not_constructible": bad}}
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print(f"\n已写出 {os.path.relpath(OUT, HERE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
