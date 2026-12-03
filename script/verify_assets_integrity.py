"""校验素材层产物：被替换/放大的 hzc1 文件结构是否完好（不只是尺寸对）。

检查项：
  1. magic = hzc1
  2. u32@4（解压后字节数）能整除 w*h，得到通道数 3 或 4
  3. zlib 流能解开，且解压长度 = u32@4
  4. u32@0x24 必须为 0（官方文件恒为 0；该字段不是帧数，写进去会弄坏文件）

帧数不单独存，只能靠 u32@4 / (w*h*ch) 推出来。

用法：python script/verify_assets_integrity.py
"""
import sys
import os
import struct
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tool"))
import paths  # noqa: E402


def check_one(path):
    """返回 (ok, 说明)。"""
    with open(path, "rb") as f:
        d = f.read()
    if d[:4] != b"hzc1":
        return False, "magic 不是 hzc1"
    if len(d) <= 0x2C:
        return False, "文件太短"
    w, h = struct.unpack_from("<HH", d, 0x14)
    unpacked = struct.unpack_from("<I", d, 4)[0]
    px = w * h
    if px == 0:
        return False, "宽高为 0"
    # 通道数只能靠整除反推。1 通道是真实存在的：graph.bin 里的 diss00~diss48
    # 是 800x600 的灰度渐变遮罩（480000 = 800*600*1），漏了 1 会被误判成损坏。
    ch = None
    for cand in (4, 3, 1):
        if unpacked % (px * cand) == 0:
            ch = cand
            break
    if ch is None:
        return False, f"u32@4={unpacked} 不能被 w*h({px}) 按 1/3/4 通道整除"
    try:
        raw = zlib.decompress(d[0x2C:])
    except zlib.error as e:
        return False, f"zlib 解压失败: {e}"
    if len(raw) != unpacked:
        return False, f"解压长度 {len(raw)} != 头部声明 {unpacked}"
    # 0x24 字段：官方文件（EN 608 个 / CN 716 个，含 6 帧表情图）**全部为 0**。
    # 它看起来像帧数，实际不是；写进去会把文件写坏。
    # 真实帧数只能靠 u32@4 / (w*h*ch) 推出。
    field_24 = struct.unpack_from("<I", d, 0x24)[0]
    if field_24 != 0:
        return False, f"0x24 应为 0，实际 {field_24}（曾被误写为帧数）"
    frames = unpacked // (px * ch)
    return True, f"{w}x{h} ch={ch} frames={frames}"


def main():
    live = os.path.join(paths.GAME_DIR, "graph_bs")
    bak = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "backup", "cn"))

    # 只检查「被素材层动过」的文件：备份目录里的全部 + 当前 graph_bs 全部
    targets = []
    for folder in ("graph_bs", "graph"):
        d = os.path.join(live.replace("graph_bs", folder))
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            # 跳过容器包（如 graph_bs/graph_bs.bin），它不是单张 hzc1
            if name.endswith(".bin"):
                continue
            if os.path.isfile(os.path.join(bak, folder, name)) or folder == "graph_bs":
                targets.append(os.path.join(d, name))

    print(f"检查 {len(targets)} 个 hzc1 文件（graph_bs 全部 + graph 被改动的）")
    bad = []
    for i, p in enumerate(targets):
        try:
            ok, why = check_one(p)
        except Exception as e:
            ok, why = False, repr(e)
        if not ok:
            bad.append((os.path.basename(p), why))
        if (i + 1) % 200 == 0:
            print(f"  ... {i + 1}/{len(targets)}", flush=True)

    print()
    if bad:
        print(f"[失败] {len(bad)} 个文件结构异常：")
        for n, why in bad[:15]:
            print(f"   {n}: {why}")
        return 1
    print(f"[OK] 全部 {len(targets)} 个文件结构完好（magic / 通道 / zlib / 0x24=0）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
