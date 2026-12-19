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
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include "trigger_patches.h"
#include "plugin_stub.h"
#include "plugin_stub_blob.h"
#include "hoshi_plugin.h"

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


/* ===================== 插件宿主（可选） =====================
 * 核心交付不携带插件。只有游戏目录存在 plugin\*.plugin.dll 时，
 * 触发器才会：截断并写 hoshi_plugin.log；把嵌入的宿主 stub 映射到子进程；
 * 把 0x3F795 的 call rel32 位移临时指向 stub.render_hook；放行后拉起加载线程。
 * 任何一步失败都只记日志，不中断核心启动。
 */

static WCHAR g_game_dir_w[MAX_PATH];   /* 无尾随反斜杠 */
static WCHAR g_plog_path[MAX_PATH];
static int   g_plog_on;

typedef struct PluginEntry {
    WCHAR wpath[MAX_PATH];
    WCHAR wname[MAX_PATH];
    char  name_utf8[512];
} PluginEntry;

static PluginEntry g_plugs[HOSHI_STUB_MAX_PLUGINS];
static int g_nplug;

typedef struct PluginHostPlan {
    int active;
    int hook_valid;
    int hook_installed;
    void *remote_img;
    void *remote_init;
    uintptr_t remote_entry;
    uintptr_t hook_addr;
} PluginHostPlan;

static int wide_to_utf8(const WCHAR *w, char *out, int cap)
{
    int n;
    if (cap <= 0) return 0;
    out[0] = 0;
    if (!w) return 0;
    n = WideCharToMultiByte(CP_UTF8, 0, w, -1, out, cap, NULL, NULL);
    if (n <= 0) { out[0] = 0; return 0; }
    return n - 1;
}

static void plog_init(const WCHAR *dir)
{
    HANDLE h;
    wsprintfW(g_plog_path, L"%shoshi_plugin.log", dir);
    h = CreateFileW(g_plog_path, GENERIC_WRITE,
                    FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                    CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        g_plog_on = 0;
        return;
    }
    CloseHandle(h);
    g_plog_on = 1;
}

static void plog_write(const char *level, const char *plugin, const char *fmt, ...)
{
    SYSTEMTIME st;
    char msg[1024];
    char line[1536];
    va_list ap;
    int n;
    HANDLE h;
    DWORD written = 0;
    if (!g_plog_on) return;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);
    GetLocalTime(&st);
    n = snprintf(line, sizeof(line),
                 "%04u-%02u-%02u %02u:%02u:%02u [%s] [%s] tid=%lu %s\n",
                 (unsigned)st.wYear, (unsigned)st.wMonth, (unsigned)st.wDay,
                 (unsigned)st.wHour, (unsigned)st.wMinute, (unsigned)st.wSecond,
                 level, plugin ? plugin : "host",
                 (unsigned long)GetCurrentThreadId(), msg);
    if (n <= 0) return;
    if (n >= (int)sizeof(line)) n = (int)sizeof(line) - 1;
    h = CreateFileW(g_plog_path, FILE_APPEND_DATA,
                    FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                    OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return;
    WriteFile(h, line, (DWORD)n, &written, NULL);
    CloseHandle(h);
}

static int is_plugin_name(const WCHAR *n)
{
    int len = lstrlenW(n);
    const WCHAR *suffix = L".plugin.dll";
    int sl = 11;
    return len >= sl && lstrcmpiW(n + (len - sl), suffix) == 0;
}

static void sort_plugins(void)
{
    int i, j;
    for (i = 1; i < g_nplug; ++i) {
        PluginEntry tmp = g_plugs[i];
        j = i - 1;
        while (j >= 0 && lstrcmpiW(g_plugs[j].wname, tmp.wname) > 0) {
            g_plugs[j + 1] = g_plugs[j];
            --j;
        }
        g_plugs[j + 1] = tmp;
    }
}

