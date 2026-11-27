"""可复跑的稳定性验收：启动补丁版引擎，连续推进 N 次，记录每次弹窗原文。

用途：给「过序章不崩、不报资源缺失」提供可复跑的证据文件
（审计不接受只有口头的「400 次 0 弹窗」，必须有留存记录）。

用法：
    python script/soak_test.py            # 默认 400 次，日志写 resource/evidence/
    python script/soak_test.py 150        # 指定次数

退出码：0 = 全程无弹窗且进程存活；1 = 出现弹窗 / 秒退 / 进程退出。
"""
import ctypes
import ctypes.wintypes as w
import datetime
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

EVID = os.path.join(HERE, "resource", "evidence")
GAME = paths.GAME_DIR
u = ctypes.WinDLL("user32")
CB = ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)

IGNORE_CLASS = ("HS_MAIN", "MSCTFIME", "IME")


def killall():
    for n in ("Memoria.exe", "HoshiMemo_HD.exe"):
        subprocess.run(["taskkill", "/F", "/IM", n], capture_output=True)
    time.sleep(2)


def winsof(pid):
    out = []

    def cb(h, l):
        q = w.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(q))
        if q.value == pid:
            c = ctypes.create_unicode_buffer(256)
            u.GetClassNameW(h, c, 256)
            out.append((h, c.value))
        return True

    u.EnumWindows(CB(cb), 0)
    return out


def child_texts(hwnd):
    """读出弹窗里所有子控件的文本（含按钮）。"""
    out = []

    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 2)
        u.GetWindowTextW(h, b, n + 2)
        if b.value.strip():
            c = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(h, c, 128)
            out.append({"class": c.value, "text": b.value})
        return True

    u.EnumChildWindows(hwnd, CB(cb), 0)
    return out


def to_sjis(text):
    """中文系统会把 SJIS 显示成 GBK 乱码，这里还原成引擎原文。"""
    try:
        return text.encode("gbk", "replace").decode("cp932", "replace")
    except Exception:
        return text


def main(argv):
    n = int(argv[1]) if len(argv) > 1 else 400
    os.makedirs(EVID, exist_ok=True)

    killall()
    p = subprocess.Popen([os.path.join(GAME, "Memoria.exe")], cwd=GAME)
    time.sleep(22)
    if p.poll() is not None:
        print(f"秒退 rc={p.returncode}（多半是残留进程持锁，见 doc/04）")
        return 1

    mains = [x for x in winsof(p.pid) if x[1].startswith("HS_MAIN")]
    if not mains:
        print("找不到 HS_MAIN 主窗口")
        return 1
    hwnd = mains[0][0]
    u.MoveWindow(hwnd, 0, 0, 1936, 1119, True)
    u.ShowWindow(hwnd, 9)
    u.SetForegroundWindow(hwnd)
    time.sleep(3)

    cr = w.RECT()
    u.GetClientRect(hwnd, ctypes.byref(cr))
    org = w.POINT(0, 0)
    u.ClientToScreen(hwnd, ctypes.byref(org))
    CW, CH = cr.right, cr.bottom
    print(f"客户区 {CW}x{CH}；计划推进 {n} 次")

    def click(cx, cy, wait=0.12):
        u.SetCursorPos(org.x + cx, org.y + cy)
        time.sleep(0.04)
        u.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.03)
        u.mouse_event(4, 0, 0, 0, 0)
        time.sleep(wait)

    click(CW // 2, int(CH * 0.547), 10)   # GAME START

    dialogs = []
    for i in range(1, n + 1):
        click(CW // 2, int(CH * 0.88))
        if i % 3 == 0:
            extra = [x for x in winsof(p.pid) if not x[1].startswith(IGNORE_CLASS)]
            if extra:
                h, cls = extra[0]
                kids = child_texts(h)
                dialogs.append({
                    "click": i,
                    "class": cls,
                    "texts": [to_sjis(k["text"]) for k in kids],
                })
                for hh, _ in extra:
                    u.PostMessageW(hh, 0x0010, 0, 0)
                time.sleep(0.4)
                break
        if p.poll() is not None:
            break

    alive = p.poll() is None
    killall()

    rec = {
        "when": datetime.datetime.now().isoformat(timespec="seconds"),
        "clicks_requested": n,
        "client_size": [CW, CH],
        "dialogs": dialogs,
        "process_alive_at_end": alive,
        "game_dir": "<游戏目录>",
    }
    out = os.path.join(EVID, "soak_last.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=2)

    print(f"弹窗 {len(dialogs)} 次；进程存活 {alive}")
    for d in dialogs[:3]:
        print(f"  #{d['click']}: {d['texts']}")
    print(f"记录 -> {os.path.relpath(out, HERE)}")

    ok = (not dialogs) and alive
    print("结论：" + ("通过（无弹窗、进程存活）" if ok else "失败"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
