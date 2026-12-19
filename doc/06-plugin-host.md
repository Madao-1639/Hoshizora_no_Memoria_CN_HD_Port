# 06 · 插件宿主与插件接口

> 本文是插件作者与核心维护者之间的接口约定。核心交付不携带任何插件；文本回跳等扩展功能由插件提供。

## 1. 边界

- 核心补丁仍只交付 `Memoria.exe` + `scn.hcb`，默认安装不携带 DLL。
- 触发器提供可选插件入口，但**不携带、不校验、不审核任何插件**。
- 插件与游戏在同一进程运行；只应放入信任来源的 `.plugin.dll`，插件崩溃等同游戏崩溃。
- 宿主不提供 `FreeLibrary`、`Shutdown`、进程句柄、hook 辅助或 `LoadLibrary` 封装。

## 2. 放置与加载

| 项 | 约定 |
|---|---|
| 扫描范围 | `<游戏目录>/plugin/*.plugin.dll`；不递归子目录；后缀再次复核；按文件名排序（大小写不敏感） |
| 加载时机 | 先完成本体补丁校验与施加，全部成功后扫描插件 |
| 加载方式 | `LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH)`；不使用 `SetDllDirectoryW` |
| 去重 | `GetFullPathNameW` 归一化后比较；同一路径只加载一次 |
| 导出入口 | `int HoshiPlugin_Init(const HoshiHostApi *api)`、`void HoshiPlugin_PostInit(void)`，均为 `cdecl` |
| 顺序 | 全部插件 `Init` 返回后，再在游戏主线程触发 `PostInit`（不是逐个插件交叉调用） |
| Init 失败 | `Init` 返回非 0：记日志、不调用该插件的 `PostInit`、继续下一个；核心照常启动 |
| 卸载 | 不调用 `FreeLibrary`，无 `Shutdown` |

没有 `plugin/` 目录或没有 `.plugin.dll` 时，触发器不创建日志、不注入宿主代码，行为与无插件版本完全一致。

## 3. 头文件与 ABI

头文件：`include/hoshi_plugin.h`。

约定：

- 32 位 i386 DLL；建议 `/MT`（或静态链接 CRT）；MinGW 至少加 `-static-libgcc`，避免游戏目录缺 `libgcc_s_dw2-1.dll` 时 `LoadLibraryExW` 返回 126。
- 当前 `HOSHI_PLUGIN_ABI_VERSION = 1`。
- 只有一个 `abi_version` 整数；beta 阶段不承诺向后兼容，布局变化就递增版本。请把插件 pin 到具体 release tag；**已有 tag 不移动**，接口变化发布新的 `v0.2.0-beta.N` 并递增 `abi_version`。
- `HoshiHostApi::struct_size` 为 `sizeof(HoshiHostApi)`。

| 字段 | 说明 |
|---|---|
| `abi_version` | 当前宿主 ABI 版本 |
| `struct_size` | `HoshiHostApi` 大小 |
| `game_dir` | 游戏目录，UTF-8 |
| `exe_path` | 官方 `HoshiMemo_HD.exe` 路径，UTF-8 |
| `scn_path` | 当前生效的 `scn.hcb` 路径，UTF-8 |
| `exe_base` | 目标引擎运行时映像基址 |
| `log(int level, const char *utf8_msg)` | 任意线程可调用；`level` 为 `HOSHI_LOG_INFO/WARN/ERROR` |

## 4. 线程与时机

### Init

- 在加载线程调用；调用时游戏引擎可能已经启动。
- 只允许：ABI 比对、读取配置、校验哈希、打开日志、启动自有线程。
- 禁止：触碰引擎状态、创建窗口、安装 hook、依赖线程局部状态持续。

### PostInit

