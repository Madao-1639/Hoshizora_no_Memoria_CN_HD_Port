r"""把 i686 mingw-w64 工具链装进 GalRev conda 环境。

为什么需要
----------
本机 conda 的 m2w64 工具链只有 x86_64 目标：dlltool -m i386 会产出错误的
amd64 哨兵成员，ld -m i386pe 拒绝整个归档；硬翻转 Machine 字段能链接，但
.idata$2 落到未对齐位置、DataDirectory[1] 指向 null 项，运行即崩。
结论：这套工具链的 32 位通路不可用，必须引入完整 i686 工具链。

为什么用 msvcrt 而不是 ucrt
--------------------------
ucrt 依赖 Win10 起自带的 Universal CRT，msvcrt 从 Windows 95 就有。
本补丁的目标是尽量兼容老旧设备，故选 msvcrt 构建。

为什么装进 conda 环境
--------------------
与 EDA / GalRev 的环境隔离约定一致：工具链归属到使用它的环境，
不散落在项目目录或系统 PATH 上。

为什么需要提权
--------------
GalRev 目录对 BUILTIN\Users 只给 RX（读+执行），写权限只有 Administrators。
装完后普通用户可读可执行，日常调用 python 脚本不受影响。

用法（普通权限调用即可，脚本会自请求 UAC 提权）：
    python script/install_i686_toolchain.py --zip <winlibs-i686-msvcrt.zip>
    python script/install_i686_toolchain.py --check
"""

import ctypes
import os
import shutil
import subprocess
import sys
import zipfile

# 目标环境：优先用环境变量，便于在其他机器复用
ENV_ROOT = os.environ.get("HOSHIMEMO_TOOLCHAIN_ENV_ROOT") or r"D:/miniforge3/envs/GalRev"
DEST = os.path.join(ENV_ROOT, "mingw32")
MARKER = os.path.join(DEST, "bin", "i686-w64-mingw32-gcc.exe")


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def verify_zip(path):
    if not os.path.isfile(path):
        raise SystemExit(f"找不到 zip：{path}")
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad is not None:
            raise SystemExit(f"zip 已损坏，首个坏成员：{bad}")
        tops = {n.split("/")[0] for n in z.namelist()}
        print(f"zip 完好：{len(z.namelist())} 个成员，顶层 {sorted(tops)}")
        if "mingw32" not in tops:
            raise SystemExit("zip 顶层不是 mingw32/，与预期布局不符")


def do_install(zip_path):
    """在提权后执行真正的解压安装。"""
    print(f"[提权进程] 安装到 {DEST}")
    staging = os.path.join(os.environ.get("TEMP", "."), "hoshimemo_i686_stage")
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging, exist_ok=True)

    with zipfile.ZipFile(zip_path) as z:
        z.extractall(staging)

    src = os.path.join(staging, "mingw32")
    if not os.path.isdir(src):
        raise SystemExit(f"解压结果里没有 mingw32/：{staging}")

    if os.path.isdir(DEST):
        print(f"目标已存在，先删除旧副本：{DEST}")
        shutil.rmtree(DEST)

    shutil.move(src, DEST)
    shutil.rmtree(staging, ignore_errors=True)

    if not os.path.isfile(MARKER):
        raise SystemExit(f"安装后找不到编译器：{MARKER}")
    print(f"[完成] {MARKER}")
    return 0


def do_check():
    ok = True
    print(f"环境根：{ENV_ROOT}")
    print(f"工具链：{DEST}")
    if not os.path.isfile(MARKER):
        print(f"  [失败] 缺 {MARKER}")
        return 1
    print(f"  [OK]   {os.path.basename(MARKER)}")
    gcc = os.path.join(DEST, "bin", "gcc.exe")
    if os.path.isfile(gcc):
        r = subprocess.run([gcc, "--version"], capture_output=True, text=True)
        first = (r.stdout or "").splitlines()
        print(f"  [OK]   {first[0] if first else '?'}")
    return 0 if ok else 1


def elevate_and_install(zip_path):
    """以管理员身份重新启动本脚本。"""
    params = f'"{os.path.abspath(__file__)}" --install-elevated "{os.path.abspath(zip_path)}"'
    print("请求管理员权限……")
    rc = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, params, None, 1
    )
    if rc <= 32:
        raise SystemExit(f"提权被拒绝或失败（ShellExecuteW 返回 {rc}）")
    print("已在管理员窗口中开始安装，请等该窗口显示 [完成] 后运行 --check 确认。")
    return 0


def main(argv):
    if "--check" in argv:
        return do_check()
    if "--install-elevated" in argv:
        i = argv.index("--install-elevated")
        return do_install(argv[i + 1])

    if "--zip" not in argv:
        print(__doc__)
        return 2
    zip_path = argv[argv.index("--zip") + 1]
    verify_zip(zip_path)

    if is_admin():
        return do_install(zip_path)
    return elevate_and_install(zip_path)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
