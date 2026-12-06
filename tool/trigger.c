/* 星空的记忆 简中 HD 移植补丁 -- 零 DLL 触发器（Memoria.exe）
 *
 * 职责
 *   以挂起方式启动官方 HoshiMemo_HD.exe，在其入口代码执行之前改写 2 处
 *   硬编码立即数，使 HD 引擎按 GBK 处理文本；随后放行线程，由 HD 引擎接管。
 *
 * 为什么是触发器而不是替换 exe
 *   1. 官方 HoshiMemo_HD.exe 保持逐字节原样，随时可直接启动玩原版
 *   2. payload 只带一个几十 KB 的触发器，不必分发 625 KB 引擎副本
 *   3. 改的是官方常量，改完引擎走完全正常的代码路径：无 hook、无 DLL 注入
 *   4. 补丁点全部来自脚本生成的 trigger_patches.h，不在本文件硬编码
 *
 * 两处改动（RVA 相对 ImageBase，由构建脚本从文件偏移换算后写入头文件）
 *   0x4D0DF  文件 0x4C4DF  mov eax,0x3a4 -> 0x3a8   内部代码页 getter 932 -> 936
 *   0x2D22E  文件 0x2C62E  push 0x80  -> 0x86       CreateFontA charset -> GB2312
 *   前两处缺一不可，见 doc/03-engine-mechanics.md 3.2；刻意不动的 0x5b94d 也在那一节。
 *
 * 第四处（目录模式）
 *   0x5DBB4  文件 0x5C5B4  "*.hcb\0\0\0" -> "scn.hcb\0"   8 字节等长替换
 *   引擎靠 FindFirstFileA 取第一个匹配，且无 FindNextFileA。改成确切名后只命中 scn.hcb；
 *   直启官方 exe 时仍是 *.hcb，而 scn.hcb 排在 Hoshimemo_HD.hcb 之后，
 *   故直启走英文原版。见 doc/03 §2.4。
 *
 * 为什么是 32 位
 *   与目标 exe 同架构：不需要跨架构读 WOW64 PEB，也不依赖任何 64 位系统组件。
 *   官方 HoshiMemo_HD.exe 是 i386（PE32），本触发器同样是 i386。
 *   构建用 msvcrt 版工具链（非 ucrt）：msvcrt 从 Windows 95 起就有，
 *   ucrt 要 Win10 自带的 Universal CRT，会抬高老系统的门槛。
 *
 * 基址的取得方式
 *   同架构（32→32）不等于同基址：触发器是 Memoria.exe、目标是 HoshiMemo_HD.exe，
 *   是两个不同映像。因此仍要问子进程要它的 PEB 基址：
 *   NtQueryInformationProcess(ProcessBasicInformation) 拿子进程 32 位 PEB，
 *   再从 PEB+0x08 读 ImageBaseAddress。不依赖"没有 ASLR"这类隐含前提。
 *   （不用 ProcessWow64Information：那是 64 位进程取 32 位子进程 PEB 时用的。）
 *
 * 存活策略
 *   默认        放行后立即退出。Steam 沿进程链跟踪到子进程，父进程驻留无收益
 *   --wait      等子进程退出后再退出，供排查「谁先退出」这类问题时使用
 *   --selftest  打完补丁后 4 秒杀掉子进程，弹窗回显结果，用于安装后自检
 *
 * 失败处理
 *   任何一处 before 值不匹配（版本不符 / 已被别的补丁改过）都立即中止并弹窗，
 *   绝不"改一半继续跑"—— 那样只会得到满屏 '?'，比明确报错更难排查。
 *   诊断日志写 %TEMP%\HoshiMemoTrigger.log。
 *
 * 构建：python script/build_trigger.py
 */

#include <windows.h>
#include <stdio.h>
#include <stdarg.h>

#include "trigger_patches.h"

#define LOG_MAX 4096

static char g_log[LOG_MAX];
static int  g_loglen;

