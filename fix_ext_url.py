#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fix_ext_url.py —— 把规则/脚本地址里的中文、空格、™ 这些字符做百分号编码

为什么必须做：
  `cf/json/水果派.json` 这种地址直接交给播放器，GitHub 返回 HTTP 400，
  规则下不来 → 站点整站空白、搜索也搜不到（搜索走的是同一套规则）。
  实测 433 个 ext 地址里 21/24 打不开，全是这个原因。

只编码 path 部分，query 一个字不动；已编码过的先解码再编码，重复跑不会变成 %2520。
"""
import json, os, re, sys, urllib.parse

REPO = os.path.dirname(os.path.abspath(__file__))
CFG = ['cf.json', 't6.json', 'hl6.json', 'xq.json']


PH = re.compile(r'\{[^}]*\}')
PCT = re.compile(r'%[0-9A-Fa-f]{2}')


def enc(u):
    """只给「没编码过的非 ASCII / 空格」补百分号编码。
    - {cateId} {wd} 这类占位符原样保留
    - 已经是 %3B %2B 的原生编码一个字节都不动（解码再编码会改变语义）"""
    try:
        p = urllib.parse.urlsplit(u)
    except Exception:
        return u, False
    if not p.scheme.startswith('http'):
        return u, False
    # 只修指向本仓/代码托管站的地址（中文文件名会被 GitHub 判 400）；
    # 外部站的规则 URL 是上游原本能跑的，绝不擅自动它
    if not any(h in p.netloc for h in ('raw.githubusercontent.com', 'github.com',
                                       'gitee.com', 'jsdelivr.net')):
        return u, False
    stash = []

    def keep(m):
        stash.append(m.group(0))
        return '__K%05d__' % (len(stash) - 1)

    tmp = PH.sub(keep, p.path)
    tmp = PCT.sub(keep, tmp)
    tmp = urllib.parse.quote(tmp, safe="/:@&=+$,;~()*!'%")
    new_path = re.sub(r'__K(\d{5})__', lambda m: stash[int(m.group(1))], tmp)
    if new_path == p.path:
        return u, False
    return urllib.parse.urlunsplit((p.scheme, p.netloc, new_path, p.query, p.fragment)), True


def walk(obj, hits, where=''):
    """递归修所有字符串里的 http 地址（ext 可能是 dict / list / str）"""
    if isinstance(obj, str):
        if obj.startswith('http'):
            new, ch = enc(obj)
            if ch:
                hits.append((where, obj, new))
                return new
        return obj
    if isinstance(obj, list):
        return [walk(x, hits, where) for x in obj]
    if isinstance(obj, dict):
        return {k: walk(v, hits, '%s.%s' % (where, k) if where else k) for k, v in obj.items()}
    return obj


def load(p):
    raw = open(p, encoding='utf-8-sig').read()
    body = '\n'.join(l for l in raw.splitlines() if not l.strip().startswith('//'))
    return json.loads(body)


def main():
    dry = '--dry-run' in sys.argv
    total = 0
    for f in CFG:
        if not os.path.exists(f):
            continue
        d = load(f)
        hits = []
        for s in d.get('sites', []):
            if 'ext' in s:
                s['ext'] = walk(s['ext'], hits, s.get('name', '?'))
            if isinstance(s.get('api'), str) and s['api'].startswith('http'):
                s['api'] = walk(s['api'], hits, s.get('name', '?') + '.api')
            if isinstance(s.get('jar'), str) and s['jar'].startswith('http'):
                s['jar'] = walk(s['jar'], hits, s.get('name', '?') + '.jar')
        for x in d.get('lives', []) or []:
            if isinstance(x.get('url'), str):
                x['url'] = walk(x['url'], hits, 'live')
        if hits:
            total += len(hits)
            print('%s: %d 处需要编码' % (f, len(hits)))
            for w, o, n in hits[:3]:
                print('   %-16s %s' % (w[:16], n.split('/main/')[-1][:70]))
            if not dry:
                json.dump(d, open(f, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('\n%s：共 %d 处' % ('预演' if dry else '已修', total))


if __name__ == '__main__':
    main()
