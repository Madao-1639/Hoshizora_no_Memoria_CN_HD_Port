"""从 EN 原生脚本提取立绘调用的静态数据（反编译法）。

为什么不用「解释器推演」
------------------------
旧版实现了一个精简的栈式解释器去跑名字构造函数，但要正确执行必须模拟
完整的多帧调用链（参数由外层函数逐层转传，1500+ 个函数无静态可追溯的
调用者）。实测其覆盖率仅 330/608，会把真实会被请求的文件判成「不请求」。

正确做法：用 rfvp 的 `hcb2lua_decompiler` 把 `.hcb` 反编译成 Lua，
直接从生成的代码里读常量——包装函数把前 4 个参数硬编码成字面量，
构造函数里的分支也是字面量，无需推演。

前置条件
--------
`hcb2lua_decompiler` 需要自行构建（见 README 的 Rust 说明）。默认从
环境变量 `HCB2LUA` 或 `<参考引擎>/rfvp/target/release/hcb2lua_decompiler.exe` 找。

产物
----
    resource/baseline/sprite_roles.json     角色表、a3/a5 后缀表、g891 语义
    resource/baseline/sprite_requests.json  3188 个 (角色,表情,服装,变体) 四元组

用法
----
    python script/analyze_sprites.py            # 只报告
    python script/analyze_sprites.py --write    # 刷新 resource/baseline/*.json
"""
import collections
import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'tool'))
import paths  # noqa: E402

OUT_DIR = os.path.join(HERE, 'resource', 'baseline')

# 角色 ID：反编译构造函数里角色段的出现顺序，即 arg0 的取值顺序
# （缺 18 / 20，最大到 21；与 sprite_requests.json 的 role 分布一致）
ROLE_IDS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 19, 21]
DECOMP_LUA = os.path.join(HERE, 'tmp', 'decomp', 'en_hd.lua')
SRC_HCB = os.path.join(paths.GAME_DIR_EN, 'Hoshimemo_HD.hcb')


def find_decompiler():
    """定位 hcb2lua_decompiler.exe。

    查找顺序：
      1. 环境变量 HCB2LUA
      2. 本仓库 tool/hcb2lua/（随仓库分发，见该目录的 README）
      3. 参考引擎的构建产物
    """
    env = os.environ.get('HCB2LUA')
    if env and os.path.isfile(env):
        return env
    p = os.path.join(HERE, 'tool', 'hcb2lua', 'hcb2lua_decompiler.exe')
    if os.path.isfile(p):
        return p
    if paths.ENGINES:
        p = os.path.join(paths.ENGINES, 'rfvp', 'target', 'release',
                         'hcb2lua_decompiler.exe')
        if os.path.isfile(p):
            return p
    return None


def decompile():
    """反编译 EN 脚本到 tmp/decomp/en_hd.lua（已存在则复用）。"""
    if os.path.isfile(DECOMP_LUA) and \
            os.path.getmtime(DECOMP_LUA) > os.path.getmtime(SRC_HCB):
        return DECOMP_LUA
    exe = find_decompiler()
    if exe is None:
        raise SystemExit(
            '找不到 hcb2lua_decompiler.exe。\n'
            '  构建方式见 README「Rust 工具链」一节，或用环境变量 HCB2LUA 指定路径。')
    os.makedirs(os.path.dirname(DECOMP_LUA), exist_ok=True)
    print('反编译 %s ...' % SRC_HCB)
    r = subprocess.run([exe, '-i', SRC_HCB, '-o', DECOMP_LUA],
                       capture_output=True, text=True, errors='replace')
    if r.returncode != 0 or not os.path.isfile(DECOMP_LUA):
        raise SystemExit('反编译失败：%s\n%s' % (r.returncode, r.stderr[:500]))
    return DECOMP_LUA


