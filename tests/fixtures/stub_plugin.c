/* selftest 预置测试桩源码（产物已随仓库放在 tests/fixtures/，不进发布物）。
 * 编译示例见同目录 README.md。
 */
#include <windows.h>
#include <string.h>
#include "hoshi_plugin.h"

#ifndef FIXTURE_TAG
#define FIXTURE_TAG "fixture"
#endif
#ifndef FIXTURE_INIT_RESULT
#define FIXTURE_INIT_RESULT 0
#endif
#ifndef FIXTURE_NO_EXPORTS
#define FIXTURE_NO_EXPORTS 0
#endif

#if !FIXTURE_NO_EXPORTS
static const HoshiHostApi *g_api;

static int ends_with(const char *s, const char *suffix)
{
    size_t a = strlen(s), b = strlen(suffix);
    return a >= b && strcmp(s + a - b, suffix) == 0;
}

__declspec(dllexport) int HoshiPlugin_Init(const HoshiHostApi *api)
{
    g_api = api;
    if (api && api->log) {
        if (!api->game_dir || !api->exe_path || !api->scn_path ||
            strncmp(api->exe_path, api->game_dir, strlen(api->game_dir)) != 0 ||
            strncmp(api->scn_path, api->game_dir, strlen(api->game_dir)) != 0 ||
            !ends_with(api->exe_path, "\\HoshiMemo_HD.exe") ||
            !ends_with(api->scn_path, "\\scn.hcb")) {
            api->log(HOSHI_LOG_ERROR, FIXTURE_TAG ": bad host paths");
            return 4;
        }
        api->log(HOSHI_LOG_INFO, FIXTURE_TAG ":init");
    }
    return FIXTURE_INIT_RESULT;
}

__declspec(dllexport) void HoshiPlugin_PostInit(void)
{
    if (g_api && g_api->log)
        g_api->log(HOSHI_LOG_INFO, FIXTURE_TAG ":postinit");
}
#endif

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID reserved)
{
    (void)h; (void)reason; (void)reserved;
    return TRUE;
}
