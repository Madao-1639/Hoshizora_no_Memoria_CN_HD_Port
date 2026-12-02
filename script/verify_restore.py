"""检查游戏目录当前处于哪种状态：官方原始 / 已安装补丁 / 有实验残留。

三种用途：
  1. 实机实验后：确认没有实验残留（以 `.` 开头的 `.hcb`、`.hidden` 改名目录等）
  2. 卸载后：确认关键文件已回到 `backup/cn/` 的官方状态
  3. 安装后：确认 `Memoria.exe` 就是补丁版（不算偏差），并报告素材层状态

用法：python script/verify_restore.py
退出码：0 = 状态正常；1 = 存在实验残留或意外偏差
"""

import hashlib
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

# 游戏目录里必须与官方备份逐字节一致的文件（不含大体积 .bin）
CRITICAL = [
    "Memoria.exe",
    "HoshiMemo_HD.exe",
    "Memoria.hcb",
    "Hoshimemo_HD.hcb",
    "cursor1.ani",
    "cursor2.ani",
]

# 本补丁正式交付的前导点脚本，不应被当作残留
LEGIT_DOT_HCB = {".cn.hcb"}

# 反汇编 / 调试时产生的非游戏文件，不属于官方 depot。
# 判定用后缀 + 前缀，因为 IDA 会为不同目标生成同名不同编号的文件。
STRAY_SUFFIXES = (
    (".id0", "IDA 数据库"),
    (".id1", "IDA 数据库"),
    (".id2", "IDA 数据库"),
    (".nam", "IDA 名字表"),
    (".til", "IDA 结构体表"),
)
STRAY_NAMES = {
    "trigger64_probe.exe": "触发器调试产物",
}


# 实验残留的判定规则
def stray_entries(root):
    out = []
    for name in sorted(os.listdir(root)):
        full = os.path.join(root, name)
        if name.startswith(".") and name.lower().endswith(".hcb"):
            # .cn.hcb 是本补丁的正式交付脚本（前导点抢占脚本选择），不算残留；
            # 其它前导点 .hcb 才是实验遗留。
            if name not in LEGIT_DOT_HCB:
                out.append((name, "前导点 .hcb（非交付物，疑似实验遗留）"))
            continue
        if name.endswith(".hidden"):
            out.append((name, "改名藏起来的目录/文件"))
            continue
        if name.endswith(".bak"):
            out.append((name, "备份残留"))
            continue
        if name in STRAY_NAMES:
            out.append((name, STRAY_NAMES[name]))
            continue
        for suf, why in STRAY_SUFFIXES:
            if name.lower().endswith(suf):
                out.append((name, why))
                break
    return out


# 补丁安装后 Memoria.exe（触发器）的预期值来自 payload/METADATA.json，不硬编码。
import json as _json  # noqa: E402

_META = _json.load(open(os.path.join(HERE, "payload", "METADATA.json"), encoding="utf-8"))
PATCHED_MEMORIA = _META["files"]["Memoria.exe"]["sha256"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main():
    problems = []

    if not os.path.isdir(paths.BACKUP):
        print(f"[FAIL] 备份目录不存在: {paths.BACKUP}")
        return 1

    print(f"游戏目录: {paths.GAME_DIR}")
    print(f"备份目录: {paths.BACKUP}\n")

    for name in CRITICAL:
        live = os.path.join(paths.GAME_DIR, name)
        ref = os.path.join(paths.BACKUP, name)
        if not os.path.exists(ref):
            print(f"[SKIP] {name:20} 备份里没有，跳过")
            continue
        if not os.path.exists(live):
            print(f"[FAIL] {name:20} 游戏目录里缺失")
            problems.append(name)
            continue
        a, b = sha256(live), sha256(ref)
        if a == b:
            print(f"[ OK ] {name:20} {a[:16]}")
        elif name == "Memoria.exe" and a.startswith(PATCHED_MEMORIA):
            # 本补丁有意替换的二进制（32 位触发器），不算偏差
            print(f"[ OK ] {name:20} {a[:16]}  （32 位触发器，已安装）")
        else:
            print(f"[FAIL] {name:20} 与官方不一致 live={a[:16]} ref={b[:16]}")
            problems.append(name)

    strays = stray_entries(paths.GAME_DIR)
    print()
    if strays:
        for name, why in strays:
            print(f"[FAIL] 残留: {name}  ({why})")
            problems.append(name)
    else:
        print("[ OK ] 无实验残留")

    # 素材层：apply_hd_assets.py --restore 可把被替换的立绘/CG 还原。
    # backup/cn/ 存在 = 素材层被改动过。
    print()
    asset_dir = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "backup", "cn"))
    if os.path.isdir(asset_dir):
        changed = 0
        total = 0
        for folder in ("graph_bs", "graph"):
            d = os.path.join(asset_dir, folder)
            if not os.path.isdir(d):
                continue
            for name in os.listdir(d):
                ref = os.path.join(d, name)
                live = os.path.join(paths.GAME_DIR, folder, name)
                total += 1
                if not os.path.exists(live) or sha256(live) != sha256(ref):
                    changed += 1
        if changed:
            print(f"[INFO] 素材层已改动：{changed}/{total} 个文件与官方备份不同")
            print("       → 需要还原请跑 python script/apply_hd_assets.py --restore")
        else:
            print(f"[ OK ] 素材层（{total} 个文件）与官方备份一致")
    else:
        print("[ OK ] 素材层未被改动（backup/cn/ 不存在）")

    print()
    if problems:
        print(f"结论：存在 {len(problems)} 处偏差，需要还原")
        return 1
    print(f"结论：没有实验残留；二进制层为已安装补丁状态（Memoria.exe 触发器）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
