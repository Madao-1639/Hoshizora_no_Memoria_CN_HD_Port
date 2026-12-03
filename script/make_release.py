"""把 payload 打成 release/{cn,en}/ 下的分发包。

目录结构
--------
    release/<基线>/
    ├── README.txt                安装说明（留在包根，不进游戏目录）
    ├── asset/                    补丁载荷：内容与游戏目录同构
    │   ├── Memoria.exe           触发器（覆盖那个 2009 年的 SD 版）
    │   ├── scn.hcb               GBK 简体中文脚本（新增）
    │   ├── graph/…               界面与文字图
    │   ├── graph_bs/…            立绘
    │   ├── graph_vis/…           CG 与背景（原本只在 .bin 归档里）
    │   └── graph_bg/…            背景（原本只在 .bin 归档里）
    └── version/<版本>/
        └── METADATA.json         该版本的校验元数据

为什么 asset/ 只放游戏目录该有的东西
------------------------------------
`asset/` 就是用户要拖进游戏目录的那一层：`asset/graph/a.png` 落到
`<游戏目录>/graph/a.png`。说明和元数据放进 `asset/` 会被一起拖进游戏目录，
变成无关文件，所以它们留在包根与 `version/` 下。

为什么元数据按版本分目录
------------------------
同一基线可以并存多个版本（热修、回滚）。`version/0.1.0/` 各带一份完整
清单，安装器按版本号取最新的那个，也可以 `--version` 指定回退。

METADATA.json 内嵌每个素材的路径/大小/哈希，让 release/ 自包含：
校验时不依赖 resource/baseline/asset_source_map.json。

用法
----
    python script/make_release.py                      # 打 cn + en，版本默认 0.1.0
    python script/make_release.py --baseline cn
    python script/make_release.py --version 0.1.1
    python script/make_release.py --zip                # 额外压 zip
"""

import hashlib
import json
import os
import shutil
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

PAYLOAD = os.path.join(HERE, "payload")
RELEASE = os.path.join(HERE, "release")
ASSET_MAP = os.path.join(HERE, "resource", "baseline", "asset_source_map.json")

DEFAULT_VERSION = "0.1.0"

README = """星空的记忆 -Wish upon a shooting star- HD · 简体中文补丁（{baseline} 基线）

版本 {version}
安装（两步，不需要跑任何脚本）
------------------------------
1. 关闭游戏。
2. 把 asset/ 目录里的**所有内容**拖进游戏目录，同名文件选「覆盖」。

   游戏目录一般是：
     <SteamLibrary>/steamapps/common/Hoshizora no Memoria -Wish upon a Shooting Star-

3. 从 Steam 以简体中文启动。

asset/ 的结构就是游戏目录的样子
-------------------------------
  Memoria.exe      触发器，覆盖那个 2009 年的 SD 版；官方 HoshiMemo_HD.exe 一个字节都不改
  scn.hcb          简体中文脚本（新增文件）
  graph/           界面与文字图
  graph_bs/        立绘
  graph_vis/       CG 与背景（游戏原本只在 .bin 归档里有，这里放松散文件）
  graph_bg/        背景（游戏原本只在 .bin 归档里有）

为什么松散文件能生效
--------------------
引擎找资源时先试松散文件、失败才回退 .bin 归档。所以 graph_vis/ 与
graph_bg/ 这类本来只在归档里的图，放成松散文件就能压过归档里的旧版。

校验
----
每个文件的 SHA-256 记在 version/{version}/METADATA.json。核对：

    python script/install_release.py --baseline {baseline} --verify

还原
----
删掉 Memoria.exe、scn.hcb；用 Steam「验证文件完整性」把被覆盖的图还原。
用 install_release.py 装的话，`--restore` 可回滚到安装前。
"""

