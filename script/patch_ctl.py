"""安装 / 卸载 / 校验 HoshiMemo HD 简体中文补丁（零 DLL 触发器形态）。

补丁形态（详见 doc/05-patch-design.md）
----------------------------------------
往游戏目录放 2 个文件，官方 exe 一个字节都不改：

  Memoria.exe   32 位触发器：以挂起方式启动官方 HoshiMemo_HD.exe，
                在其入口代码执行前改写 4 处硬编码区段，随后放行
  scn.hcb       GBK 编码的简体中文脚本

为什么是触发器而不是「存一份改过的引擎副本」
------------------------------------------
- 官方 HoshiMemo_HD.exe 保持逐字节原样，随时可直接启动玩原版
- payload 只带一个 53 KB 的触发器，不必分发 625 KB 引擎副本
- 改的是官方常量，改完引擎走完全正常的代码路径：无 hook、无 DLL 注入
- Steam 验证完整性不会破坏本补丁（它只还原 Memoria.exe，我们本来就覆盖它）

为什么触发器是 32 位
--------------------
与目标 exe 同架构（官方 HD 引擎是 i386/PE32），不依赖任何 64 位组件，
子系统版本 4.0（比游戏本身的 5.0 更宽松）。构建用 msvcrt 版工具链：
msvcrt 从 Windows 95 起就有，ucrt 要 Win10 的 Universal CRT。

对官方引擎的要求
----------------
安装与校验都断言 ``HoshiMemo_HD.exe`` 与 ``backup/cn/`` 逐字节一致。
期望哈希记录在 ``payload/METADATA.json`` 的 ``target`` 段，不在本文件硬编码。
若 Steam 更新过引擎导致补丁点不再匹配，触发器会明确报错中止，不会改一半继续跑。

脚本选择机制
------------
引擎调 FindFirstFileA，且**没有** FindNextFileA —— 只取第一个匹配结果。

触发器把 exe 里的模式串 `*.hcb` 原地改写成 `scn.hcb`（8 字节等长），
于是经触发器启动时只匹配中文脚本。直启官方 exe 时模式串仍是 `*.hcb`，
而 `scn.hcb` 排在 `Hoshimemo_HD.hcb` 之后（`s` > `H`），故走英文原版。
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

# 校验和全部来自 payload/METADATA.json（由 build_trigger.py 生成），
# 不在脚本里硬编码 —— 补丁一旦变化只需重新生成 METADATA。
META_PATH = os.path.join(PAYLOAD, "METADATA.json")


def load_meta():
    import json
    with open(META_PATH, encoding="utf-8") as f:
        return json.load(f)


META = load_meta()

# payload 里的文件名就是目标文件名（Memoria.exe 会被覆盖）
FILES = sorted(META["files"])

# 目标引擎：本补丁依赖它存在且未被改动
TARGET_EXE = META["target"]["exe"]
TARGET_SHA = META["target"]["sha256"]

# 目录内所有 *.hcb 都会参与 FindFirstFileA 的比较；这里列出本补丁关心的几个，
# 用来确认「谁会被选中」。
SCRIPT_SLOTS = ["scn.hcb", "Hoshimemo_HD.hcb", "Memoria.hcb"]

# 本补丁不应触碰的官方文件；校验方式是「与 backup/cn 逐字节比对」，
# 不在脚本里写死哈希。
OFFICIAL_FILES = [
    TARGET_EXE, "Hoshimemo_HD.hcb", "Memoria.hcb",
    "cursor1.ani", "cursor2.ani",
]


def find_game_dir():
    for d in GAME_DIRS:
        if os.path.isdir(d) and os.path.isfile(os.path.join(d, TARGET_EXE)):
            return d
    return None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_target_exe(game, verbose=True):
    """官方 HD 引擎必须原样存在。返回 (ok, 说明)。"""
    p = os.path.join(game, TARGET_EXE)
    if not os.path.isfile(p):
        if verbose:
            print(f"  [失败] 缺少 {TARGET_EXE}")
            print(f"         本补丁不携带引擎副本，需要游戏目录里的官方原文件。")
            print(f"         请用 Steam「验证文件完整性」恢复后再安装。")
        return False, "缺失"
    got = sha256(p)
    if got != TARGET_SHA:
        if verbose:
            print(f"  [失败] {TARGET_EXE} 与预期不符")
            print(f"         期望 {TARGET_SHA[:16]}")
            print(f"         实际 {got[:16]}")
            print(f"         触发器要求的补丁点已经对不上，改一半继续跑只会得到乱码，")
            print(f"         所以这里直接拒绝。请用 Steam 验证完整性恢复官方文件。")
        return False, got[:16]
    if verbose:
        print(f"  [OK]   {TARGET_EXE:22} {got[:16]}")
    return True, got[:16]


def cmd_status(game):
    print(f"游戏目录: {game}")
    print()
    print("补丁文件:")
    for name in FILES:
        dst = os.path.join(game, name)
        if not os.path.isfile(dst):
            print(f"  [缺失] {name}")
            continue
        got = sha256(dst)
        want = META["files"][name]["sha256"]
        print(f"  [{'一致' if got == want else '不同'}] {name:22} {got[:16]}")
    print()
    print(f"目标引擎（本补丁依赖其原样存在）:")
    check_target_exe(game)
    print()
    print("官方文件（不应被本补丁触碰，逐个与 backup/cn 比对）:")
    ok = True
    for name in OFFICIAL_FILES:
        p = os.path.join(game, name)
        bak = os.path.join(HERE, "backup", "cn", name)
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

    print("第 1 步：确认官方 HD 引擎原样存在")
    ok, _ = check_target_exe(game)
    if not ok:
        print()
        print("安装中止：本补丁不携带引擎副本，必须在官方原文件上工作。")
        return 1
    print()

    print("第 2 步：写入补丁文件")
    for name in FILES:
        src = os.path.join(PAYLOAD, name)
        dst = os.path.join(game, name)
        if not os.path.isfile(src):
            print(f"  [错误] payload 缺少 {name}")
            return 1
        shutil.copyfile(src, dst)
        note = "（触发器，官方引擎不改）" if name == TARGET_EXE else ""
        print(f"  写入 {name:22} {os.path.getsize(dst):>9} B{note}")

    print()
    if with_assets:
        # 优先用补丁包自带的素材（用户只有简中版时的常规路径），
        # 包里没有才退回读本机英文语言环境。
        has_payload = os.path.isdir(os.path.join(HERE, "payload", "assets"))
        if has_payload:
            print("第 3 步：安装素材层（来自 payload/assets/，638 个原生 HD）")
            rc = _run_assets("--apply-from-payload")
        else:
            print("第 3 步：安装素材层（payload/assets/ 不存在，改读本机英文语言环境）")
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
    sys.stdout.flush()          # 否则子进程输出会插到本进程未刷新缓冲之前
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
        print("还原素材层（从 backup/cn/ 回拷简中原图）")
        _run_assets("--restore")
    print("卸载完成。")
    print(f"注意：{TARGET_EXE} 全程未被本补丁修改，卸载后它仍是官方原文件；")
    print("      Memoria.exe 已删除，Steam「验证文件完整性」会把它恢复成简中 SD 构建。")
    return 0


def cmd_verify(game):
    ok = True
    print(f"游戏目录: {game}")
    print()
    print("目标引擎原样存在（触发器依赖）:")
    good, _ = check_target_exe(game)
    ok = ok and good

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
        bak = os.path.join(HERE, "backup", "cn", name)
        if not os.path.isfile(bak):
            print(f"  [跳过] {name}（无备份可比）")
            continue
        if sha256(p) == sha256(bak):
            print(f"  [OK]   {name:22} {sha256(p)[:16]}")
        else:
            print(f"  [失败] {name} 与官方备份不一致")
            ok = False

    print()
    print("脚本选择（触发器把 *.hcb 改写成 scn.hcb；直启时取 *.hcb 第一个）:")
    present = [s for s in SCRIPT_SLOTS if os.path.isfile(os.path.join(game, s))]
    for s in SCRIPT_SLOTS:
        exists = s in present
        mark = "OK" if exists else "--"
        print(f"  [{mark}] {s}")
    if present:
        print(f"  → 生效: {present[0]}")
        if present[0] != "scn.hcb":
            print("  [失败] scn.hcb 缺失，被其它脚本抢先")
            ok = False
    else:
        print("  [失败] 目录内没有中文脚本，游戏会加载官方脚本")
        ok = False

    print()
    print("素材（立绘需为 HD；UI 必须保持简中）:")
    ok = check_assets(game) and ok

    print()
    print("无 DLL 注入:")
    leftovers = [f for f in os.listdir(game)
                 if f.lower() in ("d3dx9_31.dll", "d3dx9_31_orig.dll", "fvpkernel.dll")]
    if leftovers:
        for f in leftovers:
            print(f"  [失败] 发现遗留 DLL: {f}")
        ok = False
    else:
        print("  [OK]   游戏目录内没有本补丁引入的 DLL")

    print()
    if ok:
        print("结论：补丁已正确安装 ——")
        print(f"        二进制层：Memoria.exe 为 32 位触发器，"
              f"运行期改 {len(META['patches'])} 处立即数；")
        print(f"                  {TARGET_EXE} 保持官方原样（{TARGET_SHA[:16]}）")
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
        got = dims(os.path.join(game, folder, name))
        if got == want:
            print(f"  [OK]   UI {name:14} {got}")
        else:
            print(f"  [失败] UI {name:14} {got} != {want}（被英文素材覆盖？）")
            ok = False
    return ok


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    with_assets = "--with-assets" in argv

    if cmd == "status":
        game = find_game_dir()
        if game is None:
            print(f"找不到游戏目录（需要含 {TARGET_EXE}）：{GAME_DIRS}")
            return 1
        return cmd_status(game)

    # 卸载时官方引擎可能已缺失，不强制要求它存在
    game = find_game_dir()
    if game is None:
        for d in GAME_DIRS:
            if os.path.isdir(d):
                game = d
                break
    if game is None:
        print(f"找不到游戏目录：{GAME_DIRS}")
        return 1

    if cmd == "install":
        return cmd_install(game, with_assets)
    if cmd == "uninstall":
        return cmd_uninstall(game, with_assets)
    if cmd == "verify":
        return cmd_verify(game)

    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
