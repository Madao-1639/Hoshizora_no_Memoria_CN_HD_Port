"""FVP `.hcb` 脚本容器：解析 / 线性扫指令 / 字符串槽定位。

结论依据（见 doc/02-hcb-format.md）：
    文件 = [u32 code_size][code: 0x04 .. code_size][header: code_size .. EOF]
    header = u32 entry_offset
             + 6 字节未知（两版取值不同，按原样保留）
             + pascal 字符串（工程标题，单字节长度）
             + u16 系统导入函数个数 + 每项 pascal 字符串
             + u16 0x0000 终止符

所有写操作都是**原位改字节**，不重排、不重算偏移。
"""

import struct

# opcode -> (名字, 参数宽度字节数)。0x0E 是变长字符串，单独处理。
# 参数宽度 0 表示无参数。
OPCODES = {
    0x00: ("nop", 0),
    0x01: ("initstack", 2),
    0x02: ("call", 4),
    0x03: ("syscall", 2),
    0x04: ("ret", 0),
    0x05: ("ret2", 0),
    0x06: ("jmp", 4),
    0x07: ("jmpcond", 4),
    0x08: ("push_nil", 0),
    0x09: ("push_true", 0),
    0x0A: ("pushint32", 4),
    0x0B: ("pushint16", 2),
    0x0C: ("pushint8", 1),
    0x0D: ("pushfloat", 4),
    0x0E: ("pushstring", -1),
    0x0F: ("pushglobal", 2),
    0x10: ("pushstack", 1),
    0x11: ("op11", 2),
    0x12: ("op12", 1),
    0x13: ("pushtop", 0),
    0x14: ("pushtemp", 0),
    0x15: ("popglobal", 2),
    0x16: ("copystack", 1),
    0x17: ("op17", 2),
    0x18: ("op18", 1),
    0x19: ("neg", 0),
    0x1A: ("add", 0),
    0x1B: ("sub", 0),
    0x1C: ("mul", 0),
    0x1D: ("div", 0),
    0x1E: ("mod", 0),
    0x1F: ("test", 0),
    0x20: ("logand", 0),
    0x21: ("logor", 0),
    0x22: ("eq", 0),
    0x23: ("neq", 0),
    0x24: ("gt", 0),
    0x25: ("le", 0),
    0x26: ("lt", 0),
    0x27: ("ge", 0),
}


class HcbFormatError(Exception):
    pass


