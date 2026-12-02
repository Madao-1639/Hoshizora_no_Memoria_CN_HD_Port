"""用英文语言环境的原生 HD 素材，补足简中 depot 的 SD 素材。

原则
----
**只保证完备性，不做画质加工。**

- 英文语言环境里**有同名文件** → 直接复制其原生 HD 版本
- 英文语言环境里**没有** → **不动**（保持简中原文件）
- 内嵌文字的 UI 图形 → **不动**（跨语言替换会变成英文）

不做像素放大：放大品是插值出来的假细节，信息量不增反降，
既不是「原生 HD」，也谈不上质量更高。英文版没有的素材，
说明它在本作里不需要——英文版能完整通关即为证。

判据来源
--------
「哪些名字会被脚本请求」由 `script/analyze_sprites.py` 静态求出
（反汇编 `.hcb` 的立绘名构造函数），结论见 `doc/03` §4.4。

用法
----
    python script/apply_hd_assets.py --plan      只报告，不改文件
    python script/apply_hd_assets.py --apply     执行替换（源：本机英文语言环境）
    python script/apply_hd_assets.py --restore   从 backup/asset_restore 还原

    python script/apply_hd_assets.py --export    把 638 个 HD 素材导出到 payload/assets/
    python script/apply_hd_assets.py --apply-from-payload
                                                 从 payload/assets/ 安装（无需英文版）

素材来源有两种，靠目录是否存在决定，不靠命令行开关猜：

- 本机装有英文语言环境 → 直接从那里复制（`--apply`）
- 只有中文版 → 用补丁包自带的 `payload/assets/`（`--apply-from-payload`）

为什么必须自带素材：Steam 同一 appid 同时只能装一种语言，装中文版就没有英文版
文件，「从本机英文版读」对大多数用户不成立。

**zlib 不重压缩**：素材一律逐字节复制。hzc1 内部是 zlib，重打包会改变帧数与
通道推断，引发新的读取 bug。
"""

import json
import os
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

BACKUP = os.path.join(HERE, "backup", "asset_restore")
PAYLOAD = os.path.join(HERE, "payload", "assets")
# 只有这两个目录需要处理（graph_vis.bin 等引擎内部容器不动）
FOLDERS = ("graph_bs", "graph")
# graph/ 里只有这些前缀是「语言无关的 CG」，其余是内嵌文字的 UI，不能跨语言混用
CG_PREFIXES = ("cut_", "a_cg_", "a_snd_", "a_bu_", "eyecatch", "a_mem_", "a_sndt_")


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


def same_file(a, b):
    """两个文件是否逐字节相同。"""
    if not (os.path.isfile(a) and os.path.isfile(b)):
        return False
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, "rb") as f1, open(b, "rb") as f2:
        return f1.read() == f2.read()


def collect_plan(src_base=None):
    """生成处理计划。

    src_base 决定「HD 源在哪」：
      None / paths.GAME_DIR_EN  -> 本机英文语言环境
      PAYLOAD                   -> 补丁包自带的 payload/assets/

    清单（哪些文件要装）永远以**源目录**为准：源里有、简中目录也有同名文件，
    就是待替换项。不能拿英文目录是否存在当先决条件——用户只有中文版时英文目录不存在，
    那样 plan 会全空，--apply-from-payload 就什么也不做。
    """
    cn_base = paths.GAME_DIR
    src_base = src_base or paths.GAME_DIR_EN
    # 源清单：优先用源目录里实际存在的文件
    manifest = set()
    for folder in FOLDERS:
        d = os.path.join(src_base, folder)
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            if os.path.isfile(os.path.join(d, name)):
                manifest.add((folder, name))

    plan = []
    for folder in FOLDERS:
        cn_dir = os.path.join(cn_base, folder)
        src_dir = os.path.join(src_base, folder)
        if not os.path.isdir(cn_dir):
            continue
        for name in sorted(os.listdir(cn_dir)):
            if folder == "graph" and not is_cg(name):
                continue                      # UI 素材：语言相关，不动
            cnp = os.path.join(cn_dir, name)
            cd = dims(cnp)
            if cd is None:
                continue                      # 不是 hzc1，不处理
            if (folder, name) not in manifest:
                # 源里没有同名文件 => 没有原生 HD => 保持简中原样。
                plan.append({"folder": folder, "name": name,
                             "action": "keep_cn", "cn_dims": cd})
                continue
            src_p = os.path.join(src_dir, name)
            ed = dims(src_p)
            if ed is None:
                plan.append({"folder": folder, "name": name,
                             "action": "keep_cn", "cn_dims": cd})
                continue
            # 判据用「与源逐字节相同」，不能用「尺寸相同」
            # 尺寸相同不等于内容相同（同尺寸不同画面完全可能），
            # 而且装过后尺寸必然和源一致，用尺寸判会永远跳过。
            if same_file(cnp, src_p):
                plan.append({"folder": folder, "name": name,
                             "action": "same", "cn_dims": cd, "en_dims": ed})
                continue
            plan.append({"folder": folder, "name": name,
                         "action": "replace", "cn_dims": cd, "en_dims": ed})
    return plan