static void tlog(const char *fmt, ...){
    va_list ap;
    int room = LOG_MAX - g_loglen - 1;
    if (room <= 0) {
        return;
    }
    va_start(ap, fmt);
    g_loglen += vsnprintf(g_log + g_loglen, (size_t)room, fmt, ap);
    va_end(ap);
    if (g_loglen < 0) {
        g_loglen = 0;
    }
}

/* 把最多 8 字节转成十六进制字符串，仅供日志。
 * 用轮转 buffer，允许一次 tlog 里出现多个 hexpeek 调用。 */
static const char *hexpeek(const BYTE *b, int len)
{
    static char buf[4][24];
    static int  slot;
    char *o = buf[slot];
    int i, n = len > 8 ? 8 : len;

    slot = (slot + 1) & 3;
    o[0] = 0;
    for (i = 0; i < n; i++) {
        wsprintfA(o + i * 2, "%02X", b[i]);
    }
    return o;
}

/* 日志落盘，便于事后排查；同时输出到调试器。失败不影响主流程。 */
static void log_flush(void)
{
    char path[MAX_PATH];
    DWORD n = GetTempPathA(MAX_PATH, path);
    if (n == 0 || n > MAX_PATH - 32) {
        return;
    }
    lstrcatA(path, "HoshiMemoTrigger.log");
    HANDLE h = CreateFileA(path, GENERIC_WRITE, FILE_SHARE_READ, NULL,
                           CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        return;
    }
    DWORD written = 0;
    WriteFile(h, g_log, (DWORD)g_loglen, &written, NULL);
    CloseHandle(h);
    OutputDebugStringA(g_log);
}

/* 取自身所在目录（含尾部反斜杠）。补丁必须装在游戏目录，因此它同时也是游戏目录。 */
static BOOL self_dir(WCHAR *out, DWORD cch)
{
    DWORD n = GetModuleFileNameW(NULL, out, cch);
    if (n == 0 || n >= cch) {
        return FALSE;
    }
    WCHAR *slash = wcsrchr(out, (WCHAR)0x5C);
    if (slash == NULL) {
        return FALSE;
    }
    slash[1] = 0;
    return TRUE;
}

/* 取子进程主模块基址。

   注意：不能用自己的 GetModuleHandleW(NULL)。触发器是 Memoria.exe、目标是
   HoshiMemo_HD.exe，是两个不同映像，基址不同（实测得到自己的 0x6d0000 而
   不是对子的 0x400000，ReadProcessMemory 报 err=299 ERROR_PARTIAL_COPY）。

   同架构（32→32）时用 NtQueryInformationProcess(ProcessBasicInformation) 直接
   拿子进程 32 位 PEB 地址，再从 PEB+0x08 读 ImageBaseAddress。
   这里不用 ProcessWow64Information：那是在 64 位进程里取 32 位子进程 PEB 用的。 */
typedef LONG (NTAPI *PNtQueryInformationProcess)(HANDLE, ULONG, PVOID, ULONG, PULONG);

/* 32 位 PROCESS_BASIC_INFORMATION */
typedef struct {
    LONG      ExitStatus;
    ULONG_PTR PebBaseAddress;
    ULONG_PTR AffinityMask;
    LONG      BasePriority;
    ULONG_PTR UniqueProcessId;
    ULONG_PTR InheritedFromUniqueProcessId;
} PBI32;

