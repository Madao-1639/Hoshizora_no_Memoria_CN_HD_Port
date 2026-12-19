/* HoshiMemo CN HD Port — plugin host ABI.
 *
 * 32-bit i386 DLL only. Compile with /MT (or link msvcrt statically) so the
 * plugin does not depend on a shared C runtime DLL. On MinGW add
 * -static-libgcc (the game directory has no libgcc_s_dw2-1.dll).
 *
 * Beta note: abi_version may be incremented during the beta period; pin your
 * plugin to a specific release tag.
 */
#ifndef HOSHI_PLUGIN_H
#define HOSHI_PLUGIN_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define HOSHI_PLUGIN_ABI_VERSION 1u

/* Log levels passed to HoshiHostApi::log. */
#define HOSHI_LOG_INFO  0
#define HOSHI_LOG_WARN  1
#define HOSHI_LOG_ERROR 2

typedef struct HoshiHostApi {
    uint32_t abi_version;  /* HOSHI_PLUGIN_ABI_VERSION */
    uint32_t struct_size;  /* sizeof(HoshiHostApi) */
    const char *game_dir;  /* UTF-8, game directory */
    const char *exe_path;  /* UTF-8, official HoshiMemo_HD.exe path */
    const char *scn_path;  /* UTF-8, active scn.hcb path */
    uintptr_t exe_base;    /* runtime image base of HoshiMemo_HD.exe */
    void (*log)(int level, const char *utf8_msg);
} HoshiHostApi;

/*
 * Required exports (cdecl):
 *
 *   int  HoshiPlugin_Init(const HoshiHostApi *api);
 *   void HoshiPlugin_PostInit(void);
 *
 * Init runs on the loader thread before the game has called PostInit; it must
 * not touch engine state, create windows, install hooks, or rely on
 * thread-local state. It may check ABI/configuration, hash files, open logs,
 * and start its own thread.
 *
 * PostInit runs once on the game's main thread after Init has returned. All
 * engine hooks, windows and input registrations belong there.
 *
 * Init returning non-zero disables this plugin's PostInit; other plugins and
 * the core game continue normally. The host never calls FreeLibrary.
 */

#ifdef __cplusplus
}
#endif

#endif /* HOSHI_PLUGIN_H */
