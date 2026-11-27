"""反汇编辅助：统一用 capstone，并兜住它在 Windows 上的一个坑。

为什么要这层封装
----------------
capstone 的 Python 包在 Windows 上会 `join(os.getenv('CONDA_PREFIX'), "lib")`
去找原生库。激活环境或用 `mamba run -n <env> python` 时该变量存在，
但用 `python.exe` 的绝对路径直接调用时它是 `None`，于是 `import capstone` 直接抛：

    TypeError: expected str, bytes or os.PathLike object, not NoneType

这里在 import 之前把 `CONDA_PREFIX` 兜底设成当前解释器所在环境根目录，
所以无论怎么调用都能用，不必为了反汇编去切别的 conda 环境。

用法
----
    import sys; sys.path.insert(0, "tool")
    from disasm import disasm

    for addr, mnemonic, op_str in disasm(data, va, count=20):
        print(f"{addr:#010x}  {mnemonic:8} {op_str}")
"""

import os
import sys

if not os.environ.get("CONDA_PREFIX"):
    # sys.executable 形如 ...\envs\<env>\python.exe → 环境根目录
    os.environ["CONDA_PREFIX"] = os.path.dirname(os.path.abspath(sys.executable))

from capstone import (  # noqa: E402
    CS_ARCH_X86,
    CS_MODE_32,
    CS_MODE_64,
    Cs,
)

__all__ = ["CS_ARCH_X86", "CS_MODE_32", "CS_MODE_64", "Cs", "disasm"]


def disasm(data, va, count=None, mode=CS_MODE_32, arch=CS_ARCH_X86):
    """把字节流反汇编成 (address, mnemonic, op_str) 列表。

    count 限定最多返回多少条（None = 全部）。
    """
    md = Cs(arch, mode)
    out = []
    for ins in md.disasm(data, va):
        out.append((ins.address, ins.mnemonic, ins.op_str))
        if count is not None and len(out) >= count:
            break
    return out
