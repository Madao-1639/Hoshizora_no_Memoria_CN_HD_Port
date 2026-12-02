"""安装 / 卸载 / 校验 HoshiMemo HD 简体中文补丁（零 DLL 形态）。

补丁形态（详见 doc/05-patch-design.md）
----------------------------------------
只往游戏目录放 2 个文件，不需要任何代理 DLL，也不需要分发系统 DLL：

  Memoria.exe   打过 2 处等长字节补丁的官方 HD 引擎
                （Steam 启动项 Memoria.exe 由此从 SD 变为 HD）
  .cn.hcb       GBK 编码的简体中文脚本（前导点命名，字典序最前）

素材层（638 个原生 HD 立绘/CG）随包分发在 payload/assets/，装到游戏目录的
graph_bs/ 与 graph/ 松散位置。必须自带的原因是 Steam 同一 appid 同时只能装
一种语言，用户装简中版就没有英文版文件。

为什么是 Memoria.exe
--------------------
- 英文 depot 的 Memoria.exe 与 HoshiMemo_HD.exe 字节完全相同，说明官方原本就让
  Memoria.exe = HD 引擎；简中 depot 把它换成 2009 年 SD 构建才是异常。
- Steam 按文件名启动，启动项不可改，所以要让 Steam 走 HD 只能换这个文件。
- 两个 exe 都不含 steam_api.dll / SteamAPI_Init 导入，因此替换不涉及成就与
  Steam 计数逻辑；云存档按 appid 同步 save/ 目录，与 exe 文件名无关。

脚本选择机制
------------
引擎调 FindFirstFileA("*.hcb")，且**没有** FindNextFileA —— 只取第一个匹配结果。
NTFS 按大小写不敏感字典序枚举，`.` = 0x2E 排在所有字母之前，
所以前导点命名的 `.cn.hcb` 必然先被命中，不需要改 exe。
见 doc/03-engine-mechanics.md §2。

卸载 = 删掉这 2 个文件，或 Steam「验证文件完整性」自动还原 Memoria.exe。

用法
----
    python script/patch_ctl.py install                  # 只装二进制层（2 个文件）
    python script/patch_ctl.py install --with-assets    # 二进制层 + 素材层（从 payload/assets 装）
    python script/patch_ctl.py uninstall                # 删二进制层
    python script/patch_ctl.py uninstall --with-assets  # 删二进制层 + 还原素材
    python script/patch_ctl.py status
    python script/patch_ctl.py verify
"""

import hashlib
import os
import shutil
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

PAYLOAD = paths.PAYLOAD

# 游戏目录由 tool/paths.py 解析（环境变量 > paths.local.json），不硬编码盘符。
# 本机取值见不入库的 AGENTS.local.md。
GAME_DIRS = [paths.GAME_DIR]

# 校验和全部来自 payload/METADATA.json（由 patch_exe.py --apply 生成），
# 不在脚本里硬编码 —— 补丁一旦变化只需重新生成 METADATA。
META_PATH = os.path.join(PAYLOAD, "METADATA.json")


def load_meta():
    import json
    with open(META_PATH, encoding="utf-8") as f:
        return json.load(f)


META = load_meta()

# payload 里的文件名就是目标文件名（Memoria.exe 会被覆盖）
FILES = sorted(META["files"])

# 目录内所有 *.hcb 都会参与 FindFirstFileA 的比较；这里列出本补丁关心的两个，
# 用来确认「谁会被选中」。
SCRIPT_SLOTS = [".cn.hcb", "Hoshimemo_HD.hcb", "Memoria.hcb"]

# 本补丁不应触碰的官方文件；校验方式是「与 backup/original 逐字节比对」，
# 不在脚本里写死哈希。
OFFICIAL_FILES = [
    "HoshiMemo_HD.exe", "Hoshimemo_HD.hcb", "Memoria.hcb",
    "cursor1.ani", "cursor2.ani",
]


def find_game_dir():
    for d in GAME_DIRS:
        if os.path.isdir(d) and os.path.isfile(os.path.join(d, "HoshiMemo_HD.exe")):
            return d
    return None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_status(game):
    print(f"游戏目录: {game}")
    print()
    for name in FILES:
        dst = os.path.join(game, name)
        if not os.path.isfile(dst):
            print(f"[缺失] {name}")
            continue
        got = sha256(dst)
        want = META["files"][name]["sha256"]
        print(f"[{'一致' if got == want else '不同'}] {name:22} {got[:16]}")
    print()
    print("官方文件（不应被本补丁触碰，逐个与 backup/original 比对）:")
    ok = True
    for name in OFFICIAL_FILES:
        p = os.path.join(game, name)
        bak = os.path.join(HERE, "backup", "original", name)
        if not os.path.isfile(p):
            print(f"  [缺失] {name}")
            ok = False
            continue
        if not os.path.isfile(bak):
            print(f"  [跳过] {name}（无备份可比）")
            continue
        got = sha256(p)[:16]
        good = sha256(p) == sha256(bak)
        ok = ok and good
        print(f"  [{'OK' if good else '被改动!'}] {name:22} {got}")
    print()
    return 0 if ok else 1


