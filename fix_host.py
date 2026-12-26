#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""域名校正：规则里写死的主域名打不开、而注释里写了「永久地址/回家地址」的，替换成能打开的那个。

这类包的规则头普遍是：
    //永久地址:https://www.190av.cc/
    //回家地址 → https://www.444.coffee/数字改
主域名一换，整站空白；注释里那个才是当前地址。

用法：
  python3 fix_host.py --dry-run   # 只看能救多少
  python3 fix_host.py             # 实际改写规则文件
"""
import json, os, re, sys, urllib.request, concurrent.futures as cf
from collections import Counter

DIRS = ["cf/json", "t6/mov/json", "hl/json", "xq/XYQHike", "xq/js"]
UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) Chrome/120 Mobile Safari/537.36"}
DRY = "--dry-run" in sys.argv
HOST_RE = re.compile(r"https?://([A-Za-z0-9][A-Za-z0-9.\-]{2,}\.[A-Za-z]{2,})")
SKIP = ("githubusercontent.com", "github.com", "gitee.com", "gitlab.com", "jsdelivr.net",
        "unpkg.com", "googleapis.com", "gstatic.com", "baidu.com", "qq.com", "aliyuncs.com")


def probe(host, t=7):
    for scheme in ("https", "http"):
        try:
            r = urllib.request.urlopen(urllib.request.Request(
                f"{scheme}://{host}/", headers=UA), timeout=t)
            return r.status < 400
        except Exception as e:
            if getattr(e, "code", 0) and getattr(e, "code") < 400:
                return True
    return False


def scan_file(p):
    txt = open(p, encoding="utf-8", errors="ignore").read()
    hosts = Counter(h for h in HOST_RE.findall(txt) if not any(s in h for s in SKIP))
    if not hosts:
        return None
    main = hosts.most_common(1)[0][0]
    # 注释行里的候选（// 开头）
    cands = []
    KEY = ("永久", "回家", "最新", "地址", "官网", "备用", "发布页")
    BAD = re.compile(r"xxx|x{3,}|example|your|abc\.|test\.|localhost|127\.0|\d{1,3}\.\d{1,3}\.", re.I)
    for line in txt.splitlines():
        t = line.strip()
        if not (t.startswith("//") or t.startswith("#")):
            continue
        if not any(k in t for k in KEY):     # 只认明确写了「永久地址/回家地址」这类注释
            continue
        for h in HOST_RE.findall(t):
            if h != main and h not in cands and not any(k in h for k in SKIP) and not BAD.search(h):
                cands.append(h)
    return main, cands, txt


def main():
    files = []
    for d in DIRS:
        for root, _, fs in os.walk(d):
            for f in fs:
                if f.endswith((".json", ".js")):
                    files.append(os.path.join(root, f))
    print(f"规则文件 {len(files)} 个")
    rows = []
    for p in files:
        r = scan_file(p)
        if r:
            rows.append((p, *r))
    print(f"含主域名的 {len(rows)} 个")
    mains = sorted({r[1] for r in rows})
    with cf.ThreadPoolExecutor(16) as ex:
        ok = dict(zip(mains, ex.map(probe, mains)))
    dead = [h for h in mains if not ok[h]]
    print(f"主域名 {len(mains)} 个，打不开 {len(dead)} 个")

    fixed = 0
    for p, main, cands, txt in rows:
        if ok.get(main):
            continue
        if not cands:
            continue
        with cf.ThreadPoolExecutor(6) as ex:
            cres = list(ex.map(probe, cands[:4]))
        pick = next((c for c, good in zip(cands[:4], cres) if good), None)
        print(f"  {'[dry]' if DRY else '替换'} {os.path.basename(p):26s} {main} → {pick or '无可用候选'}")
        if pick and not DRY:
            open(p, "w", encoding="utf-8").write(txt.replace(main, pick))
            fixed += 1
        elif pick:
            fixed += 1
    print(f"{'可救' if DRY else '已换域名'} {fixed} 个规则文件")


if __name__ == "__main__":
    main()
