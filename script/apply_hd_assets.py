"""按 asset_source_map.json 安装 / 导出 / 还原素材层。

数据来源
--------
``resource/baseline/asset_source_map.json`` 是唯一清单。它按**基线**分两个
独立命名空间（``CN`` = 简中 depot、``EN`` = 英文 depot），两条基线的轴不同：

- ``CN``：基线是简中 depot。把 SD 图换成 HD、把英文/日文 UI 换成中文重绘。
- ``EN``：基线是英文 depot。只补它缺的东西。

每项记录：``name`` / ``family`` / ``source`` / ``sha256`` / ``size`` / ``target``。
``source`` 决定去谁那里取：

=================  ==========================================================
``scheme1``        外部中文源的松散文件（文件名是 GBK 变形，需反解成 SJIS）
``scheme1-loose``  同上；单独标出是因为它压在归档条目之上（本地化重绘）
``en``             英文语言环境。``graph_vis`` 走归档条目（用 ``offset``），
                   其余走松散文件
``cn``             ``resource/assets/<family>/<name>``——已修好的素材
                   （官方归档条目损坏，见 doc/03）
=================  ==========================================================

为什么不再用启发式
------------------
旧版本靠 ``CG_PREFIXES`` 白名单猜「哪些是语言无关的 CG」，把
``eyecatch_*`` / ``a_sndt_*``（内嵌日期与曲名的文字图）判成 CG，放行后
英文版盖掉了中文。现在判据全部固化在表里，脚本不再猜。

装到哪里
--------
一律写成**松散文件** ``<游戏目录>/<family>/<name>``。引擎先试松散文件、
失败才回退归档（doc/03 §4.0），所以松散文件天然压过同名归档条目。
``graph_vis`` 与 ``graph_bg`` 本来只有归档，靠这条规则生效。

用法
----
    python script/apply_hd_assets.py --plan --baseline cn
    python script/apply_hd_assets.py --export --baseline cn
    python script/apply_hd_assets.py --apply-from-payload --baseline cn
    python script/apply_hd_assets.py --apply --baseline cn
    python script/apply_hd_assets.py --restore --baseline cn

``--apply`` 直接读本机（外部中文源 + 英文语言环境），供开发时用。
``--apply-from-payload`` 读 ``payload/assets/<baseline>/``，供分发时用。
``--restore`` 从 ``backup/asset_restore/<baseline>/`` 逐字节回拷。
"""

import hashlib
import json
import os
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

MAP = os.path.join(HERE, "resource", "baseline", "asset_source_map.json")
ASSETS = os.path.join(HERE, "resource", "assets")
PAYLOAD = os.path.join(HERE, "payload", "assets")
BACKUP = os.path.join(HERE, "backup", "asset_restore")

SCHEME1_HINTS = (
    os.path.join(HERE, "..", "Exp", "【方案一】星空的记忆steam官中bug修复包"),
)


def scheme1_dir():
    v = os.environ.get("HOSHIMEMO_SCHEME1")
    if v and os.path.isdir(v):
        return v
    for p in SCHEME1_HINTS:
        if os.path.isdir(p):
            return os.path.abspath(p)
    return None


def canon(name):
    """外部中文源的文件名是 GBK 变形，反解成 SJIS 原名。"""
    try:
        return name.encode("gbk").decode("cp932")
    except Exception:
        return name


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_arc_entry(arc_path, name, offset=None):
    """从 .bin 归档里取一个条目的原始字节。"""
    with open(arc_path, "rb") as f:
        d = f.read()
    cnt, namesz = struct.unpack_from("<II", d, 0)
    blob = d[8 + cnt * 12: 8 + cnt * 12 + namesz]
    for i in range(cnt):
        no, do, ds = struct.unpack_from("<III", d, 8 + i * 12)
        if offset is not None and do == offset:
            return d[do:do + ds]
        if offset is None:
            e = blob.find(b"\x00", no)
            if blob[no:e].decode("cp932", "replace") == name:
                return d[do:do + ds]
    return None


