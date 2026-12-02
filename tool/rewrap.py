"""把中文文档里「按固定宽度硬换行」的段落合并成整行。

规则依据 AGENTS.md：每个逻辑行必须整行输出，禁止按固定字符数自动换行。

不动的行：
  - 代码块内（``` 包裹）
  - 标题（#）、表格（|）、引用（>）
  - 列表项起始行（- * + 1. 等），但它们的缩进续行会并回上一行
  - 缩进 4 空格以上的行（ASCII 图、嵌套代码）

合并时的空格判断：前一行末尾是 ASCII 字母/数字且后一行开头也是 ASCII 字母/数字时补一个空格，
中文与代码之间不补（中文排版惯例）。

用法：
    python tmp/rewrap.py --dry-run doc/*.md AGENTS.md
    python tmp/rewrap.py --write   doc/*.md AGENTS.md
"""

import re
import sys

# 结构性行：作为段落边界，不参与合并
RE_HEADING = re.compile(r"^#{1,6}\s")
RE_TABLE = re.compile(r"^\|")
RE_QUOTE = re.compile(r"^>")
RE_LIST = re.compile(r"^(\s*)([-*+]|\d+[.)])\s")
RE_HR = re.compile(r"^(-{3,}|\*{3,}|_{3,})\s*$")

END_PUNCT = ("。", "！", "？", "：", "」", "』", "）", "…", "；")


def _is_cjk(ch):
    """是否为中日韩字符（含全角标点）。这类字符之间不需要空格。"""
    o = ord(ch)
    return (
        0x3000 <= o <= 0x303F          # CJK 标点
        or 0x3040 <= o <= 0x30FF       # 日文假名
        or 0x3400 <= o <= 0x4DBF       # CJK 扩展 A
        or 0x4E00 <= o <= 0x9FFF       # CJK 基本区
        or 0xF900 <= o <= 0xFAFF       # CJK 兼容
        or 0xFF00 <= o <= 0xFF65       # 全角符号
    )


def join_lines(prev, nxt):
    """合并两行，必要时补空格。

    Markdown 里换行渲染为空格，所以合并时默认要补空格；
    唯一例外是两侧都是中日韩字符（中文排版不在字间加空格）。
    这样 ``cursor*.ani`` + 全部 会得到 ``cursor*.ani`` 全部，
    而中文 + 中文直接相连。
    """
    a, b = prev.rstrip(), nxt.strip()
    if not a:
        return b
    if not b:
        return a
    if _is_cjk(a[-1]) and _is_cjk(b[0]):
        return a + b
    return a + " " + b


def rewrap(path, dry_run=True):
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")

    out = []
    changes = []
    in_code = False
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # 代码块开关
        if stripped.startswith("```"):
            in_code = not in_code
            out.append(line)
            i += 1
            continue

        if in_code:
            out.append(line)
            i += 1
            continue

        # 结构性行原样输出
        if (not stripped
                or RE_HEADING.match(stripped)
                or RE_TABLE.match(stripped)
                or RE_QUOTE.match(stripped)
                or RE_HR.match(stripped)):
            out.append(line)
            i += 1
            continue

        # 缩进 4+ 空格视为代码/ASCII 图，不动
        if line.startswith("    ") and not RE_LIST.match(line):
            out.append(line)
            i += 1
            continue

        # 列表项：起始行保留，后续缩进续行并入
        m = RE_LIST.match(line)
        if m:
            indent = m.group(1)
            merged = line.rstrip()
            start = i
            j = i + 1
            while j < n:
                nxt = lines[j]
                ns = nxt.strip()
                if not ns:
                    break
                if (ns.startswith("```") or RE_HEADING.match(ns)
                        or RE_TABLE.match(ns) or RE_QUOTE.match(ns)
                        or RE_HR.match(ns) or RE_LIST.match(nxt)):
                    break
                # 续行必须有缩进，否则视为新段落
                if not nxt.startswith(indent + " ") and not nxt.startswith("\t"):
                    break
                merged = join_lines(merged, ns)
                j += 1
            if j > start + 1:
                changes.append((start + 1, j, merged))
            out.append(merged)
            i = j
            continue

        # 普通正文段落：把连续正文行并成一行
        merged = line.rstrip()
        start = i
        j = i + 1
        while j < n:
            nxt = lines[j]
            ns = nxt.strip()
            if not ns:
                break
            if (ns.startswith("```") or RE_HEADING.match(ns)
                    or RE_TABLE.match(ns) or RE_QUOTE.match(ns)
                    or RE_HR.match(ns) or RE_LIST.match(nxt)):
                break
            if nxt.startswith("    "):
                break
            merged = join_lines(merged, ns)
            j += 1
        if j > start + 1:
            changes.append((start + 1, j, merged))
        out.append(merged)
        i = j

    new_text = "\n".join(out)

    if changes:
        print(f"\n=== {path}  {len(changes)} 处合并")
        for start, end, merged in changes:
            print(f"  L{start}-{end} → 1 行（{end - start + 1}→1）")
            print(f"      {merged[:110]}{'…' if len(merged) > 110 else ''}")

    if not dry_run and changes:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_text)
    return len(changes)


def main(argv):
    dry = "--dry-run" in argv or "--write" not in argv
    files = [a for a in argv[1:] if not a.startswith("--")]
    total = 0
    for p in files:
        total += rewrap(p, dry_run=dry)
    print(f"\n合计 {total} 处合并" + ("（dry-run，未写入）" if dry else "（已写入）"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
