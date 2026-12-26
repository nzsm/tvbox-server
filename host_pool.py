#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
host_pool.py —— 给每个站找「同一个站的其他域名」候选池

用户的话：「这域名死的话，能不能做成动态域名？针对它原先的，是不是有其他的域名？」

做法：不猜域名，只从三个有依据的地方收候选
  1) 同一条规则文件里出现的其它域名   —— 上游自己在规则里写的备用/图片/搜索域名
  2) 同名规则文件在别的目录里的副本     —— 同一条规则被搬过多次，副本里可能是新域名
  3) 同站名（去掉 emoji/装饰符后相同）在其它配置里的域名 —— 同一站在别处登记的地址

产出 hosts.json：
  {"ts": "...", "map": {"老域名": {"to": "新域名", "site": "站名", "why": "..."}}}
Worker 和配置重写都读它，播放器一个字不用改。
"""
import json, os, re, sys, glob, urllib.parse

REPO = os.path.dirname(os.path.abspath(__file__))
CFG = ['cf.json', 't6.json', 'hl6.json', 'xq.json']
DOM = re.compile(r'https?://([A-Za-z0-9.\-]+\.[A-Za-z]{2,})')
SKIP_HOST = {'raw.githubusercontent.com', 'github.com', 'gh-proxy.com', 'ghfast.top',
             'workers.dev', 'cdn.jsdelivr.net', 'gitee.com', 'gcore.jsdelivr.net'}
# 这些不是主站域名，只是图片/统计/公共库
SKIP_SUB = ('cdn.', 'img.', 'static.', 'assets.', 'p.', 'pic.')


def is_site_host(h):
    h = h.lower()
    if any(h == s or h.endswith('.' + s) for s in SKIP_HOST):
        return False
    if h.startswith(SKIP_SUB):
        return False
    return True


def load(path):
    raw = open(path, encoding='utf-8-sig').read()
    raw = '\n'.join(l for l in raw.splitlines() if not l.strip().startswith('//'))
    return json.loads(raw)


def site_addr(s):
    """返回 (地址字符串, 主域名)"""
    api = str(s.get('api') or '')
    ext = s.get('ext')
    if api == 'csp_XBPQ' and isinstance(ext, dict):
        for k in ('分类url', '主页url'):
            v = str(ext.get(k) or '')
            if v.startswith('http'):
                return v, urllib.parse.urlparse(v).netloc
    if api.startswith('http'):
        return api, urllib.parse.urlparse(api).netloc
    if isinstance(ext, str) and ext.startswith('http'):
        return ext, urllib.parse.urlparse(ext).netloc
    return '', ''


def norm_name(n):
    n = re.sub(r'[^\u4e00-\u9fa5A-Za-z0-9]', '', n or '')
    return n.lower()


def collect_hosts(text):
    return {m.group(1).lower() for m in DOM.finditer(text) if is_site_host(m.group(1))}


def main():
    # 1. 全部主配置：站名 -> 域名列表；域名 -> 站名
    sites = []
    name_hosts = {}
    host_names = {}
    for f in CFG:
        if not os.path.exists(f):
            continue
        for s in load(f).get('sites', []):
            addr, host = site_addr(s)
            if not host:
                continue
            nm = norm_name(s.get('name', ''))
            sites.append({'cfg': f, 'name': s.get('name', ''), 'key': nm,
                          'host': host, 'addr': addr})
            if nm:
                name_hosts.setdefault(nm, set()).add(host)
            host_names.setdefault(host, set()).add(s.get('name', ''))

    # 2. 规则文件：文件名 -> 域名集合；域名 -> 文件名集合
    file_hosts, host_files = {}, {}
    rule_files = []
    for pat in ('cf/json/*.json', 'cf/py/*.py', 'cf/js/*.js', 'cf/lib/*.js',
                't6/**/*.json', 't6/**/*.js', 't6/**/*.py',
                'hl/**/*.json', 'hl/**/*.js', 'hl/**/*.py',
                'xq/XYQHike/*.json', 'xq/js/*.js'):
        rule_files += glob.glob(pat, recursive=True)
    import hashlib
    fp_hosts = {}          # 内容指纹 -> 域名集合（同一份规则的不同副本 = 同站，域名不同就是换了域名）
    for p in rule_files:
        try:
            txt = open(p, encoding='utf-8', errors='ignore').read()
        except Exception:
            continue
        hs = collect_hosts(txt)
        if not hs:
            continue
        fp = hashlib.md5(re.sub(r'https?://[A-Za-z0-9.\-]+', '<H>', txt)
                         .encode('utf-8', 'ignore')).hexdigest()[:12]
        fp_hosts.setdefault(fp, set()).update(hs)
        b = os.path.basename(p)
        file_hosts.setdefault(b, set()).update(hs)
        for h in hs:
            host_files.setdefault(h, set()).add(b)
    # 域名 -> 指纹集合
    host_fp = {}
    for fp, hs in fp_hosts.items():
        for h in hs:
            host_fp.setdefault(h, set()).add(fp)

    # 3. 给每个站算候选
    out = []
    for s in sites:
        cand = {}   # host -> why
        nm = s['key']
        # a) 同站名在别处登记的域名
        for h in name_hosts.get(nm, ()):
            if h != s['host']:
                cand[h] = '同站名'
        # b) 该站规则文件里的其它域名
        rel = set()
        ext = None
        for f in CFG:
            if not os.path.exists(f):
                continue
            for x in load(f).get('sites', []):
                if x.get('name') == s['name'] and str(x.get('api')) == str(
                        [y for y in load(f)['sites'] if y.get('name') == s['name']][0].get('api')):
                    pass
        # 同名规则文件的其它副本里出现的域名
        for fn in host_files.get(s['host'], ()):
            for h in file_hosts.get(fn, ()):
                if h != s['host'] and h not in cand:
                    cand[h] = '同规则(%s)' % fn
        # 同一份规则内容（指纹相同）的其它域名 —— 这就是上游换域名后同一站的旧/新地址
        for fp in host_fp.get(s['host'], ()):
            for h in fp_hosts.get(fp, ()):
                if h != s['host']:
                    cand[h] = '同规则指纹' 
        out.append({**s, 'cand': cand})

    alive_pool = {h for s in out for h in s['cand']}
    # 报告
    print('站总数 %d，主域名 %d 个' % (len(out), len({s["host"] for s in out})))
    print('候选域名池 %d 个（去重）' % len(alive_pool))
    by = {}
    for s in out:
        n = len(s['cand'])
        by[n] = by.get(n, 0) + 1
    print('每站候选数分布:', dict(sorted(by.items())))
    print('\n候选最多的 15 站:')
    for s in sorted(out, key=lambda x: -len(x['cand']))[:15]:
        print('  %-22s %-34s %d 候补 %s' % (s['name'][:20], s['host'], len(s['cand']),
                                          list(s['cand'])[:3]))

    # 落盘待探测
    pool = {}
    for s in out:
        for h, why in s['cand'].items():
            pool.setdefault(h, {'why': why, 'for': []})['for'].append(s['name'])
    json.dump({'sites': out, 'pool': pool}, open('host_pool.json', 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('\n已写 host_pool.json')


if __name__ == '__main__':
    main()
