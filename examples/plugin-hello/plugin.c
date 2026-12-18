/* 插件宿主最简示例：只在 Init / PostInit 各写一行日志。
 * 不依赖 scn.hcb 的具体偏移；真实插件应自行校验目标版本。
 */
#include <windows.h>
#include "hoshi_plugin.h"

static const HoshiHostApi *g_api;

__declspec(dllexport) int HoshiPlugin_Init(const HoshiHostApi *api)
{
    g_api = api;
    if (!api)
        return 1;
    if (api->abi_version != HOSHI_PLUGIN_ABI_VERSION ||
        api->struct_size < sizeof(HoshiHostApi)) {
        if (api->log)
            api->log(HOSHI_LOG_ERROR, "plugin-hello: ABI mismatch");
        return 2;
    }
    if (api->log) {
        api->log(HOSHI_LOG_INFO, "plugin-hello: Init ok");
        api->log(HOSHI_LOG_INFO, api->game_dir);
    }
    return 0;
}

__declspec(dllexport) void HoshiPlugin_PostInit(void)
{
    if (g_api && g_api->log)
        g_api->log(HOSHI_LOG_INFO, "plugin-hello: PostInit ok");
}
