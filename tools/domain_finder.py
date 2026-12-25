#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""domain_finder —— 给影视源找备用域名（不猜域名，只从站点自己的证据里挖）

对 rose.json / hl13.json 里的每个站，按下面几条“站自己给的线索”找同站备用域名：
  1. 跳转链：Location 头里出现的新域名（最常见，换域名时老站会 301 过去）
  2. 证书 SAN：TLS 证书的 subjectAltName 里同名兄弟域名
  3. 首页外链：首页 HTML 里指向同模板、同标题的域名
  4. 搜索引擎：站名 + 关键词（可选，--search）

每个候选都要“验明正身”才算数：拉它的首页，标题相似度够高、或 maccms 的
api.php/provide/vod/?ac=list 能返回带 class 的 JSON，才收进候选池。
同名不同站的，一律丢弃。

用法：
  python3 tools/domain_finder.py --config rose.json --out domain_map.json
  python3 tools/domain_finder.py --config rose.json --only lebo,zp011
  python3 tools/domain_finder.py --config hl13.json --workers 6 --limit 60
"""
import argparse
import base64
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = 'okhttp/3.15.0'
TIMEOUT = 12
LOCK = threading.Lock()

# 本机出口被拦的特征：503 + 一百来字节的 envoy 报错，不代表站点死了
EGRESS_MARK = ('upstream connect error', 'disconnect/reset before headers',
               'connection timeout', 'no healthy upstream')


def _ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


CTX = _ctx()


def http(url, method='GET', timeout=TIMEOUT, follow=True):
    """返回 dict(code, body, final, hops)。hops 记录每一跳的 URL。"""
    hops = []

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            hops.append(newurl)
            if follow:
                return urllib.request.HTTPRedirectHandler.redirect_request(
                    self, req, fp, code, msg, headers, newurl)
            return None

    opener = urllib.request.build_opener(NoRedirect,
                                         urllib.request.HTTPSHandler(context=CTX))
    req = urllib.request.Request(url, method=method,
                                 headers={'User-Agent': UA,
                                          'Accept-Language': 'zh-CN,zh;q=0.9'})
    try:
        with opener.open(req, timeout=timeout) as r:
            return {'code': r.status, 'body': r.read(200000),
                    'final': r.geturl(), 'hops': hops}
    except urllib.error.HTTPError as e:
        try:
            body = e.read(4000)
        except Exception:
            body = b''
        return {'code': e.code, 'body': body, 'final': url, 'hops': hops}
    except Exception as e:
        return {'code': 0, 'body': str(e)[:200].encode(), 'final': url,
                'hops': hops}


def classify(res):
    """ok / redirect / egress / dead"""
    code, body = res['code'], res['body'] or b''
    low = body[:400].decode('utf-8', 'ignore').lower()
    if any(m in low for m in EGRESS_MARK):
        return 'egress'
    if code == 0:
        return 'dead'
    if 200 <= code < 300:
        return 'ok' if len(body) >= 500 else 'dead'
    return 'dead'


def host_of(url):
    try:
        return urllib.parse.urlsplit(url).netloc.lower()
    except Exception:
        return ''


def title_of(html):
    m = re.search(r'<title[^>]*>(.*?)</title>', html, re.S | re.I)
    if not m:
        return ''
    t = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', m.group(1))).strip()
    return t[:80]


def title_sim(a, b):
    """粗相似度：去标点后取 2-gram 交集占比，够用且不依赖第三方库"""
    def grams(s):
        s = re.sub(r'[\s\W_]+', '', s or '').lower()
        return {s[i:i + 2] for i in range(max(0, len(s) - 1))}
    ga, gb = grams(a), grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / min(len(ga), len(gb))


SEARCH_JUNK = ('bing.com', 'baidu.com', 'baike.', 'zhihu.com', 'douban.com',
                'wikipedia.org', 'so.com', 'sogou.com', '360.cn', 'google.',
                'weibo.com', 'bilibili.com', 'iqiyi.com', 'youku.com', 'qq.com',
                '163.com', 'sina.com', 'toutiao.com', 'csdn.net', 'github.com',
                'miit.gov.cn', 'mps.gov.cn', 'beian.', 'fandom.com', 'apple.com',
                'microsoft.com', 'amazon.', 'jd.com', 'taobao.com', 'tmall.com')


def bing_hosts(keyword, limit=10):
    """用必应搜「站名 官网 最新网址」，抽出结果域名。搜索引擎只给线索，是否同站仍要验明正身。"""
    q = urllib.parse.quote(keyword)
    res = http('https://www.bing.com/search?q=%s&setlang=zh-Hans&count=20' % q, timeout=16)
    if res['code'] != 200:
        return []
    html = (res['body'] or b'').decode('utf-8', 'ignore')
    raw_hosts = []
    for m in re.finditer(r'u=a1([A-Za-z0-9_\-%]+)', html):
        s64 = urllib.parse.unquote(m.group(1))
        s64 += '=' * (-len(s64) % 4)
        try:
            u = base64.urlsafe_b64decode(s64).decode('utf-8', 'ignore')
        except Exception:
            continue
        raw_hosts.append(host_of(u))
    for m in re.finditer(r'<cite[^>]*>(.*?)</cite>', html, re.S):
        t = re.sub(r'<[^>]+>', '', m.group(1)).strip()
        raw_hosts.append(re.sub(r'^https?://', '', t).split('/')[0].lower())
    out = []
    for h in raw_hosts:
        if not h or '.' not in h:
            continue
        if any(x in h for x in SEARCH_JUNK):
            continue
        if h not in out:
            out.append(h)
    return out[:limit]


def san_domains(host):
    """拿证书 SAN 里的域名（兄弟域名常在这里）"""
    try:
        out = subprocess.run(
            'echo | timeout 10 openssl s_client -connect %s:443 -servername %s 2>/dev/null '
            '| openssl x509 -noout -ext subjectAltName 2>/dev/null' % (host, host),
            shell=True, capture_output=True, timeout=15).stdout.decode('utf-8', 'ignore')
        return [d.strip().lower().lstrip('*.') for d in re.findall(r'DNS:([^\s,]+)', out)]
    except Exception:
        return []


def same_family(host, cand, base_host):
    """只认同一族：相同主域尾、或同前缀不同编号（lbapi9/lbapi8 那种）"""
    def core(h):
        return re.sub(r'^www\.', '', h)
    a, b = core(base_host), core(cand)
    if a == b:
        return True
    ta, tb = a.split('.'), b.split('.')
    if len(ta) >= 2 and len(tb) >= 2 and ta[-2:] == tb[-2:]:
        return True          # 同二级域
    # 同前缀 + 数字/字母尾（lbapi9 -> lbapiby）
    pa = re.sub(r'[0-9]+$', '', ta[0])
    pb = re.sub(r'[0-9]+$', '', tb[0])
    return len(pa) >= 4 and pa == pb and ta[-1] == tb[-1]


def maccms_ok(host):
    """type:1 采集站专用探针：能出带 class 的 JSON 就算这套接口活着"""
    for scheme in ('https', 'http'):
        for path in ('/api.php/provide/vod/at/json/?ac=list',
                     '/api.php/provide/vod/?ac=list'):
            res = http('%s://%s%s' % (scheme, host, path), timeout=10)
            if classify(res) != 'ok':
                continue
            try:
                j = json.loads((res['body'] or b'').decode('utf-8', 'ignore'))
            except Exception:
                continue
            if j.get('class'):
                return True
    return False


def discover(site, search=False):
    """对一个站做发现，返回 dict"""
    key = site.get('key') or site.get('name')
    name = site.get('name') or key
    raw = site.get('api') or site.get('url') or ''
    # ext 里可能藏着主页url
    host = host_of(raw)
    if not host:
        m = re.search(r'https?://([^/"\\]+)', str(site.get('ext') or ''))
        host = m.group(1).lower() if m else ''
    out = {'key': key, 'name': name, 'current': raw[:160], 'host': host,
           'status': 'skip', 'candidates': [], 'evidence': [], 'note': ''}
    if not host:
        out['note'] = '没有可解析的主机名'
        return out

    base_res = http('https://%s/' % host)
    st = classify(base_res)
    out['status'] = st

    cands = {}

    # 1) 跳转链
    for hop in base_res['hops']:
        h = host_of(hop)
        if h and h != host:
            cands.setdefault(h, set()).add('redirect')

    # 2) 证书 SAN
    for d in san_domains(host):
        if d and d != host and same_family(host, d, host):
            cands.setdefault(d, set()).add('cert')

    # 3) 首页外链（只要同族的）
    if base_res['body']:
        html = base_res['body'].decode('utf-8', 'ignore')
        base_title = title_of(html)
        out['title'] = base_title
        hosts = re.findall(r'https?://([a-z0-9.-]+\.[a-z]{2,})', html)
        for h in set(h.lower() for h in hosts):
            if h == host or not same_family(host, h, host):
                continue
            if any(x in h for x in ('alicdn', 'google', 'gstatic', 'cloudflare',
                                    'googletagmanager', 'yandex', 'baidu', 'qq.com',
                                    'bootstrapcdn', 'github', 'gitlab', 'jsdelivr',
                                    'unpkg', 'cloudfront', 'aliyuncs', 'qcloud',
                                    'myqcloud', 'cnzz', '51.la', 'umeng',
                                    'fontawesome', 'w3.org', 'schema.org')):
                continue
            cands.setdefault(h, set()).add('link')

    # 3.4) 搜索引擎线索（只对死站/出口被拦的站做，省时间）
    if search and st in ('dead', 'egress'):
        kw = re.sub(r'[^\u4e00-\u9fa5A-Za-z0-9]', ' ', name).strip()
        kw = re.sub(r'\s+', ' ', kw)
        for h in bing_hosts(kw + ' 官网 最新网址'):
            if h != host:
                cands.setdefault(h, set()).add('search')

    # 3.5) 全局剔除基础设施域名（无论来自跳转、证书还是外链）
    INFRA = ('github', 'gitlab', 'jsdelivr', 'unpkg', 'cloudfront', 'aliyuncs',
             'qcloud', 'myqcloud', 'cnzz', '51.la', 'umeng', 'google', 'gstatic',
             'cloudflare', 'baidu', 'qq.com', 'alicdn', 'fontawesome',
             'w3.org', 'schema.org', 'bootstrapcdn', 'windows.net', 'akamai')
    cands = {h: w for h, w in cands.items() if not any(x in h for x in INFRA)}

    # 4) 逐个验明正身
    is_mac = 'api.php' in raw
    for h, why in cands.items():
        ev = ','.join(sorted(why))
        res = http('https://%s/' % h, timeout=10)
        cst = classify(res)
        if cst == 'egress':
            out['candidates'].append({'host': h, 'state': 'egress',
                                      'evidence': ev, 'title': ''})
            continue
        if cst != 'ok':
            out['candidates'].append({'host': h, 'state': cst,
                                      'evidence': ev, 'title': ''})
            continue
        html = (res['body'] or b'').decode('utf-8', 'ignore')
        t = title_of(html)
        ref = out.get('title') or re.sub(r'[^\u4e00-\u9fa5A-Za-z0-9]', '', name)
        sim = title_sim(ref, t)
        api_ok = maccms_ok(h) if is_mac else False
        good = sim >= 0.6 or api_ok
        out['candidates'].append({'host': h, 'state': 'verified' if good else 'mismatch',
                                  'evidence': ev, 'title': t[:60],
                                  'sim': round(sim, 2), 'api': api_ok})

    out['candidates'].sort(key=lambda c: (c['state'] != 'verified', c['host']))
    return out


def load_sites(path):
    raw = open(path, 'rb').read().decode('utf-8-sig')
    raw = re.sub(r'^\s*//.*$', '', raw, flags=re.M)      # 容忍 hl13 那种 // 注释
    d = json.loads(raw)
    return d.get('sites') or []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', default='rose.json')
    ap.add_argument('--out', default='domain_map.json')
    ap.add_argument('--only', default='')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--search', action='store_true', help='对死站用必应搜线索（慢）')
    a = ap.parse_args()

    sites = load_sites(a.config)
    if a.only:
        want = {x.strip() for x in a.only.split(',') if x.strip()}
        sites = [s for s in sites if (s.get('key') in want or s.get('name') in want)]
    if a.limit:
        sites = sites[:a.limit]

    print('[%s] 共 %d 站，%d 线程' % (a.config, len(sites), a.workers))
    results, done = [], [0]

    def work(s):
        try:
            r = discover(s, search=a.search)
        except Exception as e:
            r = {'key': s.get('key'), 'name': s.get('name'), 'status': 'error',
                 'candidates': [], 'note': str(e)[:80]}
        with LOCK:
            done[0] += 1
            v = [c for c in r.get('candidates', []) if c['state'] == 'verified']
            print('  [%d/%d] %-22s %-8s 候选%d(可用%d)' %
                  (done[0], len(sites), (r.get('name') or '')[:20],
                   r.get('status'), len(r.get('candidates', [])), len(v)))
            results.append(r)

    threads = []
    for s in sites:
        while len([t for t in threads if t.is_alive()]) >= a.workers:
            time.sleep(0.2)
        t = threading.Thread(target=work, args=(s,), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join()

    order = {s.get('key'): i for i, s in enumerate(sites)}
    results.sort(key=lambda r: order.get(r.get('key'), 999))
    payload = {'generated': time.strftime('%Y-%m-%d %H:%M:%S'),
               'source': a.config, 'total': len(results), 'sites': results}
    open(a.out, 'w', encoding='utf-8').write(
        json.dumps(payload, ensure_ascii=False, indent=1))

    ok = [r for r in results if r['status'] == 'ok']
    eg = [r for r in results if r['status'] == 'egress']
    verified = [r for r in results if any(c['state'] == 'verified'
                                          for c in r['candidates'])]
    print('\n== 汇总 ==')
    print('在线 %d / 出口被拦 %d / 其它 %d' % (len(ok), len(eg), len(results) - len(ok) - len(eg)))
    print('找到可用备用域名的站 %d 个：' % len(verified))
    for r in verified:
        vs = [c['host'] for c in r['candidates'] if c['state'] == 'verified']
        print('  %-22s -> %s' % (r['name'][:20], ', '.join(vs[:5])))
    print('\n明细写入 %s' % a.out)


if __name__ == '__main__':
    main()