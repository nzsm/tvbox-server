#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
merge_all.py —— 把四套配置并成一个 all.json（去重，不缩水）

四套各自的来源不同、更新节奏不同，所以平时是分开的四个接口；
但播放器里挂四个确实烦，这里再出一个合并版：一个地址装全部。

去重键 = 去掉 emoji/装饰符后的站名 + 主域名。
同一个站被抄进两套配置，只留一份；站名不同或域名不同的都保留（不同源）。
站一个都不主动删，只是不重复列。
"""
import json, os, re, urllib.parse

REPO = os.path.dirname(os.path.abspath(__file__))
SRC = ['cf.json', 'hl6.json', 't6.json', 'xq.json']   # 顺序即优先级：先出现的留下
SPIDER = 'https://raw.githubusercontent.com/nzsm/tvbox-server/main/jar/qist_spider_lite.jar'


def load(p):
    raw = open(p, encoding='utf-8-sig').read()
    raw = '\n'.join(l for l in raw.splitlines() if not l.strip().startswith('//'))
    return json.loads(raw)


def host_of(s):
    api = str(s.get('api') or '')
    ext = s.get('ext')
    if isinstance(ext, dict):
        for k in ('分类url', '主页url'):
            v = str(ext.get(k) or '')
            if v.startswith('http'):
                return urllib.parse.urlparse(v).netloc
    if api.startswith('http'):
        return urllib.parse.urlparse(api).netloc
    if isinstance(ext, str) and ext.startswith('http'):
        return urllib.parse.urlparse(ext).netloc
    return ''


def key(s):
    nm = re.sub(r'[^\u4e00-\u9fa5A-Za-z0-9]', '', s.get('name', '') or '').lower()
    return (nm, host_of(s))


def uniq(items):
    out, seen = [], set()
    for it in items:
        k = json.dumps(it, ensure_ascii=False, sort_keys=True)
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    return out


def main():
    base = None
    sites, lives, parses, flags, rules, ads = [], [], [], [], [], []
    stat = {}
    for f in SRC:
        if not os.path.exists(f):
            continue
        d = load(f)
        if base is None:
            base = {k: v for k, v in d.items()
                    if k not in ('sites', 'lives', 'parses', 'flags', 'rules', 'ads')}
        before = len(sites)
        for s in d.get('sites', []):
            sites.append(s)
        stat[f] = len(d.get('sites', []))
        lives += d.get('lives') or []
        parses += d.get('parses') or []
        flags += d.get('flags') or []
        rules += d.get('rules') or []
        ads += d.get('ads') or []

    # 去重（保序）
    seen, merged = set(), []
    for s in sites:
        k = key(s)
        if k in seen:
            continue
        seen.add(k)
        merged.append(s)

    out = dict(base or {})
    out['spider'] = SPIDER
    out['sites'] = merged
    out['lives'] = uniq(lives)
    out['parses'] = uniq(parses)
    out['flags'] = uniq(flags)
    out['rules'] = uniq(rules)
    out['ads'] = uniq(ads)

    json.dump(out, open('all.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    print('输入：' + '  '.join('%s=%d' % (k, v) for k, v in stat.items()))
    print('合计 %d 站 → 去重后 %d 站（合并掉 %d 个重复）'
          % (len(sites), len(merged), len(sites) - len(merged)))
    print('直播 %d 条 / 解析 %d / flags %d / rules %d / ads %d'
          % (len(out['lives']), len(out['parses']), len(out['flags']),
             len(out['rules']), len(out['ads'])))
    from collections import Counter
    c = Counter(str(s.get('api')) if str(s.get('api', '')).startswith('csp') else '接口/脚本' for s in merged)
    for k, v in c.most_common():
        print('  %-18s %d' % (k, v))


if __name__ == '__main__':
    main()
