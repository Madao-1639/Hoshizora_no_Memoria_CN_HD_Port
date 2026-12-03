"""Windows 目录枚举：复现 HD 引擎的脚本选择顺序。

引擎用 `FindFirstFileA(目录 + pattern)` 取**第一个**匹配结果，且不调 `FindNextFileA`，
因此「谁排第一」直接决定加载哪个脚本。本工具用来离线验证这件事，不启动游戏。

用法：
    python tool/winsort.py <目录>
    python tool/winsort.py <目录> --pattern '*.hcb'

输出该目录下按引擎实际枚举顺序排列的匹配项，并标出引擎会取哪一个。
"""
import ctypes
import ctypes.wintypes as w
import os
import sys

k = ctypes.WinDLL('kernel32')
k.FindFirstFileA.restype = w.HANDLE
k.FindFirstFileA.argtypes = [w.LPCSTR, ctypes.POINTER(ctypes.c_byte)]
k.FindNextFileA.argtypes = [w.HANDLE, ctypes.POINTER(ctypes.c_byte)]
k.FindNextFileA.restype = w.BOOL
k.FindClose.argtypes = [w.HANDLE]
INVALID = w.HANDLE(-1).value


class WIN32_FIND_DATAA(ctypes.Structure):
    _fields_ = [('dwFileAttributes', w.DWORD), ('ftCreationTime', w.FILETIME),
                ('ftLastAccessTime', w.FILETIME), ('ftLastWriteTime', w.FILETIME),
                ('nFileSizeHigh', w.DWORD), ('nFileSizeLow', w.DWORD),
                ('dwReserved0', w.DWORD), ('dwReserved1', w.DWORD),
                ('cFileName', ctypes.c_char * 260),
                ('cAlternateFileName', ctypes.c_char * 14)]


def enum(directory, pattern='*.hcb'):
    """按 `FindFirstFileA`/`FindNextFileA` 的真实顺序返回匹配项。"""
    f = WIN32_FIND_DATAA()
    p = ctypes.cast(ctypes.byref(f), ctypes.POINTER(ctypes.c_byte))
    h = k.FindFirstFileA(os.path.join(directory, pattern).encode('mbcs'), p)
    if h == INVALID:
        return []
    out = []
    while True:
        out.append(f.cFileName.decode('mbcs'))
        if not k.FindNextFileA(h, p):
            break
    k.FindClose(h)
    return out


def main(argv):
    if not argv or argv[0] in ('-h', '--help'):
        print(__doc__)
        return 2
    directory = argv[0]
    pattern = argv[2] if len(argv) > 2 and argv[1] == '--pattern' else '*.hcb'
    if not os.path.isdir(directory):
        print('不是目录：%s' % directory)
        return 2

    names = enum(directory, pattern)
    if not names:
        print('目录内没有匹配 %s 的文件' % pattern)
        return 0

    print('目录: %s' % directory)
    print('pattern: %s' % pattern)
    print()
    for i, n in enumerate(names):
        print('  %2d  %s' % (i, n))
    print()
    print('引擎按 "%s" 只取第一个 => %s' % (pattern, names[0]))
    print()
    print('对照：引擎按 "*.hcb" 会取 => %s' % enum(directory, '*.hcb')[0])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
