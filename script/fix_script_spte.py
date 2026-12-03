"""从 resource 源件生成 payload 的中文脚本，并修正官方脚本的一处拼写错误。

背景
----
官方 HD 脚本（以及基于它改的第三方中文脚本）在「明日歩」段的服装 selector 里，
把 `s[244]=4`（冬私服）的吹出分支写成了夏私服：

    selector:  pushstack s[244] ; pushint8 4 ; pushint8 10 ; add ; eq
    当前字符串: _夏私服_吹出L       <- 错
    正确应为:   _冬私服_吹出L

同一段里 `s[244]=3`（真正的夏私服）已有 `_夏私服_吹出L/R`，因此这两处是复制粘贴错误。
后果：明日歩 穿冬私服侧身时会显示夏私服立绘。

磁盘上 `CHR_明日歩_{基,喜,悲}_冬私服_吹出L/R` 全部存在（简中 depot 8 个齐全），
修正后这些素材才会真正被加载。

做法
----
等长替换：`_夏私服_吹出X`（13 字节）→ `_冬私服_吹出X`（13 字节），
只改第 2 个汉字的 SJIS 字节（`89c4` → `937e`），不移动任何偏移。

定位不写死绝对偏移：按 selector 的字节模式搜索，且只替换
「服装ID=4 却写着夏私服」的那些位置；同段里本就正确的冬私服位置不受影响。

`.cn.hcb` 在 `0x113f` 处无法全量线性反汇编（非标准尾部），因此这里直接匹配
字节序列，不依赖 `iter_ops()`。

用法
----
    python script/fix_script_spte.py --check    # 只报告
    python script/fix_script_spte.py --apply    # 生成 payload/scn.hcb
"""
import hashlib
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

SRC = os.path.join(HERE, "resource", "source", "cn_script_orig.hcb")
SCRIPT_NAME = "scn.hcb"
OUT = os.path.join(paths.PAYLOAD, SCRIPT_NAME)

# 服装 ID = 4（冬私服）的吹出 selector，却写成了夏私服 —— 需要修正的两处
WRONG = {"_夏私服_吹出L": "_冬私服_吹出L",
         "_夏私服_吹出R": "_冬私服_吹出R"}
SPTE_ID = 4
DIR_OFF = (0x0A, 0x14)          # +10 / +20
# selector 起点 → 字符串内容的字节数：
# 0x10 0xF4 | 0x0C 0x04 | 0x0C DIR | 0x1A | 0x22 | 0x07 +4 | 0x10 0x00 | 0x0E 长度
HEAD = 17


def sjis(s):
    return s.encode("cp932")


def find_spte_branches(data):
    """定位「服装ID=SPTE_ID + 吹出方向」的 selector 与其字符串。

    selector 形态：
        pushstack s[244]  0x10 0xF4
        pushint8 4        0x0C 0x04
        pushint8 DIR      0x0C 0x0A | 0x14
        add               0x1A
        eq                0x22
        jmpcond T         0x07 + 4 字节
        pushstack 0       0x10 0x00
        pushstring F      0x0E + 1 字节长度 + 内容

    返回 [(selector_offset, dir, string_offset, text)]。
    """
    out = []
    for d in DIR_OFF:
        pat = re.compile(
            rb"\x10\xf4\x0c\x04\x0c" + bytes([d])
            + rb"\x1a\x22\x07.{4}\x10\x00\x0e(.)", re.S)
        for m in pat.finditer(data):
            strlen = m.group(1)[0]
            soff = m.start() + HEAD
            raw = data[soff:soff + strlen].split(b"\x00")[0]
            try:
                txt = raw.decode("cp932")
            except Exception:
                continue
            out.append((m.start(), d, soff, txt))
    return out


def main(argv):
    if not os.path.isfile(SRC):
        print(f"找不到源件: {SRC}")
        return 1
    data = bytearray(open(SRC, "rb").read())
    print(f"源件 {os.path.relpath(SRC, HERE)}  {len(data):,} B")
    print(f"  SHA-256 {hashlib.sha256(bytes(data)).hexdigest()[:32]}…")

    hits = find_spte_branches(data)
    print(f"\n服装ID={SPTE_ID} 的吹出 selector 共 {len(hits)} 处：")
    todo = []
    for sel, d, soff, txt in hits:
        want = WRONG.get(txt)
        if want:
            print(f"  {soff:#08x}  dir+{d:<2}  {txt!r}  → 应为 {want!r}")
            todo.append((soff, txt, want))
        # 正确的位置不逐个打印，避免噪音

    print(f"  其中需要修正: {len(todo)} 处")
    if "--check" in argv or not todo:
        return 0

    for soff, cur, want in todo:
        a, b = sjis(cur), sjis(want)
        assert len(a) == len(b), f"长度不等 {len(a)} vs {len(b)}"
        assert bytes(data[soff:soff + len(a)]) == a, f"{soff:#08x} 处不是预期内容"
        data[soff:soff + len(b)] = b
        print(f"  [改] {soff:#08x}  {a.hex()} → {b.hex()}")

    for soff, cur, want in todo:                     # 回读校验
        got = bytes(data[soff:soff + len(sjis(want))]).decode("cp932")
        assert got == want, f"{soff:#08x} 回读不一致: {got}"

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "wb").write(bytes(data))
    print(f"\n输出 {os.path.relpath(OUT, HERE)}  {len(data):,} B")
    print(f"  SHA-256 {hashlib.sha256(bytes(data)).hexdigest()}")
    print("\n注意：payload/METADATA.json 由 patch_exe.py --apply 刷新。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
