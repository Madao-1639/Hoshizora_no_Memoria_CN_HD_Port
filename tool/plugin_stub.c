/* 注入到游戏进程的宿主加载器 / 日志 / PostInit 触发。
 *
 * 本文件不链接 CRT，也不引用任何外部符号：所有 Win32 调用都通过
 * StubInit::api 传入的函数指针完成。构建时由 build_trigger.py 编译、
 * 链接成扁平位置无关镜像，再嵌入 Memoria.exe。
 */
#include <windows.h>
#include <stdint.h>
#include "plugin_stub.h"
#include "hoshi_plugin.h"

#define MAXP HOSHI_STUB_MAX_PLUGINS
#define THUNK_SIZE 32
#define LOG_BUF_SIZE 1536
#define MSG_BUF_SIZE 512

typedef struct PluginState {
    int (*init_fn)(const HoshiHostApi *);
    void (*post_fn)(void);
    int init_ok;
    const char *name;
} PluginState;

StubInit *g_init;                       /* trigger 在恢复主线程前写入 */
static HoshiHostApi g_apis[MAXP];
static PluginState g_plugins[MAXP];
static unsigned char g_thunks[MAXP][THUNK_SIZE];
static volatile uint32_t g_ready;
static volatile uint32_t g_post_started;

/* ---- 最小内存/字符串工具，避免编译器向 CRT 借符号 ---- */
void *memcpy(void *dst, const void *src, unsigned int n)
{
    unsigned char *d = (unsigned char *)dst;
    const unsigned char *s = (const unsigned char *)src;
    while (n--) *d++ = *s++;
    return dst;
}

void *memset(void *dst, int c, unsigned int n)
{
    unsigned char *d = (unsigned char *)dst;
    while (n--) *d++ = (unsigned char)c;
    return dst;
}

static char *put_str(char *p, char *end, const char *s)
{
    if (!s) s = "";
    while (*s && p < end) *p++ = *s++;
    return p;
}

static char *put_u32(char *p, char *end, uint32_t v)
{
    char tmp[12];
    unsigned n = 0;
    if (!v) tmp[n++] = '0';
    while (v && n < sizeof(tmp)) {
        tmp[n++] = (char)('0' + (v % 10u));
        v /= 10u;
    }
    while (n && p < end) *p++ = tmp[--n];
    return p;
}

static char *put_u32_pad2(char *p, char *end, uint32_t v)
{
    if (v < 10u && p < end) *p++ = '0';
    return put_u32(p, end, v);
}

static char *put_hex(char *p, char *end, uint32_t v)
{
    static const char hex[] = "0123456789ABCDEF";
    char tmp[12];
    unsigned n = 0;
    int i;
    if (!v) tmp[n++] = '0';
    while (v && n < sizeof(tmp)) {
        tmp[n++] = hex[v & 0xFu];
        v >>= 4;
    }
    for (i = (int)n - 1; i >= 0; --i)
        if (p < end) *p++ = tmp[i];
    return p;
}

static const char *level_name(int level)
{
    if (level == HOSHI_LOG_ERROR) return "ERROR";
    if (level == HOSHI_LOG_WARN) return "WARN";
    return "INFO";
}

/* level, plugin name, msg 都来自宿主或插件；任意线程可调用。 */
static void host_log_impl(int level, const char *msg, const char *name)
{
    char buf[LOG_BUF_SIZE];
    char *p = buf;
    char *end = buf + sizeof(buf) - 2;
    StubInit *init = g_init;
    SYSTEMTIME st;
    HANDLE h;
    DWORD written = 0;

    if (!init || !init->api.GetLocalTime) return;
    init->api.GetLocalTime(&st);
    p = put_u32(p, end, st.wYear); *p++ = '-';
    p = put_u32_pad2(p, end, st.wMonth); *p++ = '-';
    p = put_u32_pad2(p, end, st.wDay); *p++ = ' ';
    p = put_u32_pad2(p, end, st.wHour); *p++ = ':';
    p = put_u32_pad2(p, end, st.wMinute); *p++ = ':';
    p = put_u32_pad2(p, end, st.wSecond);
    p = put_str(p, end, " ["); p = put_str(p, end, level_name(level)); p = put_str(p, end, "] [");
    p = put_str(p, end, name ? name : "?");
    p = put_str(p, end, "] tid=");
    if (init->api.GetCurrentThreadId)
        p = put_u32(p, end, (uint32_t)init->api.GetCurrentThreadId());
    *p++ = ' ';
    p = put_str(p, end, msg ? msg : "");
    *p++ = '\n';
    if (p > end) p = end;

    h = init->api.CreateFileW(init->log_path, FILE_APPEND_DATA,
                              FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                              OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE || h == NULL) return;
    init->api.WriteFile(h, buf, (DWORD)(p - buf), &written, NULL);
    init->api.CloseHandle(h);
}

