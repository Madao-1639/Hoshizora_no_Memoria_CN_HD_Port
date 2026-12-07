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

    def _decode(self, p, end):
        """解析 p 处一条指令，返回 (op, 参数, 长度)。越界或未知 opcode 返回 None。"""
        if p < 0 or p + 1 > end:
            return None
        op = self.data[p]
        if op not in OPCODES:
            return None
        name, width = OPCODES[op]
        if width < 0:
            if p + 1 >= end:
                return None
            n = self.data[p + 1]
            if p + 2 + n > end:
                return None
            return op, bytes(self.data[p + 2:p + 2 + n]), 2 + n
        if p + 1 + width > end:
            return None
        return op, bytes(self.data[p + 1:p + 1 + width]), 1 + width

    def _trampoline(self, target):
        """识别「外移长句」这种 trampoline：`pushstring` 紧跟一条跳回 code 区的 `jmp`。

        见 `doc/02` §2.1。只认这一种两指令形态，不跟任何别的进附加区的跳转 ——
        回跳补丁的追加块里也有 `jmp` 指回代码区，那是**真实代码**，
        若一并跟进就会与代码区互相跳转成环。

        返回 (指令列表, 跳回目标)；形态不符返回 None。
        """
        first = self._decode(target, len(self.data))
        if first is None or first[0] != 0x0E:
            return None
        second = self._decode(target + first[2], len(self.data))
        if second is None or second[0] != 0x06 or second[2] != 5:
            return None
        back = struct.unpack("<I", second[1])[0]
        if not 4 <= back < self.code_size:
            return None
        return [(target, first[0], first[1]),
                (target + first[2], second[0], second[1])], back

    def iter_ops(self):
        """线性扫描 code 区，遇到「外移长句」的 `jmp` 就跟进去（trampoline）。

        见 `doc/02` §2.1：本作的简体中文脚本有 4306 处「长句外移到附加区」，
        原地残留旧字符串字节，纯线性扫描会在 `0x113F` 撞到未知 opcode。

        只跟进 `pushstring + jmp 回代码区` 两指令形态（见 `_trampoline`），
        因此附加区里的真实代码（例如文本回跳补丁的追加块）不会被误当成外移长句，
        扫描也不会与代码区互相跳转成环。追加块本身由 `trailer_ops()` 遍历。

        未知 opcode 处前移 1 字节继续，跳过的位置记在 ``self.stray_bytes``。
        """
        p = 4
        end = self.code_size
        stray, external = [], set()
        while p < end:
            got = self._decode(p, end)
            if got is None:
                stray.append(p)
                p += 1
                continue
            op, arg, step = got
            if op == 0x06 and step == 5:
                target = struct.unpack("<I", arg)[0]
                if self.header_end <= target < len(self.data):
                    followed = self._trampoline(target)
                    if followed is not None:
                        ops, back = followed
                        for q, o, a in ops:
                            yield q, o, a
                        p = back
                        continue
                    external.add(target)
            yield p, op, arg
            p += step
        self.stray_bytes = stray
        self.external_targets = external

    def trailer_ops(self):
        """遍历附加区里的真实代码（文本回跳补丁的追加块等）。

        起点取 `iter_ops()` 记录的、**不是**外移长句的最早外部跳转目标 ——
        在打了回跳补丁的脚本里那就是追加块的入口。没有这种跳转时返回空列表，
        调用方据此判断「这份脚本没有追加代码」。

        返回 [(offset, opcode, 参数)]；扫描途中的未知 opcode 记在 ``self.stray_trailer``。
        """
        # 排除「外移长句」形态：本作官方脚本的最后一条 trampoline 在文件末尾
        # 被截掉了 jmp 的最后一个字节，形态判定会失败，但它是字符串不是代码。
        targets = {t for t in getattr(self, "external_targets", set())
                   if (self._decode(t, len(self.data)) or (None,))[0] != 0x0E}
        if not targets:
            return []
        p, out, stray = min(targets), [], []
        while p < len(self.data):
            got = self._decode(p, len(self.data))
            if got is None:
                stray.append(p)
                p += 1
                continue
            out.append((p, got[0], got[1]))
            p += got[2]
        self.stray_trailer = stray
        return out

    def verify_roundtrip(self):
        """把扫描出的指令逐条重编码，必须与原始 code 区（从 4 起）逐字节相同。

        前 4 字节是 code_size 本身，不属于指令流。
        只有无 trampoline 的脚本（官方 EN / CN SD）才可能整体一致；
        带附加区的脚本请改用 `coverage()`。
        """
        out = bytearray()
        for off, op, arg in self.iter_ops():
            out.append(op)
            if op == 0x0E:
                # pushstring 的 payload 是「长度字节 + 内容」，iter_ops 只给出内容
                out.append(len(arg))
            out += arg
        return bytes(out) == bytes(self.data[4:self.code_size])

    def coverage(self):
        """跟随 trampoline 扫描后的 code 区覆盖情况。

        返回 dict：
            covered  被指令覆盖的字节数
            total    code 区字节数（`code_size - 4`）
            gaps     未被覆盖的区间列表 [(start, end)]

        官方两份脚本 gaps 为空。本作的简体中文脚本有 4306 处「长句外移到附加区」，
        原地残留的旧字符串字节不再是任何指令的起点，于是留下 4306 个空洞 ——
        这是脚本本身的结构，不是扫描失败。`stray` 是「未知 opcode 被前移 1 字节
        跳过」的位置，它们全部落在 code 区末尾那个空洞里（49 字节，真实非指令尾巴）。
        """
        spans = []
        for off, op, arg in self.iter_ops():
            if off >= self.code_size:
                continue
            step = 2 + len(arg) if op == 0x0E else 1 + OPCODES[op][1]
            spans.append((off, min(off + step, self.code_size)))
        spans.sort()
        covered, cursor, gaps = 0, 4, []
        for a, b in spans:
            if b <= cursor:
                continue
            if a > cursor:
                gaps.append((cursor, a))
            covered += b - max(a, cursor)
            cursor = max(cursor, b)
        if cursor < self.code_size:
            gaps.append((cursor, self.code_size))
        return {"covered": covered, "total": self.code_size - 4,
                "gaps": gaps, "stray": list(getattr(self, "stray_bytes", []))}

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
