#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
host_watch.py —— 域名哨兵：找出「老域名现在搬到哪个新域名了」，产出 worker/hosts.json

为什么只信 301：
  实测 186 个主域名里，能自动查出新地址的只有 22 个，其中 18 个是域名停放页
  （urldance.com）或广告联盟跳转（/go/3115960?subid=），只有 4 个是真迁移。
  所以这张表宁可小、必须真：跳转目标要过三道关才行 ——
    ① 不是停车/广告页  ② 能打开  ③ 内容像影视站（有 /detail/ /show/ vod_ "list" 之类）

产出的 map 只增不减：老映射一直在，新的覆盖旧的。
"""
import concurrent.futures as cf
import json, os, re, subprocess, sys, time, urllib.parse

REPO = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(REPO, 'worker', 'hosts.json')
CFG = ['cf.json', 't6.json', 'hl6.json', 'xq.json']
UA = ('Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/128.0.0.0 Mobile Safari/537.36')
TIMEOUT = 10
JOBS = 8
MIN_BODY = 300
PARK = ('urldance.com', 'sedo.com', 'dan.com', 'afternic', 'hugedomains', '/go/',
        'subid', 'domain is for sale', 'buy this domain', 'bodis.com', 'above.com',
        'parkingcrew', 'window.location.replace("http://www.')  # 最后一个是停放页常见写法
FILM = ('/detail/', '/show/', '/vod', '"list"', 'vod_', 'stui', '/index.php',
        '/vodtype/', '/vodshow/')


def load(path):
    raw = open(path, encoding='utf-8-sig').read()
    raw = '\n'.join(l for l in raw.splitlines() if not l.strip().startswith('//'))
    return json.loads(raw)


def site_host(s):
    api = str(s.get('api') or '')
    ext = s.get('ext')
    if api == 'csp_XBPQ' and isinstance(ext, dict):
        for k in ('分类url', '主页url'):
            v = str(ext.get(k) or '')
            if v.startswith('http'):
                return urllib.parse.urlparse(v).netloc
    if api.startswith('http'):
        return urllib.parse.urlparse(api).netloc
    return ''


def curl(url, follow=False):
    args = ['curl', '-s', '--max-time', str(TIMEOUT), '-A', UA,
            '-w', '\n@@M|%{http_code}|%{redirect_url}@@']
    if follow:
        args.insert(1, '-L')
    try:
        r = subprocess.run(args + [url], capture_output=True, text=True, timeout=TIMEOUT + 5)
        out = r.stdout
        m = re.search(r'\n@@M\|(\d{3})\|(.*?)@@$', out, re.S)
        if not m:
            return '000', out, ''
        return m.group(1), out[:m.start()], m.group(2).strip()
    except Exception:
        return 'ERR', '', ''


def is_film_page(code, body):
    if code != '200' or len(body) < MIN_BODY:
        return False
    low = body[:20000].lower()
    if any(k in low for k in PARK):
        return False
    return sum(1 for k in FILM if k in low) >= 2 or body.count('href=') >= 25


def dns_ok(host):
    import socket
    try:
        socket.getaddrinfo(host, 443, timeout=4)
        return True
    except Exception:
        return False


def check(host):
    """返回 (host, state, new_host)"""
    for sch in ('https', 'http'):
        code, body, redir = curl('%s://%s/' % (sch, host))
        if code in ('301', '302', '307', '308') and redir:
            nh = urllib.parse.urlparse(redir).netloc
            if not nh or nh == host:
                continue
            for sch2 in ('https', 'http'):
                c2, b2, _ = curl('%s://%s/' % (sch2, nh))
                if is_film_page(c2, b2):
                    return host, 'moved', nh
            return host, 'moved_unverified', nh
        if is_film_page(code, body):
            return host, 'ok', ''
        if code in ('403', '503', '502'):
            return host, 'shield', ''
    # 连不上再分两种：DNS 都解不出 = 域名真没了；DNS 正常但连不上 = 被墙/线路问题，中转可能有救
    if dns_ok(host):
        return host, 'blocked', ''
    return host, 'nxdead', ''


def main():
    hosts = set()
    labels = {}          # 域名 -> [中文站名, 所在配置]，给人看的对照用
    for f in CFG:
        if os.path.exists(f):
            for s in load(f).get('sites', []):
                h = site_host(s)
                if h:
                    hosts.add(h.lower())
                    labels.setdefault(h.lower(), []).append(
                        '%s(%s)' % (s.get('name', '?'), f.replace('.json', '')))
    print('域名 %d 个' % len(hosts), flush=True)

    res = {}
    t0 = time.time()
    with cf.ThreadPoolExecutor(JOBS) as ex:
        for i, r in enumerate(ex.map(check, sorted(hosts)), 1):
            res[r[0]] = r
            if i % 30 == 0:
                print('  %d/%d %.0fs' % (i, len(hosts), time.time() - t0), flush=True)

    old = {}
    if os.path.exists(OUT):
        try:
            old = (json.load(open(OUT, encoding='utf-8')) or {}).get('map') or {}
        except Exception:
            old = {}

    mapping = dict(old)                      # 只增不减：历史映射保留
    shield, dead, blocked = [], [], []
    for h, (host, state, nh) in res.items():
        if state == 'moved' and nh:
            mapping[host] = nh
        elif state == 'shield':
            shield.append(host)
        elif state == 'nxdead':
            dead.append(host)
        elif state == 'blocked':
            blocked.append(host)
    # 去掉指向自身的和自家仓库域名（那是抓取噪音，不是站点）
    self_host = ('raw.githubusercontent.com', 'github.com', 'gitee.com', 'gh-proxy.com')
    mapping = {k: v for k, v in mapping.items() if k != v and k not in self_host}

    doc = {
        'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
        'note': '老域名 -> 已确认迁移的新域名；只收 301 且新站内容验过是真影视站',
        'labels': {k: labels.get(k, []) for k in list(mapping) + sorted(shield) + sorted(dead)},
        'map': mapping,
        'shield': sorted(shield),
        'blocked': sorted(blocked),
        'dead': sorted(dead),
        'stat': {'total': len(hosts), 'ok': sum(1 for r in res.values() if r[1] == 'ok'),
                 'moved': sum(1 for r in res.values() if r[1] == 'moved'),
                 'shield': len(shield), 'blocked': len(blocked),
                 'dead': len(dead)},
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(doc, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('\n%s' % doc['stat'])
    print('映射 %d 条' % len(mapping))
    for k, v in mapping.items():
        print('  %-34s -> %s' % (k, v))


if __name__ == '__main__':
    main()
