"""用英文 depot 的 HD 素材替换简中 depot 的 SD 素材（立绘 + 语言无关 CG）。

为什么要替换（详见 doc/03-engine-mechanics.md §4.3）
----------------------------------------------------
简中 depot 是「SD/HD 混装」：
  graph_bg.bin / graph_vis1.bin / graph_vis2.bin   已是 HD
  graph_vis.bin / graph_bs/（立绘）/ graph/ 的 CG 层   仍是 SD
HD 引擎按 HD 坐标绘制，SD 立绘就会缩在左上角。

为什么可以跨 depot 混用
------------------------
立绘与 CG 是纯画面、与语言无关，两个 depot 是同一批美术资源的不同分辨率版本。
脚本里的资源名一律是 SJIS 字节（两个 depot 相同），所以文件名能直接对上。

三类处理
--------
  同名且尺寸不同   -> 用英文 HD 版覆盖                      （修复）
  同名且尺寸相同   -> 不动
  仅简中存在       -> 英文没有 HD 源。按同角色兄弟素材的缩放系数
                      放大，保证视觉尺寸与 HD 坐标一致     （近似，画面会略软）

用法
----
    python script/apply_hd_assets.py --plan      只报告，不改文件
    python script/apply_hd_assets.py --apply     执行替换
    python script/apply_hd_assets.py --restore   从 backup/asset_restore 还原
"""

import os
import sys
import json
import struct
import zlib
import shutil

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

BACKUP = os.path.join(HERE, "backup", "asset_restore")
# 只有这两个目录需要处理（graph_vis.bin 等是引擎内部容器，不动）
FOLDERS = ("graph_bs", "graph")
# graph/ 里只有这些前缀是「语言无关的 CG」，其余是内嵌文字的 UI，不能跨语言混用
CG_PREFIXES = ("cut_", "a_cg_", "a_snd_", "a_bu_", "eyecatch", "a_mem_", "a_sndt_")
# 仅简中存在时，放大用的默认系数（简中 SD -> HD，实测中位数）
DEFAULT_UPSCALE = 1.797
KEEP_HD = 1000          # 宽 >= 此值视为 HD


def dims(path):
    try:
        with open(path, "rb") as f:
            h = f.read(0x18)
    except OSError:
        return None
    if h[:4] != b"hzc1":
        return None
    return struct.unpack_from("<HH", h, 0x14)


def is_cg(name):
    return name.startswith(CG_PREFIXES)


def upscale_hzc1(src, dst, factor):
    """把 hzc1 放大 factor 倍后写成新的 hzc1（保持容器结构，重新 zlib 压缩）。

    只处理单帧图；多帧（表情）按帧逐个处理。
    """
    from PIL import Image

    with open(src, "rb") as f:
        d = f.read()
    if d[:4] != b"hzc1":
        return False
    w, h = struct.unpack_from("<HH", d, 0x14)
    unpacked = struct.unpack_from("<I", d, 4)[0]
    px = w * h
    if px == 0:
        return False
    ch = None
    for cand in (4, 3):
        if unpacked % (px * cand) == 0:
            ch = cand
            break
    if ch is None:
        return False
    try:
        raw = zlib.decompress(d[0x2C:])
    except zlib.error:
        return False
    one = px * ch
    frames = len(raw) // one
    if frames < 1:
        return False

    nw, nh = max(1, int(round(w * factor))), max(1, int(round(h * factor)))
    if nw > 8192 or nh > 8192:
        return False
    mode = {4: "RGBA", 3: "RGB"}[ch]

    out_frames = bytearray()
    for i in range(frames):
        im = Image.frombytes(mode, (w, h), raw[i * one:(i + 1) * one])
        im = im.resize((nw, nh), Image.LANCZOS)
        out_frames += im.tobytes()

    body = zlib.compress(bytes(out_frames), 9)
    # 头部原样拷贝 0x00..0x2C，只改「解压后字节数」和「宽高」。
    #
    # 【坑】不要写 0x24：它看起来像「帧数」，但官方文件里该字段**恒为 0**
    # （EN 608 个与 CN 716 个全部为 0，连 6 帧的表情图也是 0），
    # 真实帧数只能靠 u32@4 / (w*h*ch) 推出。往 0x24 写帧数会把文件写坏，
    # 引擎读到后报错（表现：转场 / 立绘出现时报「打开资源失败」）。
    head = bytearray(d[:0x2C])
    struct.pack_into("<I", head, 4, nw * nh * ch * frames)
    struct.pack_into("<HH", head, 0x14, nw, nh)
    with open(dst, "wb") as f:
        f.write(bytes(head) + body)
    return True


def same_as_backup(folder, name, live_path):
    """当前文件与备份是否逐字节相同（即「尚未处理」）。

    幂等标记不能用「备份文件是否存在」：`--restore` 把文件还原后备份仍然在，
    那样再跑 `--apply` 会被误判成「已处理」而什么都不做。
    也不能用「当前宽度是否达标」：表情小图放大后仍可能 <1000，会反复放大。
    只能用「当前内容 vs 备份内容」这个真实状态。
    """
    bk = os.path.join(BACKUP, folder, name)
    if not os.path.isfile(bk) or not os.path.isfile(live_path):
        return False
    if os.path.getsize(bk) != os.path.getsize(live_path):
        return False
    with open(bk, "rb") as f1, open(live_path, "rb") as f2:
        return f1.read() == f2.read()