def cmd_install(game, with_assets=False):
    print(f"安装到: {game}")
    print()

    # 记录原始 Memoria.exe，方便卸载时判断
    mem = os.path.join(game, "Memoria.exe")
    if os.path.isfile(mem):
        got = sha256(mem)
        if got == META["files"]["Memoria.exe"]["sha256"]:
            print("  Memoria.exe 已是补丁版，将覆盖重写")
        else:
            print(f"  当前 Memoria.exe 校验和 {got[:16]}，将被替换为补丁版 HD 引擎")

    for name in FILES:
        src = os.path.join(PAYLOAD, name)
        dst = os.path.join(game, name)
        if not os.path.isfile(src):
            print(f"  [错误] payload 缺少 {name}")
            return 1
        shutil.copyfile(src, dst)
        print(f"  写入 {name:22} {os.path.getsize(dst):>9} B")

    print()
    if with_assets:
        # 优先用补丁包自带的素材（用户只有简中版时的常规路径），
        # 包里没有才退回读本机英文语言环境。
        has_payload = os.path.isdir(os.path.join(HERE, "payload", "assets"))
        if has_payload:
            print("第 2 步：安装素材层（来自 payload/assets/，638 个原生 HD）")
            rc = _run_assets("--apply-from-payload")
        else:
            print("第 2 步：安装素材层（payload/assets/ 不存在，改读本机英文语言环境）")
            rc = _run_assets("--apply")
        if rc != 0:
            print("  [失败] 素材层未应用；二进制层已就绪，游戏仍可进入（立绘会是 SD 尺寸）")
            return rc
    else:
        print("提示：以上为二进制层（2 个文件）。若立绘仍是 SD 尺寸、缩在左上角，")
        print("      再跑 python script/apply_hd_assets.py --apply-from-payload 应用素材层，")
        print("      或直接用 python script/patch_ctl.py install --with-assets 一步到位。")
        print()
    print("安装完成。Steam 以简体中文直接启动即可（启动项无需改动）。")
    print("卸载：python script/patch_ctl.py uninstall（素材层用 --with-assets 一并还原）")
    return 0


def _run_assets(flag):
    """调起 apply_hd_assets.py（避免把 200 行素材逻辑复制进本文件）。"""
    import subprocess
    sys.stdout.flush()          # 否则子进程输出会插到本进程未刷新的缓冲之前
    script = os.path.join(HERE, "script", "apply_hd_assets.py")
    return subprocess.call([sys.executable, script, flag])


def cmd_uninstall(game, with_assets=False):
    print(f"从 {game} 卸载")
    print()
    for name in FILES:
        dst = os.path.join(game, name)
        if os.path.isfile(dst):
            os.remove(dst)
            print(f"  删除 {name}")
        else:
            print(f"  跳过 {name}（不存在）")
    print()
    if with_assets:
        print("还原素材层（从 backup/asset_restore/ 回拷官方原图）")
        _run_assets("--restore")
    print("卸载完成。")
    print("注意：Memoria.exe 已删除，需 Steam「验证文件完整性」把它恢复成简中 SD 构建。")
    return 0