def report(plan):
    names = {
        "replace": "待替换（源有原生 HD，且简中当前与源不同）",
        "same": "与源逐字节相同，无需处理",
        "keep_cn": "源无同名，保持简中原样",
    }
    for action in ("replace", "same", "keep_cn"):
        sub = [p for p in plan if p["action"] == action]
        if sub:
            print(f"  {len(sub):4} 个  {names[action]}")
    tot = sum(os.path.getsize(os.path.join(paths.GAME_DIR_EN, p["folder"], p["name"]))
              for p in plan if p["action"] == "replace")
    print(f"  需从英文语言环境读取约 {tot / 1048576:.0f} MB")


def do_backup(plan):
    """把将被改动的简中原始文件备份到 backup/asset_restore/。"""
    saved = 0
    for p in plan:
        if p["action"] != "replace":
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
    done = 0
    for p in plan:
        if p["action"] != "replace":
            continue
        cn_p = os.path.join(paths.GAME_DIR, p["folder"], p["name"])
        en_p = os.path.join(paths.GAME_DIR_EN, p["folder"], p["name"])
        shutil.copy2(en_p, cn_p)
        done += 1
        if done % 100 == 0:
            print(f"  ... 已替换 {done}", flush=True)
    print(f"  替换 {done} 个（原生 HD 复制，无放大）")


def do_restore(plan):
    """从 backup/asset_restore/ 还原。

    必须遍历备份目录本身，不能遍历 plan：
    文件被替换成英文版后，尺寸已与英文一致，`collect_plan` 会把它归到
    `same`，那样就不在「待还原」里了，会漏还原。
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


def do_export(plan=None):
    """把待替换的 HD 素材逐字节复制到 payload/assets/（不重压缩）。

    清单不能取自 plan：素材已经装好后，plan 会把它们归为 `same`（与源相同），
    导出会变成 0 个。正确的清单是「简中目录里有、且在备份里出现过」的那些文件——
    备份记录了所有被动过的文件，就是上一轮实际替换集合。
    """
    todo = []
    for folder in FOLDERS:
        bd = os.path.join(BACKUP, folder)
        if not os.path.isdir(bd):
            continue
        for name in os.listdir(bd):
            if folder == "graph" and not is_cg(name):
                continue
            todo.append((folder, name))
    print(f"  待导出 {len(todo)} 个（取自 backup/asset_restore/）")

    n = 0
    tot = 0
    miss = []
    for folder, name in sorted(todo):
        src = os.path.join(paths.GAME_DIR_EN, folder, name)
        if not os.path.isfile(src):
            miss.append(f"{folder}/{name}")
            continue
        dst = os.path.join(PAYLOAD, folder, name)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if not (os.path.isfile(dst) and same_file(dst, src)):
            shutil.copy2(src, dst)
        n += 1
        tot += os.path.getsize(src)
        if n % 100 == 0:
            print(f"  ... 已导出 {n}", flush=True)
    print(f"  已导出 {n} 个到 payload/assets/（{tot / 1048576:.1f} MB，逐字节复制）")
    if miss:
        # 这些不是错误：它们就是「英文语言环境没有同名文件」的那批，
        # 按完备性原则应保持简中原样、不纳入补丁包。
        print(f"  {len(miss)} 个无英文源，按原则不入包（保持简中原样）：{miss[:3]} ...")
    return 0


def do_apply_from_payload(plan):
    """从 payload/assets/ 安装，不需要英文语言环境。"""
    if not os.path.isdir(PAYLOAD):
        print(f"  错误：{os.path.relpath(PAYLOAD, HERE)} 不存在，先跑 --export")
        return 1
    done = 0
    missing = []
    for p in plan:
        if p["action"] != "replace":
            continue
        src = os.path.join(PAYLOAD, p["folder"], p["name"])
        if not os.path.isfile(src):
            missing.append(f"{p['folder']}/{p['name']}")
            continue
        dst = os.path.join(paths.GAME_DIR, p["folder"], p["name"])
        shutil.copy2(src, dst)
        done += 1
        if done % 100 == 0:
            print(f"  ... 已安装 {done}", flush=True)
    print(f"  从 payload 安装 {done} 个（逐字节复制）")
    if missing:
        print(f"  警告：payload 缺 {len(missing)} 个，例如 {missing[:3]}")
        return 1
    return 0


def main(argv):
    from_payload = "--apply-from-payload" in argv
    plan = collect_plan(PAYLOAD if from_payload else None)
    print("=== 素材替换计划（目标目录：<游戏目录>）===")
    report(plan)

    if "--restore" in argv:
        do_restore(plan)
        return 0
    if "--export" in argv:
        return do_export()
    if "--apply-from-payload" in argv:
        do_backup(plan)
        return do_apply_from_payload(plan)
    if "--apply" in argv:
        do_backup(plan)
        do_apply(plan)
        out = os.path.join(HERE, "resource", "baseline", "asset_replace_plan.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump([p for p in plan if p["action"] == "replace"],
                      f, ensure_ascii=False, indent=1)
        print(f"  计划已写出 {out}")
        return 0
    if "--plan" in argv or not argv:
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
