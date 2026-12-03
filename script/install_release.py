"""把 release/<基线>/asset/ 整目录安装到游戏目录，并保证可完全还原。

与 apply_hd_assets.py 的分工
----------------------------
- `apply_hd_assets.py` 是**构建期**工具：按 asset_source_map.json 从各个源
  （方案一 / 英文 depot / resource/assets）取素材，导出到 payload/，或直接装机。
- `make_release.py` 打 `release/<基线>/asset/` + `version/<版本>/METADATA.json`。
- 本脚本是**分发期**工具：只认 `release/<基线>/asset/` 这个成品目录，
  不关心某个文件从哪来。它就是用户手工「拖进游戏目录覆盖」的自动化版本，
  加一层备份以便还原。

安装 = 把 asset/ 里的每个文件按相对路径覆盖进游戏目录
-----------------------------------------------------
`asset/graph/a_cg_cp2` 落到 `<游戏目录>/graph/a_cg_cp2`，路径没有歧义。

版本
----
`release/<基线>/version/<版本>/METADATA.json` 各带一份完整清单。
默认取版本号最大的那个；`--version 0.1.0` 可指定。

可还原性
--------
装前把每个会被覆盖的目标文件复制到 `backup/asset_restore/<基线>/<相对路径>`；
装前不存在的（新增）记进 `_created.json`，还原时删除。
`--restore` 按这两份记录整体回滚。

用法
----
    python script/install_release.py --baseline cn --plan
    python script/install_release.py --baseline cn
    python script/install_release.py --baseline cn --verify
    python script/install_release.py --baseline cn --restore
    python script/install_release.py --baseline cn --version 0.1.0
"""

import hashlib
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

RELEASE = os.path.join(HERE, "release")
BACKUP = os.path.join(HERE, "backup", "asset_restore")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def version_key(v):
    out = []
    for part in v.split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


def available_versions(baseline):
    d = os.path.join(RELEASE, baseline, "version")
    if not os.path.isdir(d):
        return []
    return sorted((v for v in os.listdir(d)
                   if os.path.isfile(os.path.join(d, v, "METADATA.json"))),
                  key=version_key)


def pick_version(baseline, want=None):
    vs = available_versions(baseline)
    if not vs:
        return None
    if want:
        return want if want in vs else None
    return vs[-1]