- 在游戏主线程、所有插件 `Init` 返回后调用一次。
- 所有引擎 hook、窗口、输入注册放在这里。
- 触发挂点为渲染帧调用 `RVA 0x3F795`（`call rel32`，目标 `RVA 0x38D20`）：
  1. 触发器在挂起阶段校验并临时改写该 call 的 4 字节位移；
  2. 首次命中时先恢复原位移，再调用各成功插件的 `PostInit`；
  3. 之后该调用点不再经过宿主。
- 若目标字节不符或挂点写入失败：记日志、跳过 PostInit，不中断核心启动。
- 注入线程在 `Init` 全部返回后退出；需要长期工作的内容由插件自己建线程并保管句柄。

## 5. 日志

- 路径：`<游戏目录>/hoshi_plugin.log`，与触发器同目录。
- 只有检测到至少一个 `.plugin.dll` 时才在启动时截断/创建；同一文件由触发器和宿主继续追加。
- UTF-8 无 BOM、逐行写入、带时间戳、级别、插件名与线程号（`tid=`）；每行 flush（关闭文件句柄）。
- 宿主记录本体补丁结果、每个插件的枚举/加载/导出查找/Init/PostInit 结果、错误码、DLL 基址与大小。
- 插件通过 `HoshiHostApi::log` 写入的消息同样记录插件名。
- 日志打不开时静默放弃；日志调用可在任意线程（含 DllMain 内）执行，不依赖 loader 锁。

## 6. 脚本承诺与区段指纹

核心承诺：`scn.hcb` 只做译文调整与固定修正，不改代码区段；逐字节同源校验由 `selftest.py` 保持。

`METADATA.json` 的 `script_regions` 提供三个区段的 SHA-256（文件偏移半开区间）：

| 区段 | 范围 | 说明 |
|---|---|---|
| `dialogue` | `0x4F43E`–`0x4FD68` | 对话相关代码 |
| `history` | `0x80279`–`0x80976` | 历史窗口代码（`g976` / `g987` / `g984` 与行命中所依赖） |
| `metadata` | `0x467156`–`0x467972` | 脚本头部/元数据 |

字段形态：

```json
"script_regions": {
  "file": "scn.hcb",
  "algorithm": "sha256",
  "regions": {
    "dialogue": {"start": "0x4F43E", "end": "0x4FD68", "sha256": "..."},
    "history": {"start": "0x80279", "end": "0x80976", "sha256": "..."},
    "metadata": {"start": "0x467156", "end": "0x467972", "sha256": "..."}
  }
}
```

**`METADATA.json` 不在游戏目录，`HoshiHostApi` 也不传指纹值**：插件须把自己 pin 的 tag 对应的区段哈希编进 DLL（或自行比对完整脚本文件），不匹配时明确报错并禁用自身，不要盲目套用旧偏移。`HoshiHostApi` 仅传 `scn_path` 等路径，宿主不代做校验。

## 7. 插件责任

插件作者独立负责：

- 目标 `HoshiMemo_HD.exe` 与 `scn.hcb` 兼容性校验
- 自己的 hook 安装与冲突处理（当前 beta 不提供 hook 辅助或冲突协调；多个插件 hook 同一位置时由插件自行避免/声明）
- 快照存储、线程、配置与日志
- 插件升级与版本发布；不需要等待核心发版

宿主只保证接口、加载顺序与日志。若 beta 期间作者实测发现缺少 hook 辅助/冲突协调确实阻塞开发，可在后续 `v0.2.0-beta.N` 评估追加，但不阻塞当前 beta 的最小实现。

## 8. 示例与测试

- 示例插件：`examples/plugin-hello/`，只有源码与构建命令；编译产物放进 `<游戏目录>/plugin/`，文件名必须以 `.plugin.dll` 结尾。
- 测试桩：`tests/fixtures/`，仅用于 `script/selftest.py`，不进发布物。
- selftest 覆盖：无插件、缺导出、正常插件、多插件/Init 失败、普通文件名 DLL、删除插件恢复无插件状态。
