"""只读核验 Steam HD 引擎与稳定版 scn.hcb 的回跳接入点。"""
import argparse
import hashlib
import json
from pathlib import Path
import struct


def verified(path, entry):
    raw = path.read_bytes()
    if len(raw) != entry["size"] or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise ValueError(f"{path.name} 与所选 METADATA.json 不匹配")
    return raw


def check(executable, script, metadata):
    target = json.loads(metadata.read_text(encoding="utf-8"))
    exe = verified(executable, target["target"])
    hcb = verified(script, target["files"]["scn.hcb"])
    # 已核验整份 EXE。使用上游元数据里 .text 的 RVA / 文件偏移差，
    # 避免把 PE 的 VA 或 RVA 直接当作文件偏移。
    text = next(p for p in target["patches"] if p["section"] == ".text")
    delta = int(text["rva"], 16) - int(text["file_offset"], 16)
    for rva, expected in (
        (0x3FD7E, "b9 50 77 43 00"),  # InputGetDown
        (0x403F5, "b9 c0 b9 43 00"),  # PrimHit
        (0x3FCA2, "b9 e0 a5 43 00"),  # HistorySet
        (0x3F795, "e8 86 95 ff ff"),  # 渲染帧
        (0x3F7D2, "e8 b9 e6 ff ff"),  # 原生序列化
    ):
        if exe[rva-delta:rva-delta+5] != bytes.fromhex(expected):
            raise ValueError(f"引擎调用点不匹配：RVA {rva:#x}")
    for row in range(5):
        pc = 0x805CC + row * 40
        prefix = struct.pack("<BHB BH", 0x0B, 2516 + row, 9, 3, 76)
        if hcb[pc-len(prefix):pc] != prefix:
            raise ValueError(f"历史窗口第 {row + 1} 行命中检测不匹配")
    if hcb[0x808E2:0x808F1] != bytes.fromhex("03 1f 00 14 0c 02 1f 03 1f 00 14 0c 00 1f 21"):
        raise ValueError("所选行的点击激活路径不匹配")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("executable", "script", "metadata"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        check(args.executable, args.script, args.metadata)
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        parser.exit(1, f"校验失败：{exc}\n")
    print("已核验五处引擎调用、五个可见历史行和点击激活路径。")
