#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
normalize.py —— 全站保留前提下的可用性统一

做四件事，一个站都不删：
1. searchable / quickSearch 全置 1        —— 让他能对全部源发搜索
2. 剥掉 jar / api / ext 里的中转前缀        —— gitdl.cn 这类前缀播放器不认，引擎等于没加载
3. 逐站核对「这个壳里有没有它要的类」       —— 缺类的换成 jar/qist_spider.jar（全覆盖，已核 20/20）
4. 根 spider 补齐 .jar 后缀 / 换成可用的壳

原则：能自己验证的壳就留着（上游配的壳往往带定制 parser），验证不了或缺类才换。
"""
import json, os, re, subprocess, zipfile

REPO = os.path.dirname(os.path.abspath(__file__))
CFG = ['cf.json', 't6.json', 'hl6.json', 'xq.json']
QIST = 'jar/qist_spider.jar'
BASE = 'https://raw.githubusercontent.com/nzsm/tvbox-server/main/'
# 播放器解析不了的中转前缀（会在 url 里出现两个 https://）
PROXIES = ['https://gitdl.cn/', 'http://gitdl.cn/', 'https://tvv.tw/', 'http://tvv.tw/',
           'https://gh-proxy.com/', 'https://ghfast.top/', 'https://ghproxy.net/',
           'https://gh.llkk.cc/', 'https://cdn.jsdelivr.net/']


def load(p):
    raw = open(p, encoding='utf-8-sig').read()
    return json.loads('\n'.join(l for l in raw.splitlines() if not l.strip().startswith('//')))


def save(p, d):
    json.dump(d, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def strip_proxy(u):
    """反复剥，直到没有前缀为止"""
    if not isinstance(u, str):
        return u, 0
    n = 0
    changed = True
    while changed:
        changed = False
        for pre in PROXIES:
            if u.startswith(pre) and u[len(pre):].startswith('http'):
                u = u[len(pre):]
                n += 1
                changed = True
    return u, n


_cls_cache = {}


def jar_classes(rel):
    """读本地 jar 里的 spider 类名（只在仓库内的壳可验证）"""
    if rel in _cls_cache:
        return _cls_cache[rel]
    path = os.path.join(REPO, rel)
    names = set()
    if os.path.exists(path):
        try:
            with zipfile.ZipFile(path) as z:
                for n in z.namelist():
                    if n.endswith('.dex'):
                        b = z.read(n)
                        names |= {m.decode() for m in re.findall(
                            rb'Lcom/github/catvod/spider/([A-Za-z0-9_]+);', b)}
        except Exception:
            pass
    _cls_cache[rel] = names
    return names


def localize(u):
    """把绝对地址还原成仓库内相对路径，方便本地核对"""
    if not isinstance(u, str):
        return None
    if u.startswith(BASE):
        return u[len(BASE):]
    if u.startswith('http'):
        return None      # 外部 jar，本地没有，无法验证
    return u


def main():
    report = []
    for f in CFG:
        if not os.path.exists(f):
            continue
        d = load(f)
        sites = d.get('sites') or []
        stat = {'file': f, 'sites': len(sites), 'search_on': 0, 'proxy_stripped': 0,
                'jar_to_qist': 0, 'jar_ok': 0, 'jar_missing': 0}

        # 根 spider：补 .jar 后缀、缺类就换全覆盖壳
        sp = d.get('spider') or ''
        sp2, n = strip_proxy(sp)
        rel = localize(sp2)
        if rel:
            cls = jar_classes(rel)
            if not cls:
                d['spider'] = BASE + QIST
                stat['root_spider'] = '%s → 换成 qist（原壳读不到类）' % rel
            elif rel.endswith('/xyqxbpq') or not rel.endswith('.jar'):
                # 没有 .jar 后缀，某些播放器按后缀判断会拒
                newrel = rel + '.jar'
                if not os.path.exists(os.path.join(REPO, newrel)):
                    src = os.path.join(REPO, rel)
                    if os.path.exists(src):
                        import shutil
                        shutil.copyfile(src, os.path.join(REPO, newrel))
                d['spider'] = BASE + newrel
                stat['root_spider'] = '%s → %s（补后缀）' % (rel, newrel)
            else:
                stat['root_spider'] = rel + '（可用）'
        stat['proxy_stripped'] += n

        for s in sites:
            # 1. 搜索开关，一个不漏
            if int(s.get('searchable') or 0) == 0:
                s['searchable'] = 1
                stat['search_on'] += 1
            else:
                s['searchable'] = 1
            if int(s.get('quickSearch') or 0) == 0:
                s['quickSearch'] = 1
                stat['search_on'] += 1
            else:
                s['quickSearch'] = 1

            # 2. 各字段剥中转前缀
            for k in ('jar', 'api'):
                if isinstance(s.get(k), str):
                    v, n = strip_proxy(s[k])
                    if n:
                        s[k] = v
                        stat['proxy_stripped'] += n
            e = s.get('ext')
            if isinstance(e, str):
                v, n = strip_proxy(e)
                if n:
                    s['ext'] = v
                    stat['proxy_stripped'] += n
            elif isinstance(e, dict):
                for kk in list(e):
                    if isinstance(e[kk], str):
                        v, n = strip_proxy(e[kk])
                        if n:
                            e[kk] = v
                            stat['proxy_stripped'] += n

            # 3. 壳与类是否对得上
            api = str(s.get('api') or '')
            if not api.startswith('csp_'):
                continue
            need = api[4:]
            jrel = localize(s.get('jar') or '')
            if not jrel:                      # 没写 jar → 用根 spider
                jrel = localize(d.get('spider') or '')
            cls = jar_classes(jrel) if jrel else set()
            if not cls:
                s['jar'] = BASE + QIST
                stat['jar_to_qist'] += 1
                stat['jar_missing'] += 1
            elif need not in cls:
                s['jar'] = BASE + QIST
                stat['jar_to_qist'] += 1
            else:
                stat['jar_ok'] += 1

        # 直播地址也剥一遍
        for x in d.get('lives') or []:
            if isinstance(x.get('url'), str):
                v, n = strip_proxy(x['url'])
                if n:
                    x['url'] = v
                    stat['proxy_stripped'] += n

        save(f, d)
        report.append(stat)
        print('%s: %d 站 | 搜索开关补齐 %d 处 | 剥前缀 %d 处 | 换全覆盖壳 %d 个 | 原壳可用 %d 个'
              % (f, stat['sites'], stat['search_on'], stat['proxy_stripped'],
                 stat['jar_to_qist'], stat['jar_ok']))
        print('   根 spider: %s' % stat.get('root_spider', '?'))

    json.dump(report, open('normalize_report.json', 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