static int enumerate_plugins(const WCHAR *dir)
{
    WCHAR pattern[MAX_PATH + 32];
    WIN32_FIND_DATAW fd;
    HANDLE h;
    g_nplug = 0;
    wsprintfW(pattern, L"%splugin\\*.plugin.dll", dir);
    h = FindFirstFileW(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE) return 0;
    do {
        WCHAR full[MAX_PATH];
        WCHAR norm[MAX_PATH];
        DWORD r;
        int i, dup = 0;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
        if (!is_plugin_name(fd.cFileName)) continue;
        wsprintfW(full, L"%splugin\\%s", dir, fd.cFileName);
        r = GetFullPathNameW(full, MAX_PATH, norm, NULL);
        if (!r || r >= MAX_PATH) lstrcpynW(norm, full, MAX_PATH);
        for (i = 0; i < g_nplug; ++i) {
            if (lstrcmpiW(g_plugs[i].wpath, norm) == 0) { dup = 1; break; }
        }
        if (dup) continue;
        if (g_nplug >= HOSHI_STUB_MAX_PLUGINS) break;
        lstrcpynW(g_plugs[g_nplug].wpath, norm, MAX_PATH);
        lstrcpynW(g_plugs[g_nplug].wname, fd.cFileName, MAX_PATH);
        wide_to_utf8(fd.cFileName, g_plugs[g_nplug].name_utf8,
                     (int)sizeof(g_plugs[g_nplug].name_utf8));
        ++g_nplug;
    } while (FindNextFileW(h, &fd));
    FindClose(h);
    sort_plugins();
    return g_nplug;
}

typedef struct Pack {
    unsigned char *buf;
    size_t size;
    size_t cap;
} Pack;

static size_t pack_reserve(Pack *p, size_t n, size_t align)
{
    size_t off = (p->size + align - 1) & ~(align - 1);
    if (off + n > p->cap) return (size_t)-1;
    memset(p->buf + off, 0, n);
    p->size = off + n;
    return off;
}

static size_t pack_bytes(Pack *p, const void *data, size_t n, size_t align)
{
    size_t off = pack_reserve(p, n, align);
    if (off == (size_t)-1) return off;
    if (data) memcpy(p->buf + off, data, n);
    return off;
}

static size_t pack_wstr(Pack *p, const WCHAR *w)
{
    return pack_bytes(p, w, (wcslen(w) + 1) * sizeof(WCHAR), 2);
}

static size_t pack_str(Pack *p, const char *s)
{
    return pack_bytes(p, s, strlen(s) + 1, 1);
}

static int host_api_resolve(StubWinApi *a)
{
    HMODULE k32 = GetModuleHandleW(L"kernel32.dll");
    if (!k32) return 0;
#define RESOLVE(field, name, type) do { \
        farproc = GetProcAddress(k32, name); \
        if (!farproc) return 0; \
        a->field = (type)(void *)farproc; \
    } while (0)
    {
        FARPROC farproc;
        RESOLVE(CreateFileW, "CreateFileW",
                HANDLE (WINAPI *)(LPCWSTR, DWORD, DWORD, LPSECURITY_ATTRIBUTES,
                                  DWORD, DWORD, HANDLE));
        RESOLVE(WriteFile, "WriteFile",
                BOOL (WINAPI *)(HANDLE, LPCVOID, DWORD, LPDWORD, LPOVERLAPPED));
        RESOLVE(CloseHandle, "CloseHandle", BOOL (WINAPI *)(HANDLE));
        RESOLVE(GetLocalTime, "GetLocalTime", void (WINAPI *)(LPSYSTEMTIME));
        RESOLVE(LoadLibraryExW, "LoadLibraryExW",
                HMODULE (WINAPI *)(LPCWSTR, HANDLE, DWORD));
        RESOLVE(GetProcAddress, "GetProcAddress",
                FARPROC (WINAPI *)(HMODULE, LPCSTR));
        RESOLVE(VirtualProtect, "VirtualProtect",
                BOOL (WINAPI *)(LPVOID, SIZE_T, DWORD, PDWORD));
        RESOLVE(FlushInstructionCache, "FlushInstructionCache",
                BOOL (WINAPI *)(HANDLE, LPCVOID, SIZE_T));
        RESOLVE(GetCurrentProcess, "GetCurrentProcess", HANDLE (WINAPI *)(void));
        RESOLVE(GetCurrentThreadId, "GetCurrentThreadId", DWORD (WINAPI *)(void));
        RESOLVE(GetLastError, "GetLastError", DWORD (WINAPI *)(void));
    }
