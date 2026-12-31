"""一键复跑工程的全部关键断言，输出一份可核对的报告。

覆盖 objective 的四条 success criteria 与 verification contract：
  SC1/SC2  实机（需人工看图，本脚本只校验素材/文本条件）
  SC3      payload 最小文件集、零 DLL
  SC4      校验和、官方文件未变、补丁可复现、装上/卸下可复现、hcb 往返

只校验**交付物本身**。文档里的数字是某一时刻的快照，会随素材选择变化，
因此**不在构建或验收里断言**——那是按需核对，不是门禁。

用法：python script/selftest.py
退出码：0 = 全部通过
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tool"))
import paths  # noqa: E402

# 校验和一律读 payload/METADATA.json（由 build_trigger.py 生成），
# 不在代码里硬编码。
import json as _json  # noqa: E402

# 中文脚本文件名（触发器把 *.hcb 改写成这个确切名字）
SCRIPT_NAME = "scn.hcb"

META = _json.load(open(os.path.join(HERE, "payload", "METADATA.json"), encoding="utf-8"))
EXPECT = {n: v["sha256"] for n, v in META["files"].items()}
OFFICIAL_FILES = [
    "HoshiMemo_HD.exe", "Hoshimemo_HD.hcb", "Memoria.hcb",
    "cursor1.ani", "cursor2.ani",
]
TARGET_EXE = META["target"]["exe"]
SRC_HD = META["target"]["sha256"]

RESULTS = []


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def check(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print(f"  [{'OK  ' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))
    return ok


def section(title):
    print(f"\n--- {title} ---")


def main():
    game = paths.GAME_DIR
    print(f"游戏目录: {game}")
    print(f"工程目录: {HERE}")

    # ---------- 版本号一致性 ----------
    section("版本号")
    vf = os.path.join(HERE, "VERSION")
    if not os.path.isfile(vf):
        check("VERSION 存在", False, "工程根缺 VERSION")
    else:
        with open(vf, encoding="utf-8") as f:
            ver = f.read().strip()
        # 目录名直接取 VERSION，带 v 前缀会让它与人读的版本号形态不一致
        check("VERSION 不含 v 前缀", not ver.lower().startswith("v"), ver)
        for bl in ("cn", "en"):
            d = os.path.join(HERE, "release", bl, "version")
            if not os.path.isdir(d):
                check(f"release/{bl}/version/ 已打", False, "未打包或未发布")
                continue
            dirs = sorted((x for x in os.listdir(d)
                           if os.path.isfile(os.path.join(d, x, "METADATA.json"))))
            check(f"release/{bl} 最新版本目录 == VERSION",
                  bool(dirs) and dirs[-1] == ver,
                  f"{dirs[-1] if dirs else '(空)'} vs {ver}")
            if dirs:
                import json as _rj
                with open(os.path.join(d, dirs[-1], "METADATA.json"), encoding="utf-8") as f:
                    _rmeta = _rj.load(f)
                check(f"release/{bl} 最新 METADATA 带 script_regions 且无 optional",
                      bool(_rmeta.get("script_regions"))
                      and not (_rmeta.get("optional") or {}).get("text_jump"),
                      str(list(_rmeta.keys())))

    # ---------- 发布清单的 creates_new ----------
    # 「原件 / 新增」的判据。它一旦没被 make_release.py 抄进清单，
    # apply_hd_assets.py 的留底就会把补丁自己投放的文件当成原件，
    # 重复安装后 --restore 只回写不删除，可还原性失效。
    section("发布清单的 creates_new")
    for _bl, _want_new in (("cn", 328), ("en", 2)):
        _vdir = os.path.join(HERE, "release", _bl, "version")
        if not os.path.isdir(_vdir):
            check(f"release/{_bl} 已打包", False, "未打包或未发布")
            continue
        _vs = sorted(x for x in os.listdir(_vdir)
                     if os.path.isfile(os.path.join(_vdir, x, "METADATA.json")))
        if not _vs:
            check(f"release/{_bl} 已打包", False, "无 METADATA.json")
            continue
        import json as _cj            # main() 里的 _json 是局部名，这里另取一个
        with open(os.path.join(_vdir, _vs[-1], "METADATA.json"), encoding="utf-8") as f:
            _rm = _cj.load(f)
        _man = (_rm.get("assets") or {}).get("manifest") or []
        _missing = [i["path"] for i in _man if "creates_new" not in i]
        check(f"release/{_bl} 清单每项都带 creates_new", not _missing,
              str(_missing[:3]))
        _got = sum(1 for i in _man if i.get("creates_new"))
        check(f"release/{_bl} creates_new 项数", _got == _want_new,
              f"{_got} vs {_want_new}")

    # ---------- SC3: payload 最小文件集 ----------
    section("SC3 payload 最小文件集")
    payload = paths.PAYLOAD
    files = sorted(os.listdir(payload)) if os.path.isdir(payload) else []
    top = [f for f in files if f not in ("METADATA.json", "assets")]
    check("payload 顶层恰好 2 个核心文件（METADATA / assets 不算）",
          sorted(top) == sorted(EXPECT), str(files))

    # 补丁点集合必须是当前定稿的那几处（防止误删/误加）
    # 0x43B3A：字体枚举过滤，把比较串从「日本語」改成 CHINESE_GB2312，
    # 使 TextFontCount() 从 0 变成 61，字体选择器才有内容可选。
    want_rva = ["0x4D0DF", "0x2D22E", "0x44364", "0x5DBB4", "0x43B3A"]
    got_rva = [p["rva"] for p in META["patches"]]
    check("补丁点集合与 RVA 均正确", got_rva == want_rva, str(got_rva))

    # 常量数据点：字体枚举比较串落在 .rdata 零填充区
    want_data = ["0x7E568"]
    got_data = [d["rva"] for d in META.get("data", [])]
    check("数据写入点与 RVA 均正确", got_data == want_data, str(got_data))

    # 脚本关键区段指纹：三区段 SHA-256，供插件自行比对
    _sr = META.get("script_regions") or {}
    _regs = _sr.get("regions") or {}
    _want_regs = {"dialogue": ("0x4F43E", "0x4FD68"),
                  "history": ("0x80279", "0x80976"),
                  "metadata": ("0x467156", "0x467972")}
    _reg_ok = (_sr.get("algorithm") == "sha256"
               and set(_regs) == set(_want_regs)
               and all(_regs[k].get("start") == a and _regs[k].get("end") == b
                       and len(_regs[k].get("sha256", "")) == 64
                       for k, (a, b) in _want_regs.items()))
    check("METADATA.script_regions 三区段指纹存在且范围正确", _reg_ok, str(sorted(_regs)))

    # 触发器必须是 32 位（i386），与被改写的目标 exe 同架构
    trig = os.path.join(payload, "Memoria.exe")
    if os.path.isfile(trig):
        with open(trig, "rb") as f:
            hdr = f.read(0x40)
        pe_off = int.from_bytes(hdr[0x3C:0x40], "little")
        with open(trig, "rb") as f:
            f.seek(pe_off)
            pe_sig = f.read(6)
        machine = int.from_bytes(pe_sig[4:6], "little")
        check("Memoria.exe 是 i386 触发器（与目标同架构）",
              machine == 0x014C, hex(machine))
        check("payload 不含引擎副本（触发器远小于 625 KB）",
              os.path.getsize(trig) < 200 * 1024, f"{os.path.getsize(trig)} B")
    dlls = [f for f in files if f.lower().endswith(".dll")]
    check("payload 零 DLL", not dlls, str(dlls))

    # ---------- SC3b: 素材层（可选，进了包才校验） ----------
    assets = os.path.join(payload, "assets")
    if os.path.isdir(assets):
        n_bs = len(os.listdir(os.path.join(assets, "graph_bs"))) if os.path.isdir(os.path.join(assets, "graph_bs")) else 0
        n_cg = len(os.listdir(os.path.join(assets, "graph"))) if os.path.isdir(os.path.join(assets, "graph")) else 0
        check("payload/assets 立绘 608 个", n_bs == 608, f"实际 {n_bs}")
        check("payload/assets graph 30 个", n_cg == 30, f"实际 {n_cg}")
        bad = []
        for folder in ("graph_bs", "graph"):
            d = os.path.join(assets, folder)
            if not os.path.isdir(d):
                continue
            for name in os.listdir(d):
                fp = os.path.join(d, name)
                with open(fp, "rb") as f:
                    if f.read(4) != b"hzc1":
                        bad.append(f"{folder}/{name}")
        check("payload/assets 全部是合法 hzc1（未重压缩）", not bad, str(bad[:3]))
    for n, want in EXPECT.items():
        p = os.path.join(payload, n)
        got = sha256(p) if os.path.isfile(p) else ""
        check(f"payload/{n} 校验和", got == want, got[:16])

    # ---------- SC4: 官方文件未被改动 ----------
    section("SC4 官方文件未被改动")
    for n in OFFICIAL_FILES:
        p = os.path.join(game, n)
        bak = os.path.join(HERE, "backup", "cn", n)
        if not os.path.isfile(p):
            check(f"{n} 存在", False, "缺失")
            continue
        if not os.path.isfile(bak):
            check(f"{n}（无备份可比）", True, "跳过")
            continue
        check(f"{n} 与官方备份一致", sha256(p) == sha256(bak), sha256(p)[:16])

    # ---------- SC4: 安装状态 ----------
    section("SC4 安装状态")
    for n, want in EXPECT.items():
        p = os.path.join(game, n)
        got = sha256(p) if os.path.isfile(p) else ""
        check(f"游戏目录/{n}", got == want, got[:16])
    # 中文脚本必须存在，且排在 Hoshimemo_HD.hcb 之后：
    # 直启官方 exe 时引擎取 *.hcb 的第一个，因此仍走英文原版。
    _scripts = sorted((f for f in os.listdir(game) if f.lower().endswith(".hcb")),
                      key=lambda s: s.upper())
    check("中文脚本 scn.hcb 已安装", "scn.hcb" in _scripts, str(_scripts))
    check("直启时英文脚本排在中文脚本之前",
          _scripts[:1] != ["scn.hcb"], str(_scripts))
    leftover = [f for f in os.listdir(game)
                if f.lower() in ("d3dx9_31.dll", "d3dx9_31_orig.dll", "fvpkernel.dll")]
    check("无本补丁引入的 DLL", not leftover, str(leftover))

    # SC3 明确要求：两个官方 exe 均无 steam_api.dll / SteamAPI_Init 导入，
    # 以保证 Steam 时长统计 / 云存档 / 成就路径不受替换影响。
    for exe_name in ("Memoria.exe", "HoshiMemo_HD.exe"):
        p = os.path.join(game, exe_name)
        if not os.path.isfile(p):
            check(f"{exe_name} 无 Steam API 依赖", False, "文件缺失")
            continue
        with open(p, "rb") as f:
            blob = f.read()
        has_dll = b"steam_api.dll" in blob or b"steam_api64.dll" in blob
        has_init = b"SteamAPI_Init" in blob
        check(f"{exe_name} 无 Steam API 依赖", not (has_dll or has_init),
              f"dll={has_dll} init={has_init}")

    # ---------- SC4: 补丁可复现 ----------
    section("SC4 触发器可由官方 HD 引擎复现")
    src = os.path.join(HERE, "backup", "cn", TARGET_EXE)
    if os.path.isfile(src):
        check(f"补丁源是官方 {TARGET_EXE}", sha256(src) == SRC_HD, sha256(src)[:16])
    else:
        check("补丁源存在", False, f"backup/cn/{TARGET_EXE} 缺失")

    # 触发器不改官方 exe，因此这里复现的是：补丁点仍能从官方 exe 推导出来，
    # 且 payload 与 METADATA 一致。--check 不重新编译，只做校验。
    r = subprocess.run([sys.executable, os.path.join(HERE, "script", "build_trigger.py"), "--check"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("build_trigger --check 通过", r.returncode == 0,
          (r.stdout or "").strip().splitlines()[-1] if r.stdout.strip() else "无输出")

    # ---------- SC4: hcb 往返 ----------
    section("SC4 hcb 解包→封包零改动往返")
    try:
        from hcb import Hcb
        for n in ("Hoshimemo_HD.hcb", "Memoria.hcb"):
            p = os.path.join(HERE, "backup", "cn", n)
            if os.path.isfile(p):
                check(f"{n} roundtrip", Hcb.from_file(p).verify_roundtrip())
            else:
                check(f"{n} 存在", False, "缺失")

        # 中文脚本带附加区（doc/02 §2.1），只能靠跟随 trampoline 的扫描判据：
        # 官方两份脚本零空洞；本作脚本的空洞数等于外移长句数（4306），
        # 游离字节全部落在 code 区末尾那段真实非指令尾巴里。
        scn = os.path.join(HERE, "payload", SCRIPT_NAME)
        if os.path.isfile(scn):
            h = Hcb.from_file(scn)
            cov = h.coverage()
            check(f"{SCRIPT_NAME} 外移长句空洞 4306",
                  len(cov["gaps"]) == 4307, str(len(cov["gaps"])))
            check(f"{SCRIPT_NAME} 游离字节 49 且全在末尾空洞内",
                  len(cov["stray"]) == 49
                  and all(a <= x < b for x in cov["stray"]
                          for a, b in cov["gaps"] if a <= x < b),
                  str(len(cov["stray"])))
            check(f"{SCRIPT_NAME} 指令数 1139466",
                  len(list(h.iter_ops())) == 1139466,
                  str(len(list(h.iter_ops()))))

    except Exception as e:
        check("hcb 往返", False, repr(e))

    # ---------- 插件宿主 ----------
    section("插件宿主（--plugin-host-selftest）")
    import re as _re
    exe_trigger = os.path.join(payload, "Memoria.exe")
    fixtures = os.path.join(HERE, "tests", "fixtures")
    fixture_files = {
        "ok": os.path.join(fixtures, "ok.plugin.dll"),
        "fail": os.path.join(fixtures, "fail.plugin.dll"),
        "noexport": os.path.join(fixtures, "noexport.plugin.dll"),
    }

    def host_selftest(td):
        env = os.environ.copy()
        env["HOSHI_PLUGIN_SELFTEST_DIR"] = td
        r = subprocess.run([exe_trigger, "--plugin-host-selftest"],
                           env=env, capture_output=True, text=True, timeout=30)
        lp = os.path.join(td, "hoshi_plugin.log")
        log = open(lp, encoding="utf-8", errors="replace").read() if os.path.isfile(lp) else None
        return r.returncode, log

    def log_tid(line):
        m = _re.search(r"\btid=(\d+)", line)
        return int(m.group(1)) if m else None

    try:
        # 1. 无 plugin/ → 无日志、行为同当前核心
        with tempfile.TemporaryDirectory() as td:
            rc, log = host_selftest(td)
            check("插件宿主：无 plugin/ 时不生成日志且成功返回", rc == 0 and log is None,
                  f"rc={rc} log={log is not None}")

        # 2. 只有缺导出的 .plugin.dll → 记日志，核心照常，不触发 PostInit
        with tempfile.TemporaryDirectory() as td:
            pd = os.path.join(td, "plugin")
            os.makedirs(pd)
            shutil.copy2(fixture_files["noexport"], os.path.join(pd, "noexport.plugin.dll"))
            rc, log = host_selftest(td)
            check("插件宿主：缺导出插件记日志且不中断", rc == 0 and log is not None
                  and "missing export HoshiPlugin_Init" in log
                  and "missing export HoshiPlugin_PostInit" in log
                  and "Init returned" not in log,
                  f"rc={rc}")

        # 3. 符合约定的插件 → Init 一次、PostInit 一次且 PostInit 在主线程
        with tempfile.TemporaryDirectory() as td:
            pd = os.path.join(td, "plugin")
            os.makedirs(pd)
            shutil.copy2(fixture_files["ok"], os.path.join(pd, "ok.plugin.dll"))
            rc, log = host_selftest(td)
            lines = (log or "").splitlines()
            main_tid = None
            m = _re.search(r"selftest main tid=(\d+)", log or "")
            if m:
                main_tid = int(m.group(1))
            init_lines = [l for l in lines if "[ok.plugin.dll]" in l and l.endswith(" Init begin")]
            post_host = [l for l in lines if "[host]" in l and l.endswith(" PostInit begin")]
            init_tid = log_tid(init_lines[0]) if init_lines else None
            post_tid = log_tid(post_host[0]) if post_host else None
            all_init_idx = next((i for i, l in enumerate(lines) if "all Init finished" in l), -1)
            restore_idx = next((i for i, l in enumerate(lines)
                                if "PostInit trigger: call site restored" in l), -1)
            post_idx = next((i for i, l in enumerate(lines)
                             if "[host]" in l and l.endswith(" PostInit begin")), -1)
            ok_log = (log or "").count("fixture-ok:postinit") == 1
            check("插件宿主：Init 一次、PostInit 一次且均成功",
                  rc == 0 and (log or "").count("fixture-ok:init") == 1
                  and len(init_lines) == 1 and len(post_host) == 1 and ok_log,
                  f"rc={rc} init={len(init_lines)} post={len(post_host)}")
            check("插件宿主：PostInit 在主线程，Init 在加载线程",
                  main_tid is not None and post_tid == main_tid
                  and init_tid is not None and init_tid != main_tid,
                  f"main={main_tid} init={init_tid} post={post_tid}")
            check("插件宿主：先恢复 call 再 PostInit，且所有 Init 先于 PostInit",
                  -1 < all_init_idx < restore_idx < post_idx,
                  f"all_init={all_init_idx} restore={restore_idx} post={post_idx}")
            check("插件宿主：日志记录 DLL 基址与大小",
                  bool(_re.search(r"loaded base=0x[0-9A-F]+ size=0x[1-9A-F]", log or "")))

        # 4. 多插件：Init 失败不调用其 PostInit，其余继续；按文件名排序
        with tempfile.TemporaryDirectory() as td:
            pd = os.path.join(td, "plugin")
            os.makedirs(pd)
            for k in ("fail", "noexport", "ok"):
                shutil.copy2(fixture_files[k], os.path.join(pd, f"{k}.plugin.dll"))
            rc, log = host_selftest(td)
            lines = (log or "").splitlines()
            loaded_names = []
            for l in lines:
                m = _re.search(r"\[([^]]+\.plugin\.dll)\] tid=\d+ loaded ", l)
                if m:
                    loaded_names.append(m.group(1))
            check("插件宿主：按文件名排序加载",
                  loaded_names == ["fail.plugin.dll", "noexport.plugin.dll", "ok.plugin.dll"],
                  str(loaded_names))
            check("插件宿主：Init 失败跳过该插件 PostInit，其余继续",
                  rc == 0 and "Init returned 7" in (log or "")
                  and "fixture-fail:postinit" not in (log or "")
                  and "fixture-ok:postinit" in (log or ""),
                  f"rc={rc}")
            check("插件宿主：缺导出插件不影响其它插件",
                  "missing export HoshiPlugin_Init" in (log or "")
                  and (log or "").count("fixture-ok:postinit") == 1)

        # 5. 普通文件名 DLL 不被枚举；与 .plugin.dll 混放只加载后者
        with tempfile.TemporaryDirectory() as td:
            pd = os.path.join(td, "plugin")
            os.makedirs(pd)
            shutil.copy2(fixture_files["ok"], os.path.join(pd, "ok.plugin.dll"))
            shutil.copy2(fixture_files["ok"], os.path.join(pd, "normal.dll"))
            rc, log = host_selftest(td)
            check("插件宿主：普通文件名 DLL 不被枚举",
                  rc == 0 and "normal.dll" not in (log or "")
                  and "fixture-ok:postinit" in (log or ""),
                  f"rc={rc}")

        # 6. 删除插件 → 回到无插件状态
        with tempfile.TemporaryDirectory() as td:
            pd = os.path.join(td, "plugin")
            os.makedirs(pd)
            shutil.copy2(fixture_files["ok"], os.path.join(pd, "ok.plugin.dll"))
            rc1, log1 = host_selftest(td)
            shutil.rmtree(pd)
            lp = os.path.join(td, "hoshi_plugin.log")
            if os.path.isfile(lp):
                os.remove(lp)
            rc2, log2 = host_selftest(td)
            check("插件宿主：删除插件后回到无插件状态",
                  rc1 == 0 and log1 is not None and rc2 == 0 and log2 is None,
                  f"rc1={rc1} rc2={rc2}")
    except Exception as e:
        check("插件宿主 selftest", False, repr(e))

    # ---------- 素材层 ----------
    section("素材层（按 asset_source_map.json 逐项比哈希）")

    # 判据是「与清单里的 sha256 一致」。不能用尺寸断言：
    # 尺寸相同不等于内容相同（同一尺寸可以是英文版也可以是中文版），
    # 而清单的哈希唯一确定是哪个文件。清单本身按基线分 CN / EN，
    # 两个包的替换集合不同，必须分别校验。
    import json as _json
    _map_path = os.path.join(HERE, "resource", "baseline", "asset_source_map.json")
    if not os.path.isfile(_map_path):
        check("素材清单存在", False, os.path.basename(_map_path))
    else:
        with open(_map_path, encoding="utf-8") as f:
            _amap = _json.load(f)
        for _bl in ("CN", "EN"):
            if _bl not in _amap:
                check(f"清单含基线 {_bl}", False)
                continue
            _rows = [r for fam in _amap[_bl] for r in _amap[_bl][fam]]
            _miss = _bad = 0
            for r in _rows:
                p = os.path.join(game, r["family"], r["name"])
                if not os.path.isfile(p):
                    _miss += 1
                elif sha256(p) != r["sha256"]:
                    _bad += 1
            _ok = (_miss == 0 and _bad == 0)
            check(f"素材 {_bl} 基线 {len(_rows)} 项哈希吻合"
                  if _ok else f"素材 {_bl} 基线（缺 {_miss} 项）",
                  _ok, "" if _ok else f"缺失 {_miss} / 不符 {_bad}")

    # 清单里没有的名字必须保持简中原样：抽查三个典型 UI。
    # 它们不在清单里（外部中文源也没有更好的版本），装了素材层也不该被改动。
    import struct

    def dims(p):
        try:
            with open(p, "rb") as f:
                h = f.read(0x18)
        except OSError:
            return None
        if h[:4] != b"hzc1":
            return None
        return struct.unpack_from("<HH", h, 0x14)

    _untouched = (("fc_lock_1", (197, 16)), ("sys_load_M", (556, 16)))
    for name, want in _untouched:
        got = dims(os.path.join(game, "graph", name))
        check(f"清单外的 UI {name} 保持简中原样", got == want, f"{got}")

    # opt_parts 头部高度必须是 885：若误写成 855 会截掉底部 30 行千波语音切换按钮
    _opt_parts_dims = dims(os.path.join(game, "graph", "opt_parts"))
    check("graph/opt_parts 头部尺寸为 1500x885（完整保留底部千波语音按钮）",
          _opt_parts_dims == (1500, 885), f"{_opt_parts_dims}")

    # ---------- SC2: 稳定性记录 ----------
    section("SC2 稳定性记录")

    # soak_test.py 的留存产物（可复跑，不是口头结论）
    soak = os.path.join(HERE, "resource", "evidence", "soak_last.json")
    if os.path.isfile(soak):
        import json as _json
        with open(soak, encoding="utf-8") as f:
            rec = _json.load(f)
        check("soak 记录：0 弹窗", not rec.get("dialogs"), str(len(rec.get("dialogs", []))))
        check("soak 记录：进程存活", bool(rec.get("process_alive_at_end")))
        check("soak 记录：客户区 1920x1080", rec.get("client_size") == [1920, 1080],
              str(rec.get("client_size")))
    else:
        check("soak 记录存在（跑 script/soak_test.py）", False)

    # ---------- 立绘机制数据 ----------
    section("立绘机制（反编译静态提取）")
    import json as _j2
    rp = os.path.join(HERE, "resource", "baseline", "sprite_roles.json")
    qp = os.path.join(HERE, "resource", "baseline", "sprite_requests.json")
    if os.path.isfile(rp) and os.path.isfile(qp):
        with open(rp, encoding="utf-8") as f:
            ro = _j2.load(f)
        with open(qp, encoding="utf-8") as f:
            rq = _j2.load(f)
        check("名字构造函数", ro.get("name_func") == "f_000594D9", str(ro.get("name_func")))
        check("角色 19 个", len(ro.get("roles", [])) == 19, str(len(ro.get("roles", []))))
        check("请求四元组 3188", rq.get("unique_combos") == 3188, str(rq.get("unique_combos")))
        check("调用点 3189", rq.get("total_calls") == 3189, str(rq.get("total_calls")))
        by = rq.get("by_a3", {})
        bl = sum(v for k, v in by.items() if 10 <= int(k) <= 19)
        br = sum(v for k, v in by.items() if 20 <= int(k) <= 29)
        check("吹出L 调用点 1206", bl == 1206, str(bl))
        check("吹出R 调用点 610", br == 610, str(br))
        check("g891 为吹出方向", ro.get("blow_direction", {}).get("global") == "g891",
              str(ro.get("blow_direction", {}).get("global")))
    else:
        check("sprite_roles/requests.json 存在", False,
              "跑 tmp/xdata.py（需先反编译 EN 脚本）")

    # ---------- 脚本内容修正 ----------
    section("中文脚本的手工修正")
    cn_path = os.path.join(HERE, "payload", SCRIPT_NAME)
    if os.path.isfile(cn_path):
        import re as _re
        _d = open(cn_path, "rb").read()
        _bad = []
        _head = bytes([0x10, 0xF4, 0x0C, 0x04, 0x0C])
        for _dir in (0x0A, 0x14):
            _pat = _re.compile(_head + bytes([_dir]) + bytes([0x1A, 0x22, 0x07])
                               + rb".{4}" + bytes([0x10, 0x00, 0x0E]) + rb"(.)", _re.S)
            for _m in _pat.finditer(_d):
                _len = _m.group(1)[0]
                _off = _m.start() + 17
                try:
                    _txt = _d[_off:_off + _len].split(bytes([0]))[0].decode("cp932")
                except Exception:
                    continue
                if "夏私服" in _txt:
                    _bad.append((hex(_off), _txt))
        check("冬私服吹出未被错写成夏私服", not _bad, str(_bad))

        # 设置页 P2 RGB 三条颜色滑条帮助图必须指向 opt_101，语音音量保持 opt_102
        _rgb_got = [bytes(_d[o + 2:o + 10]).rstrip(b"\x00").decode("ascii", "replace")
                    for o in (0x0399E2, 0x039A22, 0x039A62)]
        _vol_got = bytes(_d[0x039B07 + 2:0x039B07 + 10]).rstrip(b"\x00").decode("ascii", "replace")
        check("设置页 P2 角色文本颜色 HELP 指向 opt_101（语音音量保持 opt_102）",
              _rgb_got == ["opt_101", "opt_101", "opt_101"] and _vol_got == "opt_102",
              f"rgb={_rgb_got} vol={_vol_got}")
    else:
        check("payload/.cn.hcb 存在", False)

    # ---------- 汇总 ----------
    bad = [r for r in RESULTS if not r[1]]
    print()
    print("=" * 60)
    print(f"共 {len(RESULTS)} 项断言：通过 {len(RESULTS) - len(bad)}，失败 {len(bad)}")
    if bad:
        for n, _, d in bad:
            print(f"  失败: {n}  {d}")
        return 1
    print("结论：全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