static void log_msg(int level, const char *name, const char *msg)
{
    host_log_impl(level, msg, name);
}

/* 为每个插件生成一个 log 闭包：把插件名压栈后调用 host_log_impl。 */
static void make_log_thunk(unsigned char *t, const char *name)
{
    uintptr_t fn = (uintptr_t)&host_log_impl;
    int32_t rel;
    unsigned p = 0;
    t[p++] = 0x55;                 /* push ebp */
    t[p++] = 0x89; t[p++] = 0xE5;  /* mov ebp, esp */
    t[p++] = 0x68;                 /* push imm32 name */
    *(uint32_t *)(t + p) = (uint32_t)(uintptr_t)name; p += 4;
    t[p++] = 0xFF; t[p++] = 0x75; t[p++] = 0x0C; /* push [ebp+0xC] msg */
    t[p++] = 0xFF; t[p++] = 0x75; t[p++] = 0x08; /* push [ebp+8] level */
    t[p++] = 0xE8;                 /* call host_log_impl */
    rel = (int32_t)(fn - ((uintptr_t)t + p + 4));
    *(int32_t *)(t + p) = rel; p += 4;
    t[p++] = 0x83; t[p++] = 0xC4; t[p++] = 0x0C; /* add esp, 12 */
    t[p++] = 0x5D;                 /* pop ebp */
    t[p++] = 0xC3;                 /* ret */
}

static uint32_t module_image_size(HMODULE h)
{
    unsigned char *m = (unsigned char *)h;
    uint32_t pe;
    if (!m || m[0] != 'M' || m[1] != 'Z') return 0;
    pe = *(uint32_t *)(m + 0x3C);
    if (pe < 0x40 || pe > 0x4000000u) return 0;
    if (*(uint32_t *)(m + pe) != 0x00004550u) return 0;
    return *(uint32_t *)(m + pe + 0x50);
}

/* 游戏主循环每帧调用；只有安装成功且 ready 时第一次接管。 */
__attribute__((thiscall)) void render_hook(void *self, int a, int b)
{
    typedef void (__thiscall *RenderFn)(void *, int, int);
    RenderFn orig;
    StubInit *init = g_init;

    if (!init) return;
    orig = (RenderFn)init->render_original;

    if (!g_ready) {
        orig(self, a, b);
        return;
    }
    if (!g_post_started) {
        DWORD old = 0, tmp = 0;
        uintptr_t site = (uintptr_t)init->exe_base + init->postinit_disp_rva;
        g_post_started = 1;
        /* 先恢复原指令，再调用 PostInit */
        if (init->api.VirtualProtect((void *)site, 4, PAGE_EXECUTE_READWRITE, &old)) {
            *(volatile uint32_t *)site = init->postinit_orig_disp;
            init->api.FlushInstructionCache(init->api.GetCurrentProcess(),
                                            (void *)site, 4);
            init->api.VirtualProtect((void *)site, 4, old, &tmp);
            log_msg(HOSHI_LOG_INFO, "host", "PostInit trigger: call site restored");
        }
        log_msg(HOSHI_LOG_INFO, "host", "PostInit begin");
        {
            unsigned i;
            for (i = 0; i < init->plugin_count && i < MAXP; ++i) {
                if (g_plugins[i].init_ok && g_plugins[i].post_fn) {
                    log_msg(HOSHI_LOG_INFO, g_plugins[i].name, "PostInit begin");
                    g_plugins[i].post_fn();
                    log_msg(HOSHI_LOG_INFO, g_plugins[i].name, "PostInit done");
                }
            }
        }
        log_msg(HOSHI_LOG_INFO, "host", "PostInit done");
    }
    orig(self, a, b);
}

