#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
quan_build.py —— 生成「全」聚合配置 quan.json（影视 + 直播一体）

【影视来源】
  拉取 Lightconer/tvbox-ysc-config 的 9 个分仓和 1 个单仓聚合，
  按 key+api 去重合并。spider 用本仓库自己的 qist_spider.jar，
  不用对方任何一个 jar —— 实测本仓库的包对 csp_ 类覆盖 92%，
  对方那种 "png 伪装的 1.2MB jar" 只覆盖 16%。

【直播来源】
  万象（AudiHub）+ suxuang myIPTV，合并去重后按「移动优先」重排：
  移动专线源（含 cmvideo.cn，即咪咕移动 CDN）全部排最前面。
  这类源在非移动网络下返回 403 属正常现象，只在移动宽带内可播，
  所以机房探测失败不能作为剔除依据。

【产物】
  quan.json          总配置（影视站 + 直播分组）
  live/mobile.m3u    移动专线（央卫视，移动宽带优先）
  live/cctv.m3u      央卫视（移动专线 + 三网兜底）
  live/hkmo.m3u      港澳门台
  live/all.m3u       全部频道
  live/meta.json     本次生成的统计

用法：
    python3 quan_build.py              生成并写盘
    python3 quan_build.py --dry-run    只统计不写盘