def parse(lua_path):
    text = io.open(lua_path, encoding='utf-8', errors='replace').read()

    # 名字构造函数：首个含 graph_bs/CHR_ 的函数
    i = text.find('graph_bs/CHR_')
    s = text.rfind('\nfunction ', 0, i) + 1
    name = re.match(r'function (\w+)', text[s:]).group(1)
    e = text.find('\nfunction ', s + 10)
    body = text[s:e if e > 0 else len(text)]

    # 角色段边界：每个 a0 = "graph_bs/CHR_xxx" 开启一段
    bounds = [(m.start(), m.group(1))
              for m in re.finditer(r'a0 = "graph_bs/CHR_([^"]*)"', body)]
    bounds.append((len(body), None))
    roles = [b[1] for b in bounds[:-1]]

    # 后缀必须按角色段提取：同一个 a3 数值在不同角色下含义不同
    SUF = re.compile(r'if a3 == (\d+) == 0 then.{0,300}?a0 = a0 \+ "([^"]+)"', re.S)
    suf_by_role = {}
    for k in range(len(bounds) - 1):
        a, role = bounds[k]
        b = bounds[k + 1][0]
        d = {}
        for m in SUF.finditer(body[a:b]):
            d[int(m.group(1))] = m.group(2)     # 同段后者覆盖前者
        suf_by_role[role] = d

    # 表情片段：a2 == N -> "_基"/"_喜"/...
    EMO = re.compile(
        r'if a2 == (\d+) == 0 then.{0,400}?a0 = a0 \+ "(_[^"]+)"', re.S)
    emo_by_role = {}
    for k in range(len(bounds) - 1):
        a, role = bounds[k]
        b = bounds[k + 1][0]
        d = {}
        for m in EMO.finditer(body[a:b]):
            d[int(m.group(1))] = m.group(2)
        emo_by_role[role] = d

    # 自动检出段内 bug：a3 的 +10/+20 后缀去掉 _吹出L/R 后应与基础 a3 一致
    bugs = []
    for role, d in suf_by_role.items():
        for v, sfx in d.items():
            if v < 10:
                continue
            base = v - 10 if v < 20 else v - 20
            if base not in d:
                continue
            norm = sfx.replace('_吹出L', '').replace('_吹出R', '')
            norm = norm.replace('n乗り', '_乗り').replace('n飛び', '_飛び')
            if norm != d[base]:
                bugs.append({'role': role, 'a3': v,
                             'base_a3': base,
                             'base_suffix': d[base],
                             'actual': sfx,
                             'expected': d[base] + ('_吹出L' if v < 20 else '_吹出R')})

    VAR = re.compile(r'if a5 == (-?\d+) == 0 then.{0,300}?a0 = a0 \+ "([^"\s]+)"', re.S)
    variants = {int(m.group(1)): m.group(2) for m in VAR.finditer(body)}

    # 吹出方向写入点：popglobal g891
    gname = 'g891'
    writes = collections.Counter()
    for m in re.finditer(r'(\w+) = (\d+)\s*\n\s*__pc', body):
        pass
    # setter 在构造函数外，全局搜
    setter_writes = []
    for m in re.finditer(r'if (\w+) == (\d+) == 0 then\s*\n\s*__pc = \d+\s*\n\s*else\s*\n\s*__pc = \d+\s*\n\s*end\s*\n\s*elseif __pc == \d+ then\s*\n\s*(\w+) = (\d+)', text):
        setter_writes.append(m.groups())

    CALL = re.compile(
        r'%s\(\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,'
        % re.escape(name))
    quads = collections.Counter(tuple(int(m.group(i)) for i in range(1, 5))
                                for m in CALL.finditer(text))
    n_wrappers = len(CALL.findall(text))
    return dict(name=name, roles=roles, suf_by_role=suf_by_role,
                emo_by_role=emo_by_role, bugs=bugs, variants=variants,
                quads=quads, wrappers=n_wrappers)


def main(argv):
    lua = decompile()
    d = parse(lua)
    quads = d['quads']
    bl = sum(n for q, n in quads.items() if 10 <= q[3] <= 19)
    br = sum(n for q, n in quads.items() if 20 <= q[3] <= 29)

    print('名字构造函数: %s' % d['name'])
    print('包装函数调用点: %d' % d['wrappers'])
    print('唯一四元组: %d' % len(quads))
    print('角色: %d 个' % len(d['roles']))
    print('吹出L 调用点: %d   吹出R 调用点: %d' % (bl, br))
    print('a5 变体: %r' % d['variants'])
    if d['bugs']:
        print()
        print('检出段内后缀不一致（官方脚本 bug）%d 处:' % len(d['bugs']))
        for b in d['bugs']:
            print('   %-8s a3=%-3d 实际 %-24s 应为 %s'
                  % (b['role'], b['a3'], b['actual'], b['expected']))
    else:
        print()
        print('段内后缀一致，未检出 bug')

    if '--write' not in argv:
        print('\n（加 --write 刷新 resource/baseline/*.json）')
        return 0

    os.makedirs(OUT_DIR, exist_ok=True)
    meta = {
        'source': os.path.basename(SRC_HCB),
        'decompiler': 'rfvp/crates/hcb2lua_decompiler',
        'name_func': d['name'],
        'wrapper_calls': d['wrappers'],
        'roles': ['CHR_' + r for r in d['roles']],
        # 角色 ID 按脚本里出现的顺序递增（缺 18/20，到 21 结束）
        'role_ids': {str(i): r for i, r in zip(ROLE_IDS, d['roles'])},
        'suffix_by_role': {r: {str(k): v for k, v in sorted(dd.items())}
                           for r, dd in d['suf_by_role'].items()},
        'emo_by_role': {r: {str(k): v for k, v in sorted(dd.items())}
                        for r, dd in d['emo_by_role'].items()},
        'suffix_bugs': d['bugs'],
        'variant_by_a5': {str(k): v for k, v in d['variants'].items()},
        'blow_direction': {
            'global': 'g891',
            'values': {'0': '无偏移', '1': '+10 → _吹出L', '2': '+20 → _吹出R'},
        },
    }
    req = {
        'unique_combos': len(quads),
        'total_calls': sum(quads.values()),
        'blow_L': bl,
        'blow_R': br,
        'by_a3': {str(k): v for k, v in sorted(
            collections.Counter(q[3] for q in quads.elements()).items())},
        'combos': [{'role': a, 'emo': b, 'wear': c, 'a3': dd, 'calls': n}
                   for (a, b, c, dd), n in sorted(quads.items())],
    }
    io.open(os.path.join(OUT_DIR, 'sprite_roles.json'), 'w',
            encoding='utf-8').write(json.dumps(meta, ensure_ascii=False, indent=1))
    io.open(os.path.join(OUT_DIR, 'sprite_requests.json'), 'w',
            encoding='utf-8').write(json.dumps(req, ensure_ascii=False, indent=1))
    print('\n已写入 resource/baseline/sprite_roles.json 与 sprite_requests.json')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