/* 注入线程入口：扫描结果由 trigger 传入，这里负责加载、Init。 */
void stub_entry(StubInit *init)
{
    unsigned i;
    char msg[MSG_BUF_SIZE];
    char *p;
    char *end;

    g_init = init;
    log_msg(HOSHI_LOG_INFO, "host", "plugin host entry");

    for (i = 0; i < init->plugin_count && i < MAXP; ++i) {
        const StubPluginEntry *e = &init->plugins[i];
        HMODULE h;
        FARPROC fi, fp;
        const char *name = e->name ? e->name : "?";
        int rc;
        DWORD err;

        if (!e->wpath) continue;
        h = init->api.LoadLibraryExW(e->wpath, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
        if (!h) {
            err = init->api.GetLastError();
            p = msg; end = msg + sizeof(msg) - 1;
            p = put_str(p, end, "LoadLibraryExW failed err=");
            p = put_u32(p, end, (uint32_t)err);
            *p = 0;
            log_msg(HOSHI_LOG_ERROR, name, msg);
            continue;
        }
        {
            char base_msg[MSG_BUF_SIZE];
            char *q = base_msg, *qe = base_msg + sizeof(base_msg) - 1;
            uint32_t sz = module_image_size(h);
            q = put_str(q, qe, "loaded base=0x");
            q = put_hex(q, qe, (uint32_t)(uintptr_t)h);
            q = put_str(q, qe, " size=0x");
            q = put_hex(q, qe, sz);
            *q = 0;
            log_msg(HOSHI_LOG_INFO, name, base_msg);
        }

        fi = init->api.GetProcAddress(h, "HoshiPlugin_Init");
        fp = init->api.GetProcAddress(h, "HoshiPlugin_PostInit");
        if (!fi || !fp) {
            if (!fi) log_msg(HOSHI_LOG_ERROR, name, "missing export HoshiPlugin_Init");
            if (!fp) log_msg(HOSHI_LOG_ERROR, name, "missing export HoshiPlugin_PostInit");
            continue;
        }

        g_plugins[i].name = name;
        g_plugins[i].init_fn = (int (*)(const HoshiHostApi *))fi;
        g_plugins[i].post_fn = (void (*)(void))fp;
        g_plugins[i].init_ok = 0;

        make_log_thunk(g_thunks[i], name);
        g_apis[i].abi_version = HOSHI_PLUGIN_ABI_VERSION;
        g_apis[i].struct_size = (uint32_t)sizeof(HoshiHostApi);
        g_apis[i].game_dir = init->game_dir;
        g_apis[i].exe_path = init->exe_path;
        g_apis[i].scn_path = init->scn_path;
        g_apis[i].exe_base = init->exe_base;
        g_apis[i].log = (void (*)(int, const char *))g_thunks[i];

        log_msg(HOSHI_LOG_INFO, name, "Init begin");
        rc = g_plugins[i].init_fn(&g_apis[i]);
        if (rc == 0) {
            g_plugins[i].init_ok = 1;
            log_msg(HOSHI_LOG_INFO, name, "Init returned 0");
        } else {
            g_plugins[i].post_fn = 0;
            p = msg; end = msg + sizeof(msg) - 1;
            p = put_str(p, end, "Init returned ");
            p = put_u32(p, end, (uint32_t)rc);
            p = put_str(p, end, " (PostInit skipped)");
            *p = 0;
            log_msg(HOSHI_LOG_ERROR, name, msg);
        }
    }

    g_ready = 1;
    log_msg(HOSHI_LOG_INFO, "host", "all Init finished; PostInit pending");
}
