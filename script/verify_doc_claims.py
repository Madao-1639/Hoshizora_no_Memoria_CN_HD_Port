"""核对 doc/ 里引用的关键数字，确认每条都能复现。

数据源分三档，各有明确用途
--------------------------
1. `resource/baseline/depot_state.json` —— 两个 depot 的**官方原样**快照
   （文件数、宽度分布、`.bin` 哈希）。由 `tmp/record_depot_state.py` 生成，
   必须在素材层未应用时采集。文档里「1060 / 1077 / 716 / 608」这类
   depot 级数字只能对这里核。

2. `resource/baseline/asset_geometry.json` —— 逐素材的 CN/EN 尺寸与缩放比。
   文档里「608 同名 / 108 简中独有 / 宽度比中位 1.797」由它复现，
   不依赖游戏目录当前状态。

3. 现算 —— 只用于**中文源与英文 depot 的对比**这类与补丁状态无关的量。
   凡涉及「简中原样」的量一律不现算：素材层装过之后实时目录已不是基线，
   拿它比等于在比一个已被改过的对象。

为什么不拿 `backup/cn/` 回填
----------------------------
`backup/cn/` 只存顶文件与脚本，**不含 `graph/`、`graph_bs/` 的松散素材**。
早期版本试图用「备份里有就用备份的尺寸」回填简中基线，那在备份缺项时
会静默取到已替换的文件，结论看似通过实则无意义。现在改为认基线快照，
不再猜测。

只读，不改任何文件。

这是**按需工具，不是门禁**
--------------------------
文档里的数字是写文档那一刻的快照。素材选择一变（比如新增一批替换项），
这些数字就该跟着变——那是文档需要更新，不是代码有 bug。

所以：
  - **不要**把它接进 `selftest.py`、`make_release.py` 或任何构建/验收流程；
  - **不要**拿它的 rc 当发布条件；
  - 想核对文档时手工跑一次，看到不符就去改文档，而不是改这里去迁就文档。

构建与验收的唯一门禁是 `script/selftest.py`。
"""

import json
import os
import statistics
import struct
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

BASELINE = os.path.join(HERE, "resource", "baseline")
STATE = os.path.join(BASELINE, "depot_state.json")
GEOM = os.path.join(BASELINE, "asset_geometry.json")
MAP = os.path.join(BASELINE, "asset_source_map.json")

CHECKS = []


def check(label, got, want, note=""):
    ok = got == want
    CHECKS.append((label, ok))
    print("  [%s] %-50s got=%s  doc=%s %s"
          % ("OK " if ok else "BAD", label, got, want, note))


def check_close(label, got, want, tol, note=""):
    ok = abs(got - want) <= tol
    CHECKS.append((label, ok))
    print("  [%s] %-50s got=%.4f  doc=%.3f ±%.3f %s"
          % ("OK " if ok else "BAD", label, got, want, tol, note))


def dims(p):
    try:
        with open(p, "rb") as f:
            h = f.read(0x18)
    except OSError:
        return None
    if h[:4] != b"hzc1":
        return None
    return struct.unpack_from("<HH", h, 0x14)


def load(path, what):
    if not os.path.isfile(path):
        print("  [跳过] %s 不存在（%s）" % (os.path.basename(path), what))
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def section(title):
    print()
    print("=== %s ===" % title)


def verify_depot_state(state):
    """doc/01 §3 与 doc/05 §1.3：两个 depot 的松散素材规模。"""
    section("doc/01 §3 / doc/05 §1.3：depot 松散素材规模（源 depot_state.json）")
    cn, en = state["CN"]["loose"], state["EN"]["loose"]
    check("CN graph 文件数", cn["graph"]["files"], 1077)
    check("EN graph 文件数", en["graph"]["files"], 1060)
    check("CN graph_bs 文件数", cn["graph_bs"]["files"], 716,
          "（含目录内的 graph_bs.bin，故比有效图像多 1）")
    check("EN graph_bs 文件数", en["graph_bs"]["files"], 608)


def verify_geometry(geom, state):
    """doc/05 §1.3：立绘同名/独有数与宽度比中位数。"""
    section("doc/05 §1.3：立绘 graph_bs 的同名与缩放（源 asset_geometry.json）")
    bs = geom["graph_bs"]
    named = [r for r in bs if r.get("en_dims")]
    check("graph_bs 两 depot 同名", len(named), 608)
    check("graph_bs 简中独有（英文没有）", len(bs) - len(named), 108)

    ratios = [r["sx"] for r in named if r.get("sx")]
    check_close("graph_bs 宽度比中位数", statistics.median(ratios), 1.797, 0.001,
                "≈ 1080/600")

    section("doc/05 §1.3：CG 与 UI graph 的三分类（源 asset_geometry.json + 清单）")
    mp = load(MAP, "素材清单")
    if mp is None:
        return
    replaced = {r["name"] for r in mp["CN"]["graph"]}
    g = {r["name"]: r for r in geom["graph"]}
    total = len(g)
    check("graph 简中总项数", total, 1077)
    cn_only = [n for n, r in g.items() if r["kind"] == "CN_ONLY"]
    check("graph 简中独有", len(cn_only), 17)
    check("graph 需替换", len(replaced), 269)
    check("graph 保持简中原样", total - len(replaced) - len(cn_only), 791)

    same = sum(1 for n in replaced if g[n]["kind"] == "SAME_SIZE")
    diff = len(replaced) - same
    check("  └ 其中尺寸与简中相同", same, 204)
    check("  └ 其中尺寸不同", diff, 65)


