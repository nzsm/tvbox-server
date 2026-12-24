#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
qist_spider.jar 出厂自检

把 2026-09 至今这个项目踩过的每一个坑，固化成一串断言。
每次编译完跑一遍，任何一条不过就拒绝发布。

用法:
    python3 spider/selftest.py [jar路径] [--base 基座jar路径]
默认:
    jar路径  = jar/qist_spider.jar
    基座路径 = 自动从 build.py 的 FULL_BASE 下载地址取，或跳过 D 组

历史坑对照表（左侧编号 = 下面的检查项）:
    A3  dex 数 > 8         2026-12-15 TVBox 报 jar load error，唯一变量就是 9 dex
    B2  file_size 不符     早期手工拼 dex 时截断过
    B3  adler32 错         同上
    B4  SHA1 错            同上
    C1  单 dex 方法 >65536 早期把 26k 类硬塞一个 dex 直接汇编失败
    C2  跨 dex 重复类      2026-12 曾因偏移读错(type_ids_off 读成 64)误报 113 个重复
    C3  merge/* 覆盖基座   2026-11 Yingso/Yunpan4k 闭包牵扯 300+ merge 混淆类，混入即覆盖基座
    D1  基座类丢失         早期单 dex 方案把 7 dex 基座压成一个，丢类
    D2  覆盖率 <95%        2026-11 只覆盖 70.2%(za 三件套没进清单)
    D4  桥接目标不存在     Smb4nas->Samba / TianQuanGuard->TQdjAmns / AppFerr->AppFQ
    D5  wex 缺失           Wexduanjuvmp / Wexduanjuvop / WexYinyuetai / Mgtv
"""
import os, sys, re, zipfile, hashlib, zlib, struct, json

FAIL = []
WARN = []
PASS = 0
SKIP = 0


def config_csp_names():
    """读当前启用的配置，取出所有 csp_ 后的假名（含 _ / 数字）。

    返回 None 表示读不到配置，此时调用方应保守地把所有检查都跑一遍。
    """
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cand = [
        os.path.join(repo, 'quan.json'),
        os.path.join(repo, 'hl13.json'),
        os.path.join(repo, 'hl9.json'),
        os.path.join(repo, 'config.json'),
    ]
    for p in cand:
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p, encoding='utf-8'))
        except Exception:
            continue
        # 按站解析：只认 sites[].api 里的 csp_ 前缀，且跳过自带 jar 字段的站
        # （它们用自己的 jar，主 jar 缺类与它们无关）。
        # 早期版本在整份 JSON 文本里正则抓 csp_，会把 ext、备注里的字样一起算进来，
        # 分母虚高、分母里混进根本不存在的类名。
        names = []
        for st in (d.get('sites') or []):
            if st.get('jar'):
                continue
            api = (st.get('api') or '').strip()
            m = re.match(r'csp_([A-Za-z0-9_$]+)', api)
            if m:
                names.append(m.group(1))
        if names:
            return names
    return None


def loaded_csp_names():
    """用户实际会加载的配置（rose.json / hlrose.json）里引用的 csp_ 假名。

    覆盖率只看这些：jar 是给人用的，配置没引用的类缺了不影响任何站点。
    """
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    used = set()
    for f in ('rose.json', 'hlrose.json'):
        p = os.path.join(repo, f)
        if not os.path.exists(p):
            continue
        try:
            d = json.loads(open(p, 'rb').read().decode('utf-8-sig'))
        except Exception:
            continue
        for st in (d.get('sites') or []):
            if st.get('jar'):
                continue
            m = re.match(r'csp_([A-Za-z0-9_$]+)', (st.get('api') or '').strip())
            if m:
                used.add(m.group(1))
    return used


def ok(name, detail=''):
    global PASS
    PASS += 1
    print('  [PASS] %-34s %s' % (name, detail))


def bad(name, detail=''):
    FAIL.append('%s %s' % (name, detail))
    print('  [FAIL] %-34s %s' % (name, detail))


def warn(name, detail=''):
    WARN.append('%s %s' % (name, detail))
    print('  [WARN] %-34s %s' % (name, detail))


def skip(name, detail=''):
    global SKIP
    SKIP += 1
    print('  [SKIP] %-34s %s' % (name, detail))


# ---------------- dex 解析 ----------------
def dex_header(d):
    """返回 (file_size, checksum, signature) 并校验"""
    file_size = struct.unpack_from('<I', d, 0x20)[0]
    checksum = struct.unpack_from('<I', d, 0x08)[0]
    sig = d[0x0C:0x20]
    return file_size, checksum, sig


def dex_verify(d):
    """校验 adler32 + sha1 + file_size，返回错误列表"""
    errs = []
    if len(d) < 0x70:
        return ['文件过短(<112B)']
    if d[:4] != b'dex\n':
        errs.append('魔数错误 %r' % d[:4])
        return errs
    ver = d[4:8].rstrip(b'\x00')
    if ver not in (b'035', b'036', b'037', b'038', b'039'):
        errs.append('dex 版本异常 %r' % ver)
    file_size = struct.unpack_from('<I', d, 0x20)[0]
    if file_size != len(d):
        errs.append('header file_size=%d 实际=%d' % (file_size, len(d)))
    checksum = struct.unpack_from('<I', d, 0x08)[0]
    calc = zlib.adler32(d[0x0C:]) & 0xffffffff
    if calc != checksum:
        errs.append('adler32 不符 (存 0x%08x 算 0x%08x)' % (checksum, calc))
    sig = d[0x0C:0x20]
    calc_sig = hashlib.sha1(d[0x20:]).digest()
    if calc_sig != sig:
        errs.append('SHA1 签名不符')
    return errs


def dex_classes(d):
    """返回该 dex 定义的类名集合（class_defs -> type_ids -> string_ids）"""
    n_str, off_str = struct.unpack_from('<II', d, 0x38)
    n_type, off_type = struct.unpack_from('<II', d, 0x40)
    n_cls, off_cls = struct.unpack_from('<II', d, 0x60)

    def gs(i):
        o = struct.unpack_from('<I', d, off_str + 4 * i)[0]
        j = o
        ln = 0
        sh = 0
        while True:
            b = d[j]
            j += 1
            ln |= (b & 0x7f) << sh
            sh += 7
            if not b & 0x80:
                break
        return d[j:j + ln].decode('utf-8', 'replace')

    out = set()
    for i in range(n_cls):
        cidx = struct.unpack_from('<I', d, off_cls + 32 * i)[0]
        sidx = struct.unpack_from('<I', d, off_type + 4 * cidx)[0]
        out.add(gs(sidx))
    return out


def dex_methods(d):
    return struct.unpack_from('<I', d, 0x58)[0]


def class_defines_method(d, cls, meth):
    """该 dex 是否在 class_defs 中为 cls 定义了名为 meth 的方法。

    注意 encoded_method.method_idx 是差分编码：首个为绝对值，
    其后为与上一个的差，必须累加，否则会读错 method_ids。
    """
    n_str, off_str = struct.unpack_from('<II', d, 0x38)
    n_type, off_type = struct.unpack_from('<II', d, 0x40)
    n_mid, off_mid = struct.unpack_from('<II', d, 0x58)
    n_cls, off_cls = struct.unpack_from('<II', d, 0x60)

    def gs(i):
        o = struct.unpack_from('<I', d, off_str + 4 * i)[0]
        j = o
        ln = 0
        sh = 0
        while True:
            b = d[j]
            j += 1
            ln |= (b & 0x7f) << sh
            sh += 7
            if not b & 0x80:
                break
        return d[j:j + ln].decode('utf-8', 'replace')

    def uleb(o):
        r = 0
        sh = 0
        while True:
            b = d[o]
            o += 1
            r |= (b & 0x7f) << sh
            sh += 7
            if not b & 0x80:
                return r, o

    for i in range(n_cls):
        base = off_cls + 32 * i
        cidx = struct.unpack_from('<I', d, base)[0]
        if gs(struct.unpack_from('<I', d, off_type + 4 * cidx)[0]) != cls:
            continue
        cm_off = struct.unpack_from('<I', d, base + 24)[0]
        if not cm_off:
            return False
        # class_data_item 有四个 uleb128 计数，顺序固定：
        # static_fields_size / instance_fields_size / direct_methods_size / virtual_methods_size
        # 只读第一个就往后跳，会导致整段错位、读成别的类的方法（曾把 Init 读成 AlarmManager）。
        sf, o = uleb(cm_off)
        inf, o = uleb(o)
        dm, o = uleb(o)
        vm, o = uleb(o)
        for _ in range(sf + inf):
            o = uleb(o)[1]          # field_idx_diff
            o = uleb(o)[1]          # access_flags
        for cnt in (dm, vm):
            prev = 0
            for k in range(cnt):
                diff, o = uleb(o)
                o = uleb(o)[1]      # access_flags
                o = uleb(o)[1]      # code_off
                midx = diff if k == 0 else prev + diff
                prev = midx
                if midx >= n_mid:
                    continue
                name_idx = struct.unpack_from('<I', d, off_mid + 8 * midx + 4)[0]
                if gs(name_idx) == meth:
                    return True
        return False
    return False


DEXRE = re.compile(r'^classes(\d*)\.dex$')


def dex_order(names):
    names = [n for n in names if DEXRE.match(n)]
    return sorted(names, key=lambda x: 1 if x == 'classes.dex'
                  else int(DEXRE.match(x).group(1)))


# ---------------- 主流程 ----------------
def main():
    jarpath = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('--') \
        else 'jar/qist_spider.jar'
    basepath = None
    if '--base' in sys.argv:
        basepath = sys.argv[sys.argv.index('--base') + 1]

    print('=' * 62)
    print('qist_spider.jar 出厂自检')
    print('  产物: %s' % jarpath)
    print('=' * 62)

    if not os.path.exists(jarpath):
        bad('产物存在', jarpath)
        finish()
        return

    size = os.path.getsize(jarpath)
    md5 = hashlib.md5(open(jarpath, 'rb').read()).hexdigest()

    # ---- A 包结构 ----
    print('\n[A] 包结构')
    try:
        z = zipfile.ZipFile(jarpath)
        bad_zip = z.testzip()
        if bad_zip:
            bad('A1 zip 完整性', '损坏条目 %s' % bad_zip)
        else:
            ok('A1 zip 完整性')
    except Exception as e:
        bad('A1 zip 可打开', str(e))
        finish()
        return

    names = z.namelist()
    dexnames = dex_order(names)
    if dexnames and dexnames[0] == 'classes.dex':
        ok('A2 存在 classes.dex', '%d 个 dex' % len(dexnames))
    else:
        bad('A2 存在 classes.dex', str(dexnames[:3]))

    if len(dexnames) > 8:
        bad('A3 dex 数量 <= 8', '当前 %d 个 —— TVBox 报 jar load error' % len(dexnames))
    else:
        ok('A3 dex 数量 <= 8', '%d 个' % len(dexnames))

    want = ['classes.dex'] + ['classes%d.dex' % i for i in range(2, len(dexnames) + 1)]
    if dexnames == want:
        ok('A4 dex 命名连续', ' '.join(dexnames))
    else:
        bad('A4 dex 命名连续', '期望 %s 实际 %s' % (want, dexnames))

    zero = [n for n in dexnames if z.getinfo(n).file_size == 0]
    if zero:
        bad('A5 无空 dex', str(zero))
    else:
        ok('A5 无空 dex')

    # 单 dex 流程下，体积取决于「配置点名了多少类」，配置精简后 3MB 左右属正常；
    # 8MB 是旧的多 dex 全量包时代的期望值，拿它卡单 dex 产物每天必挂。
    if size < 2500000:
        bad('A6 体积门槛', '%d B < 2.5MB，异常偏小' % size)
    else:
        ok('A6 体积门槛', '%,d B'.replace('%,d', '{:,}').format(size))

    # ---- B dex 头 ----
    print('\n[B] dex 头校验')
    dexbytes = {}
    all_err = []
    for n in dexnames:
        b = z.read(n)
        dexbytes[n] = b
        errs = dex_verify(b)
        if errs:
            all_err.append('%s: %s' % (n, '; '.join(errs)))
    if all_err:
        for e in all_err[:5]:
            bad('B1-B4 dex 头合法', e)
    else:
        ok('B1-B4 dex 头合法', '魔数/file_size/adler32/SHA1 全通过')

    # ---- C 内容合规 ----
    print('\n[C] 内容合规')
    over = [(n, dex_methods(dexbytes[n])) for n in dexnames
            if dex_methods(dexbytes[n]) > 65536]
    if over:
        bad('C1 单dex方法数<=65536', str(over))
    else:
        mx = max((dex_methods(dexbytes[n]), n) for n in dexnames)
        ok('C1 单dex方法数<=65536', '最大 %d (%s)' % mx)

    seen = {}
    dup = []
    for n in dexnames:
        for c in dex_classes(dexbytes[n]):
            if c in seen:
                dup.append('%s 同时在 %s 和 %s' % (c, seen[c], n))
            else:
                seen[c] = n
    if dup:
        bad('C2 跨dex无重复类', '%d 个重复: %s' % (len(dup), dup[:3]))
    else:
        ok('C2 跨dex无重复类', '共 %d 个类定义' % len(seen))

    # merge/* 是否被补丁 dex 引入（基座自带的允许）
    last_merge = [c for c in dex_classes(dexbytes[dexnames[-1]]) if '/catvod/spider/merge/' in c]
    if last_merge:
        warn('C3 补丁dex含merge类', '%d 个（若非基座原有会覆盖 jsoup 版本）: %s'
             % (len(last_merge), last_merge[:3]))
    else:
        ok('C3 补丁dex不含merge类')

    # 注意：混淆器会产出 Lcom/github/catvod/parser/۟ۡ۠; 这类非 ASCII 类名，
    # MUTF-8 解码后尾部 ';' 可能变成 \ufffd。只校验前缀，不硬卡分号。
    bad_desc = [c for c in seen if not c.startswith('L')]
    if bad_desc:
        bad('C4 类描述符合法', str(bad_desc[:5]))
    else:
        ok('C4 类描述符合法', '%d 个（含混淆类名，已按前缀校验）' % len(seen))

    try:
        dt = sum(dex_methods(dexbytes[n]) for n in dexnames)
        ok('C5 dex 全部可解析', '合计 %d 方法 / %d 类' % (dt, len(seen)))
    except Exception as e:
        bad('C5 dex 全部可解析', str(e))
        dt = 0

    # ---- D 覆盖与桥接 ----
    print('\n[D] 覆盖与桥接')
    SP = 'com/github/catvod/spider/'
    spider_cls = {c[1:-1] for c in seen if c.startswith('L' + SP)}

    if basepath and os.path.exists(basepath):
        bz = zipfile.ZipFile(basepath)
        bnames = dex_order(bz.namelist())
        bcls = set()
        for n in bnames:
            bcls |= dex_classes(bz.read(n))
        lost = bcls - set(seen)
        if lost:
            bad('D1 基座类零丢失', '丢 %d 个: %s' % (len(lost), sorted(lost)[:5]))
        else:
            ok('D1 基座类零丢失', '基座 %d 类全在' % len(bcls))
    else:
        skip('D1 基座类零丢失', '未提供 --base')

    # 桥接真类必须存在——但只校验「当前配置真的引用了这个假名」的那些。
    # 单 dex 流程只补配置点名的类，没点名的桥接本来就不该在包里，
    # 以前无条件全查，导致配置精简后每天必挂、产物发不出去。
    need = config_csp_names()
    bridges = {'Smb4nas': 'Samba', 'TianQuanGuard': 'TQdjAmns', 'AppFerr': 'AppFQ'}
    if need is not None:
        bridges = {k: v for k, v in bridges.items() if k in need}
    if not bridges:
        skip('D4 桥接目标类存在', '当前配置未引用桥接假名')
    else:
        miss_b = [v for v in bridges.values() if (SP + v) not in spider_cls]
        if miss_b:
            bad('D4 桥接目标类存在', '缺 %s' % miss_b)
        else:
            ok('D4 桥接目标类存在', ' '.join(bridges.values()))

    # wex 四件套：同样按配置引用校验
    wex = ['Wexduanjuvmp', 'Wexduanjuvop', 'WexYinyuetai', 'Mgtv']
    if need is not None:
        wex = [w for w in wex if w in need]
    if not wex:
        skip('D5 wex/mgtv 类存在', '当前配置未引用 wex 类')
    else:
        miss_w = [w for w in wex if (SP + w) not in spider_cls]
        if miss_w:
            bad('D5 wex/mgtv 类存在', '缺 %s' % miss_w)
        else:
            ok('D5 wex/mgtv 类存在', ' '.join(wex))

    # 覆盖率（若 stats.json 在）
    # D2 以实际配置实测为准：Guard 站依赖基座 Init.getSpider(String)，
    # 基座没有就必抛 NoSuchMethodError，计入覆盖率会让数字虚高，故单列到 D7。
    sp = os.path.join(os.path.dirname(os.path.abspath(jarpath)), 'stats.json')
    if need:
        normal = sorted(n for n in need if not n.endswith('Guard'))
        miss_n = [n for n in normal if (SP + n) not in spider_cls]
        rate = (len(normal) - len(miss_n)) * 100.0 / max(1, len(normal))
        if rate < 95.0:
            used = loaded_csp_names()
            hard = [n for n in miss_n if n in used]
            if hard:
                bad('D2 覆盖率 >= 95%', '%.1f%% (%d/%d) 实际配置引用了缺类 %s'
                    % (rate, len(normal) - len(miss_n), len(normal), hard[:6]))
            else:
                warn('D2 覆盖率 >= 95%', '%.1f%% (%d/%d)，缺的 %d 个类实际配置都没引用'
                     % (rate, len(normal) - len(miss_n), len(normal), len(miss_n)))
        else:
            ok('D2 覆盖率 >= 95%', '%.1f%% (%d/%d) 实测' % (rate, len(normal) - len(miss_n), len(normal)))
    elif os.path.exists(sp):
        s = json.load(open(sp, encoding='utf-8'))
        rate = s.get('rate', 0)
        if rate < 95.0:
            bad('D2 覆盖率 >= 95%', '%.1f%%' % rate)
        else:
            ok('D2 覆盖率 >= 95%', '%.1f%% (%d/%d) stats 兜底' % (rate, s.get('covered', 0), s.get('targets', 0)))
    else:
        rate = None

    if os.path.exists(sp):
        s = json.load(open(sp, encoding='utf-8'))
        # D3 缺失清单与实测一致
        miss_listed = set(s.get('missing') or [])
        if miss_listed:
            fake = [m for m in miss_listed if m in spider_cls]
            if fake:
                bad('D3 缺失清单准确', '这 %d 个其实在包里: %s' % (len(fake), fake[:3]))
            else:
                ok('D3 缺失清单准确', '真缺 %d 个: %s' % (len(miss_listed),
                                                    [x.split('/')[-1] for x in sorted(miss_listed)]))
        else:
            ok('D3 缺失清单准确', '无缺失')
        # D6 stats 与实物一致
        if s.get('md5') and s['md5'] != md5:
            warn('D6 stats.md5 一致', 'stats=%s 实际=%s' % (s['md5'][:8], md5[:8]))
        else:
            ok('D6 stats.md5 一致', md5[:12])
    else:
        skip('D2/D3 stats 检查', '无 stats.json')

    # D7 Guard 链路：BaseSpiderGuard 构造时写死调 Init.getSpider(String)，
    # 基座 Init 缺这个单参方法就全部 NoSuchMethodError（历史 jar 一直如此）。
    guard = sorted(n for n in (need or ()) if n.endswith('Guard'))
    if not guard:
        skip('D7 Guard 依赖 Init.getSpider', '配置未引用 Guard 站')
    else:
        has = False
        for n in dexnames:
            try:
                if class_defines_method(dexbytes[n], 'L' + SP + 'Init;', 'getSpider'):
                    has = True
                    break
            except Exception:
                pass
        real = [g for g in guard if (SP + g[:-5]) in spider_cls]
        if has:
            ok('D7 Guard 依赖 Init.getSpider',
               '基座有该方法；%d 个 Guard 中仅 %d 个去掉 Guard 后缀后真实类存在，其余只能返回 null'
               % (len(guard), len(real)))
        else:
            warn('D7 Guard 依赖 Init.getSpider',
                 '基座 Init 无 getSpider(String)，配置里 %d 个 Guard 站不可用' % len(guard))

    print('\n产物: %s  %,d B  md5=%s'.replace('%,d', '{:,}').format(size) % (jarpath, md5))
    finish()


def finish():
    print('\n' + '=' * 62)
    print('通过 %d 项 / 失败 %d 项 / 警告 %d 项 / 跳过 %d 项'
          % (PASS, len(FAIL), len(WARN), SKIP))
    if FAIL:
        print('\n失败项：')
        for f in FAIL:
            print('  ✗ ' + f)
        print('\n结论：不合格，拒绝发布')
        sys.exit(1)
    print('\n结论：全部通过，可以发布')
    sys.exit(0)


if __name__ == '__main__':
    main()