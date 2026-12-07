"""把 payload 打成 release/{cn,en}/ 下的分发包。

目录结构
--------
    release/<基线>/
    ├── README.txt                安装说明（可选：resource/release/ 里存在就带上）
    ├── asset/                    补丁载荷：内容与游戏目录同构
    │   ├── Memoria.exe           触发器（覆盖那个 2009 年的 SD 版）
    │   ├── scn.hcb               GBK 简体中文脚本（新增）
    │   ├── graph/…               界面与文字图
    │   ├── graph_bs/…            立绘
    │   ├── graph_vis/…           CG 与背景（原本只在 .bin 归档里）
    │   ├── graph_bg/…            背景（原本只在 .bin 归档里）
    │   └── 可选功能-文本回跳/     可选功能，默认不启用
    │       ├── scn.hcb           启用版脚本（与基线无关，两个包都带）
    │       └── README.txt        功能说明与启用、回退步骤
    └── version/<版本>/
        └── METADATA.json         该版本的校验元数据

可选功能的放置方式
------------------
`payload/scn.hcb.jump` 由 `script/build_jump.py` 从 `payload/scn.hcb` 派生，
不进入 `METADATA.files`：它既不是核心文件（不必须装），也不该被
`patch_ctl.py` 自动装进游戏目录。打包时复制到子目录并改回同名 `scn.hcb`，
用户复制过去就是覆盖，不用改名。

子目录而不是包根，是因为主包的用法是「全选拖进游戏目录」——两份 `scn.hcb`
同级会出现同名覆盖歧义，而子目录里的那个不会动到包根的稳定脚本。

为什么 asset/ 只放游戏目录该有的东西
------------------------------------
`asset/` 就是用户要拖进游戏目录的那一层：`asset/graph/a.png` 落到
`<游戏目录>/graph/a.png`。说明与元数据放进 `asset/` 会被一起拖进游戏目录，
变成无关文件，所以它们留在包根与 `version/` 下。

为什么元数据按版本分目录
------------------------
同一基线可以并存多个版本（热修、回滚）。`version/<版本>/` 各带一份完整
清单，用于事后核对某个具体版本发了哪些文件。

版本号取工程根的 `VERSION`（不带 `v` 前缀，它就是这个目录名）；
`--version` 只覆盖本次产物的目录名，不回写 `VERSION`。

METADATA.json 内嵌每个素材的路径/大小/哈希，让 release/ 自包含：
校验时不依赖 resource/baseline/asset_source_map.json。

用法
----
    python script/make_release.py                      # 打 cn + en，版本取 VERSION
    python script/make_release.py --baseline cn
    python script/make_release.py --version 0.1.1      # 不改 VERSION，临时打一份
    python script/make_release.py --7z                 # 额外打 7z 分卷包
"""

import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

PAYLOAD = os.path.join(HERE, "payload")
RELEASE = os.path.join(HERE, "release")
ASSET_MAP = os.path.join(HERE, "resource", "baseline", "asset_source_map.json")
VERSION_FILE = os.path.join(HERE, "VERSION")
# 包内说明是固定文件，不由脚本生成；没有就跳过
README_SRC = os.path.join(HERE, "resource", "release", "README.txt")

# 可选功能：文本回跳。
#
# 与基线无关 —— CN / EN 两个包都带同一份，所以从 payload 取、不带基线前缀。
# 放在包内子目录里而不是包根：用户「全选拖进游戏目录」时不会覆盖稳定版
# scn.hcb，只有想启用的人才会进这个目录手动替换。
JUMP_DIR_NAME = "可选功能-文本回跳"
JUMP_HCB_SRC = os.path.join(PAYLOAD, "scn.hcb.jump")
JUMP_README_SRC = os.path.join(HERE, "resource", "release",
                               "README-可选功能-文本回跳.txt")


def read_version():
    """补丁分发版本，唯一来源是工程根的 `VERSION`。

    不带 `v` 前缀：它直接成为 `release/<基线>/version/<版本>/` 的目录名，
    人工与脚本都按数字段读它。
    """
    with open(VERSION_FILE, encoding="utf-8") as f:
        return f.read().strip()


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def load_assets(baseline):
    with open(ASSET_MAP, encoding="utf-8") as f:
        m = json.load(f)
    tag = baseline.upper()
    return [r for fam in m[tag] for r in m[tag][fam]]


