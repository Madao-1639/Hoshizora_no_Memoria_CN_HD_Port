"""对 HoshiMemo_HD.exe 应用 2 处等长字节补丁，产出可用于 Memoria.exe 的 HD 引擎。

为什么需要补丁
--------------
官方 HD 引擎在中文环境下有两处硬编码不匹配：

  0x4c4df   mov eax, 0x3a4      → 0x3a8    内部「取当前代码页」getter，文本字符切分走这条
  0x2c62e   CreateFontA charset 0x80 → 0x86  SHIFTJIS_CHARSET → GB2312_CHARSET

不改这两处，GBK 文本会被按 SJIS 前导字节规则拆成单字节 → 满屏 '?'。
A/B 四变体实验证明两处缺一不可，见 doc/03-engine-mechanics.md §3.2。

刻意不改 0x5b94d（文件名转换的 MultiByteToWideChar 代码页，保持 932）：
脚本里的资源名一律是 SJIS 字节，改成 936 会拼出磁盘上不存在的文件名。
官方中文 SD 版正是这个分工。见 doc/03 §3.2。

脚本选择靠前导点命名（.cn.hcb）抢占，不需要改 exe，见 doc/03 §2。

用法
----
    python script/patch_exe.py --apply              # 生成 payload/Memoria.exe + METADATA.json
    python script/patch_exe.py --check <exe路径>    # 校验某个 exe 的补丁状态
"""

import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SRC = os.path.join(HERE, "backup", "original", "HoshiMemo_HD.exe")
OUT = os.path.join(HERE, "payload", "Memoria.exe")

PATCHES = [
    # 0x5b94d（文件名/资源路径转换的 MultiByteToWideChar 代码页）**刻意保持 932**：
    # 脚本里的资源名是 SJIS 字节，改成 936 会拼出不存在的文件名。
    # 官方中文 SD 版也是这个分工（getter=936 处理文本，文件名仍 932）。见 doc/03 §3.2。
    (0x4C4DF, bytes([0xA4]), bytes([0xA8]),
     "内部代码页 getter 932 → 936（文本字符切分走这条）"),
    (0x2C62E, bytes([0x80]), bytes([0x86]),
     "CreateFontA charset SHIFTJIS → GB2312"),
]

META = os.path.join(HERE, "payload", "METADATA.json")


def sha256(data):
    import hashlib

    return hashlib.sha256(data).hexdigest()


def main(argv):
    if len(argv) == 3 and argv[1] == "--check":
        path = argv[2]
        data = open(path, "rb").read()
        print(f"文件: {path}")
        print(f"大小: {len(data)} B")
        print(f"SHA-256: {sha256(data)[:32]}…")
        print()
        applied = 0
        for off, old, new, desc in PATCHES:
            cur = data[off : off + len(old)]
            if cur == new:
                state = "已打补丁"
                applied += 1
            elif cur == old:
                state = "未打补丁"
            else:
                state = f"未知值 {cur.hex()}"
            print(f"  {off:#08x}  {state:14}  {desc}")
        print()
        if applied == len(PATCHES):
            print("结论：这是打过补丁的 HD 引擎（可直接用作 Memoria.exe）")
        elif applied == 0:
            print("结论：这是原始 HD 引擎（日文/英文环境用）")
        return 0 if applied == len(PATCHES) else 1

    if len(argv) != 2 or argv[1] != "--apply":
        print(__doc__)
        return 2

    if not os.path.isfile(SRC):
        print(f"找不到补丁源: {SRC}")
        return 1

    data = bytearray(open(SRC, "rb").read())
    src_sha = sha256(data)
    print(f"补丁源: {SRC}")
    print(f"  大小 {len(data)} B")
    print(f"  SHA-256 {src_sha}")
    # 若已有 METADATA，校验补丁源未被改动；否则视为首次生成。
    if os.path.isfile(META):
        import json
        prev = json.load(open(META, encoding="utf-8"))
        want = prev.get("source_sha256")
        if want and want != src_sha:
            print()
            print("[错误] 补丁源与上次记录的官方 HD 引擎不一致，拒绝继续。")
            print(f"  记录 {want}")
            return 1
        print("  [OK] 与上次记录的补丁源一致")
    else:
        print("  [信息] 首次生成，将把该源哈希写入 METADATA.json")
    print()

    for off, old, new, desc in PATCHES:
        cur = bytes(data[off : off + len(old)])
        if cur != old:
            print(f"[错误] {off:#08x} 期望 {old.hex()}，实际 {cur.hex()}")
            return 1
        data[off : off + len(new)] = new
        print(f"  [补丁] {off:#08x}  {old.hex()} → {new.hex()}    {desc}")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "wb").write(data)

    out_sha = sha256(data)
    print()
    print(f"输出: {OUT}")
    print(f"  大小 {len(data)} B（与源相同，等长替换）")
    print(f"  SHA-256 {out_sha}")

    # 把校验和写进 payload 自带元数据，供安装/校验脚本读取，
    # 避免把哈希硬编码在脚本和文档里（补丁一变就要改多处）。
    import json
    import time
    meta = {
        "generated_by": "script/patch_exe.py --apply",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": "HoshiMemo_HD.exe",
        "source_sha256": src_sha,
        "patches": [
            {"offset": f"0x{off:08x}", "old": old.hex(), "new": new.hex(), "desc": desc}
            for off, old, new, desc in PATCHES
        ],
        "files": {},
    }
    for name in os.listdir(os.path.dirname(OUT)):
        f = os.path.join(os.path.dirname(OUT), name)
        if os.path.isfile(f) and name != "METADATA.json":
            b = open(f, "rb").read()
            meta["files"][name] = {"size": len(b), "sha256": sha256(b)}
    open(META, "w", encoding="utf-8").write(
        json.dumps(meta, ensure_ascii=False, indent=2) + chr(10))
    print(f"  METADATA: {META}")
    print()
    print("这个文件在安装时被复制为游戏目录的 Memoria.exe ——")
    print("Steam 启动项 Memoria.exe 由此变为 HD 引擎，且不需要任何 DLL。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