static ULONG_PTR child_image_base(HANDLE proc)
{
    PNtQueryInformationProcess q;
    PBI32  pbi;
    ULONG  ret = 0;
    LONG   st;
    ULONG_PTR base = 0;
    SIZE_T got = 0;

    /* GetProcAddress 返回 FARPROC，需显式转成目标签名；
     * 用中间 void* 转换避开 GCC 的 -Wcast-function-type 警告。 */
    q = (PNtQueryInformationProcess)(void *)
        GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "NtQueryInformationProcess");
    if (q == NULL) {
        tlog("FATAL  NtQueryInformationProcess not found\r\n");
        return 0;
    }

    ZeroMemory(&pbi, sizeof(pbi));
    /* ProcessBasicInformation = 0 */
    st = q(proc, 0, &pbi, (ULONG)sizeof(pbi), &ret);
    if (st != 0 || pbi.PebBaseAddress == 0) {
        tlog("FATAL  ProcessBasicInformation failed st=%ld peb=%p\r\n",
             st, (void *)pbi.PebBaseAddress);
        return 0;
    }

    /* 32 位 PEB 的 ImageBaseAddress 在偏移 0x08 */
    if (!ReadProcessMemory(proc, (LPCVOID)(pbi.PebBaseAddress + 8),
                           &base, sizeof(base), &got)
        || got != sizeof(base) || base == 0) {
        tlog("FATAL  read ImageBaseAddress failed peb=%p got=%llu err=%lu\r\n",
             (void *)pbi.PebBaseAddress, (unsigned long long)got, GetLastError());
        return 0;
    }
    return base;
}

