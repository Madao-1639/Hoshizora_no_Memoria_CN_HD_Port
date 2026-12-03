"""两个 depot 的备份基线：取用与状态判定。

备份目录约定（**两种语言各自独立，互不覆盖**）：

    backup/cn/            简中 depot 的官方原样（顶文件 + 根目录 .bin 归档）
    backup/en/            英文 depot 的官方原样（顶文件 + 根目录 .bin 归档）

graph/ 与 graph_bs/ 是松散素材目录，体积大且可用 Steam 校验重下，
不进备份；需要它们时从各自 depot 的 .bin 归档解出。

为什么要分开：测试 EN depot 时会往里装补丁，装完它就不再是基线了。
基线必须来自**各自**的备份目录，不能拿当前目录当基线。

用法：
    from tool.depot import backup_dir, is_pristine
    backup_dir('CN')            # backup/cn 的绝对路径
    is_pristine('EN')           # 该 depot 当前目录是否仍与基线逐字节一致
"""

import hashlib
import os

import paths

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKUP_ROOT = os.path.join(HERE, "backup")

TAGS = {"CN": "cn", "EN": "en"}

# 与本补丁无关、但会被工具产生或测试改动的顶文件；比对时忽略
IGNORE_TOP = {
    "scn.hcb",
    "trigger64_probe.exe",
    "FontFix.pdb",
}
IGNORE_SUFFIX = (".id0", ".id1", ".id2", ".nam", ".til")

# 不应参与逐字节比对的目录（存档、设置）
IGNORE_DIRS = {"save", "steam_settings"}


def backup_dir(tag):
    """该语言 depot 的官方基线目录。tag ∈ {'CN','EN'}"""
    t = TAGS.get(tag.upper())
    if t is None:
        raise ValueError("未知 depot: %r（只支持 CN / EN）" % tag)
    return os.path.join(BACKUP_ROOT, t)


def live_dir(tag):
    """该语言 depot 的当前游戏目录。"""
    return paths.GAME_DIR if tag.upper() == "CN" else paths.GAME_DIR_EN


def should_ignore(name):
    if name in IGNORE_TOP:
        return True
    low = name.lower()
    if any(low.endswith(s) for s in IGNORE_SUFFIX):
        return True
    return False


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 22), b""):
            h.update(c)
    return h.hexdigest()


def compare(tag, only=None):
    """把当前目录与基线逐字节比对。

    返回 dict:
        missing  基线有、当前没有
        differ   两边都有但内容不同
        extra    当前有、基线没有（不属于官方 depot 的产物）
        same     一致的文件数
    only: 只比对这些相对路径（可省略，默认比对根目录顶文件）
    """
    bk = backup_dir(tag)
    live = live_dir(tag)
    res = {"missing": [], "differ": [], "extra": [], "same": 0}
    if not os.path.isdir(bk):
        raise FileNotFoundError("缺少基线目录 %s（先建备份）" % bk)

    if only is None:
        names = [n for n in os.listdir(bk)
                 if os.path.isfile(os.path.join(bk, n)) and n not in IGNORE_DIRS]
    else:
        names = list(only)

    for n in sorted(names):
        if should_ignore(n):
            continue
        b = os.path.join(bk, n)
        l = os.path.join(live, n)
        if not os.path.isfile(b):
            continue
        if not os.path.isfile(l):
            res["missing"].append(n)
        elif sha256(l) == sha256(b):
            res["same"] += 1
        else:
            res["differ"].append(n)

    if only is None:
        for n in sorted(os.listdir(live)):
            p = os.path.join(live, n)
            if not os.path.isfile(p) or should_ignore(n) or n in IGNORE_DIRS:
                continue
            if not os.path.isfile(os.path.join(bk, n)):
                res["extra"].append(n)
    return res


def is_pristine(tag):
    """当前目录是否仍是纯净基线（无差异、无多余产物）。"""
    r = compare(tag)
    return not (r["missing"] or r["differ"] or r["extra"])


if __name__ == "__main__":
    import sys
    for tag in ("CN", "EN"):
        try:
            r = compare(tag)
        except FileNotFoundError as e:
            print("%s: %s" % (tag, e))
            continue
        print("%s  depot=%s" % (tag, live_dir(tag)))
        print("   基线=%s" % backup_dir(tag))
        print("   一致 %d  不同 %d  缺失 %d  多余 %d"
              % (r["same"], len(r["differ"]), len(r["missing"]), len(r["extra"])))
        for k in ("differ", "missing", "extra"):
            if r[k]:
                print("   %s: %r" % (k, r[k][:8]))
        print("   纯净: %s" % is_pristine(tag))