ASSET_NOTE = """
素材说明（{baseline} 基线）
==============================

共 {n_assets} 个素材文件，{mb:.1f} MB。

  graph       UI 与文字图。第三方方案一已把英文/日文版重绘成中文，
              尺寸多半也比简中原版大，所以取它。语言优先于分辨率：
              有 71 项它的画布比简中小，但内容确实是中文，仍取它。
  graph_bs    立绘。取英文语言环境的原生 HD（与方案一同一批、尺寸相同），
              连同 _表情 部件成对替换。另补 1 个简中缺失的本体 CHR_夢_幼少。
  graph_vis   CG 与背景。简中是 1600x1200 SD、英文是 3840x2160 HD。
              这批只在归档里，取条目写成松散文件。
              ETC_e10a~d 取方案一的中文重绘（原版内嵌日文字幕）。
  graph_bg    官方 graph_bg.bin 有 2 个损坏条目（BG019_000b / BG020_010b，
              两者解压都失败），已修好放进包里。

不补的
  - 108 个简中独有的 _吹出L/R 立绘：英文、方案一、方案二都没有 HD 源，
    按既定口径不补，保持简中原样。
"""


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


def version_key(v):
    """'0.1.0' -> (0, 1, 0)，用于排序。"""
    out = []
    for part in v.split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


def build_one(baseline, version, do_zip=False):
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
        manifest.append({"path": rel, "size": got, "sha256": r["sha256"]})
        total += got

    # 3) 版本元数据
    ver_meta = {
        "version": version,
        "baseline": baseline,
        "generated_by": "script/make_release.py",
        "trigger": meta.get("trigger"),
        "target": meta.get("target"),
        "patches": meta.get("patches"),
        "files": meta.get("files"),
        "assets": {
            "count": len(manifest),
            "bytes": total,
            "manifest": manifest,
        },
    }
    with open(os.path.join(ver_dir, "METADATA.json"), "w", encoding="utf-8") as f:
        json.dump(ver_meta, f, ensure_ascii=False, indent=1)

    # 4) 说明放包根：不进 asset/，不会拖进游戏目录
    with open(os.path.join(out, "README.txt"), "w", encoding="utf-8") as f:
        f.write(README.format(baseline=baseline.upper(), version=version))
        f.write(ASSET_NOTE.format(baseline=baseline.upper(),
                                  n_assets=len(manifest), mb=total / 1048576.0))

    size = sum(os.path.getsize(os.path.join(dp, fn))
               for dp, _, fns in os.walk(out) for fn in fns)
    print("  %-3s v%s  %4d 个素材  %8.1f MB  包总 %8.1f MB  -> %s"
          % (baseline.upper(), version, len(manifest), total / 1048576.0,
             size / 1048576.0, os.path.relpath(out, HERE)))

    if do_zip:
        zp = os.path.join(RELEASE, "HoshiMemo_HD_CN_patch_%s_%s.zip" % (baseline, version))
        print("       压缩中 ...", end="", flush=True)
        t = time.time()
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            # 只压 asset/ 的内容：解压后整目录拖进游戏目录即可
            for dp, _, fns in os.walk(asset_dir):
                for fn in fns:
                    full = os.path.join(dp, fn)
                    z.write(full, os.path.relpath(full, asset_dir))
        print(" %.0f 秒  %.1f MB" % (time.time() - t, os.path.getsize(zp) / 1048576.0))
    return 0


def main(argv):
    which = [b for b in ("cn", "en") if ("--baseline %s" % b) in " ".join(argv)]
    if not which:
        which = ["cn", "en"]
    do_zip = "--zip" in argv

    version = DEFAULT_VERSION
    for i, a in enumerate(argv):
        if a == "--version" and i + 1 < len(argv):
            version = argv[i + 1]

    os.makedirs(RELEASE, exist_ok=True)
    print("=== 打包到 %s（版本 %s，zip: %s）==="
          % (os.path.relpath(RELEASE, HERE), version, "开" if do_zip else "关"))
    rc = 0
    for b in which:
        rc |= build_one(b, version, do_zip)
    if rc == 0:
        print()
        print("完成。安装方式：把 release/<基线>/asset/ 里的全部内容拖进游戏目录覆盖。")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