def cmd_verify(game):
    ok = True
    print(f"游戏目录: {game}")
    print()
    print("补丁文件:")
    for name in FILES:
        dst = os.path.join(game, name)
        if not os.path.isfile(dst):
            print(f"  [失败] {name} 未安装")
            ok = False
            continue
        got = sha256(dst)
        if got == META["files"][name]["sha256"]:
            print(f"  [OK]   {name:22} {got[:16]}")
        else:
            print(f"  [失败] {name:22} {got[:16]} != {META['files'][name]['sha256'][:16]}")
            ok = False

    print()
    print("官方文件未被改动:")
    for name in OFFICIAL_FILES:
        p = os.path.join(game, name)
        if not os.path.isfile(p):
            print(f"  [失败] {name} 缺失")
            ok = False
            continue
        bak = os.path.join(HERE, "backup", "original", name)
        if not os.path.isfile(bak):
            print(f"  [跳过] {name}（无备份可比）")
            continue
        if sha256(p) == sha256(bak):
            print(f"  [OK]   {name:22} {sha256(p)[:16]}")
        else:
            print(f"  [失败] {name} 与官方备份不一致")
            ok = False

    print()
    print("脚本选择（引擎对 *.hcb 取字典序第一个，. 排在最前）:")
    present = [s for s in SCRIPT_SLOTS if os.path.isfile(os.path.join(game, s))]
    for s in SCRIPT_SLOTS:
        exists = s in present
        mark = "OK" if exists else "--"
        print(f"  [{mark}] {s}")
    if present:
        print(f"  → 生效: {present[0]}")
        if "patch.hcb" not in present:
            print("  [注意] patch.hcb 缺失，回退到了备槽")
    else:
        print("  [失败] 目录内没有中文脚本，游戏会加载官方脚本")
        ok = False

    print()
    print("素材（立绘需为 HD；UI 必须保持简中）:")
    ok = check_assets(game) and ok

    print()
    print("无 DLL 注入:")
    leftovers = [f for f in os.listdir(game)
                 if f.lower() in ("d3dx9_31.dll", "d3dx9_31_orig.dll")]
    if leftovers:
        for f in leftovers:
            print(f"  [失败] 发现遗留 DLL: {f}")
        ok = False
    else:
        print("  [OK]   游戏目录内没有本补丁引入的 DLL")

    print()
    if ok:
        print("结论：补丁已正确安装 ——")
        print(f"        二进制层：Memoria.exe 为 HD 引擎"
              f"（{len(META['patches'])} 处等长补丁）；官方 exe/hcb/cursor 未改动")
        print("        素材层：立绘已 HD，UI 保留简中原尺寸")
        return 0
    print("结论：校验失败")
    return 1


def check_assets(game):
    """检查素材状态。

    两项断言：
      1. 立绘必须是 HD（素材层已应用）—— 否则 HD 引擎下会缩在左上角
      2. UI 素材必须仍是简中原尺寸 —— 防止素材层把界面覆盖成英文
    """
    import struct

    def dims(path):
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as f:
            h = f.read(0x18)
        if h[:4] != b"hzc1":
            return None
        return struct.unpack_from("<HH", h, 0x14)

    ok = True          # 必须在所有断言之前初始化，否则会被下面的赋值覆盖

    # 断言 1：立绘必须是 HD
    HD_SPRITES = [
        ("graph_bs", "CHR_夢_幼少", (1158, 1723)),
        ("graph_bs", "CHR_夢_幼少L", (1620, 1650)),
    ]
    got_all = [dims(os.path.join(game, f, n)) for f, n, _ in HD_SPRITES]
    is_hd = all(got == want for got, (_, _, want) in zip(got_all, HD_SPRITES))
    states = ", ".join(f"{n}={g}" for (_, n, _), g in zip(HD_SPRITES, got_all))
    if is_hd:
        print(f"  [OK]   立绘已是 HD: {states}")
    else:
        print(f"  [失败] 立绘仍为 SD 尺寸: {states}")
        print("         HD 引擎下立绘会缩在左上角 → 跑 python script/apply_hd_assets.py --apply")
        ok = False

    # 硬断言 2：UI 素材必须保持简中原尺寸
    UI_KEEP = [
        ("graph", "fc_load_help", (75, 17)),
        ("graph", "menu_bg", (339, 108)),
        ("graph", "sys_load_M", (556, 16)),
    ]
    for folder, name, want in UI_KEEP:
        p = os.path.join(game, folder, name)
        got = dims(p)
        if got is None:
            print(f"  [失败] {folder}/{name} 缺失或不是 hzc1")
            ok = False
            continue
        if got == want:
            print(f"  [OK]   {folder}/{name:16} {got[0]}x{got[1]}（UI 未被英文覆盖）")
        else:
            print(f"  [失败] {folder}/{name:16} {got[0]}x{got[1]} != {want[0]}x{want[1]}（UI 被英文覆盖了）")
            ok = False
    return ok


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    flags = {a for a in argv[1:] if a.startswith("--")}
    if len(args) != 1 or args[0] not in ("install", "uninstall", "status", "verify"):
        print(__doc__)
        return 2
    if flags - {"--with-assets"}:
        print(f"未知参数: {sorted(flags - {'--with-assets'})}")
        print(__doc__)
        return 2

    game = find_game_dir()
    if not game:
        print("找不到游戏目录，请检查 GAME_DIRS")
        return 1

    cmd = args[0]
    with_assets = "--with-assets" in flags
    if cmd in ("install", "uninstall"):
        return {"install": cmd_install, "uninstall": cmd_uninstall}[cmd](game, with_assets)
    if with_assets:
        print(f"--with-assets 只对 install / uninstall 有效，忽略。\n")
    return {"status": cmd_status, "verify": cmd_verify}[cmd](game)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