"""
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request

REPO = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(REPO, 'quan.json')
LIVE_DIR = os.path.join(REPO, 'live')

BASE = 'https://raw.githubusercontent.com/Lightconer/tvbox-ysc-config/main/output/'
SPLIT = ['feimao', 'wangerxiao', 'laoliubei', 'xiaoma', 'ouge',
         '4k', 'xiaohezi', 'shiguang', 'tinghao']
AGG = '单仓聚合.json'

LIVE_SRC = [
    ('万象', 'https://raw.githubusercontent.com/AudiHub/WanXiang-Release/main/IPTV.m3u'),
    ('myIPTV', 'https://raw.githubusercontent.com/suxuang/myIPTV/main/ipv4.m3u'),
]

UA = 'okhttp/3.15.0'
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

# 移动专线判定：咪咕/移动 CDN，只在移动宽带内可播
MOBILE_HOSTS = ('cmvideo.cn', 'migu', 'itv.cm')
CTV_KEYS = ('cctv', '央视', 'cgtn', '卫视')


def log(msg):
    print('[quan] %s' % msg, flush=True)


def fetch(url, timeout=40, retries=2):
    """带重试的抓取，返回 bytes 或 None"""
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            return urllib.request.urlopen(req, timeout=timeout, context=CTX).read()
        except Exception as e:
            if i == retries - 1:
                log('  抓取失败 %s（%s）' % (url[:70], str(e)[:50]))
                return None
            time.sleep(1.5)


def load_json(url):
    b = fetch(url)
    if not b:
        return None
    try:
        return json.loads(b.decode('utf-8', 'replace'))
    except Exception as e:
        log('  JSON 解析失败 %s：%s' % (url[:60], str(e)[:50]))
        return None


# ---------------- 影视 ----------------

def collect_sites():
    """单仓聚合为主（最全），分仓补充它没有的站"""
    merged = {}
    order = []

    agg = load_json(BASE + urllib.parse.quote(AGG))
    if agg:
        for s in agg.get('sites') or []:
            k = (str(s.get('key') or '').strip(), str(s.get('api') or '').strip())
            if k not in merged:
                merged[k] = s
                order.append(k)
        log('单仓聚合并入 %d 站' % len(order))

    base_n = len(order)
    for f in SPLIT:
        c = load_json(BASE + f + '.json')
        if not c:
            continue
        added = 0
        for s in c.get('sites') or []:
            k = (str(s.get('key') or '').strip(), str(s.get('api') or '').strip())
            if k in merged:
                continue
            merged[k] = s
            order.append(k)
            added += 1
        if added:
            log('  分仓 %-11s +%d 站' % (f, added))

    log('影视站合计 %d（聚合 %d + 分仓补充 %d）' % (len(order), base_n, len(order) - base_n))
    return [merged[k] for k in order]


def sanitize_sites(sites):
    """相对路径资源上游已缺失，换成仓库内的 drpy2 运行时，避免连站都进不去"""
    n = 0
    for s in sites:
        api = str(s.get('api') or '')
        if api.startswith('./') and api.endswith('drpy2.min.js'):
            s['api'] = './js/drpy2.min.js'
            n += 1
    if n:
        log('把 %d 个站的 drpy2 运行时指向仓库版本' % n)
    return sites


def classify(sites):
    csp = [s for s in sites if str(s.get('api') or '').startswith('csp_')]
    http_ = [s for s in sites if str(s.get('api') or '').startswith('http')]
    rel = [s for s in sites if str(s.get('api') or '').startswith('./')]
    return csp, http_, rel


# ---------------- 直播 ----------------

def parse_m3u(txt):
    """返回 [{group,name,url,logo}]"""
    out = []
    cur = {}
    for line in txt.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith('#EXTINF'):
            g = re.search(r'group-title="([^"]*)"', line)
            l = re.search(r'tvg-logo="([^"]*)"', line)
            cur = {'group': g.group(1) if g else '',
                   'name': line.split(',', 1)[-1].strip() if ',' in line else '',
                   'logo': l.group(1) if l else ''}
        elif line.startswith('http') and cur:
            # 上游 m3u 里有 19% 的地址尾部挂着 "&$8M" 这类残留标记，
            # 直接塞给播放器会 404/无法解析，这里截掉
            cur['url'] = line.split('$')[0].strip()
            cur['name'] = re.sub(r'\s+', ' ', cur.get('name') or '').strip()
            if cur['url']:
                out.append(cur)
            cur = {}
    return out


def collect_lives():
    items = []
    for name, url in LIVE_SRC:
        b = fetch(url)
        if not b:
            continue
        got = parse_m3u(b.decode('utf-8', 'replace'))
        for x in got:
            x['src'] = name
        items.extend(got)
        log('直播源 %-8s %4d 条' % (name, len(got)))

    # 按 url 去重
    seen = {}
    for x in items:
        u = x['url']
        if u not in seen:
            seen[u] = x
        else:
            # 同名优先保留移动专线的
            if is_mobile(x['url']) and not is_mobile(seen[u]['url']):
                seen[u] = x
    uniq = list(seen.values())
    log('直播去重 %d → %d 条' % (len(items), len(uniq)))
    return uniq


def is_mobile(url):
    return any(h in url for h in MOBILE_HOSTS)


def rank(item):
    """移动优先排序权重，越小越靠前"""
    u, g, n = item['url'], item['group'], item['name']
    mob = is_mobile(u) or '[移动]' in g
    ctv = any(k in g.lower() or k in n.lower() for k in CTV_KEYS)
    # 1 移动+央卫 / 2 移动+其它 / 3 非移动+央卫 / 4 非移动+其它
    return (0 if mob else 2) + (0 if ctv else 1)


def split_lives(items):
    """按用途分组，每组内已按移动优先排序"""
    srt = sorted(items, key=rank)
    mobile = [x for x in srt if is_mobile(x['url']) or '[移动]' in x['group']]
    cctv = [x for x in srt if any(k in x['group'].lower() or k in x['name'].lower() for k in CTV_KEYS)]
    hkmo = [x for x in srt if any(k in x['group'] for k in ('港澳', '台湾', '香港', '澳门'))]
    return {'mobile': mobile, 'cctv': cctv, 'hkmo': hkmo, 'all': srt}


def write_m3u(path, items, title):
    lines = ['#EXTM3U x-tvg-url="http://epg.51zmt.top:8000/e.xml"', '# %s' % title]
    for x in items:
        attrs = 'group-title="%s"' % (x['group'] or '其它')
        if x.get('logo'):
            attrs += ' tvg-logo="%s"' % x['logo']
        lines.append('#EXTINF:-1 %s,%s' % (attrs, x['name']))
        lines.append(x['url'])
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


# ---------------- 组装 ----------------

JAR_NAME = 'qist_spider_plus.jar'   # 基座 8 dex 原样 + 追加 classes9.dex（9 个 Guard 类）


def jar_md5():
    p = os.path.join(REPO, 'jar', JAR_NAME)
    if not os.path.exists(p):
        return ''
    import hashlib
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main(argv):
    dry = '--dry-run' in argv
    commit = '--commit' in argv or os.environ.get('GITHUB_ACTIONS') == 'true'
    t0 = time.time()

    log('=== 影视 ===')
    sites = collect_sites()
    sites = sanitize_sites(sites)
    csp, http_, rel = classify(sites)

    log('=== 直播 ===')
    lives = collect_lives()
    groups = split_lives(lives)

    # 生成直播文件
    if not dry:
        os.makedirs(LIVE_DIR, exist_ok=True)
        write_m3u(os.path.join(LIVE_DIR, 'mobile.m3u'), groups['mobile'], '移动专线（移动宽带内可播）')
        write_m3u(os.path.join(LIVE_DIR, 'cctv.m3u'), groups['cctv'], '央卫视频道（移动专线优先）')
        write_m3u(os.path.join(LIVE_DIR, 'hkmo.m3u'), groups['hkmo'], '港澳台频道')
        write_m3u(os.path.join(LIVE_DIR, 'all.m3u'), groups['all'], '全部频道')

    live_cfg = []
    if groups['mobile']:
        live_cfg.append({'name': '📱移动专线', 'url': './live/mobile.m3u'})
    if groups['cctv']:
        live_cfg.append({'name': '📺央卫视', 'url': './live/cctv.m3u'})
    if groups['hkmo']:
        live_cfg.append({'name': '🌏港澳台', 'url': './live/hkmo.m3u'})
    live_cfg.append({'name': '🌐全部频道', 'url': './live/all.m3u'})

    md5 = jar_md5()
    spider = 'https://gh-proxy.com/https://raw.githubusercontent.com/nzsm/tvbox-server/main/jar/' + JAR_NAME
    if md5:
        spider += ';md5;' + md5

    cfg = {
        'spider': spider,
        'sites': sites,
        'lives': live_cfg,
        'flags': ['youku', 'qq', 'iqiyi', 'qiyi', 'letv', 'sohu', 'tudou', 'pptv',
                  'mgtv', 'wasu', 'bilibili', 'renrenmi'],
        'ijk': [{'group': '软解码', 'options': [
            {'category': 4, 'name': 'opensles', 'value': '0'},
            {'category': 4, 'name': 'framedrop', 'value': '1'}]}],
    }

    text = json.dumps(cfg, ensure_ascii=False, indent=1) + '\n'

    log('')
    log('影视 %d 站：csp_ %d（需 jar）/ 直接接口 %d / 相对资源 %d'
        % (len(sites), len(csp), len(http_), len(rel)))
    log('直播 %d 条：移动专线 %d / 央卫视 %d / 港澳台 %d'
        % (len(lives), len(groups['mobile']), len(groups['cctv']), len(groups['hkmo'])))
    log('耗时 %.1fs' % (time.time() - t0))

    if dry:
        log('--dry-run，不写盘')
        return 0

    old = open(OUT, encoding='utf-8').read() if os.path.exists(OUT) else ''
    changed = old != text
    if changed:
        with open(OUT, 'w', encoding='utf-8') as f:
            f.write(text)
        log('已写入 quan.json（%d B）' % len(text.encode()))
    else:
        log('quan.json 无变化')

    meta = {'built': time.strftime('%Y-%m-%d %H:%M:%S'),
            'sites': len(sites), 'csp': len(csp), 'http': len(http_), 'rel': len(rel),
            'lives': len(lives), 'mobile': len(groups['mobile']),
            'cctv': len(groups['cctv']), 'hkmo': len(groups['hkmo'])}
    with open(os.path.join(LIVE_DIR, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)

    if commit and changed:
        try:
            subprocess.run(['git', 'add', '-f', 'quan.json', 'live'], cwd=REPO, check=True)
            if subprocess.run(['git', 'diff', '--cached', '--quiet'], cwd=REPO).returncode == 0:
                log('git 无暂存改动')
            else:
                subprocess.run(['git', '-c', 'user.name=nzsm-sub-bot',
                                '-c', 'user.email=nzsm-sub-bot@users.noreply.github.com',
                                'commit', '-m',
                                'auto: quan 聚合更新 %s' % time.strftime('%Y%m%d-%H%M')],
                               cwd=REPO, check=True)
                for i in range(3):
                    if subprocess.run(['git', 'push'], cwd=REPO).returncode == 0:
                        log('已推送')
                        break
                    log('推送失败，先 rebase 再重试 %d' % (i + 1))
                    subprocess.run(['git', 'pull', '--rebase'], cwd=REPO)
                    time.sleep(8)
        except Exception as e:
            log('提交失败（不影响文件本身）：%s' % str(e)[:120])

    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))