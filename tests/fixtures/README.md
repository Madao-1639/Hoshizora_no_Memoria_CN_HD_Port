# selftest 测试桩 DLL

`script/selftest.py` 使用的 32 位测试插件，**不进发布物**。

| 文件 | 行为 |
|---|---|
| `ok.plugin.dll` | 导出两个入口；Init 返回 0 并写 `fixture-ok:init`，PostInit 写 `fixture-ok:postinit` |
| `fail.plugin.dll` | 导出两个入口；Init 返回 7 并写 `fixture-fail:init`；PostInit 不应被调用 |
| `noexport.plugin.dll` | 只有 DllMain，缺少两个导出 |

重建（在仓库根目录，i686 mingw）：

```text
i686-w64-mingw32-gcc -m32 -shared -O2 -s -Iinclude -DFIXTURE_TAG='"fixture-ok"' -o tests/fixtures/ok.plugin.dll tests/fixtures/stub_plugin.c -Wl,--no-insert-timestamp
i686-w64-mingw32-gcc -m32 -shared -O2 -s -Iinclude -DFIXTURE_TAG='"fixture-fail"' -DFIXTURE_INIT_RESULT=7 -o tests/fixtures/fail.plugin.dll tests/fixtures/stub_plugin.c -Wl,--no-insert-timestamp
i686-w64-mingw32-gcc -m32 -shared -O2 -s -Iinclude -DFIXTURE_NO_EXPORTS=1 -o tests/fixtures/noexport.plugin.dll tests/fixtures/stub_plugin.c -Wl,--no-insert-timestamp
```
