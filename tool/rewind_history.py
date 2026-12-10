"""引擎适配参考：接收原生序列化结果，按稳定编号或历史行重组快照。"""
from collections import OrderedDict


class RewindHistory:
    """单线程调用；budget 限制去重后的快照数据和每个点的索引估算。"""

    def __init__(self, budget=32 << 20):
        if budget <= 0:
            raise ValueError("budget must be positive")
        self.budget = budget
        self.blocks = {}  # bytes -> [canonical bytes, reference count]
        self.points = OrderedDict()
        self.rows = [None] * 100
        self.serial = 0
        self.used = 0

    def clear_row(self, row):
        if not 0 <= row < len(self.rows):
            raise ValueError("invalid history row")
        self.rows[row] = None

    def capture(self, row, snapshot):
        self.clear_row(row)
        if not snapshot or len(snapshot) > self.budget:
            return None
        layout = []
        for pos in range(0, len(snapshot), 4096):
            chunk = bytes(snapshot[pos:pos + 4096])
            block = self.blocks.get(chunk)
            if block is None:
                block = self.blocks[chunk] = [chunk, 0]
                self.used += len(chunk)
            block[1] += 1
            layout.append(block[0])
        self.serial += 1
        self.points[self.serial] = layout
        self.used += 64 + 8 * len(layout)
        self.rows[row] = self.serial
        while self.used > self.budget:
            self._discard(next(iter(self.points)))
        return self.rows[row]

    def _discard(self, tag):
        layout = self.points.pop(tag)
        self.used -= 64 + 8 * len(layout)
        for chunk in layout:
            block = self.blocks[chunk]
            block[1] -= 1
            if not block[1]:
                del self.blocks[chunk]
                self.used -= len(chunk)
        for row, bound in enumerate(self.rows):
            if bound == tag:
                self.rows[row] = None

    def selected(self, current, age):
        if not 0 <= current < 100 or not 0 <= age < 100:
            return None
        return self.rows[(current - age) % 100]

    def restore_bytes(self, tag):
        layout = self.points.get(tag)
        return b"".join(layout) if layout is not None else None

    def load_completed(self, tag):
        if tag not in self.points:
            raise ValueError("unknown checkpoint")
        while next(reversed(self.points)) != tag:
            self._discard(next(reversed(self.points)))
