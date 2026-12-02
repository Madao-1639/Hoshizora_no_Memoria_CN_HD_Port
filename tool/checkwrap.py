"""检出「逻辑行被按固定宽度拆断」——中文正文段落内的非末行。"""
import re, sys

def scan(path):
    lines = open(path, encoding="utf-8").read().splitlines()
    bad = []
    in_code = False
    for i, a in enumerate(lines):
        st = a.strip()
        if st.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not st:
            continue
        # 跳过结构化行
        if st.startswith(("#", "|", ">", "-", "*", "+")) or re.match(r"^\d+[.)]", st):
            continue
        # 段内续行：下一行也是正文
        if i + 1 >= len(lines):
            continue
        b = lines[i + 1].strip()
        if not b or b.startswith(("#", "|", ">", "-", "*", "+", "```")) or re.match(r"^\d+[.)]", b):
            continue
        # 上一行以句末标点结束 = 正常换行（新句）
        if st.endswith(("。", "！", "？", "：", "」", "』", "）", "…", ".", ":", ";", "!", "?")):
            continue
        bad.append((i + 1, st[-30:], b[:30]))
    return bad

for p in sys.argv[1:]:
    bad = scan(p)
    tag = "OK  " if not bad else f"{len(bad)} 处拆断"
    print(f"[{tag}] {p}")
    for ln, left, right in bad:
        print(f"        L{ln}: ...{left}  ⏎  {right}...")
