#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
host_probe.py —— 域名级体检：这批主域名里，哪些死了、哪些自己 301 到新域名

只探域名，不逐站探（186 个域名 vs 680 个站，省 3/4 时间）。
判定：
  ok      200 且内容像数据
  moved   301/302 到新域名，且「新域名 + 原路径」能取到数据   ← 这就是「它原来的其他域名」
  shield  403/503/挑战页（Cloudflare 盾，域名没死，只是挡机器）
  dead    连不上 / NXDOMAIN
"""
import concurrent.futures as cf
import json, re, subprocess, sys, time, urllib.parse

UA = ('Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/128.0.0.0 Mobile Safari/537.36')
TIMEOUT = 8
JOBS = 8
MIN_BODY = 300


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


def alive(code, body):
    if code != '200' or len(body) < MIN_BODY:
        return False
    h = body[:30000]
    return ('"list"' in h or 'vod_' in h or 'href=' in h or '<html' in h.lower())


def probe_host(host):
    res = {'host': host}
    # 先试 https 根，再试 http 根
    for sch in ('https', 'http'):
        code, body, redir = curl('%s://%s/' % (sch, host))
        res['code_%s' % sch] = code
        if code in ('301', '302', '307', '308') and redir:
            nh = urllib.parse.urlparse(redir).netloc
            res['moved_to'] = nh
            res['redir'] = redir
            if nh and nh != host:
                # 新域名能不能取到数据？接口站试 api 路径，站群试首页
                c2, b2, _ = curl('https://%s/' % nh)
                if not alive(c2, b2):
                    c2, b2, _ = curl('http://%s/' % nh)
                res['new_alive'] = bool(alive(c2, b2))
                res['new_code'] = c2
            return res
        if alive(code, body):
            res['state'] = 'ok'
            return res
        if code in ('403', '503', '502'):
            res['state'] = 'shield'
            return res
    # 两个协议都不通
    c = res.get('code_https'), res.get('code_http')
    if '000' in c or 'ERR' in c:
        res['state'] = 'dead'
    else:
        res['state'] = 'dead'
    return res


def main():
    data = json.load(open('host_pool.json', encoding='utf-8'))
    hosts = sorted({s['host'] for s in data['sites']})
    print('待探域名 %d 个' % len(hosts), flush=True)
    out = []
    t0 = time.time()
    with cf.ThreadPoolExecutor(JOBS) as ex:
        for i, r in enumerate(ex.map(probe_host, hosts), 1):
            out.append(r)
            if i % 20 == 0:
                print('  %d/%d  %.0fs' % (i, len(hosts), time.time() - t0), flush=True)
    json.dump(out, open('host_probe.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    from collections import Counter
    cnt = Counter(r.get('state') or ('moved' if r.get('moved_to') else '?') for r in out)
    print('\n域名状态:', dict(cnt))
    moved = [r for r in out if r.get('moved_to') and r.get('new_alive')]
    print('能靠 301 换域名的: %d 个' % len(moved))
    for r in moved[:20]:
        print('  %-30s -> %-30s %s' % (r['host'], r['moved_to'], r.get('redir', '')[:60]))


if __name__ == '__main__':
    main()
