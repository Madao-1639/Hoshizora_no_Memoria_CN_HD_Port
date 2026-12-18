# 文档索引

本目录是《星空的记忆 -Wish upon a shooting star- HD-》简中 HD 移植补丁的文档体系。

**原则**：只写**当前成立的最新结论**与可复跑步骤；不写过程叙述、不保留废弃方案、不保留截图。过程证据放 `tmp/`（不提交），唯一例外是 `04-lessons-learned.md`。

---

## 阅读路径

| 目的 | 先读 |
|---|---|
| 了解 depot 差异与问题来源 | [01-baseline.md](01-baseline.md) |
| 了解 `.hcb` 脚本容器格式 | [02-hcb-format.md](02-hcb-format.md) |
| 引擎行为（脚本选择、编码、字体、资源查找） | [03-engine-mechanics.md](03-engine-mechanics.md) |
| 补丁形态、字节改动、验收方式 | [05-patch-design.md](05-patch-design.md) |
| 插件宿主接口与插件放置规则 | [06-plugin-host.md](06-plugin-host.md) |
| 踩坑与返工教训 | [04-lessons-learned.md](04-lessons-learned.md) |

---

## 文档清单

| 文档 | 写什么（不写什么） |
|---|---|
| [01-baseline.md](01-baseline.md) | 安装信息、两个 exe 的身份、语言切换的文件差异、三种「混合」的来源、备份。*不写*引擎运行时行为 |
| [02-hcb-format.md](02-hcb-format.md) | **静态格式**：整体布局、header 字段、28 个 opcode 的指令编码、往返校验方式 |
| [03-engine-mechanics.md](03-engine-mechanics.md) | **引擎运行时行为**：脚本选择规则（`FindFirstFileA` + 字典序）、文本编码与字符切分、字体、资源查找（松散优先、失败回退 `.bin`、归档格式与 `0x441f60` 流程）、绘制行为、分辨率与坐标。*不写*素材数据、补丁方针、实现细节、实验过程 |
| [04-lessons-learned.md](04-lessons-learned.md) | 踩坑与返工教训：每条给出「当初的错判 → 正确的验证手段」。*允许写过程* |
| [05-patch-design.md](05-patch-design.md) | 交付物构成、**素材处置方针与实测数据**（完备性优先、零放大、`graph/` 全不动、立绘构造规则、对账、应用与还原）、字节补丁、校验与复现、已知限制。*不写*引擎行为 |
| [06-plugin-host.md](06-plugin-host.md) | 可选插件宿主：放置/加载/失败策略、C ABI、线程与 PostInit 时机、日志、脚本区段指纹、插件责任 |
