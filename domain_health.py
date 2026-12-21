#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
domain_health.py —— 影视接口域名体检与自愈

【解决的问题】
  上游换域名（301 到新站）、或者在部分线路上 https 被掐断（TLS 握手直接超时），
  客户端仍然拿旧地址去请求，结果就是点进去空白 / 一直转圈。

【怎么修】
  逐站探测接口地址，只在「确认能取到真数据」时才动手：

  keep     原地址能取到数据        → 一个字都不改
  to_http  https 连不上、http 能取到 → 只把协议从 https 降到 http，路径不动
  to_host  上游 301 到新域名、且「新域名 + 原路径」能取到 → 只换域名，路径不动
  dead     怎么都不行              → 原样保留，只记进报告（不删站，只增不减）

  替换范围严格限制在 scheme + host，路径模板一个字不改；
  站名、图标、品牌前缀完全不碰。

用法：
    python3 domain_health.py                   体检并就地修正 rose.json
    python3 domain_health.py --dry-run         只体检、只出报告，不写盘
    python3 domain_health.py --file rose.json  指定文件
    python3 domain_health.py --quiet           少打日志（供 rose_sync 调用）

退出码恒为 0：体检失败绝不能让订阅流水线标红。
"""
import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

REPO = os.path.dirname(os.path.abspath(__file__))
REPORT = os.path.join(REPO, 'domain_health.json')

# https -> http 降级总开关。
# 关掉的原因：这站 https 只是偶尔慢/握手抖，降成 http 后会被中间设备插内容、
# 或者跳到一个固定落地页，表现为"点哪个条目都进同一个画面"。
# 关掉后体检只报告、不动配置，协议保持上游原样。
ALLOW_HTTPS_DOWNGRADE = False
UA = ('Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/128.0.0.0 Mobile Safari/537.36')
TIMEOUT = 9
# 并发别太高：Cloudflare 站点同时对同一域名发多个请求会回 503，误判成「站死了」
WORKERS = 5
RETRY_SLEEP = 1.5
# 首页/分类页至少这么多字节才算活着（错误页通常很小）
MIN_BODY = 300


def log(msg, quiet=False):
    if not quiet:
        print('[health] %s' % msg, flush=True)


# ---------------------------------------------------------------- 地址提取

def extract_addr(site):
    """返回 (可探测地址, 写回位置)。写回位置是 'api' 或 ext 的键名。"""
    api = str(site.get('api') or '')
    if api == 'csp_XBPQ':
        ext = site.get('ext')
        if not isinstance(ext, dict):
            return None, None
        for key in ('分类url', '主页url'):
            v = str(ext.get(key) or '')
            if v.startswith('http'):
                return v, key
        return None, None
    if api.startswith('http'):
        return api, 'api'
    return None, None


def fill_placeholders(addr):
    """把规则里的占位符填成「能出一个列表页」的值，只为探测用。"""
    table = [
        ('{cateId}', '1'), ('{catePg}', '1'), ('{pg}', '1'),
        ('{area}', ''), ('{by}', ''), ('{class}', ''), ('{year}', ''),
        ('{lang}', ''), ('{letter}', ''), ('{wd}', ''), ('{ids}', '1'),
        ('{id}', '1'), ('{sort}', ''), ('{ac}', 'list'),
    ]
    out = addr
    for k, v in table:
        out = out.replace(k, v)
    # 剩下没替换的 {...} 一律清掉，避免把花括号发出去
    return re.sub(r'\{[^}]*\}', '', out)


def split_addr(addr):
    p = urllib.parse.urlparse(addr)
    path = addr[len('%s://%s' % (p.scheme, p.netloc)):] or '/'
    return p.scheme, p.netloc, path


# ---------------------------------------------------------------- 探测

def curl(url):
    """返回 (http_code, body, redirect_url)。不跟随跳转，自己判断。"""
    try:
        r = subprocess.run(
            ['curl', '-s', '--max-time', str(TIMEOUT), '-A', UA,
             '-w', '\n@@META|%{http_code}|%{redirect_url}@@', url],
            capture_output=True, text=True, timeout=TIMEOUT + 4)
        out = r.stdout
        m = re.search(r'\n@@META\|(\d{3})\|(.*?)@@$', out, re.S)
        if not m:
            return '000', out, ''
        code, redir = m.group(1), m.group(2).strip()
        body = out[:m.start()]
        return code, body, redir
    except Exception:
        return 'ERR', '', ''


def curl_fallback(url):
    """curl 不可用时退回 urllib（Actions 里 curl 一定有，这里只兜底）。"""
    try:
        req = urllib.request.Request(url, headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return str(r.status), r.read(60000).decode('utf-8', 'ignore'), ''
    except Exception:
        return 'ERR', '', ''


def fetch(url, retries=2):
    """抓一次；503/000 这种瞬时失败再给一次机会，避免把限流误判成站死。"""
    code, body, redir = curl(url)
    if code == 'ERR':
        code, body, redir = curl_fallback(url)
    if code in ('000', 'ERR', '503', '502', '504') and retries > 0:
        time.sleep(RETRY_SLEEP)
        return fetch(url, retries - 1)
    return code, body, redir


def looks_alive(code, body):
    """HTTP 200 且内容像「有片子的页面/接口」才算活着。"""
    if code != '200' or len(body) < MIN_BODY:
        return False
    head = body[:30000]
    if '"list"' in head or 'vod_' in head:
        return True
    # XBPQ 类站点的分类页是 HTML：能打开、链接数够多，就算活着
    if head.count('href=') >= 20 and any(
            k in head for k in ('/detail/', '/show/', '/vod', 'stui', '/index.php')):
        return True
    if any(k in head for k in ('/detail/', '/show/', '/voddetail/', 'stui')):
        return True
    return False


# ---------------------------------------------------------------- 单站判定

def check_site(addr):
    """返回 (verdict, new_addr, note)。new_addr 只在 verdict 为 to_* 时有效。"""
    scheme, host, path = split_addr(addr)
    probe_url = fill_placeholders(addr)

    code, body, redir = fetch(probe_url)

    # A. 原地址就好
    if looks_alive(code, body):
        return 'keep', addr, 'HTTP 200 有数据'

    # B. https 拿不到真数据 → 试同域名 http
    #   不只是握手失败(000)，也包括返回 200 但内容是 Cloudflare 挑战页/空壳的情况：
    #   这类站 https 看着活着，实际一份数据都给不出来，TVBox 拿不到 class 就只剩主页。
    if scheme == 'https':
        alt = 'http://' + host + path
        c2, b2, _ = fetch(fill_placeholders(alt))
        if looks_alive(c2, b2):
            if not ALLOW_HTTPS_DOWNGRADE:
                return 'keep', addr, 'https 暂时取不到，降级开关关闭，原样保留'
            return 'to_http', alt, 'https 握手不通，http 可取数据'
        code, body, redir = c2, b2, ''

    # C. 上游 301/302 到新域名 → 新域名 + 原路径重测
    if code in ('301', '302') and redir:
        new_host = urllib.parse.urlparse(redir).netloc
        if new_host and new_host != host:
            for sch in (scheme, 'http', 'https'):
                cand = '%s://%s%s' % (sch, new_host, path)
                c3, b3, _ = fetch(fill_placeholders(cand))
                if looks_alive(c3, b3):
                    return 'to_host', cand, '上游已迁到 %s' % new_host
            return 'dead', addr, '上游迁到 %s 但新域名取不到数据' % new_host

    # D. 什么都不通
    return 'dead', addr, 'HTTP %s，原样保留' % code


# ---------------------------------------------------------------- 主流程

def load_cfg(path):
    raw = open(path, encoding='utf-8-sig').read()
    body = '\n'.join(l for l in raw.splitlines()
                     if not l.strip().startswith('//'))
    return json.loads(body)


def run(path, dry=False, quiet=False):
    cfg = load_cfg(path)
    sites = cfg.get('sites') or []
    log('文件 %s，共 %d 站' % (os.path.basename(path), len(sites)), quiet)

    jobs = []
    for idx, s in enumerate(sites):
        addr, where = extract_addr(s)
        if addr:
            jobs.append((idx, s.get('name', '?'), addr, where))

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(check_site, a): (i, n, a, w) for i, n, a, w in jobs}
        for f in concurrent.futures.as_completed(futs):
            i, n, a, w = futs[f]
            try:
                verdict, new_addr, note = f.result()
            except Exception as e:
                verdict, new_addr, note = 'dead', a, '探测异常 %s' % str(e)[:60]
            results.append({'idx': i, 'name': n, 'old': a, 'where': w,
                            'verdict': verdict, 'new': new_addr, 'note': note})

    stat = {'keep': 0, 'to_http': 0, 'to_host': 0, 'dead': 0}
    for r in results:
        stat[r['verdict']] = stat.get(r['verdict'], 0) + 1

    changes = [r for r in results if r['verdict'] in ('to_http', 'to_host')]
    deads = [r for r in results if r['verdict'] == 'dead']

    for r in sorted(changes, key=lambda x: x['name']):
        log('  ✔ %-16s %s → %s  (%s)'
            % (r['name'], r['old'][:46], r['new'][:46], r['note']), quiet)
    for r in sorted(deads, key=lambda x: x['name']):
        log('  · %-16s 暂不可用，保留原样：%s' % (r['name'], r['note']), quiet)

    log('结果：保持 %d / 降协议 %d / 换域名 %d / 不可用 %d'
        % (stat['keep'], stat['to_http'], stat['to_host'], stat['dead']), quiet)

    # 写回配置：只动 scheme + host
    if changes and not dry:
        for r in changes:
            site = sites[r['idx']]
            if r['where'] == 'api':
                site['api'] = r['new']
            else:
                site.setdefault('ext', {})[r['where']] = r['new']
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
        log('已写入 %s（%d 处修正）' % (os.path.basename(path), len(changes)), quiet)

    # 审计报告
    report = {
        'ts': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'file': os.path.basename(path),
        'dry_run': bool(dry),
        'total': len(jobs),
        'stat': stat,
        'changes': [{'name': r['name'], 'from': r['old'], 'to': r['new'],
                     'kind': r['verdict'], 'note': r['note']} for r in changes],
        'unreachable': [{'name': r['name'], 'addr': r['old'],
                         'note': r['note']} for r in deads],
    }
    if not dry:
        try:
            json.dump(report, open(REPORT, 'w', encoding='utf-8'),
                      ensure_ascii=False, indent=1)
        except Exception:
            pass
    return report


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--file', default=os.path.join(REPO, 'rose.json'))
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args(argv)
    try:
        run(a.file, dry=a.dry_run, quiet=a.quiet)
    except Exception as e:
        log('体检异常（不影响主流程）：%s' % str(e)[:160], a.quiet)
    return 0


if __name__ == '__main__':
    sys.exit(main())