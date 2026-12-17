#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把多 dex 包两两合并，减少 dex 数量（解析更快）。

策略：能合就合，合不了原样保留。
每对 dex 反编译到同一目录再汇编回一个 dex；
如果汇编失败（引用池超上限），这一对保持原样，不影响其他。

用法：
    python3 spider/merge_dex.py jar/qist_spider.jar [--out jar/qist_spider_m.jar]
"""

import os, sys, re, zipfile, shutil, subprocess, hashlib, json

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(ROOT)
WORK = os.path.join(ROOT, '.work')
TOOLS = os.path.join(ROOT, 'tools')

TOOL_NAMES = ['smali.jar', 'baksmali.jar', 'dexlib2.jar', 'util.jar',
              'antlr.jar', 'guava.jar', 'jcommander.jar']


def log(msg):
    print(msg, flush=True)


def classpath():
    paths = [os.path.join(TOOLS, n) for n in TOOL_NAMES]
    paths = [p for p in paths if os.path.exists(p)]
    if not paths:
        sys.exit('找不到工具 jar，请先放到 spider/tools/')
    return ':'.join(paths)


def dex_stat(data):
    """返回 (方法数, 类数)"""
    if len(data) < 112 or data[:4] != b'dex\n':
        return 0, 0
    import struct
    string_ids_size = struct.unpack_from('<I', data, 56)[0]
    class_defs_size = struct.unpack_from('<I', data, 96)[0]
    # 方法数：统计 method_ids 数量（偏移 88）
    method_ids_size = struct.unpack_from('<I', data, 88)[0]
    return method_ids_size, class_defs_size


def merge_two(dex_a, dex_b, out_path, tag):
    """把两个 dex 合并成一个；失败返回 None"""
    d = os.path.join(WORK, 'mg_' + tag)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)

    for i, raw in enumerate((dex_a, dex_b)):
        src = os.path.join(WORK, 'mg_%s_%d.dex' % (tag, i))
        open(src, 'wb').write(raw)
        r = subprocess.run(['java', '-Xmx3000m', '-cp', classpath(),
                            'org.jf.baksmali.Main', 'd', src, '-o', d],
                           capture_output=True, text=True)
        if r.returncode != 0:
            log('    %s 反编译失败：%s' % (tag, (r.stderr or '')[-300:]))
            shutil.rmtree(d, ignore_errors=True)
            return None
        os.remove(src)

    if os.path.exists(out_path):
        os.remove(out_path)
    r = subprocess.run(['java', '-Xmx3500m', '-cp', classpath(),
                        'org.jf.smali.Main', 'a', d, '-o', out_path],
                       capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out_path):
        log('    %s 汇编失败（引用池可能超限），保留原样' % tag)
        log('      ' + (r.stderr or '').strip().split('\n')[0][:160])
        shutil.rmtree(d, ignore_errors=True)
        return None

    shutil.rmtree(d, ignore_errors=True)
    return open(out_path, 'rb').read()


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, 'jar', 'qist_spider.jar')
    out = os.path.join(REPO, 'jar', 'qist_spider_m.jar')
    if '--out' in sys.argv:
        out = sys.argv[sys.argv.index('--out') + 1]

    z = zipfile.ZipFile(src)
    names = [n for n in z.namelist() if re.match(r'classes(\d*)\.dex$', n)]
    names.sort(key=lambda s: (0 if s == 'classes.dex' else 1, s))
    dexes = [z.read(n) for n in names]
    z.close()

    log('原包：%d 个 dex / %.2f MB' % (len(dexes), os.path.getsize(src) / 1048576.0))
    for n, d in zip(names, dexes):
        m, c = dex_stat(d)
        log('  %-14s %8d B  %5d 类  %6d 方法' % (n, len(d), c, m))

    # 两两配对：(0,1)(2,3)(4,5)(6,7)
    merged, used = [], [False] * len(dexes)
    i = 0
    while i < len(dexes):
        if i + 1 < len(dexes):
            tag = 'p%d' % i
            log('  合并 %s + %s ...' % (names[i], names[i + 1]))
            m1, c1 = dex_stat(dexes[i])
            m2, c2 = dex_stat(dexes[i + 1])
            if m1 + m2 > 64000:
                log('    方法数 %d 超 64000，跳过' % (m1 + m2))
                merged.append(dexes[i]); merged.append(dexes[i + 1])
                i += 2
                continue
            r = merge_two(dexes[i], dexes[i + 1], os.path.join(WORK, 'm_%s.dex' % tag), tag)
            if r:
                mm, cc = dex_stat(r)
                log('    成功：%d B / %d 类 / %d 方法' % (len(r), cc, mm))
                merged.append(r)
            else:
                merged.append(dexes[i]); merged.append(dexes[i + 1])
            i += 2
        else:
            merged.append(dexes[i])
            i += 1

    log('合并后：%d 个 dex' % len(merged))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.exists(out):
        os.remove(out)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for i, raw in enumerate(merged):
            name = 'classes.dex' if i == 0 else 'classes%d.dex' % (i + 1)
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zi.create_system = 3
            z.writestr(zi, raw)

    md5 = hashlib.md5(open(out, 'rb').read()).hexdigest()
    size = os.path.getsize(out)
    log('产物：%s  %d B  %.2f MB  md5 %s' % (out, size, size / 1048576.0, md5))

    total_m = total_c = 0
    zz = zipfile.ZipFile(out)
    for n in [x for x in zz.namelist() if x.endswith('.dex')]:
        m, c = dex_stat(zz.read(n))
        total_m += m; total_c += c
    zz.close()
    log('合计：%d 类 / %d 方法' % (total_c, total_m))
    log('原包：%d 类 / %d 方法' % (sum(dex_stat(d)[1] for d in dexes),
                                  sum(dex_stat(d)[0] for d in dexes)))


if __name__ == '__main__':
    main()