class Hcb:
    """`.hcb` 容器。`data` 是整份文件的可变字节串。"""

    def __init__(self, data):
        self.data = bytearray(data)
        self.code_size = struct.unpack_from("<I", self.data, 0)[0]
        if not 0x10 < self.code_size <= len(self.data):
            raise HcbFormatError(f"code_size 越界: {self.code_size:#x} (文件 {len(self.data):#x})")
        self._parse_header()

    @classmethod
    def from_file(cls, path):
        with open(path, "rb") as f:
            return cls(f.read())

    def _parse_header(self):
        p = self.code_size
        self.entry = struct.unpack_from("<I", self.data, p)[0]
        p += 4
        self.unknown6 = bytes(self.data[p:p + 6])
        p += 6
        n = self.data[p]
        self.title = bytes(self.data[p + 1:p + 1 + n])
        p += 1 + n
        count = struct.unpack_from("<H", self.data, p)[0]
        p += 2
        self.imports = []
        for _ in range(count):
            ln = self.data[p + 1]
            self.imports.append(bytes(self.data[p + 2:p + 2 + ln]).rstrip(b"\0").decode("ascii"))
            p += 2 + ln
        self.import_terminator = struct.unpack_from("<H", self.data, p)[0]
        p += 2
        self.header_end = p
        # header 之后若还有字节，说明该 hcb 追加了额外数据（见 doc/02 §2.1）
        self.extra = bytes(self.data[p:])

    # ---------- 指令 ----------

    def iter_ops(self):
        """线性扫描 code 区，逐条产出 (offset, opcode, 参数原始字节或字符串)。"""
        p = 4
        end = self.code_size
        while p < end:
            op = self.data[p]
            if op not in OPCODES:
                raise HcbFormatError(f"未知 opcode {op:#04x} @ {p:#x}")
            name, width = OPCODES[op]
            if width < 0:
                n = self.data[p + 1]
                yield p, op, bytes(self.data[p + 2:p + 2 + n])
                step = 2 + n
            else:
                yield p, op, bytes(self.data[p + 1:p + 1 + width])
                step = 1 + width
            p += step
        if p != end:
            raise HcbFormatError(f"线性扫描未对齐: 停在 {p:#x}，code_end={end:#x}")

    def verify_roundtrip(self):
        """把扫描出的指令逐条重编码，必须与原始 code 区（从 4 起）逐字节相同。

        前 4 字节是 code_size 本身，不属于指令流。
        """
        out = bytearray()
        for off, op, arg in self.iter_ops():
            out.append(op)
            if op == 0x0E:
                # pushstring 的 payload 是「长度字节 + 内容」，iter_ops 只给出内容
                out.append(len(arg))
            out += arg
        return bytes(out) == bytes(self.data[4:self.code_size])

    def strings(self):
        """所有 pushstring 的位置与内容。"""
        return [(off, arg) for off, op, arg in self.iter_ops() if op == 0x0E]

    def syscalls(self):
        """所有 syscall 的位置与函数名。"""
        out = []
        for off, op, arg in self.iter_ops():
            if op == 0x03:
                idx = struct.unpack("<H", arg)[0]
                out.append((off, idx, self.imports[idx] if idx < len(self.imports) else None))
        return out

    def calls(self):
        """所有 call 的位置与目标文件偏移。"""
        out = []
        for off, op, arg in self.iter_ops():
            if op == 0x02:
                out.append((off, struct.unpack("<I", arg)[0]))
        return out

    def function_starts(self):
        return [off for off, op, _ in self.iter_ops() if op == 0x01]

    # ---------- 写 ----------

    def set_string(self, offset, text_bytes, encoding="cp932"):
        """把 offset 处的 pushstring 换成 text_bytes，长度可任意（会改变后续偏移）。

        警告：改变长度会让所有 jmp/jmpcond/call 的绝对偏移失效。
        只在无跳转跨越该点时安全；本项目优先使用**等长替换**（见 replace_string_same_len）。
        """
        if isinstance(text_bytes, str):
            text_bytes = text_bytes.encode(encoding)
        if self.data[offset] != 0x0E:
            raise HcbFormatError(f"{offset:#x} 不是 pushstring")
        old_len = self.data[offset + 1]
        old = bytes(self.data[offset:offset + 2 + old_len])
        new = bytes([0x0E, len(text_bytes)]) + text_bytes
        delta = len(new) - len(old)
        self.data[offset:offset + len(old)] = new
        self.code_size += delta
        struct.pack_into("<I", self.data, 0, self.code_size)
        self._rebase_after(offset + len(old), delta)
        self._parse_header()

    def _rebase_after(self, pos, delta):
        """把文件中 pos 之后（含）的所有绝对偏移引用加上 delta。

        无法区分“偏移”与“恰好等于某个值的整数”，因此仅在显式调用时使用，
        并且调用方必须随后用 verify_roundtrip + 结构自检确认。
        """
        raise NotImplementedError("长度变化的重定位需要按指令类型逐个改写，见 doc/02-hcb-format.md")

    def save(self, path):
        with open(path, "wb") as f:
            f.write(self.data)


def describe(path):
    h = Hcb.from_file(path)
    print(f"{path}")
    print(f"  size       {len(h.data):,}")
    print(f"  code_size  {h.code_size:#x}  ({h.code_size:,})")
    print(f"  entry      {h.entry:#x}")
    print(f"  unknown6   {h.unknown6.hex()}")
    print(f"  title      {h.title!r}")
    print(f"  imports    {len(h.imports)}")
    print(f"  header_end {h.header_end:#x}   extra {len(h.extra):,} B")
    print(f"  线性扫描对齐 + 往返一致: {h.verify_roundtrip()}")
    return h


if __name__ == "__main__":
    import sys

    for a in sys.argv[1:]:
        describe(a)
