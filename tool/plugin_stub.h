/* 触发器与注入到目标进程的宿主 stub 共用的布局。仅 32 位 i386。 */
#ifndef PLUGIN_STUB_H
#define PLUGIN_STUB_H

#include <windows.h>
#include <stdint.h>

#define HOSHI_STUB_MAX_PLUGINS 64

typedef struct StubPluginEntry {
    const wchar_t *wpath;
    const char *name;      /* UTF-8 basename for log lines */
} StubPluginEntry;

typedef struct StubWinApi {
    HANDLE (WINAPI *CreateFileW)(LPCWSTR, DWORD, DWORD, LPSECURITY_ATTRIBUTES,
                                 DWORD, DWORD, HANDLE);
    BOOL (WINAPI *WriteFile)(HANDLE, LPCVOID, DWORD, LPDWORD, LPOVERLAPPED);
    BOOL (WINAPI *CloseHandle)(HANDLE);
    void (WINAPI *GetLocalTime)(LPSYSTEMTIME);
    HMODULE (WINAPI *LoadLibraryExW)(LPCWSTR, HANDLE, DWORD);
    FARPROC (WINAPI *GetProcAddress)(HMODULE, LPCSTR);
    BOOL (WINAPI *VirtualProtect)(LPVOID, SIZE_T, DWORD, PDWORD);
    BOOL (WINAPI *FlushInstructionCache)(HANDLE, LPCVOID, SIZE_T);
    HANDLE (WINAPI *GetCurrentProcess)(void);
    DWORD (WINAPI *GetCurrentThreadId)(void);
    DWORD (WINAPI *GetLastError)(void);
} StubWinApi;

typedef struct StubInit {
    const wchar_t *log_path;
    const char *game_dir;       /* UTF-8 */
    const char *exe_path;       /* UTF-8 */
    const char *scn_path;       /* UTF-8 */
    uintptr_t exe_base;
    uintptr_t render_original;  /* runtime address of engine render frame function */
    uint32_t postinit_call_rva; /* RVA of `call rel32` instruction */
    uint32_t postinit_disp_rva; /* RVA of the 4-byte rel32 field */
    uint32_t postinit_orig_disp;/* original rel32 value */
    uint32_t hook_valid;        /* trigger installed the call-site redirect */
    uint32_t plugin_count;
    const StubPluginEntry *plugins;
    StubWinApi api;
} StubInit;

#endif /* PLUGIN_STUB_H */
