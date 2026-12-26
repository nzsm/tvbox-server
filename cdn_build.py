#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cdn_build.py —— 生成整套「国内可直连」版本（走 jsDelivr 而不是 raw.githubusercontent）

为什么必须整套换：
  只把入口 all.json 换成镜像没用 —— 配置里的 jar、规则文件、直播列表仍是 raw 地址，
  国内照样拉不到，表现还是「站名出来了、点进去空」。

产出：
  all_cdn.json / cf_cdn.json / t6_cdn.json / hl6_cdn.json / xq_cdn.json
  index.json      多仓入口（TVBox 里能按分组建多个仓，也能直接选「全部」）
"""
import json, os, re

REPO = os.path.dirname(os.path.abspath(__file__))
RAW = 'https://raw.githubusercontent.com/nzsm/tvbox-server/main/'
CDN = 'https://cdn.jsdelivr.net/gh/nzsm/tvbox-server@main/'
SRC = ['cf.json', 't6.json', 'hl6.json', 'xq.json', 'all.json']


def load(p):
    raw = open(p, encoding='utf-8-sig').read()
    return json.loads('\n'.join(l for l in raw.splitlines() if not l.strip().startswith('//')))


def swap(u):
    if not isinstance(u, str):
        return u
    # .jar 走 jsDelivr 会被 403，必须留 raw（播放器能加载配置就说明 raw 通）
    if u.endswith('.jar') or '/jar/' in u:
        return u
    return u.replace(RAW, CDN)


def swap_deep(o):
    if isinstance(o, str):
        return swap(o)
    if isinstance(o, list):
        return [swap_deep(x) for x in o]
    if isinstance(o, dict):
        return {k: swap_deep(v) for k, v in o.items()}
    return o


def main():
    out = {}
    for f in SRC:
        if not os.path.exists(f):
            continue
        d = load(f)
        d = swap_deep(d)
        name = f.replace('.json', '_cdn.json')
        json.dump(d, open(name, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        n = len(d.get('sites') or [])
        out[f] = (name, n)
        print('%-10s → %-14s %d 站' % (f, name, n))

    idx = {'urls': [
        {'name': '🧿 全部（%d 站，推荐）' % out.get('all.json', ('', 0))[1],
         'url': CDN + out['all.json'][0] if 'all.json' in out else ''},
        {'name': '纯福利 · %d 站' % out.get('cf.json', ('', 0))[1], 'url': CDN + 'cf_cdn.json'},
        {'name': 'hailiantian · %d 站' % out.get('hl6.json', ('', 0))[1], 'url': CDN + 'hl6_cdn.json'},
        {'name': 'XYQHike · %d 站' % out.get('xq.json', ('', 0))[1], 'url': CDN + 'xq_cdn.json'},
        {'name': '666tv · %d 站' % out.get('t6.json', ('', 0))[1], 'url': CDN + 't6_cdn.json'},
    ]}
    json.dump(idx, open('index.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('\nindex.json 写好（多仓入口，可分开选也可选「全部」）')


if __name__ == '__main__':
    main()