def verify_names(geom):
    """doc/05 §1.3 表格里点名的那几个名字，尺寸是否与文档一致。"""
    section("doc/05 §1.3：点名文件的尺寸（源 asset_geometry.json）")
    g = {r["name"]: r for r in geom["graph"] if r.get("en_dims")}
    for name, want in (
        ("fc_load_help", ([75, 17], [217, 25])),
        ("opt_sheet2", ([800, 600], [1920, 1080])),
        ("help_sys", ([674, 505], [1847, 1080])),
        ("a_cg_cp2", ([650, 400], [1425, 800])),
    ):
        r = g.get(name)
        if r is None:
            check(name, "不在几何表", want)
            continue
        check("%s 简中尺寸" % name, tuple(r["cn_dims"]), tuple(want[0]))
        check("%s 英文/中文源尺寸" % name, tuple(r["en_dims"]), tuple(want[1]))


def verify_lang_diff():
    """doc/01 §3：两个 depot 的顶层文件差异。"""
    section("doc/01 §3：depot 顶层差异（源 lang_diff.json）")
    d = load(os.path.join(BASELINE, "lang_diff.json"), "语言差异")
    if d is None:
        return
    e = d["entries"]

    # 反汇编时 IDA 生成的数据库副产品（.id0/.id1/.id2/.nam/.til）不是游戏文件，
    # 它们「仅简中版有」只是因为只在简中目录里跑过 IDA，不能算 depot 差异。
    def is_ida(name):
        return name.lower().endswith((".id0", ".id1", ".id2", ".nam", ".til"))

    games = {k: v for k, v in e.items() if not is_ida(k)}
    check("同上比文件：同名内容不同", sum(1 for v in games.values() if v["state"] == "diff"), 8)
    check("同上比文件：仅简中版有", sum(1 for v in games.values() if v["state"] == "cn_only"), 2,
          "Memoria.hcb + graph.bin")
    check("同上比文件：仅英文版有",
          sum(1 for v in games.values()
              if v["state"] == "en_only" or v["state"].startswith("en_")), 0)
    check("IDA 副产品（不计入 depot 差异）",
          sum(1 for k in e if is_ida(k)), 10)
    for k in ("graph_bg.bin", "graph_vis1.bin", "graph_vis2.bin"):
        if k in e:
            check("%s 两 depot 相同" % k, e[k]["state"], "same")


def verify_scheme1():
    """doc/05 §1.3：中文源与英文 depot 的对比（与补丁状态无关，可现算）。"""
    section("doc/05：素材清单总量（源 asset_source_map.json）")
    mp = load(MAP, "素材清单")
    if mp is None:
        return
    for tag, want in (("CN", 1204), ("EN", 271)):
        rows = [r for fam in mp[tag] for r in mp[tag][fam]]
        check("%s 基线素材项数" % tag, len(rows), want)
        check("%s 基线素材总字节" % tag,
              sum(r["size"] for r in rows) // (1 << 20),
              {"CN": 2548, "EN": 42}[tag], "MB（向下取整）")
    # 新增项：装前不存在的
    for tag in ("CN", "EN"):
        n = sum(1 for fam in mp[tag] for r in mp[tag][fam] if r.get("creates_new"))
        check("%s 基线新增项数（装前不存在）" % tag, n,
              {"CN": 328, "EN": 2}[tag])


def verify_sprites():
    """doc/03 §5：立绘请求组合。"""
    section("doc/03 §5：立绘名字构造（源 sprite_requests.json / sprite_roles.json）")
    sr = load(os.path.join(BASELINE, "sprite_requests.json"), "立绘请求")
    ro = load(os.path.join(BASELINE, "sprite_roles.json"), "角色表")
    if sr is None or ro is None:
        return
    check("角色数", len(ro.get("roles") or []), 19)
    check("请求四元组（去重）", sr.get("unique_combos"), 3188)
    check("调用点总数", sr.get("total_calls"), 3189)
    check("吹出L 调用点", sr.get("blow_L"), 1206)
    check("吹出R 调用点", sr.get("blow_R"), 610)
    check("名字构造函数", ro.get("name_func"), "f_000594D9")


def verify_live_en():
    """英文 depot 未被本补丁改动，可直接现算（用于交叉验证基线快照）。"""
    section("交叉验证：英文 depot 现目录 vs 快照")
    en = paths.GAME_DIR_EN
    for fam, want in (("graph", 1060), ("graph_bs", 608)):
        d = os.path.join(en, fam)
        if not os.path.isdir(d):
            check("EN %s 目录存在" % fam, False, want)
            continue
        vals = [dims(os.path.join(d, f)) for f in os.listdir(d)]
        vals = [v for v in vals if v]
        check("EN %s 有效图像数" % fam, len(vals), want)


def main():
    print("文档数字核对（只读）")
    state = load(STATE, "depot 基线快照")
    geom = load(GEOM, "素材几何")

    if state:
        verify_depot_state(state)
    if geom:
        verify_geometry(geom, state)
        verify_names(geom)
    verify_lang_diff()
    verify_scheme1()
    verify_sprites()
    verify_live_en()

    print()
    bad = [lbl for lbl, ok in CHECKS if not ok]
    print("结论：%d/%d 条与文档一致%s"
          % (len(CHECKS) - len(bad), len(CHECKS),
             "" if not bad else "，%d 条需修正" % len(bad)))
    for lbl in bad:
        print("  - %s" % lbl)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