# 分卷上限：GitHub Release 单个 asset 上限 2 GiB，留余量
VOL_SIZE = "1800MB"


def pack_7z(asset_dir, readme, out_7z):
    """把 asset/ 的**内容**（含 README.txt）打成一个 7z，超限自动分卷。

    做法上把 README 先放进 asset/ 根再整目录打包，之后删掉：这样压缩包
    里就是「解压后直接全选拖进游戏目录」的那一层，不带 asset/ 这层壳。
    Bandizip 的 `-v:` 只在超过大小时分卷，小包自然就是单文件。
    """
    bz = os.environ.get("BANDIZIP_BZ") or "D:\\bandizip\\bz.exe"
    if not os.path.isfile(bz):
        raise SystemExit(
            "找不到 Bandizip 命令行：%s\n"
            "用环境变量 BANDIZIP_BZ 指向 bz.exe" % bz)

    placed = False
    if readme and os.path.isfile(readme):
        dst = os.path.join(asset_dir, "README.txt")
        shutil.copy2(readme, dst)
        placed = True

    try:
        for stale in glob.glob(out_7z + "*"):
            os.remove(stale)
        # `-r '*'`：只收内容本身，不收 `.` 这条自指目录，
        # 否则解压后会多出一层空壳
        args = [bz, "c", "-fmt:7z", "-l:1", "-v:" + VOL_SIZE, "-r", "-y",
                os.path.abspath(out_7z), "*"]
        r = subprocess.run(args, cwd=asset_dir, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if r.returncode != 0:
            sys.stderr.write((r.stdout or "")[-800:] + (r.stderr or "")[-800:])
            return r.returncode
    finally:
        if placed:
            p = os.path.join(asset_dir, "README.txt")
            if os.path.isfile(p):
                os.remove(p)
    return 0


def build_one(baseline, version, do_7z=False):
    rows = load_assets(baseline)
    src_assets = os.path.join(PAYLOAD, "assets", baseline)
    if not os.path.isdir(src_assets):
        print("  [失败] payload/assets/%s/ 不存在，先跑 apply_hd_assets.py --export" % baseline)
        return 1

    out = os.path.join(RELEASE, baseline)
    asset_dir = os.path.join(out, "asset")
    ver_dir = os.path.join(out, "version", version)
    # 只重建本基线；保留其它版本目录，便于并存
    if os.path.isdir(asset_dir):
        shutil.rmtree(asset_dir)
    if os.path.isdir(ver_dir):
        shutil.rmtree(ver_dir)
    os.makedirs(asset_dir)
    os.makedirs(ver_dir)

    # 1) 二进制层：放 asset/ 根（游戏目录也是这样摆的）
    meta = json.load(open(os.path.join(PAYLOAD, "METADATA.json"), encoding="utf-8"))
    for name in meta["files"]:
        shutil.copy2(os.path.join(PAYLOAD, name), os.path.join(asset_dir, name))

    # 2) 素材层：镜像游戏目录结构，逐项核对大小（哈希取自清单，避免重复读 2.5 GB）
    total = 0
    manifest = []
    for r in rows:
        s = os.path.join(src_assets, r["family"], r["name"])
        if not os.path.isfile(s):
            print("  [失败] payload 缺 %s/%s" % (r["family"], r["name"]))
            return 1
        got = os.path.getsize(s)
        if got != r["size"]:
            print("  [失败] %s/%s 大小 %d != 清单 %d"
                  % (r["family"], r["name"], got, r["size"]))
            return 1
        rel = "%s/%s" % (r["family"], r["name"])
        d = os.path.join(asset_dir, rel)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(s, d)
        # `creates_new` 是「装前不存在」的权威判据（来自 asset_source_map），
        # 必须随包带走：安装器靠它决定「备份原件」还是「记下待删」，
        # 不能等到安装时再拿游戏目录去猜 —— 重复安装时目录里本来就有这些文件。
        manifest.append({"path": rel, "size": got, "sha256": r["sha256"],
                         "creates_new": bool(r.get("creates_new"))})
        total += got

    # 3) 可选功能：文本回跳
    #
    # 子目录内放同名 scn.hcb，用户复制过去就能直接覆盖游戏目录里的那个，
    # 不需要改名。它不进 METADATA.files，因此 patch_ctl 不会把它当核心
    # 文件安装/删除，卸载时单独清理整个目录。
    jump_row = None
    if os.path.isfile(JUMP_HCB_SRC):
        jd = os.path.join(asset_dir, JUMP_DIR_NAME)
        os.makedirs(jd, exist_ok=True)
        shutil.copy2(JUMP_HCB_SRC, os.path.join(jd, "scn.hcb"))
        if os.path.isfile(JUMP_README_SRC):
            shutil.copy2(JUMP_README_SRC, os.path.join(jd, "README.txt"))
        jump_row = {
            "dir": JUMP_DIR_NAME,
            "hcb": "%s/scn.hcb" % JUMP_DIR_NAME,
            "size": os.path.getsize(JUMP_HCB_SRC),
            "sha256": sha256_file(JUMP_HCB_SRC),
            "base_sha256": sha256_file(os.path.join(PAYLOAD, "scn.hcb")),
        }

    # 4) 版本元数据
    ver_meta = {
        "version": version,
        "baseline": baseline,
        "generated_by": "script/make_release.py",
        "trigger": meta.get("trigger"),
        "target": meta.get("target"),
        "patches": meta.get("patches"),
        "files": meta.get("files"),
        "optional": {"text_jump": jump_row} if jump_row else None,
        "assets": {
            "count": len(manifest),
            "bytes": total,
            "manifest": manifest,
        },
    }
    with open(os.path.join(ver_dir, "METADATA.json"), "w", encoding="utf-8") as f:
        json.dump(ver_meta, f, ensure_ascii=False, indent=1)

    # 5) 包内说明：固定文件，存在就复制一份，不存在就跳过
    if os.path.isfile(README_SRC):
        shutil.copy2(README_SRC, os.path.join(out, "README.txt"))

    size = sum(os.path.getsize(os.path.join(dp, fn))
               for dp, _, fns in os.walk(out) for fn in fns)
    print("  %-3s v%s  %4d 个素材  %8.1f MB  包总 %8.1f MB  -> %s"
          % (baseline.upper(), version, len(manifest), total / 1048576.0,
             size / 1048576.0, os.path.relpath(out, HERE)))

    if do_7z:
        # 产物：<基线>.HoshiMemo_CN_HD_Port_<X.X.X>.7z —— 语言前缀在最前，
        # 同一目录下两个基线的包自然挨着排序。
        # GitHub Release 的附件名不支持中括号，所以用「CN.」而不是「[CN]」。
        # 压缩的是「解压后直接全选拖进游戏目录」的那一层：asset/ 的内容
        # 加包根的 README.txt，不套 asset/ 这层壳。
        zp = os.path.join(RELEASE, "%s.HoshiMemo_CN_HD_Port_%s.7z"
                          % (baseline.upper(), version))
        for stale in glob.glob(zp + "*"):
            os.remove(stale)
        print("       压缩中 ...", end="", flush=True)
        t = time.time()
        rc = pack_7z(asset_dir, README_SRC, zp)
        if rc != 0:
            print(" 失败（bz 返回 %d）" % rc)
            return 1
        vols = sorted(glob.glob(zp + "*"))
        for v in vols:
            print("\n       %-44s %8.1f MB"
                  % (os.path.basename(v), os.path.getsize(v) / 1048576.0),
                  end="")
        print("  %.0f 秒" % (time.time() - t))
    return 0


def main(argv):
    which = [b for b in ("cn", "en") if ("--baseline %s" % b) in " ".join(argv)]
    if not which:
        which = ["cn", "en"]
    do_7z = "--7z" in argv

    # `--version` 只覆盖本次产物的目录名，不回写 `VERSION`：
    # 热修/回滚包是临时打一份，仓库的当前版本不该跟着漂。
    version = read_version()
    for i, a in enumerate(argv):
        if a == "--version" and i + 1 < len(argv):
            version = argv[i + 1]

    os.makedirs(RELEASE, exist_ok=True)
    print("=== 打包到 %s（版本 %s，7z: %s）==="
          % (os.path.relpath(RELEASE, HERE), version, "开" if do_7z else "关"))
    rc = 0
    for b in which:
        rc |= build_one(b, version, do_7z)
    if rc == 0:
        print()
        print("完成。安装方式：把 release/<基线>/asset/ 里的全部内容拖进游戏目录覆盖。")
        if not os.path.isfile(JUMP_HCB_SRC):
            print("注：payload/scn.hcb.jump 不存在，本次包内不含可选功能（文本回跳）。")
            print("    需要时先跑 python script/build_jump.py。")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
