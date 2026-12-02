"""重排 FVP 归档的名字表，使其按 Windows `lstrcmpiA` 升序。

为什么需要
----------
引擎按名字二分查找归档条目（`doc/03` §4.5）。二分要求名字表有序，而排序规则是
`lstrcmpiA` —— 「当前 ANSI 代码页 + 大小写不敏感」。

中文系统下代码页是 CP936，SJIS 字节序列在 CP936 下会被拆成不同的字符，
排序结果和「字节序」「CP932 序」都不一样。实测 `graph_bs.bin` 原生
在 `lstrcmpiA` 下完全无序，608 个名字只有 8 个能二分命中。

因此排序键必须是**真实调用 `kernel32!lstrcmpiA`**，不能自己近似。

改什么、不改什么
----------------
- 改：条目表的 `name_off` 字段、名字表的内容顺序
- 不改：`data_off` / `data_size`、数据区、文件大小
- 因此这个操作是等长替换，对已下载的补丁包也安全

用法
----
    python script/sort_pack_names.py <源归档> [输出路径]

    # 就地覆写（先自动备份为 .orig）
    python script/sort_pack_names.py graph_bs.bin --inplace

    # 只检查是否有序，不改文件
    python script/sort_pack_names.py graph_bs.bin --check
"""

import ctypes
import functools
import os
import shutil
import struct
import sys

k32 = ctypes.windll.kernel32
k32.lstrcmpiA.restype = ctypes.c_int
k32.lstrcmpiA.argtypes = [ctypes.c_char_p, ctypes.c_char_p]


def parse(path):
    """返回 (data, count, namesz, names_begin, entries)。

    entries 为 [(name_off, data_off, data_size, raw_name)]。
    """
    with open(path, 'rb') as f:
        d = f.read()
    cnt, namesz = struct.unpack_from('<II', d, 0)
    begin = 8 + cnt * 12
    blob = d[begin:begin + namesz]
    ents = []
    for i in range(cnt):
        no, do, ds = struct.unpack_from('<III', d, 8 + i * 12)
        e = blob.find(b'\x00', no)
        if e < 0:
            raise SystemExit('名字表越界 @%d（name_off=%d）' % (i, no))
        ents.append((no, do, ds, blob[no:e]))
    return d, cnt, namesz, begin, ents


def is_sorted(ents):
    for i in range(len(ents) - 1):
        if k32.lstrcmpiA(ents[i][3], ents[i + 1][3]) > 0:
            return False
    return True


def binsearch_hits(ents):
    """逐个名字做二分查找，返回命中数。"""
    def find(t):
        lo, hi = 0, len(ents) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            c = k32.lstrcmpiA(ents[mid][3], t)
            if c == 0:
                return mid
            if c > 0:
                hi = mid - 1
            else:
                lo = mid + 1
        return -1

    return sum(1 for e in ents if find(e[3]) >= 0)


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    src = argv[0]
    if not os.path.isfile(src):
        print('文件不存在:', src)
        return 2
    check_only = '--check' in argv
    inplace = '--inplace' in argv
    dst = None
    for a in argv[1:]:
        if not a.startswith('--'):
            dst = a

    d, cnt, namesz, begin, ents = parse(src)
    print('%s: %d 条，名字表 %d 字节，文件 %d 字节' % (src, cnt, namesz, len(d)))

    ordered = is_sorted(ents)
    hits = binsearch_hits(ents)
    print('  lstrcmpiA 有序: %s' % ordered)
    print('  二分命中: %d / %d（%.1f%%）' % (hits, cnt, 100.0 * hits / cnt))

    if check_only:
        return 0 if ordered and hits == cnt else 1
    if ordered and hits == cnt:
        print('  已经满足二分前提，无需改动')
        return 0

    # 用真实 lstrcmpiA 排序
    order = sorted(range(cnt), key=functools.cmp_to_key(
        lambda i, j: k32.lstrcmpiA(ents[i][3], ents[j][3])))

    new_blob = bytearray()
    new_off = []
    for i in order:
        new_off.append(len(new_blob))
        new_blob += ents[i][3] + b'\x00'
    pad = namesz - len(new_blob)
    if pad < 0:
        print('  新名字表比原表长 %d 字节，无法等长替换' % (-pad))
        return 1
    new_blob += b'\x00' * pad

    out = bytearray(d)
    for pos, i in enumerate(order):
        _, do, ds, _ = ents[i]
        struct.pack_into('<III', out, 8 + pos * 12, new_off[pos], do, ds)
    out[begin:begin + namesz] = new_blob

    # 自检
    _, cnt2, ns2, _, e2 = parse_bytes(bytes(out))
    ok_order = is_sorted(e2)
    ok_hits = binsearch_hits(e2)
    assert len(out) == len(d), '文件大小变了'
    assert sorted((e[1], e[2]) for e in ents) == sorted((e[1], e[2]) for e in e2), \
        'data_off/size 集合变了'
    print('  重排后: 有序=%s  命中=%d/%d' % (ok_order, ok_hits, cnt2))
    if not (ok_order and ok_hits == cnt2):
        print('  重排后仍不满足前提，放弃写入')
        return 1

    if inplace:
        bak = src + '.orig'
        if not os.path.isfile(bak):
            shutil.copy2(src, bak)
            print('  原文件已备份到', bak)
        target = src
    else:
        target = dst or (os.path.splitext(src)[0] + '_sorted.bin')
    with open(target, 'wb') as f:
        f.write(out)
    print('  已写出', target)
    return 0


def parse_bytes(d):
    cnt, namesz = struct.unpack_from('<II', d, 0)
    begin = 8 + cnt * 12
    blob = d[begin:begin + namesz]
    ents = []
    for i in range(cnt):
        no, do, ds = struct.unpack_from('<III', d, 8 + i * 12)
        e = blob.find(b'\x00', no)
        ents.append((no, do, ds, blob[no:e]))
    return d, cnt, namesz, begin, ents


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
