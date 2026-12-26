#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""面板主配置里的 ./ 引用，本地缺的自动补（文件从来不从面板取，面板一律 404）。

补位源（按顺序）：
  1) purepoorx/my-favorite-repos : 纯福利/     ← 完整镜像
  2) woshishiq1/hipy-drpy2       : 全树        ← 同源大仓库
先按原相对路径精确命中，再按 basename 唯一命中。
"""
import json, os, re, sys, urllib.parse, urllib.request, concurrent.futures as cf
from Crypto.Cipher import AES

REPO = os.path.dirname(os.path.abspath(__file__))
MAIN_URL = "https://hxq.xo.je/files/public/" + urllib.parse.quote("纯福利.json.txt")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
SOURCES = [("purepoorx/my-favorite-repos", "main", "github.com_yuanwangokk-1_TV-BOX_main/纯福利/"),
           ("woshishiq1/hipy-drpy2", "main", "")]


def safe(u):
    return urllib.parse.quote(u, safe=":/?&=%#[]@!$'()*+,;~-._")


def fetch_text(url, t=40):
    raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t).read()
    m = re.search(rb'toNumbers\("([0-9a-f]+)"\),b=toNumbers\("([0-9a-f]+)"\),'
                  rb'c=toNumbers\("([0-9a-f]+)"\)', raw)
    if not m:
        return raw.decode("utf-8", "ignore")
    a, b, c = [bytes.fromhex(x.decode()) for x in m.groups()]
    cookie = AES.new(a, AES.MODE_CBC, b).decrypt(c).hex()
    return urllib.request.urlopen(urllib.request.Request(url, headers={**UA, "Cookie": "__test=" + cookie}),
                                 timeout=60).read().decode("utf-8", "ignore")


def index_all():
    tok = os.environ.get("GH_TOKEN", "")
    h = {"Authorization": "token " + tok} if tok else {}
    out = []
    for slug, br, prefix in SOURCES:
        try:
            u = f"https://api.github.com/repos/{slug}/git/trees/{br}?recursive=1"
            d = json.load(urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=180))
        except Exception as e:
            print(f"  索引 {slug} 失败: {str(e)[:40]}")
            continue
        files = [b["path"] for b in d.get("tree", []) if b["type"] == "blob" and b["path"].startswith(prefix)]
        by_rel = {p[len(prefix):]: p for p in files}
        by_base = {}
        for p in files:
            by_base.setdefault(p.split("/")[-1], []).append(p)
        out.append((slug, br, prefix, by_rel, by_base))
        print(f"  索引 {slug}: {len(files)} 文件")
    return out


def main():
    try:
        text = fetch_text(MAIN_URL)
    except Exception as e:
        print("面板主配置取不到（限流/网络），本次跳过补文件:", str(e)[:60]); return 0
    refs = sorted(set(re.findall(r'"\./([^"]+)"', text)))
    todo = [r for r in refs if not (os.path.isfile(os.path.join("cf", urllib.parse.unquote(r)))
                                    and os.path.getsize(os.path.join("cf", urllib.parse.unquote(r))) > 0)]
    print(f"引用 {len(refs)} 个，本地缺 {len(todo)} 个")
    if not todo:
        return 0
    idx = index_all()
    ok = 0
    for rel in todo:
        base = urllib.parse.unquote(rel.split("/")[-1])
        for slug, br, prefix, by_rel, by_base in idx:
            cand = None
            if urllib.parse.unquote(rel) in by_rel:
                cand = by_rel[urllib.parse.unquote(rel)]
            elif len(by_base.get(base, [])) == 1:
                cand = by_base[base][0]
            if not cand:
                continue
            try:
                dst = os.path.join("cf", os.path.dirname(urllib.parse.unquote(rel)))
                os.makedirs(dst, exist_ok=True)
                data = urllib.request.urlopen(urllib.request.Request(safe(
                    f"https://raw.githubusercontent.com/{slug}/{br}/{cand}"), headers=UA), timeout=90).read()
                open(os.path.join("cf", urllib.parse.unquote(rel)), "wb").write(data)
                print(f"  + {rel} ← {slug}:{cand} ({len(data)}B)")
                ok += 1
                break
            except Exception:
                continue
        else:
            print(f"  ✗ {rel} 无源")
    print(f"补上 {ok}/{len(todo)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
