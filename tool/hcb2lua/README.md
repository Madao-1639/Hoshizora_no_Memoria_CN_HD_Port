# hcb2lua_decompiler

把 FVP `.hcb` 脚本反编译成可读 Lua。用于**静态确认脚本会请求哪些资源**，
避免自己写解释器推演（那需要完整多帧 VM 模拟，实测不可靠）。

## 来源

来自 `xmoezzz/rfvp` 的 `crates/hcb2lua_decompiler`，MPL-2.0。
本目录只放**构建产物**，源码不入库（在参考引擎仓库里）。

## 为什么用它

旧做法是写个精简解释器跑名字构造函数。问题：参数由外层函数逐层转传，
1500+ 个函数没有静态可追溯的调用者，解释器实测只能还原 330/608 个名字，
会把真实会被请求的文件误判成「不请求」。

反编译后**包装函数把前 4 个参数硬编码成字面量**，构造函数里的分支也是字面量，
直接读代码即得结论，不存在推演误差。

## 重新构建

需要 Rust（GNU 目标即可，无需 MSVC）与 GCC 9+：

```powershell
# 一次性：装 Rust（GNU 目标，装到项目自定位置）
$env:CARGO_HOME  = "<rust>/cargo"
$env:RUSTUP_HOME = "<rust>/rustup"
<下载的 rustup-init.exe> -y --no-modify-path `
  --default-host x86_64-pc-windows-gnu --default-toolchain stable --profile minimal

# 构建（PATH 里要有新版 mingw-w64 的 bin）
$env:PATH = "<mingw-w64-gcc16>/bin;$env:CARGO_HOME\bin;$env:PATH"
cd <参考引擎>/rfvp/crates/hcb2lua_decompiler
cargo build --release

# 复制产物
copy <参考引擎>/rfvp/target/release/hcb2lua_decompiler.exe tool/hcb2lua/
```

**为什么必须用新版 mingw**：conda 的 `m2w64` 是 GCC 5.3.0（2016），
缺 `libsynchronization.a`、`GetHostNameW`，且运行时错误依赖 `libgcj-16.dll`，
无法链接新版 Rust 产物。GCC 13+ 无此问题。

## 用法

```
hcb2lua_decompiler.exe -i <输入.hcb> -o <输出.lua> [-l sjis]
```

本项目通过 `script/analyze_sprites.py` 调用，产物在 `tmp/decomp/`（不入库）。

## 注意

- 生成的 Lua 是**状态机形式**（`__pc` 变量 + `elseif` 链），不是结构化代码。
  读逻辑时要按 `__pc` 跳转来跟，不能当作顺序代码。
- 局部变量与参数用 `a0..a12` / `l0..lN` 命名，与 VM 的栈槽一一对应。
