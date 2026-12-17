#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同步上游 69 源到本仓库。

做三件事：
  1. 拉取 666tv/69 最新 69.json
  2. 把它引用的资源（jar / js / mov / 直播列表）镜像到 69/ 子目录，已存在且大小相同则跳过
  3. 把 hl13.json 里指向这些资源的相对路径统一改写成 ./69/xxx

白名单里的文件永不改写：
  ./js/drpy2.min.js   —— 本仓库自己维护的 drpy2 版本
  ./js/heiliao10.js   —— 黑料站定制爬虫
  ./avlive.txt        —— 根目录直播列表（体积更小，加载更快）

用法：
    python3 sync69.py            # 同步并改写，校验通过才写盘
    python3 sync69.py --dry-run  # 只报告差异，不落盘
"""

import os
import re
import sys
import time
import urllib.parse
import urllib.request

REPO = os.path.dirname(os.path.abspath(__file__))
MIRROR = os.path.join(REPO, '69')
CONFIG = os.path.join(REPO, 'hl13.json')

UPSTREAM = [
    'https://raw.githubusercontent.com/666tv/69/main/',
    'https://gh-proxy.com/https://raw.githubusercontent.com/666tv/69/main/',
]
UA = {'User-Agent': 'Mozilla/5.0'}

KEEP = ['./js/drpy2.min.js', './js/heiliao10.js', './avlive.txt']
RES_RE = re.compile(r'\.(?:js|json|txt|m3u8?|jar)$', re.I)


def fetch(rel, timeout=45):
    """按通道顺序取一个文件，全失败返回 None"""
    for base in UPSTREAM:
        try:
            req = urllib.request.Request(base + urllib.parse.quote(rel), headers=UA)
            data = urllib.request.urlopen(req, timeout=timeout).read()
            if data:
                return data
        except Exception:
            pass
        time.sleep(0.2)
    return None


def refs_of(text):
    """从配置文本里提取所有 ./ 开头的资源引用（含 params=）"""
    out = set()
    for m in re.finditer(r'"(\./[^"]*)"', text):
        u = m.group(1).split('?')[0]
        if RES_RE.search(u):
            out.add(u[2:])
    for m in re.finditer(r'params=\./([^"&\s]+)', text):
        out.add(m.group(1))
    return sorted(out)


def main():
    dry = '--dry-run' in sys.argv

    print('拉取上游 69.json ...')
    raw = fetch('69.json')
    if not raw:
        sys.exit('上游取不到 69.json，全部通道失败')
    text = raw.decode('utf-8', 'replace')
    print('  拿到 %d B' % len(raw))

    refs = refs_of(text)
    print('  引用资源 %d 个' % len(refs))

    os.makedirs(MIRROR, exist_ok=True)
    added, updated, same, failed = [], [], [], []
    for rel in refs:
        dst = os.path.join(MIRROR, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst):
            local = os.path.getsize(dst)
        else:
            local = -1
        data = fetch(rel)
        if data is None:
            failed.append(rel)
            continue
        if local == len(data):
            same.append(rel)
            continue
        if not dry:
            with open(dst, 'wb') as f:
                f.write(data)
        (added if local < 0 else updated).append((rel, len(data)))

    print()
    print('  新增 %d | 变更 %d | 未变 %d | 上游不存在 %d'
          % (len(added), len(updated), len(same), len(failed)))
    for r, n in added:
        print('    + %s  %d B' % (r, n))
    for r, n in updated:
        print('    ~ %s  %d B' % (r, n))
    for r in failed:
        print('    ? %s  上游 404' % r)

    if dry:
        print('\n--dry-run，未写盘')
        return

    # 改写配置
    src = open(CONFIG, encoding='utf-8').read()
    ph = {}
    for i, k in enumerate(KEEP):
        tok = '\x00K%d\x00' % i
        ph[tok] = k
        src = src.replace('"%s"' % k, '"%s"' % tok)

    changed = []
    def repl(m):
        p = m.group(1)
        if os.path.exists(os.path.join(MIRROR, p)):
            changed.append(p)
            return '"./69/' + p
        return m.group(0)

    out = re.sub(r'"\./([^"\s]+)', repl, src)
    out = re.sub(r'params=\./([^"&\s]+)',
                 lambda m: 'params=./69/' + m.group(1)
                 if os.path.exists(os.path.join(MIRROR, m.group(1))) else m.group(0),
                 out)
    for tok, k in ph.items():
        out = out.replace(tok, k)

    # 校验：所有相对引用必须能落到磁盘
    all_refs = set(re.findall(r'"(\./[^"]*?\.(?:js|json|txt|m3u8?|jar))"', out))
    missing = [r for r in all_refs if not os.path.exists(os.path.join(REPO, r[2:]))]
    if missing:
        print('\n校验失败，以下引用无法解析，配置未写入：')
        for m in missing:
            print('   %s' % m)
        sys.exit(1)

    open(CONFIG, 'w', encoding='utf-8').write(out)
    print('\n改写 %d 处引用，%d 个引用全部可解析，已写入 hl13.json'
          % (len(changed), len(all_refs)))
    print('站点数 %d' % len(re.findall(r'"key"', out)))


if __name__ == '__main__':
    main()