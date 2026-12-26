#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apply_hosts.py —— 把 hosts.json 里「已确认迁移的新域名」直接写进配置，不依赖 Worker

理由：既然换域名这件事本身不需要中转（只是把字符串换个主机名），
      就没必要为了这 4 条去注册 Cloudflare、去部署 Worker。

幂等：重复跑不会叠加；只替换主机名，路径/占位符一个字不动。
用法：python3 apply_hosts.py [--dry-run]
"""
import glob, json, os, sys

REPO = os.path.dirname(os.path.abspath(__file__))
HOSTS = os.path.join(REPO, 'worker', 'hosts.json')
CFG = ['cf.json', 't6.json', 'hl6.json', 'xq.json']
# 规则副本目录：中转版引用的本地规则，里面也可能写死了老域名
RULE_GLOB = ['cf/json/*.json', 'cf/js/*.js', 'cf/py/*.py',
             't6/**/*.json', 't6/**/*.js', 't6/**/*.py',
             'hl/**/*.json', 'hl/**/*.js', 'hl/**/*.py',
             'xq/XYQHike/*.json', 'xq/js/*.js']


def main():
    dry = '--dry-run' in sys.argv
    doc = json.load(open(HOSTS, encoding='utf-8'))
    mp = {k: v for k, v in (doc.get('map') or {}).items() if k and v and k != v}
    if not mp:
        print('hosts.json 里没有可用的映射')
        return
    print('映射 %d 条：' % len(mp))
    for k, v in mp.items():
        print('  %-30s -> %s' % (k, v))

    changed = []
    for f in CFG:
        if not os.path.exists(f):
            continue
        txt = open(f, encoding='utf-8').read()
        orig = txt
        n = 0
        for old, new in mp.items():
            c = txt.count(old)
            if c:
                txt = txt.replace(old, new)
                n += c
        if txt != orig:
            changed.append((f, n))
            if not dry:
                open(f, 'w', encoding='utf-8').write(txt)

    files = []
    for pat in RULE_GLOB:
        files += glob.glob(pat, recursive=True)
    rn = 0
    for p in files:
        try:
            txt = open(p, encoding='utf-8', errors='ignore').read()
        except Exception:
            continue
        orig = txt
        for old, new in mp.items():
            if old in txt:
                txt = txt.replace(old, new)
                rn += 1
        if txt != orig:
            changed.append((p, 1))
            if not dry:
                open(p, 'w', encoding='utf-8').write(txt)

    print('\n%s：%d 个文件被改，规则内替换 %d 处' % (
        '预演' if dry else '已写入', len(changed), rn))
    for f, n in changed[:20]:
        print('  %-40s %d 处' % (f, n))


if __name__ == '__main__':
    main()