def load_meta(baseline, version):
    p = os.path.join(RELEASE, baseline, "version", version, "METADATA.json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def asset_root(baseline):
    return os.path.join(RELEASE, baseline, "asset")


def entries(meta):
    """清单 -> [(相对路径, 大小, 哈希)]，二进制层与素材层一起。"""
    out = []
    for name, info in (meta.get("files") or {}).items():
        out.append((name, info["size"], info["sha256"]))
    for it in (meta.get("assets") or {}).get("manifest", []):
        out.append((it["path"], it["size"], it["sha256"]))
    return out


def plan(baseline, version):
    root = asset_root(baseline)
    if not os.path.isdir(root):
        print("release/%s/asset/ 不存在，先跑 python script/make_release.py --baseline %s"
              % (baseline, baseline))
        return 1
    meta = load_meta(baseline, version)
    rows = entries(meta)
    game = paths.GAME_DIR

    overwrite = [r for r in rows if os.path.isfile(os.path.join(game, r[0].replace("/", os.sep)))]
    create = [r for r in rows if r not in overwrite]
    total = sum(r[1] for r in rows)

    print("基线 %s  v%s  源 %s" % (baseline.upper(), version,
                                  os.path.relpath(root, HERE)))
    print("  将安装 %d 个文件（%.1f MB）" % (len(rows), total / 1048576.0))
    print("    覆盖已有 %d 个" % len(overwrite))
    print("    新增加入 %d 个" % len(create))
    fam = {}
    for rel, _, _ in rows:
        k = rel.split("/")[0] if "/" in rel else "(包根)"
        fam[k] = fam.get(k, 0) + 1
    for k in sorted(fam):
        print("      %-12s %d" % (k, fam[k]))
    print("  安装前备份 -> %s"
          % os.path.relpath(os.path.join(BACKUP, baseline), HERE))
    return 0


def do_install(baseline, version):
    root = asset_root(baseline)
    if not os.path.isdir(root):
        print("release/%s/asset/ 不存在" % baseline)
        return 1
    meta = load_meta(baseline, version)
    rows = entries(meta)
    game = paths.GAME_DIR
    bk = os.path.join(BACKUP, baseline)

    created = []
    os.makedirs(bk, exist_ok=True)

    n_new = n_ovr = 0
    for i, (rel, size, want) in enumerate(rows, 1):
        s = os.path.join(root, rel.replace("/", os.sep))
        d = os.path.join(game, rel.replace("/", os.sep))
        if not os.path.isfile(s):
            print("  [失败] asset 缺 %s" % rel)
            return 1
        os.makedirs(os.path.dirname(d), exist_ok=True)
        if os.path.isfile(d):
            b = os.path.join(bk, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(b), exist_ok=True)
            if not os.path.isfile(b):        # 保留最原始那份
                shutil.copy2(d, b)
            n_ovr += 1
        else:
            created.append(rel)
            n_new += 1
        shutil.copy2(s, d)
        if i % 200 == 0:
            print("  ... %d/%d" % (i, len(rows)))

    with open(os.path.join(bk, "_installed.json"), "w", encoding="utf-8") as f:
        json.dump({"baseline": baseline, "version": version, "created": created},
                  f, ensure_ascii=False, indent=1)

    print("安装完成 v%s：覆盖 %d 项 / 新增 %d 项" % (version, n_ovr, n_new))
    print("备份 -> %s（%d 个文件）" % (os.path.relpath(bk, HERE), n_ovr))
    return 0


def do_verify(baseline, version):
    root = asset_root(baseline)
    meta = load_meta(baseline, version)
    rows = entries(meta)
    game = paths.GAME_DIR

    ok = bad = miss = 0
    for rel, size, want in rows:
        p = os.path.join(game, rel.replace("/", os.sep))
        if not os.path.isfile(p):
            miss += 1
            if miss <= 5:
                print("  [缺失] %s" % rel)
            continue
        got = sha256(p)
        if got != want:
            bad += 1
            if bad <= 5:
                print("  [不符] %s  %s != %s" % (rel, got[:16], want[:16]))
            continue
        ok += 1
    print("核验 %s v%s：%d 项 —— 吻合 %d / 缺失 %d / 不符 %d"
          % (baseline.upper(), version, len(rows), ok, miss, bad))
    return 0 if (miss == 0 and bad == 0) else 1


def _read_created(bk):
    """读备份目录里的新增项记录。

    两种文件名都认：`_installed.json` 是现格式（带版本号），`_created.json`
    是早期只存列表的格式。备份目录跨版本存在时要能兼容。
    """
    p = os.path.join(bk, "_installed.json")
    if os.path.isfile(p):
        return json.load(open(p, encoding="utf-8")).get("created", [])
    p = os.path.join(bk, "_created.json")
    if os.path.isfile(p):
        return json.load(open(p, encoding="utf-8"))
    return []


def do_restore(baseline):
    game = paths.GAME_DIR
    bk = os.path.join(BACKUP, baseline)
    if not os.path.isdir(bk):
        print("找不到备份目录 %s" % os.path.relpath(bk, HERE))
        return 1

    created = _read_created(bk)

    n_back = n_del = 0
    for dp, _, fns in os.walk(bk):
        for fn in fns:
            if fn.startswith("_"):        # 记账文件不是素材，不能复制进游戏目录
                continue
            full = os.path.join(dp, fn)
            rel = os.path.relpath(full, bk)
            d = os.path.join(game, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(full, d)
            n_back += 1

    for rel in created:
        d = os.path.join(game, rel.replace("/", os.sep))
        if os.path.isfile(d):
            os.remove(d)
            n_del += 1
    for rel in sorted({os.path.dirname(r.replace("/", os.sep)) for r in created},
                      key=len, reverse=True):
        p = os.path.join(game, rel)
        try:
            if os.path.isdir(p) and not os.listdir(p):
                os.rmdir(p)
        except OSError:
            pass

    shutil.rmtree(bk)
    print("还原完成：回写 %d 项 / 删除新增 %d 项" % (n_back, n_del))
    return 0


def main(argv):
    baseline = "cn"
    want_ver = None
    for i, a in enumerate(argv):
        if a == "--baseline" and i + 1 < len(argv):
            baseline = argv[i + 1].lower()
        if a == "--version" and i + 1 < len(argv):
            want_ver = argv[i + 1]
    if baseline not in ("cn", "en"):
        print("未知基线 %s（只支持 cn / en）" % baseline)
        return 2

    if "--restore" in argv:
        return do_restore(baseline)

    version = pick_version(baseline, want_ver)
    if version is None:
        vs = available_versions(baseline)
        if not vs:
            print("release/%s/version/ 下没有 METADATA.json，先跑 make_release.py" % baseline)
        else:
            print("版本 %s 不存在，可用：%s" % (want_ver, ", ".join(vs)))
        return 2

    if "--plan" in argv:
        return plan(baseline, version)
    if "--verify" in argv:
        return do_verify(baseline, version)
    return do_install(baseline, version)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