#undef RESOLVE
    return 1;
}

static int read_remote_bytes(HANDLE proc, ULONG_PTR addr, void *buf, size_t len)
{
    SIZE_T got = 0;
    return ReadProcessMemory(proc, (LPCVOID)addr, buf, len, &got) && got == len;
}

/* 校验并安装 PostInit 挂点；失败只记录并返回 0。 */
static int install_postinit_hook(HANDLE proc, ULONG_PTR base, uintptr_t hook_addr,
                                 int *valid_out)
{
    BYTE expect[5], got[5];
    uint32_t od = POSTINIT_ORIG_DISP;
    uint32_t nd;
    SIZE_T n = 0;
    DWORD oldprot = 0, tmp = 0;
    ULONG_PTR call_addr = base + POSTINIT_CALL_RVA;
    ULONG_PTR disp_addr = base + POSTINIT_DISP_RVA;

    *valid_out = 0;
    expect[0] = 0xE8;
    memcpy(expect + 1, &od, 4);
    if (!read_remote_bytes(proc, call_addr, got, 5)) {
        plog_write("WARN", "host", "PostInit hook: read call site failed err=%lu",
                   (unsigned long)GetLastError());
        return 0;
    }
    if (memcmp(got, expect, 5) != 0) {
        plog_write("WARN", "host",
                   "PostInit hook skipped: call site bytes mismatch (%02X %02X %02X %02X %02X)",
                   got[0], got[1], got[2], got[3], got[4]);
        return 0;
    }
    *valid_out = 1;
    nd = (uint32_t)(hook_addr - (base + POSTINIT_CALL_RVA + 5));
    if (!VirtualProtectEx(proc, (LPVOID)disp_addr, 4, PAGE_EXECUTE_READWRITE, &oldprot)) {
        plog_write("ERROR", "host", "PostInit hook: VirtualProtectEx failed err=%lu",
                   (unsigned long)GetLastError());
        return 0;
    }
    if (!WriteProcessMemory(proc, (LPVOID)disp_addr, &nd, 4, &n) || n != 4) {
        VirtualProtectEx(proc, (LPVOID)disp_addr, 4, oldprot, &tmp);
        plog_write("ERROR", "host", "PostInit hook: WriteProcessMemory failed err=%lu",
                   (unsigned long)GetLastError());
        return 0;
    }
    VirtualProtectEx(proc, (LPVOID)disp_addr, 4, oldprot, &tmp);
    FlushInstructionCache(proc, (LPCVOID)disp_addr, 4);
    plog_write("INFO", "host", "PostInit hook installed at RVA 0x%X -> %08X",
               (unsigned)POSTINIT_CALL_RVA, (unsigned)(uintptr_t)hook_addr);
    return 1;
}

static void restore_postinit_hook(HANDLE proc, ULONG_PTR base)
{
    uint32_t od = POSTINIT_ORIG_DISP;
    SIZE_T n = 0;
    DWORD oldprot = 0, tmp = 0;
    ULONG_PTR disp_addr = base + POSTINIT_DISP_RVA;
    if (VirtualProtectEx(proc, (LPVOID)disp_addr, 4, PAGE_EXECUTE_READWRITE, &oldprot)) {
        WriteProcessMemory(proc, (LPVOID)disp_addr, &od, 4, &n);
        VirtualProtectEx(proc, (LPVOID)disp_addr, 4, oldprot, &tmp);
        FlushInstructionCache(proc, (LPCVOID)disp_addr, 4);
    }
}

