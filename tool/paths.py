"""项目路径约定。

所有脚本共用，避免硬编码盘符散落在各处。

取值优先级（从高到低）：
  1. 环境变量（HOSHIMEMO_GAME_DIR / HOSHIMEMO_GAME_DIR_EN / HOSHIMEMO_ENGINES）
  2. 项目根的 `paths.local.json`（本机配置，已被 `*.local.*` gitignore）
  3. 找不到就明确报错，提示怎么配 —— 不做「猜一个盘符试试」的兜底

本机实际取值见 **不入库** 的 `AGENTS.local.md`；受控文档与脚本里一律用
`<游戏目录>` / `<英文语言环境>` / `<参考仓库>` 这类占位符。
"""

import json
import os

# 项目根目录（tool/ 的上一级）
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LOCAL_CONFIG = os.path.join(ROOT, "paths.local.json")


def _load_local():
    if not os.path.isfile(LOCAL_CONFIG):
        return {}
    try:
        with open(LOCAL_CONFIG, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise RuntimeError(f"读取 {LOCAL_CONFIG} 失败：{e}") from e


_LOCAL = _load_local()


def _resolve(env_key, local_key, hint):
    """env > paths.local.json > 报错。"""
    v = os.environ.get(env_key)
    if v:
        return v
    v = _LOCAL.get(local_key)
    if v:
        return v
    raise RuntimeError(
        f"未配置 {local_key}。\n"
        f"  方式一：设环境变量 {env_key}\n"
        f"  方式二：在 {LOCAL_CONFIG} 里写 {{\"{local_key}\": \"{hint}\"}}\n"
        f"  本机取值参考 AGENTS.local.md（该文件不入库）"
    )


# Steam 版游戏目录（简中语言环境，Steam 默认启动项 Memoria.exe）
GAME_DIR = _resolve(
    "HOSHIMEMO_GAME_DIR",
    "game_dir",
    r"<游戏目录>",
)

# 英文语言环境下的备份目录（用于对比语言切换带来的文件差异）
GAME_DIR_EN = _resolve(
    "HOSHIMEMO_GAME_DIR_EN",
    "game_dir_en",
    r"<英文语言环境>",
)

# 项目外部的参考/第三方资产（只读，不纳入版本控制，位于补丁目录的上一级）
_EXTERNAL = os.path.dirname(ROOT)
CN_PATCH = os.path.join(_EXTERNAL, "CN_patch")
R18_PATCH = os.path.join(_EXTERNAL, "R18_patch")
EXP = os.path.join(_EXTERNAL, "Exp")

# 官方文件备份（两种语言各自独立，互不覆盖）
#   backup/cn/  简中 depot 的官方原样
#   backup/en/  英文 depot 的官方原样
# 取用与比对统一走 tool/depot.py，不要直接拼路径。
BACKUP_ROOT = os.path.join(ROOT, "backup")
BACKUP = os.path.join(ROOT, "backup", "cn")      # 兼容旧引用：默认指简中

# 参考实现的克隆位置（可选，只有需要查参考源码时才用到）
ENGINES = os.environ.get("HOSHIMEMO_ENGINES") or _LOCAL.get("engines") or ""


# ---------- 引擎的存档目录 ----------
#
# 引擎从「文档」目录拼：<文档>/FAVORITE/Hoshizora no Memoria HD/save，
# 不放在游戏安装目录。「文档」是 Windows 的 Known Folder（CSIDL_PERSONAL），
# 可被用户重定向，所以用与引擎相同的 SHGetFolderPathA 向系统要，而不是拼环境变量。
# 机制与调用点见 `doc/03` §3.8.4。


def _documents_dir():
    """取 Windows 的「文档」文件夹（CSIDL_PERSONAL）。"""
    import ctypes

    shell32 = ctypes.WinDLL("shell32")
    buf = ctypes.create_unicode_buffer(260)
    # CSIDL_PERSONAL = 0x0005；SHGFP_TYPE_CURRENT = 0
    if shell32.SHGetFolderPathW(None, 0x0005, None, 0, buf) == 0:
        return buf.value
    raise RuntimeError("取「文档」文件夹失败（SHGetFolderPathW CSIDL_PERSONAL）")


SAVE_DIR = os.path.join(_documents_dir(), "FAVORITE", "Hoshizora no Memoria HD", "save")

# 尾部存当前字体名（见 `doc/03` §3.8.4）
SAVE_FILE = os.path.join(SAVE_DIR, "save.bin")

# 解包产物、临时文件
TMP = os.path.join(ROOT, "tmp")
DOC = os.path.join(ROOT, "doc")
RESOURCE = os.path.join(ROOT, "resource")
RELEASES = os.path.join(ROOT, "releases")
PAYLOAD = os.path.join(ROOT, "payload")