def resolve(rec, baseline):
    """按 source 取出一项的原始字节。返回 (bytes, 说明) 或 (None, 失败原因)。"""
    fam = rec["family"]
    name = rec["name"]
    src = rec["source"]

    if src == "cn":
        p = os.path.join(ASSETS, fam, name)
        if not os.path.isfile(p):
            return None, "resource/assets/%s/%s 不存在" % (fam, name)
        with open(p, "rb") as f:
            return f.read(), "resource/assets"

    if src in ("scheme1", "scheme1-loose"):
        base = scheme1_dir()
        if base is None:
            return None, "找不到外部中文源目录（设 HOSHIMEMO_SCHEME1 或放到工程根 ../Exp/）"
        cands = [name]
        try:
            cands.append(name.encode("cp932").decode("gbk"))
        except Exception:
            pass
        for c in cands:
            p = os.path.join(base, fam, c)
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    return f.read(), "外部中文源/%s" % fam
        if rec.get("offset") is not None:
            b = read_arc_entry(os.path.join(base, fam + ".bin"), name, rec["offset"])
            if b is not None:
                return b, "外部中文源/%s.bin" % fam
        return None, "外部中文源里找不到 %s/%s" % (fam, name)

    if src == "en":
        base = paths.GAME_DIR_EN
        if fam == "graph_vis":
            b = read_arc_entry(os.path.join(base, fam + ".bin"), name, rec.get("offset"))
            if b is None:
                return None, "英文 %s.bin 里找不到 %s" % (fam, name)
            return b, "英文/%s.bin" % fam
        p = os.path.join(base, fam, name)
        if not os.path.isfile(p):
            return None, "英文 %s/%s 不存在" % (fam, name)
        with open(p, "rb") as f:
            return f.read(), "英文/%s" % fam

    return None, "未知 source: %s" % src


def load_map(baseline):
    if not os.path.isfile(MAP):
        raise SystemExit("找不到清单 %s" % MAP)
    with open(MAP, encoding="utf-8") as f:
        m = json.load(f)
    tag = baseline.upper()
    if tag not in m:
        raise SystemExit("清单里没有基线 %s（有 %s）" % (tag, list(m)))
    rows = []
    for fam in sorted(m[tag]):
        for r in m[tag][fam]:
            rows.append(r)
    return rows


def do_export(baseline):
    rows = load_map(baseline)
    out_root = os.path.join(PAYLOAD, baseline)
    ok = 0
    tot = 0
    bad = []
    miss = []
    for rec in rows:
        data, why = resolve(rec, baseline)
        if data is None:
            miss.append((rec["family"], rec["name"], why))
            continue
        want = rec.get("sha256")
        if want and sha256(data) != want:
            bad.append((rec["family"], rec["name"], why))
            continue
        dst = os.path.join(out_root, rec["family"], rec["name"])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        cur = None
        if os.path.isfile(dst):
            with open(dst, "rb") as f:
                cur = sha256(f.read())
        if cur != want:
            with open(dst, "wb") as f:
                f.write(data)
        ok += 1
        tot += len(data)
        if ok % 100 == 0:
            print("  ... 已导出 %d/%d" % (ok, len(rows)), flush=True)
    print("  已导出 %d/%d 项到 payload/assets/%s/（%.1f MB，逐字节复制）"
          % (ok, len(rows), baseline, tot / 1048576.0))
    if bad:
        print("  [警告] %d 项哈希与清单不符（素材版本漂移）：" % len(bad))
        for fam, name, why in bad[:5]:
            print("     %s/%s  <- %s" % (fam, name, why))
    if miss:
        print("  [失败] %d 项取不到源：" % len(miss))
        for fam, name, why in miss[:5]:
            print("     %s/%s: %s" % (fam, name, why))
        return 1
    return 0


def _install_one(rec, src, baseline="cn"):
    """把一项写到游戏目录的松散路径，覆盖前先留底。

    备份按**当前基线**分目录：CN 与 EN 两个包的替换集合不同，
    混在一个目录里会互相覆盖，还原时张冠李戴。
    """
    fam = rec["family"]
    dst = os.path.join(paths.GAME_DIR, fam, rec["name"])
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    bak = os.path.join(BACKUP, baseline, fam, rec["name"])
    if not rec.get("creates_new") and os.path.isfile(dst) and not os.path.isfile(bak):
        os.makedirs(os.path.dirname(bak), exist_ok=True)
        shutil.copy2(dst, bak)
    shutil.copy2(src, dst)