static void setup_plugin_host(HANDLE proc, ULONG_PTR base, const WCHAR *dir,
                              PluginHostPlan *plan)
{
    const size_t DATA_SIZE = 131072;
    void *remote_data = NULL;
    unsigned char *local_data = NULL;
    unsigned char *local_img = NULL;
    Pack pk;
    StubInit *init;
    StubPluginEntry *entries;
    size_t init_off, entries_off, idx, i;
    WCHAR logw[MAX_PATH];

    memset(plan, 0, sizeof(*plan));
    if (g_nplug == 0) return;
    plog_init(dir);
    plog_write("INFO", "host", "trigger %s %s", TRIGGER_NAME, TRIGGER_VERSION);
    plog_write("INFO", "host", "base patches applied: %d byte patch points, %d data points",
               NPATCH, NDATA);
    for (i = 0; i < (unsigned)g_nplug; ++i) {
        char path_utf8[MAX_PATH * 3];
        wide_to_utf8(g_plugs[i].wpath, path_utf8, (int)sizeof(path_utf8));
        plog_write("INFO", g_plugs[i].name_utf8, "enumerated %s", path_utf8);
    }

    remote_data = VirtualAllocEx(proc, NULL, DATA_SIZE,
                                 MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!remote_data) {
        plog_write("ERROR", "host", "plugin init data alloc failed err=%lu",
                   (unsigned long)GetLastError());
        return;
    }
    local_data = (unsigned char *)calloc(1, DATA_SIZE);
    if (!local_data) {
        plog_write("ERROR", "host", "plugin init data host alloc failed");
        return;
    }
    pk.buf = local_data;
    pk.size = 0;
    pk.cap = DATA_SIZE;
    init_off = pack_reserve(&pk, sizeof(StubInit), 4);
    entries_off = pack_reserve(&pk, (size_t)g_nplug * sizeof(StubPluginEntry), 4);
    if (init_off == (size_t)-1 || entries_off == (size_t)-1) goto fail;
    init = (StubInit *)(local_data + init_off);
    entries = (StubPluginEntry *)(local_data + entries_off);

    wsprintfW(logw, L"%shoshi_plugin.log", dir);
    idx = pack_wstr(&pk, logw);
    if (idx == (size_t)-1) goto fail;
    init->log_path = (const wchar_t *)((uintptr_t)remote_data + idx);

    {
        char utf8[MAX_PATH * 3];
        size_t off;
        wide_to_utf8(g_game_dir_w, utf8, (int)sizeof(utf8));
        off = pack_str(&pk, utf8);
        if (off == (size_t)-1) goto fail;
        init->game_dir = (const char *)((uintptr_t)remote_data + off);
        {
            WCHAR exe_w[MAX_PATH], scn_w[MAX_PATH];
            char exe_u[MAX_PATH * 3], scn_u[MAX_PATH * 3];
            wsprintfW(exe_w, L"%s\\%s", g_game_dir_w, TARGET_EXE_W);
            wsprintfW(scn_w, L"%s\\%s", g_game_dir_w, L"scn.hcb");
            wide_to_utf8(exe_w, exe_u, (int)sizeof(exe_u));
            wide_to_utf8(scn_w, scn_u, (int)sizeof(scn_u));
            off = pack_str(&pk, exe_u);
            if (off == (size_t)-1) goto fail;
            init->exe_path = (const char *)((uintptr_t)remote_data + off);
            off = pack_str(&pk, scn_u);
            if (off == (size_t)-1) goto fail;
            init->scn_path = (const char *)((uintptr_t)remote_data + off);
        }
    }

    for (i = 0; i < (unsigned)g_nplug; ++i) {
        size_t wo = pack_wstr(&pk, g_plugs[i].wpath);
        size_t no = pack_str(&pk, g_plugs[i].name_utf8);
        if (wo == (size_t)-1 || no == (size_t)-1) goto fail;
        entries[i].wpath = (const wchar_t *)((uintptr_t)remote_data + wo);
        entries[i].name = (const char *)((uintptr_t)remote_data + no);
    }
    init->exe_base = base;
    init->render_original = base + POSTINIT_TARGET_RVA;
    init->postinit_call_rva = POSTINIT_CALL_RVA;
    init->postinit_disp_rva = POSTINIT_DISP_RVA;
    init->postinit_orig_disp = POSTINIT_ORIG_DISP;
    init->hook_valid = 0;
    init->plugin_count = (uint32_t)g_nplug;
    init->plugins = (const StubPluginEntry *)((uintptr_t)remote_data + entries_off);
    if (!host_api_resolve(&init->api)) {
        plog_write("ERROR", "host", "resolve kernel32 APIs failed");
        goto fail;
    }

    plan->remote_img = VirtualAllocEx(proc, NULL, STUB_IMAGE_SIZE,
                                      MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    if (!plan->remote_img) {
        plog_write("ERROR", "host", "stub image alloc failed err=%lu",
                   (unsigned long)GetLastError());
        goto fail;
    }
    plan->hook_addr = (uintptr_t)plan->remote_img + STUB_RENDER_HOOK_OFFSET;
    plan->remote_entry = (uintptr_t)plan->remote_img + STUB_ENTRY_OFFSET;
    local_img = (unsigned char *)calloc(1, STUB_IMAGE_SIZE);
    if (!local_img) {
        plog_write("ERROR", "host", "stub image host alloc failed");
        goto fail;
    }
    memcpy(local_img, STUB_IMAGE, sizeof(STUB_IMAGE) < STUB_IMAGE_SIZE ?
           sizeof(STUB_IMAGE) : STUB_IMAGE_SIZE);
    {
        uint32_t delta = (uint32_t)(uintptr_t)plan->remote_img - (uint32_t)STUB_VMA_BASE;
        size_t ri;
        for (ri = 0; ri < NSTUB_RELOC; ++ri) {
            uint32_t v;
            unsigned long ro = STUB_RELOC_OFFSETS[ri];
            memcpy(&v, local_img + ro, 4);
            v += delta;
            memcpy(local_img + ro, &v, 4);
        }
        memcpy(local_img + STUB_G_INIT_OFFSET, &remote_data, 4);
    }
    if (!WriteProcessMemory(proc, plan->remote_img, local_img, STUB_IMAGE_SIZE, NULL)) {
        plog_write("ERROR", "host", "write stub image failed err=%lu",
                   (unsigned long)GetLastError());
        goto fail;
    }

    /* 先确定挂点状态并写进 init；infra 都准备好后再改 call 位移。 */
    {
        BYTE got[5], expect[5];
        uint32_t od = POSTINIT_ORIG_DISP;
        expect[0] = 0xE8;
        memcpy(expect + 1, &od, 4);
        if (read_remote_bytes(proc, base + POSTINIT_CALL_RVA, got, 5)
            && memcmp(got, expect, 5) == 0) {
            init->hook_valid = 1;
        } else {
            plog_write("WARN", "host",
                       "PostInit hook skipped: call site bytes mismatch or unreadable");
        }
    }
    if (!WriteProcessMemory(proc, remote_data, local_data, DATA_SIZE, NULL)) {
        plog_write("ERROR", "host", "write init data failed err=%lu",
                   (unsigned long)GetLastError());
        goto fail;
    }
    plan->remote_init = remote_data;
    plan->active = 1;

    if (init->hook_valid) {
        int valid = 0;
        if (install_postinit_hook(proc, base, plan->hook_addr, &valid)) {
            plan->hook_installed = 1;
            plan->hook_valid = 1;
        } else {
            plan->hook_valid = 0;
        }
    } else {
        plan->hook_valid = 0;
    }

fail:
    if (local_data) free(local_data);
    if (local_img) free(local_img);
    return;
}


/* ===================== 宿主 selftest 模式（不启动游戏） =====================
 * 供 script/selftest.py 验证插件加载/Init/PostInit 顺序、失败跳过与日志。
 * 通过环境变量 HOSHI_PLUGIN_SELFTEST_DIR 传入临时游戏目录（含 plugin/）。
 */
static void (*g_selftest_entry)(StubInit *);

__attribute__((thiscall)) static void selftest_render_original(void *self, int a, int b)
{
    (void)self; (void)a; (void)b;
}

static DWORD WINAPI selftest_entry_thread(LPVOID p)
{
    g_selftest_entry((StubInit *)p);
    return 0;
}

static int run_plugin_host_selftest(void)
{
    WCHAR dir[MAX_PATH];
    DWORD n;
    int glen;
    unsigned char *img = NULL, *data = NULL, *dummy = NULL;
    StubInit *init;
    StubPluginEntry *entries;
    Pack pk;
    size_t init_off, entries_off, i;
    WCHAR logw[MAX_PATH];
    uint32_t delta;
    HANDLE th;

    n = GetEnvironmentVariableW(L"HOSHI_PLUGIN_SELFTEST_DIR", dir, MAX_PATH);
    if (!n || n >= MAX_PATH) return 2;
    glen = lstrlenW(dir);
    if (glen > 0 && dir[glen - 1] != L'\\' && glen < MAX_PATH - 2) {
        dir[glen++] = L'\\';
        dir[glen] = 0;
    }
    lstrcpynW(g_game_dir_w, dir, MAX_PATH);
    glen = lstrlenW(g_game_dir_w);
    if (glen > 1 && g_game_dir_w[glen - 1] == L'\\') g_game_dir_w[glen - 1] = 0;

    g_plog_on = 0;
    if (enumerate_plugins(dir) == 0) return 0;

    plog_init(dir);
    plog_write("INFO", "host", "plugin host selftest main tid=%lu",
               (unsigned long)GetCurrentThreadId());

    img = (unsigned char *)VirtualAlloc(NULL, STUB_IMAGE_SIZE,
                                        MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    dummy = (unsigned char *)VirtualAlloc(NULL, 4096,
                                          MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    data = (unsigned char *)calloc(1, 131072);
    if (!img || !dummy || !data) {
        plog_write("ERROR", "host", "selftest allocation failed");
        return 3;
    }
    memcpy(img, STUB_IMAGE, sizeof(STUB_IMAGE) < STUB_IMAGE_SIZE ?
           sizeof(STUB_IMAGE) : STUB_IMAGE_SIZE);
    delta = (uint32_t)(uintptr_t)img - (uint32_t)STUB_VMA_BASE;
    for (i = 0; i < NSTUB_RELOC; ++i) {
        uint32_t v;
        unsigned long ro = STUB_RELOC_OFFSETS[i];
        memcpy(&v, img + ro, 4);
        v += delta;
        memcpy(img + ro, &v, 4);
    }

    pk.buf = data; pk.size = 0; pk.cap = 131072;
    init_off = pack_reserve(&pk, sizeof(StubInit), 4);
    entries_off = pack_reserve(&pk, (size_t)g_nplug * sizeof(StubPluginEntry), 4);
    if (init_off == (size_t)-1 || entries_off == (size_t)-1) return 4;
    init = (StubInit *)(data + init_off);
    entries = (StubPluginEntry *)(data + entries_off);
    wsprintfW(logw, L"%shoshi_plugin.log", dir);
    {
        size_t o = pack_wstr(&pk, logw);
        if (o == (size_t)-1) return 4;
        init->log_path = (const wchar_t *)(data + o);
    }
    {
        char utf8[MAX_PATH * 3];
        size_t o;
        wide_to_utf8(g_game_dir_w, utf8, (int)sizeof(utf8));
        o = pack_str(&pk, utf8); if (o == (size_t)-1) return 4;
        init->game_dir = (const char *)(data + o);
        {
            WCHAR exe_w[MAX_PATH], scn_w[MAX_PATH];
            char exe_u[MAX_PATH * 3], scn_u[MAX_PATH * 3];
            wsprintfW(exe_w, L"%s\\%s", g_game_dir_w, TARGET_EXE_W);
            wsprintfW(scn_w, L"%s\\%s", g_game_dir_w, L"scn.hcb");
            wide_to_utf8(exe_w, exe_u, (int)sizeof(exe_u));
            wide_to_utf8(scn_w, scn_u, (int)sizeof(scn_u));
            o = pack_str(&pk, exe_u); if (o == (size_t)-1) return 4;
            init->exe_path = (const char *)(data + o);
            o = pack_str(&pk, scn_u); if (o == (size_t)-1) return 4;
            init->scn_path = (const char *)(data + o);
        }
    }
    for (i = 0; i < (unsigned)g_nplug; ++i) {
        size_t wo = pack_wstr(&pk, g_plugs[i].wpath);
        size_t no = pack_str(&pk, g_plugs[i].name_utf8);
        if (wo == (size_t)-1 || no == (size_t)-1) return 4;
        entries[i].wpath = (const wchar_t *)(data + wo);
        entries[i].name = (const char *)(data + no);
    }
    init->exe_base = (uintptr_t)dummy - POSTINIT_DISP_RVA;
    init->render_original = (uintptr_t)selftest_render_original;
    init->postinit_call_rva = POSTINIT_CALL_RVA;
    init->postinit_disp_rva = POSTINIT_DISP_RVA;
    init->postinit_orig_disp = POSTINIT_ORIG_DISP;
    init->hook_valid = 1;
    init->plugin_count = (uint32_t)g_nplug;
    init->plugins = (const StubPluginEntry *)(data + entries_off);
    if (!host_api_resolve(&init->api)) return 5;
    memcpy(img + STUB_G_INIT_OFFSET, &data, 4);

    g_selftest_entry = (void (*)(StubInit *))(img + STUB_ENTRY_OFFSET);
    th = CreateThread(NULL, 0, selftest_entry_thread, data, 0, NULL);
    if (!th) { plog_write("ERROR", "host", "selftest loader thread failed"); return 6; }
    WaitForSingleObject(th, INFINITE);
    CloseHandle(th);

    {
        typedef void (__thiscall *HookFn)(void *, int, int);
        HookFn hook = (HookFn)(img + STUB_RENDER_HOOK_OFFSET);
        hook(NULL, 0, 0);
        hook(NULL, 0, 0); /* 第二次不应再触发 PostInit */
    }
    plog_write("INFO", "host", "plugin host selftest done");
    return 0;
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
    PluginHostPlan plan;

    (void)hInst;
    (void)hPrev;
    (void)nShow;

    g_loglen = 0;
    tlog("%s %s\r\n", TRIGGER_NAME, TRIGGER_VERSION);

    if (lpCmdLine != NULL && strstr(lpCmdLine, "--plugin-host-selftest") != NULL) {
        return run_plugin_host_selftest();
    }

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

    /* 可选插件宿主：先完成并在成功应用本体补丁后，才扫描 plugin\*.plugin.dll。 */
    memset(&plan, 0, sizeof(plan));
    lstrcpynW(g_game_dir_w, dir, MAX_PATH);
    {
        int glen = lstrlenW(g_game_dir_w);
        if (glen > 1 && g_game_dir_w[glen - 1] == L'\\') {
            g_game_dir_w[glen - 1] = 0;
        }
    }
    g_plog_on = 0;
    if (enumerate_plugins(dir) > 0) {
        setup_plugin_host(pi.hProcess, base, dir, &plan);
    }

    ResumeThread(pi.hThread);

    if (plan.active) {
        HANDLE lth = CreateRemoteThread(pi.hProcess, NULL, 0,
                                        (LPTHREAD_START_ROUTINE)plan.remote_entry,
                                        plan.remote_init, 0, NULL);
        if (lth) {
            plog_write("INFO", "host", "loader thread started entry=0x%08X",
                       (unsigned)(uintptr_t)plan.remote_entry);
            CloseHandle(lth);
        } else {
            plog_write("ERROR", "host", "CreateRemoteThread failed err=%lu",
                       (unsigned long)GetLastError());
            if (plan.hook_installed) restore_postinit_hook(pi.hProcess, base);
        }
    }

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
