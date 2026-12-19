# plugin-hello

最小插件示例：不安装 hook、不读脚本布局，只在 `Init` / `PostInit` 各写一行日志。

## 构建

在仓库根目录执行（使用项目的 i686 mingw 工具链）：

```text
i686-w64-mingw32-gcc -m32 -shared -O2 -static-libgcc -Iinclude -o plugin-hello.plugin.dll examples/plugin-hello/plugin.c -Wl,--no-insert-timestamp
```

## 安装与移除

1. 在游戏目录创建 `plugin/`。
2. 把编译产物拷进去，文件名必须以 `.plugin.dll` 结尾（例如 `plugin/plugin-hello.plugin.dll`）。
3. 从 Steam 启动游戏；日志写入游戏目录 `hoshi_plugin.log`。
4. 删除 `plugin/` 下的 DLL（或整个目录）即可恢复无插件行为。

接口与线程约定见 `doc/06-plugin-host.md`。