def do_apply_from_payload(baseline):
    src_root = os.path.join(PAYLOAD, baseline)
    if not os.path.isdir(src_root):
        print("  错误：payload/assets/%s/ 不存在，先跑 --export" % baseline)
        return 1
    rows = load_map(baseline)
    done = 0
    miss = 0
    for rec in rows:
        src = os.path.join(src_root, rec["family"], rec["name"])
        if not os.path.isfile(src):
            miss += 1
            continue
        _install_one(rec, src, baseline)
        done += 1
        if done % 100 == 0:
            print("  ... 已安装 %d/%d" % (done, len(rows)), flush=True)
    print("  从 payload 安装 %d/%d 项（逐字节复制）" % (done, len(rows)))
    if miss:
        print("  [失败] payload 缺 %d 项" % miss)
        return 1
    return 0


def do_apply(baseline):
    rows = load_map(baseline)
    tmpdir = os.path.join(BACKUP, baseline, "_tmp")
    done = 0
    for rec in rows:
        data, why = resolve(rec, baseline)
        if data is None:
            print("  [失败] %s/%s: %s" % (rec["family"], rec["name"], why))
            return 1
        want = rec.get("sha256")
        if want and sha256(data) != want:
            print("  [失败] %s/%s 哈希与清单不符（%s）"
                  % (rec["family"], rec["name"], why))
            return 1
        os.makedirs(tmpdir, exist_ok=True)
        tmp = os.path.join(tmpdir, "one.bin")
        with open(tmp, "wb") as f:
            f.write(data)
        _install_one(rec, tmp, baseline)
        done += 1
        if done % 100 == 0:
            print("  ... 已安装 %d/%d" % (done, len(rows)), flush=True)
    if os.path.isdir(tmpdir):
        shutil.rmtree(tmpdir, ignore_errors=True)
    print("  安装 %d/%d 项" % (done, len(rows)))
    return 0


def do_restore(baseline):
    """从 backup/asset_restore/<baseline>/ 逐字节回拷。

    不能遍历清单：装过之后内容已与目标一致，清单会把它归到「无需处理」，
    那样就漏还原了。备份目录才是「改过哪些」的事实来源。
    装前不存在的（新增项）备份里没有，直接删掉。
    """
    root = os.path.join(BACKUP, baseline)
    rows = load_map(baseline)
    restored = 0
    if os.path.isdir(root):
        for fam in os.listdir(root):
            d = os.path.join(root, fam)
            if not os.path.isdir(d) or fam == "_tmp":
                continue
            for name in os.listdir(d):
                src = os.path.join(d, name)
                if not os.path.isfile(src):
                    continue
                dst = os.path.join(paths.GAME_DIR, fam, name)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
                restored += 1
    removed = 0
    for rec in rows:
        if not rec.get("creates_new"):
            continue
        dst = os.path.join(paths.GAME_DIR, rec["family"], rec["name"])
        bak = os.path.join(root, rec["family"], rec["name"])
        if os.path.isfile(dst) and not os.path.isfile(bak):
            os.unlink(dst)
            removed += 1
    print("  还原 %d 项，删除新增 %d 项" % (restored, removed))
    if restored == 0 and removed == 0:
        print("  备份目录为空。素材层要回到官方原貌，用 Steam「验证文件完整性」。")
    return 0


def report(baseline):
    rows = load_map(baseline)
    by = {}
    for r in rows:
        k = r["family"]
        by.setdefault(k, [0, 0])
        by[k][0] += 1
        by[k][1] += r.get("size", 0)
    print("=== 基线 %s 素材计划（清单 %s）==="
          % (baseline.upper(), os.path.relpath(MAP, HERE)))
    for k in sorted(by):
        n, b = by[k]
        print("  %-14s %4d 项 %9.1f MB" % (k, n, b / 1048576.0))
    tot = sum(r.get("size", 0) for r in rows)
    print("  %-14s %4d 项 %9.1f MB" % ("合计", len(rows), tot / 1048576.0))
    srcs = {}
    for r in rows:
        srcs[r["source"]] = srcs.get(r["source"], 0) + 1
    print("  来源：%s" % srcs)
    return 0


def main(argv):
    baseline = "cn"
    for i, a in enumerate(argv):
        if a == "--baseline" and i + 1 < len(argv):
            baseline = argv[i + 1].lower()
    if baseline not in ("cn", "en"):
        print("未知基线 %s（只支持 cn / en）" % baseline)
        return 2

    if "--restore" in argv:
        return do_restore(baseline)
    report(baseline)
    if "--export" in argv:
        return do_export(baseline)
    if "--apply-from-payload" in argv:
        return do_apply_from_payload(baseline)
    if "--apply" in argv:
        return do_apply(baseline)
    print()
    print("（--export 导出到 payload/assets/，--apply 直接装，--restore 还原）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
