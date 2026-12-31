"""修复设置页 P2「角色文本颜色设置」帮助图引用错误（opt_102 → opt_101）。

背景
----
`payload/scn.hcb` 里，设置页 P2「角色文本颜色设置」的 R / G / B 三个滑条
（对应全局变量 `g1440` / `g1441` / `g1442`）在注册帮助说明图时均写成了
`opt_102`（角色语音音量设置），导致鼠标悬停或操作 RGB 滑条时显示的说明文字
错误，且原本完好的 `graph/opt_101`（角色文本颜色设置）全脚本从未被引用。

官方英文 HD 脚本对应三处均为 `opt_101`。

做法
----
等长替换：只改 `payload/scn.hcb` 三处 `pushstring` 里的单个 ASCII 字节
`'2'`（`0x32`）→ `'1'`（`0x31`），不移动任何偏移，也不触碰 `METADATA.json`
里的 `script_regions` 三区段。

位置校验不依赖盲写：逐处校验前缀 `pushglobal` / `pushint16 255` / `pushint8`
及 `pushstring` 槽位长度（8 B，含末尾 NUL）后才写入，并回读确认。

用法：
    python script/fix_opt_help.py            # 预览 / 校验
    python script/fix_opt_help.py --check    # 同上，若未修返回非 0
    python script/fix_opt_help.py --apply    # 落盘
"""
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCN = os.path.join(HERE, "payload", "scn.hcb")

# (channel_name, pushstring_offset, expected_8byte_prefix_before_pushstring)
# 前缀结构：pushglobal g1440..1442 (0F A0/A1/A2 05) + pushint16 255 (0B FF 00) + pushint8 0x24..0x26 (0C 24/25/26)
SITES = (
    ("R", 0x0399E2, bytes.fromhex("0fa0050bff000c24")),
    ("G", 0x039A22, bytes.fromhex("0fa1050bff000c25")),
    ("B", 0x039A62, bytes.fromhex("0fa2050bff000c26")),
)

# 第 4 处 opt_102 属于「角色语音音量设置」，必须保持不动
VOICE_VOL_OFFSET = 0x039B07

OLD_SLOT = b"opt_102\x00"
NEW_SLOT = b"opt_101\x00"


def main(argv):
    apply = "--apply" in argv
    check_mode = "--check" in argv

    if not os.path.isfile(SCN):
        print(f"找不到脚本: {SCN}")
        return 1

    data = bytearray(open(SCN, "rb").read())
    todo = []
    for ch, off, prefix in SITES:
        got_pre = bytes(data[off - len(prefix):off])
        if got_pre != prefix:
            print(f"[错误] {ch} {off:#x} 前缀不符: {got_pre.hex()} != {prefix.hex()}")
            return 1
        if data[off] != 0x0E or data[off + 1] != len(OLD_SLOT):
            print(f"[错误] {ch} {off:#x} 不是 8 B pushstring: {data[off:off + 2].hex()}")
            return 1
        cur = bytes(data[off + 2:off + 2 + len(OLD_SLOT)])
        if cur == OLD_SLOT:
            txt = cur.rstrip(b"\x00").decode("ascii")
            print(f"  [待修] {ch} {off:#08x}  {txt!r} → 'opt_101'")
            todo.append((ch, off))
        elif cur == NEW_SLOT:
            print(f"  [已修] {ch} {off:#08x}  'opt_101'")
        else:
            print(f"[错误] {ch} {off:#x} 意外内容: {cur!r}")
            return 1

    # 确认角色语音音量设置处仍为 opt_102
    v_slot = bytes(data[VOICE_VOL_OFFSET + 2:VOICE_VOL_OFFSET + 2 + len(OLD_SLOT)])
    if data[VOICE_VOL_OFFSET] != 0x0E or v_slot != OLD_SLOT:
        print(f"[错误] 语音音量处 {VOICE_VOL_OFFSET:#x} 异常: {v_slot!r}")
        return 1

    if not todo:
        print("三处 RGB 滑条均已指向 opt_101，无需修改。")
        return 0

    if not apply:
        if check_mode:
            print(f"尚有 {len(todo)} 处未修复。")
            return 1
        print("\n（预览模式，加 --apply 落盘）")
        return 0

    for ch, off in todo:
        data[off + 2:off + 2 + len(NEW_SLOT)] = NEW_SLOT
        print(f"  [改] {ch} {off + 8:#08x}  0x32 ('2') → 0x31 ('1')")

    # 回读校验
    for ch, off, _ in SITES:
        got = bytes(data[off + 2:off + 2 + len(NEW_SLOT)])
        assert got == NEW_SLOT, f"{ch} {off:#x} 回读不一致: {got!r}"

    open(SCN, "wb").write(data)
    print(f"\n已写回 {os.path.relpath(SCN, HERE)}  {len(data):,} B")
    print(f"  SHA-256 {hashlib.sha256(bytes(data)).hexdigest()}")
    print("\n注意：随后运行 script/build_trigger.py 刷新 payload/METADATA.json。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
