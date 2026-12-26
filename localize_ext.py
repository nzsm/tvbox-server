#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 ext 里指向别人仓库的规则文件下载进本仓库（三套通用）。

只处理「规则文件」（.json / .js）；站方内容接口（/api.php/provide/vod 之类）不动。
"""
import gzip, base64, json, os, re, sys, urllib.parse, urllib.request, concurrent.futures as cf

SELF = "https://raw.githubusercontent.com/nzsm/tvbox-server/main/"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
STRIP = ("https://gitdl.cn/https://", "https://ghfast.top/https://", "https://gh-proxy.com/https://",
         "https://ghproxy.net/https://", "https://ghproxy.cc/https://")
FILES = {"cf.json": "cf", "t6.json": "t6", "hl6.json": "hl", "xq.json": "xq"}


def safe(u):
    return urllib.parse.quote(u, safe=":/?&=%#[]@!$'()*+,;~-._")


def strip(u):
    for p in STRIP:
        if u.startswith(p):
            return u[len(p) - 8:]
    return u


def dec(p):
    if not p.endswith(".js"):
        return False
    s = open(p, "rb").read().strip()
    for fn in (lambda b: gzip.decompress(base64.b64decode(b)).decode("utf-8"),
               lambda b: base64.b64decode(b).decode("utf-8")):
        try:
            t = fn(s)
        except Exception:
            continue
        if "rule" in t or "var " in t:
            open(p, "w", encoding="utf-8").write(t)
            return True
    return False


def is_rule(u):
    return bool(re.search(r"\.(json|js)(\?|$)", u.strip()))


def run(fn, pkg):
    cfg = json.load(open(fn, encoding="utf-8"))
    targets = []
    for s in cfg.get("sites", []):
        e = str(s.get("ext") or "")
        if e.startswith("http") and "nzsm/tvbox-server" not in e and is_rule(e):
            targets.append(s)
    print(f"\n{fn}: {len(cfg.get('sites', []))} 站 | 待本地化规则 {len(targets)}")

    def one(s):
        raw = strip(str(s["ext"]).split("$$$")[0])
        base = urllib.parse.unquote(raw.rsplit("/", 1)[-1].split("?")[0]) or "rule.json"
        sub = "js" if base.endswith(".js") else "json"
        try:
            data = urllib.request.urlopen(urllib.request.Request(safe(raw), headers=UA), timeout=45).read()
        except Exception:
            return (s["name"], base, False, 0)
        d = os.path.join(pkg, sub)
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, base)
        open(p, "wb").write(data)
        dec(p)
        tail = str(s["ext"])[len(str(s["ext"]).split("$$$")[0]):]
        s["ext"] = SELF + pkg + "/" + sub + "/" + urllib.parse.quote(base) + tail
        return (s["name"], base, True, len(data))

    with cf.ThreadPoolExecutor(8) as ex:
        res = list(ex.map(one, targets))
    ok = [r for r in res if r[2]]
    bad = [r for r in res if not r[2]]
    print(f"  本地化 {len(ok)} 个，失败 {len(bad)} 个")
    for b in bad[:10]:
        print(f"    ✗ {b[1]}")
    json.dump(cfg, open(fn, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    for fn, pkg in FILES.items():
        if os.path.exists(fn):
            run(fn, pkg)
