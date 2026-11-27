"""核对 doc/ 里引用的关键数字，确认每条都能复现。

只读游戏目录（不解压图像、不改文件）。
"""
import sys
import os
import struct
import statistics

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tool"))
import paths  # noqa: E402

CHECKS = []


def check(label, got, want, note=""):
    ok = got == want
    CHECKS.append(ok)
    flag = "OK " if ok else "BAD"
    print(f"  [{flag}] {label:52} got={got}  doc={want} {note}")


def dims(p):
    try:
        with open(p, "rb") as f:
            h = f.read(0x18)
    except OSError:
        return None
    if h[:4] != b"hzc1":
        return None
    return struct.unpack_from("<HH", h, 0x14)


def count_ge(folder, thresh, base):
    """统计某个目录里宽 >= thresh 的图像个数 / 有效图像总数。

    base 可以是实时游戏目录，也可以是 backup/asset_restore/（保存着简中原始文件）。
    注意：素材层应用后实时目录已不是基线，比较基线数字必须传备份目录。
    """
    d = os.path.join(base, folder)
    n = tot = 0
    for f in os.listdir(d):
        dd = dims(os.path.join(d, f))
        if dd is None:
            continue
        tot += 1
        if dd[0] >= thresh:
            n += 1
    return n, tot


def count_ge_baseline(folder, thresh, live_base, backup_root):
    """还原「素材层未应用」时的统计。

    backup/asset_restore/ 只含**被改动的**文件（graph/ 里只有 32 个 CG，
    其余 UI 文件从未备份），所以不能直接拿备份目录当基线。
    做法：遍历实时目录，该文件在备份里存在就用备份的尺寸，否则用实时的（未被动过）。
    """
    live = os.path.join(live_base, folder)
    bk = os.path.join(backup_root, folder)
    n = tot = 0
    for f in os.listdir(live):
        p = os.path.join(bk, f)
        if not os.path.isfile(p):
            p = os.path.join(live, f)
        dd = dims(p)
        if dd is None:
            continue
        tot += 1
        if dd[0] >= thresh:
            n += 1
    return n, tot


def main():
    cn, en = paths.GAME_DIR, paths.GAME_DIR_EN
    bak_root = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "backup", "asset_restore"))
    has_bak = os.path.isdir(bak_root)
    print(f"简中基线：{'实时目录 + 备份逐文件回填' if has_bak else '实时目录（尚未应用素材层）'}")
    print()

    def cn_count(folder, thresh):
        if has_bak:
            return count_ge_baseline(folder, thresh, cn, bak_root)
        return count_ge(folder, thresh, cn)

    print("=== doc/03 §4.3：宽>=1000 占比（简中已还原为基线）===")
    n, t = cn_count("graph", 1000)
    check("CN graph 宽>=1000 个数", n, 442)
    check("CN graph 有效图像总数", t, 1077)
    n, t = count_ge("graph", 1000, en)
    check("EN graph 宽>=1000 个数", n, 481)
    check("EN graph 有效图像总数", t, 1060)
    n, t = cn_count("graph_bs", 1000)
    check("CN graph_bs 宽>=1000 个数", n, 4)
    check("CN graph_bs 有效图像总数", t, 716)
    n, t = count_ge("graph_bs", 1000, en)
    check("EN graph_bs 宽>=1000 个数", n, 120)
    check("EN graph_bs 有效图像总数", t, 608)

    print()
    print("=== doc/04 §16：宽>=1900（SD/HD 判据）===")
    n, _ = cn_count("graph_bs", 1900)
    check("CN graph_bs 宽>=1900", n, 0)

    print()
    print("=== doc/03 §4.4：EN/CN 缩放中位数（按是否表情图分组）===")
    en_bs = os.path.join(en, "graph_bs")
    groups = {"表情": ([], []), "非表情": ([], [])}
    for f in os.listdir(en_bs):
        pa = os.path.join(bak_root, "graph_bs", f) if has_bak else os.path.join(cn, "graph_bs", f)
        a = dims(pa) if os.path.isfile(pa) else None
        b = dims(os.path.join(en_bs, f))
        if not (a and b) or a == b:
            continue
        key = "表情" if "_表情" in f else "非表情"
        groups[key][0].append(b[0] / a[0])
        groups[key][1].append(b[1] / a[1])
    for k, (sx, sy) in groups.items():
        if sx:
            print(f"  {k}: n={len(sx)}  sx中位={statistics.median(sx):.3f}  sy中位={statistics.median(sy):.3f}")

    print()
    print("=== 立绘当前状态（信息，不计入断言）===")
    # 立绘：素材层已应用则为 HD（预期）；未应用则为官方 SD（需跑 --apply）。
    HD = {"CHR_夢_幼少": (1158, 1723), "CHR_夢_幼少L": (1620, 1650)}
    SD = {"CHR_夢_幼少": (644, 958), "CHR_夢_幼少L": (901, 917)}
    for name in HD:
        got = dims(os.path.join(cn, "graph_bs", name))
        if got == HD[name]:
            tag = "HD（素材层已应用）"
        elif got == SD[name]:
            tag = "官方 SD（素材层未应用）"
        else:
            tag = "未知"
        print(f"  [INFO] {name:16} {got}  {tag}")

    print()
    bad = CHECKS.count(False)
    print(f"结论：{len(CHECKS) - bad}/{len(CHECKS)} 条与文档一致" + ("" if not bad else f"，{bad} 条需修正"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
