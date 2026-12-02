"""PE 读写的常用封装：VA/文件偏移换算、导入表查询、按 VA 定位。

为什么需要
----------
反汇编 FVP 引擎时反复要用三件事，每次手写都容易出错：

1. VA ↔ 文件偏移换算。用「减 ImageBase 再减节 RVA」手算极易偏，
   因为节有对齐填充，`.text` 的 `VirtualSize` 与 `SizeOfRawData` 并不相等，
   尾部那点 padding 落到哪个坐标上很容易算反。
2. 查某个 IAT 地址对应哪个导入函数。手工翻导入表很慢。
3. 找「哪条指令引用了这个 IAT / 这个字符串」。这是定位调用点的关键手段。

用法
----
    import sys; sys.path.insert(0, "tool")
    import pe

    exe = pe.Exe(r"...\\HoshiMemo_HD.exe")
    exe.va_of(0x45da71)          # -> IAT/数据地址都能换算
    exe.off_of(0x45da71)
    exe.string_at_va(0x45e4a0)   # -> b'%c:/%s/%s'
    exe.imports_named("mmio")    # -> {0x45d2e8: 'WINMM.dll!mmioOpenW', ...}
    exe.callers_of(0x441f60)     # -> [0x4422d9]  直接 call 的调用点
    exe.iat_callers(0x45d2e8)    # -> [0x45c57f]  call dword ptr [IAT] 的位置
"""

import os
import re
import struct

import pefile

__all__ = ["Exe"]


class Exe:
    """一个 32 位 PE 文件。VA 一律指「已加载到 ImageBase 的地址」。"""

    def __init__(self, path):
        self.path = path
        self.data = open(path, "rb").read()
        self.pe = pefile.PE(path)
        self.base = self.pe.OPTIONAL_HEADER.ImageBase

    # ---------- 地址换算 ----------

    def off_of(self, va):
        """VA → 文件偏移。不在任何节内返回 None。"""
        for s in self.pe.sections:
            start = self.base + s.VirtualAddress
            if start <= va < start + max(s.Misc_VirtualSize, s.SizeOfRawData):
                delta = va - start
                if delta >= s.SizeOfRawData:
                    return None          # 落在虚拟填充区，磁盘上没有对应字节
                return s.PointerToRawData + delta
        return None

    def va_of(self, off):
        """文件偏移 → VA。不在任何节的 raw 区返回 None。"""
        for s in self.pe.sections:
            end = s.PointerToRawData + s.SizeOfRawData
            if s.PointerToRawData <= off < end:
                return self.base + s.VirtualAddress + (off - s.PointerToRawData)
        return None

    def section_of(self, va):
        """VA 所属节名。"""
        for s in self.pe.sections:
            start = self.base + s.VirtualAddress
            if start <= va < start + max(s.Misc_VirtualSize, s.SizeOfRawData):
                return s.Name.decode(errors="replace").rstrip("\0")
        return None

    # ---------- 数据读取 ----------

    def bytes_at_va(self, va, n):
        off = self.off_of(va)
        if off is None:
            return None
        return self.data[off:off + n]

    def string_at_va(self, va):
        """读以 NUL 结尾的串（返回 bytes，不猜编码）。"""
        off = self.off_of(va)
        if off is None:
            return None
        end = self.data.find(b"\0", off)
        return self.data[off:end if end >= 0 else len(self.data)]

    def u32_at_va(self, va):
        b = self.bytes_at_va(va, 4)
        return struct.unpack("<I", b)[0] if b else None

    # ---------- 导入表 ----------

    def imports(self):
        """{IAT 地址: 'DLL!函数名'}。"""
        out = {}
        for entry in getattr(self.pe, "DIRECTORY_ENTRY_IMPORT", []):
            dll = entry.dll.decode(errors="replace")
            for imp in entry.imports:
                name = imp.name.decode(errors="replace") if imp.name else f"ord{imp.ordinal}"
                out[imp.address] = f"{dll}!{name}"
        return out

    def imports_named(self, *keys):
        """按子串过滤导入，返回 {IAT: 'DLL!名'}。"""
        return {a: n for a, n in self.imports().items()
                if any(k.lower() in n.lower() for k in keys)}

    # ---------- 交叉引用 ----------

    def callers_of(self, target_va, text_range=(0x400, None)):
        """直接 `call rel32` 到 target 的位置（返回指令地址列表）。"""
        lo, hi = text_range
        if hi is None:
            hi = len(self.data)
        out = []
        for m in re.finditer(b"\xe8", self.data[lo:hi]):
            i = lo + m.start()
            if i + 5 > len(self.data):
                break
            va = self.va_of(i)
            if va is None:
                continue
            rel = int.from_bytes(self.data[i + 1:i + 5], "little", signed=True)
            if va + 5 + rel == target_va:
                out.append(va)
        return out

    def iat_callers(self, iat_va):
        """`call dword ptr [iat]`（FF 15 xx xx xx xx）的位置。"""
        pat = b"\xff\x15" + iat_va.to_bytes(4, "little")
        return [v for v in (self.va_of(m.start()) for m in re.finditer(re.escape(pat), self.data))
                if v is not None]

    def imm32_refs(self, target_va):
        """`push imm32` / `mov eax, imm32` 形式对 target 的引用位置。"""
        out = []
        for opcode in (b"\x68", b"\xb8"):
            pat = opcode + target_va.to_bytes(4, "little")
            for m in re.finditer(re.escape(pat), self.data):
                v = self.va_of(m.start())
                if v is not None:
                    out.append(v)
        return sorted(out)

    def disp_refs(self, disp):
        """搜索任意 `[reg + disp]` 的 disp 常量（4 字节小端）。

        用于找「访问某个对象偏移」的指令 —— 注意会有巧合命中，
        必须再反汇编确认上下文。
        """
        pat = disp.to_bytes(4, "little")
        return [v for v in (self.va_of(m.start()) for m in re.finditer(re.escape(pat), self.data))
                if v is not None]

    # ---------- 节信息 ----------

    def sections(self):
        """[(名, VA, VirtualSize, SizeOfRawData, 尾部 padding)]。"""
        out = []
        for s in self.pe.sections:
            out.append((
                s.Name.decode(errors="replace").rstrip("\0"),
                self.base + s.VirtualAddress,
                s.Misc_VirtualSize,
                s.SizeOfRawData,
                s.SizeOfRawData - s.Misc_VirtualSize,
            ))
        return out