def collect_plan():
    cn_base = paths.GAME_DIR
    en_base = paths.GAME_DIR_EN
    plan = []
    for folder in FOLDERS:
        cn_dir = os.path.join(cn_base, folder)
        en_dir = os.path.join(en_base, folder)
        if not (os.path.isdir(cn_dir) and os.path.isdir(en_dir)):
            continue
        en_names = set(os.listdir(en_dir))
        for name in sorted(os.listdir(cn_dir)):
            if folder == "graph" and not is_cg(name):
                continue                      # UI 素材：语言相关，不动
            cnp = os.path.join(cn_dir, name)
            cd = dims(cnp)
            if cd is None:
                continue
            # 幂等判据：当前内容与备份不同 => 已经处理过，不再动。
            already = (not same_as_backup(folder, name, cnp))
            if name in en_names:
                ed = dims(os.path.join(en_dir, name))
                if ed is None:
                    continue
                if ed == cd:
                    continue                  # 已与英文一致，不动
                if already:
                    plan.append({"folder": folder, "name": name, "action": "skip_done",
                                 "cn_dims": cd, "en_dims": ed})
                    continue
                plan.append({"folder": folder, "name": name, "action": "replace",
                             "cn_dims": cd, "en_dims": ed})
            else:
                # 英文无同名文件：没有 HD 源，只能按同批素材的缩放系数放大。
                # 同样以备份为幂等标记，避免反复放大。
                if already:
                    plan.append({"folder": folder, "name": name, "action": "skip_done",
                                 "cn_dims": cd, "en_dims": None})
                    continue
                ratio = DEFAULT_UPSCALE if cd[0] < KEEP_HD else 1.0
                plan.append({"folder": folder, "name": name,
                             "action": "upscale" if ratio > 1.0 else "skip",
                             "cn_dims": cd, "en_dims": None, "factor": ratio})
    return plan


def report(plan):
    for action in ("replace", "upscale", "skip", "skip_done"):
        sub = [p for p in plan if p["action"] == action]
        if not sub:
            continue
        note = "（已处理过，幂等跳过）" if action == "skip_done" else ""
        print(f"  {action:10} {len(sub):4} 个{note}")
    tot = sum(os.path.getsize(os.path.join(paths.GAME_DIR_EN, p["folder"], p["name"]))
              for p in plan if p["action"] == "replace")
    print(f"  需从英文 depot 读取约 {tot / 1048576:.0f} MB")


def do_backup(plan):
    """把将被改动的简中原始文件备份到 backup/asset_restore/。"""
    saved = 0
    for p in plan:
        if p["action"] == "skip":
            continue
        src = os.path.join(paths.GAME_DIR, p["folder"], p["name"])
        dst = os.path.join(BACKUP, p["folder"], p["name"])
        if os.path.exists(dst):
            continue                       # 已备份过，不覆盖
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        saved += 1
    print(f"  已备份 {saved} 个原始文件到 backup/asset_restore/")


def do_apply(plan):
    done_r = done_u = 0
    for p in plan:
        cn_p = os.path.join(paths.GAME_DIR, p["folder"], p["name"])
        if p["action"] == "replace":
            en_p = os.path.join(paths.GAME_DIR_EN, p["folder"], p["name"])
            shutil.copy2(en_p, cn_p)
            done_r += 1
        elif p["action"] == "upscale":
            ok = upscale_hzc1(cn_p, cn_p, p["factor"])
            done_u += 1 if ok else 0
        if (done_r + done_u) % 100 == 0 and (done_r + done_u):
            print(f"  ... 已处理 {done_r + done_u}", flush=True)
    print(f"  替换 {done_r} 个，放大 {done_u} 个")


def do_restore(plan):
    """从 backup/asset_restore/ 还原。

    必须遍历备份目录本身，不能遍历 plan：
    文件被替换成英文版后，尺寸已与英文一致，`collect_plan` 会提前 `continue`，
    那些文件就不在 plan 里了（只有 english 没有的 upscale 文件还在）。
    早期版本遍历 plan，结果 --restore 只还原了 110 个，漏掉 638 个替换过的立绘。
    """
    n = 0
    for folder in FOLDERS:
        d = os.path.join(BACKUP, folder)
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            src = os.path.join(d, name)
            if not os.path.isfile(src):
                continue
            dst = os.path.join(paths.GAME_DIR, folder, name)
            shutil.copy2(src, dst)
            n += 1
    print(f"  已从 backup/asset_restore/ 还原 {n} 个文件")


def main(argv):
    plan = collect_plan()
    print(f"=== 素材替换计划（目标目录：<游戏目录>）===")
    report(plan)

    if "--restore" in argv:
        do_restore(plan)
        return 0
    if "--apply" in argv:
        do_backup(plan)
        do_apply(plan)
        out = os.path.join(HERE, "resource", "baseline", "asset_replace_plan.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False, indent=1)
        print(f"  计划已写出 {out}")
        return 0
    if "--plan" in argv or not argv:
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