/* 施加全部补丁点。返回 1 = 全部成功。 */
static int apply_patches(HANDLE proc, ULONG_PTR base)
{
    int i, ok = 1;

    tlog("info   image base = %p\r\n", (void *)base);

    for (i = 0; i < NPATCH; i++) {
        const TriggerPatch *p = &PATCH_TABLE[i];
        BYTE *addr = (BYTE *)(base + p->rva);
        BYTE before[32], after[32];
        DWORD oldprot = 0, tmp = 0;
        SIZE_T n = 0;
        BOOL w;
        int match = 1, j;

        if (p->len <= 0 || p->len > (int)sizeof(before)) {
            tlog("FAIL   %08lX %-40s bad len=%d\r\n",
                 (unsigned long)p->rva, p->desc, p->len);
            ok = 0;
            continue;
        }
        if (!ReadProcessMemory(proc, addr, before, (SIZE_T)p->len, &n) || n != (SIZE_T)p->len) {
            tlog("FAIL   %08lX %-40s read failed (err=%lu)\r\n",
                 (unsigned long)p->rva, p->desc, GetLastError());
            ok = 0;
            continue;
        }
        for (j = 0; j < p->len; j++) {
            if (before[j] != p->expect[j]) {
                match = 0;
            }
        }
        if (!match) {
            /* 版本不符或已被改过：直接放弃，不做部分修改 */
            tlog("FAIL   %08lX %-40s expect=%s actual=%s\r\n",
                 (unsigned long)p->rva, p->desc,
                 hexpeek(p->expect, p->len), hexpeek(before, p->len));
            ok = 0;
            continue;
        }

        if (!VirtualProtectEx(proc, addr, (SIZE_T)p->len, PAGE_EXECUTE_READWRITE, &oldprot)) {
            tlog("FAIL   %08lX %-40s VirtualProtectEx failed (err=%lu)\r\n",
                 (unsigned long)p->rva, p->desc, GetLastError());
            ok = 0;
            continue;
        }
        w = WriteProcessMemory(proc, addr, p->patch, (SIZE_T)p->len, &n);
        VirtualProtectEx(proc, addr, (SIZE_T)p->len, oldprot, &tmp);
        ReadProcessMemory(proc, addr, after, (SIZE_T)p->len, &n);

        if (!w || n != (SIZE_T)p->len || memcmp(after, p->patch, (size_t)p->len) != 0) {
            tlog("FAIL   %08lX %-40s write=%d err=%lu\r\n",
                 (unsigned long)p->rva, p->desc, w, GetLastError());
            ok = 0;
            continue;
        }
        tlog("OK     %08lX %-40s %s -> %s\r\n",
             (unsigned long)p->rva, p->desc,
             hexpeek(p->expect, p->len), hexpeek(p->patch, p->len));
    }

    /* 常量数据：写进节内零填充区。构建期已校验该区全零，这里再核一次，
     * 免得将来换了引擎版本后悄悄覆盖掉已有数据。 */
    for (i = 0; i < NDATA; i++) {
        const TriggerData *d = &DATA_TABLE[i];
        BYTE *addr = (BYTE *)(base + d->rva);
        BYTE before[64];
        SIZE_T n = 0;
        DWORD oldprot = 0, tmp = 0;
        int j, clean = 1;

        if (d->len <= 0 || d->len > (int)sizeof(before)) {
            tlog("FAIL   %08lX %-40s bad data len=%d\r\n",
                 (unsigned long)d->rva, d->desc, d->len);
            ok = 0;
            continue;
        }
        if (!ReadProcessMemory(proc, addr, before, (SIZE_T)d->len, &n)
            || n != (SIZE_T)d->len) {
            tlog("FAIL   %08lX %-40s read failed (err=%lu)\r\n",
                 (unsigned long)d->rva, d->desc, GetLastError());
            ok = 0;
            continue;
        }
        for (j = 0; j < d->len; j++) {
            if (before[j] != 0) {
                clean = 0;
            }
        }
        if (!clean) {
            tlog("FAIL   %08lX %-40s target not zero: %s\r\n",
                 (unsigned long)d->rva, d->desc, hexpeek(before, d->len));
            ok = 0;
            continue;
        }
        if (!VirtualProtectEx(proc, addr, (SIZE_T)d->len, PAGE_EXECUTE_READWRITE, &oldprot)) {
            tlog("FAIL   %08lX %-40s VirtualProtectEx err=%lu\r\n",
                 (unsigned long)d->rva, d->desc, GetLastError());
            ok = 0;
            continue;
        }
        WriteProcessMemory(proc, addr, d->blob, (SIZE_T)d->len, &n);
        VirtualProtectEx(proc, addr, (SIZE_T)d->len, oldprot, &tmp);
        tlog("OK     %08lX %-40s data %d B -> %s\r\n",
             (unsigned long)d->rva, d->desc, d->len, d->blob);
    }
    return ok;
}

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR lpCmdLine, int nShow)
{
    WCHAR  dir[MAX_PATH];
    WCHAR  target[MAX_PATH + 32];
    STARTUPINFOW        si;
    PROCESS_INFORMATION pi;
    ULONG_PTR base;
    int detach, selftest, ok;
    DWORD wait_rc;

    (void)hInst;
    (void)hPrev;
    (void)nShow;

    g_loglen = 0;
    tlog("%s %s\r\n", TRIGGER_NAME, TRIGGER_VERSION);

    /* 默认立即退出（与 Aoi_Tori 参考实现一致）。
     * 实测依据：Steam 的会话跟踪沿进程链跟到子进程，Game process removed 报的是
     * 子进程 PID；触发器提前退出不会让 Steam 判定游戏结束，详见 doc/03-engine-mechanics.md。
     * 因此没有必要让一个几十 KB 的进程在任务管理器里陪跑。
     *
     * --selftest 必须是独立模式：它需要在打完补丁后观察子进程，不能被 detach 提前返回。 */
    selftest = lpCmdLine != NULL && strstr(lpCmdLine, "--selftest") != NULL;
    detach   = !selftest
               && !(lpCmdLine != NULL && strstr(lpCmdLine, "--wait") != NULL);

    if (!self_dir(dir, MAX_PATH)) {
        tlog("FATAL  cannot resolve own directory\r\n");
        log_flush();
        MessageBoxA(NULL, "无法确定自身所在目录。", TRIGGER_NAME, MB_ICONERROR);
        return 2;
    }
    wsprintfW(target, L"%s" TARGET_EXE_W, dir);

    if (GetFileAttributesW(target) == INVALID_FILE_ATTRIBUTES) {
        tlog("FATAL  missing %ls (cwd=%ls)\r\n", target, dir);
        log_flush();
        MessageBoxA(NULL,
            "找不到官方的 " TARGET_EXE "。\n\n"
            "本补丁需要游戏目录内保留官方 HD 引擎原文件，请用 Steam\n"
            "「验证文件完整性」把它恢复后再启动。",
            TRIGGER_NAME, MB_ICONERROR);
        return 2;
    }

    ZeroMemory(&si, sizeof(si));
    si.cb          = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));

    tlog("info   launch %ls (suspended)\r\n", target);
    if (!CreateProcessW(target, NULL, NULL, NULL, FALSE,
                        CREATE_SUSPENDED, NULL, dir, &si, &pi)) {
        DWORD err = GetLastError();
        tlog("FATAL  CreateProcessW failed err=%lu\r\n", err);
        log_flush();
        {
            char msg[512];
            wsprintfA(msg,
                "启动 " TARGET_EXE " 失败（错误码 %lu）。\n\n"
                "请确认游戏目录内该文件完好，",
                err);
            MessageBoxA(NULL, msg, TRIGGER_NAME, MB_ICONERROR);
        }
        return 2;
    }
    tlog("info   child pid=%lu\r\n", pi.dwProcessId);

    base = child_image_base(pi.hProcess);
    ok = base != 0 && apply_patches(pi.hProcess, base);

    if (!ok) {
        log_flush();
        TerminateProcess(pi.hProcess, 3);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        MessageBoxA(NULL,
            "补丁点校验失败，已中止启动。\n\n"
            "通常说明游戏目录里的 " TARGET_EXE " 不是本补丁预期的版本\n"
            "（Steam 更新过，或已被其他补丁修改）。\n\n"
            "诊断日志：%TEMP%\\HoshiMemoTrigger.log",
            TRIGGER_NAME, MB_ICONERROR);
        return 3;
    }

    ResumeThread(pi.hThread);

    if (detach) {
        /* 与参考实现一致：放行即退出。
         * Steam 的会话跟踪是沿进程链跟到子进程的（日志里的 Game process removed
         * 报的是子进程 PID），因此父进程退出不影响时长统计与 Overlay。 */
        tlog("info   --detach: exit immediately after resume\r\n");
        log_flush();
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        return 0;
    }

    /* 以下为默认模式与 --selftest：先探一下子进程是否秒退。
       刚放行就退，通常是 HD 引擎的单实例锁被残留进程占着，或依赖缺失。
       这种情况下静默失败最难受，所以主动探一下再决定。 */
    wait_rc = WaitForSingleObject(pi.hProcess, 3000);
    if (wait_rc == WAIT_OBJECT_0) {
        DWORD code = 0;
        GetExitCodeProcess(pi.hProcess, &code);
        tlog("FAIL   child exited within 3s, exitcode=%lu\r\n", code);
        log_flush();
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        MessageBoxA(NULL,
            TARGET_EXE " 启动后立即退出。\n\n"
            "常见原因：\n"
            "  1. 已有游戏实例在运行（HD 引擎有单实例锁）；\n"
            "  2. 游戏目录不完整，请用 Steam 验证文件完整性。\n\n"
            "诊断日志：%TEMP%\\HoshiMemoTrigger.log",
            TRIGGER_NAME, MB_ICONERROR);
        return 4;
    }

    if (selftest) {
        tlog("info   --selftest: kill child after 4s\r\n");
        log_flush();
        Sleep(4000);
        TerminateProcess(pi.hProcess, 0);
        MessageBoxA(NULL, g_log, TRIGGER_NAME " -- 自检通过", MB_ICONINFORMATION);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        return 0;
    }

    tlog("info   patches applied, child resumed\r\n");
    log_flush();

    /* 默认：陪跑到游戏结束 */
    WaitForSingleObject(pi.hProcess, INFINITE);
    GetExitCodeProcess(pi.hProcess, &wait_rc);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return (int)wait_rc;
}
