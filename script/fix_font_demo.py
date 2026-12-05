"""把字体设置界面的日文演示句换成中文。

背景
----
设置界面「文本字体设置」那一行下面有一个预览框，显示一段演示文字。
第三方中文脚本里这段仍是日文：

    恋でもなんでもない想い出なのだけど、俺はたしかに彼女のことが好きだった。

中文环境下这句话没有意义（虽然 GBK 解码后能显示，但字形与内容都是日文）。

做法
----
等长替换：只改 `payload/scn.hcb` 里 `0x8A06F` 处那条 `pushstring` 的内容，
长度字节 `0x49`（73）不动，末尾补 NUL 到原长度。

为什么必须等长：`.hcb` 的 `jmp` / `jmpcond` / `call` 参数都是绝对文件偏移，
任何长度变化都要重定位，而重定位无法区分「偏移」与「恰好等于该值的整数」。

译文比原句短，余量留作 NUL 填充。实测预览框一行约 24 个汉字，
超出会自动换行，因此译文保持在 24 字以内可整句显示。

用法：
    python script/fix_font_demo.py            # 预览
    python script/fix_font_demo.py --apply    # 落盘
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCN = os.path.join(HERE, "payload", "scn.hcb")

# 字体设置预览框里的 pushstring（`pushglobal g1488` 之后紧跟这条）
OFFSET = 0x008A06F

TEXT = "在这数年里，只有这份思念依然清晰地保留在心底。"


def main(argv):
    apply = "--apply" in argv
    data = bytearray(open(SCN, "rb").read())

    if data[OFFSET] != 0x0E:
        print(f"{OFFSET:#x} 处不是 pushstring（读到 {data[OFFSET]:#04x}）")
        return 1

    slot = data[OFFSET + 1]
    old = bytes(data[OFFSET + 2:OFFSET + 2 + slot])
    new = TEXT.encode("gbk")

    print(f"位置      {OFFSET:#x}")
    print(f"槽位      {slot} B（正文上限 {slot - 1} B）")
    print(f"原串      {old.decode('gbk').rstrip(chr(0))!r}")
    print(f"新串      {TEXT!r}  {len(new)} B")

    if len(new) + 1 > slot:
        print(f"\n译文 {len(new)} B 放不下（上限 {slot - 1} B），未写盘")
        return 1

    print(f"填充      {slot - len(new)} 个 NUL，总长仍为 {slot} B")
    if not apply:
        print("\n（预览模式，加 --apply 落盘）")
        return 0

    data[OFFSET + 2:OFFSET + 2 + slot] = new + b"\x00" * (slot - len(new))
    open(SCN, "wb").write(data)
    print(f"\n已写回 {os.path.relpath(SCN, HERE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
