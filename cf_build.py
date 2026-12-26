#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cf_build.py — 以 hxq.xo.je 的「纯福利」配置为上游，编译成本仓库可直接加载的标准写法。

两个事实（都实测过）：
  · 上游只托管那一个 JSON。面板公共目录只允许平铺 TXT/JSON、无子目录，
    它引用的 157 个 ./jar ./json ./lib ./js ./PY1 ./py ./plugin 本体在那里一律 404。
  · 上游对 IP 限流很硬：约 20 个文件后 429 并封一小时；GitHub runner 的共享 IP 直接被判死。
    所以不要指望在 Actions 里定时抓这个上游。

编译策略：保持上游原有目录结构，把 157 个本体从公开的完整副本里一次性搬进本仓库 cf/，
再把配置里所有 ./ 引用换成 cf/ 下的绝对地址。每个站用它自己那套 jar，不做壳替换。

输出：
  cf.json       全量版，站名与顺序与上游逐条一致
  cf_lite.json  可用版，只留本体齐全、确实能跑的站
"""

import json
import os
import re
import sys
import urllib.parse
import urllib.request

from Crypto.Cipher import AES

MAIN_URL = "https://hxq.xo.je/files/public/" + urllib.parse.quote("纯福利.json.txt")
RAW = "https://raw.githubusercontent.com/nzsm/tvbox-server/main/"
CF = RAW + "cf/"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
PROXY = re.compile(
    r"https?://(?:ghfast\.top|gh-proxy\.com|gh-proxy\.net|ghproxy\.net|ghproxy\.cc|"
    r"ghproxy\.com|gh\.llkk\.cc|gh-proxy\.top|ghps\.cc|mirror\.ghproxy\.com|"
    r"ghproxy\.homeboyc\.cn|hubs\.la|ghp\.ci)/"
)


def fetch_text(url):
    """取正文，必要时先算 aes.js 的 __test cookie。"""
    raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40).read()
    m = re.search(rb'toNumbers\("([0-9a-f]+)"\),b=toNumbers\("([0-9a-f]+)"\),'
                  rb'c=toNumbers\("([0-9a-f]+)"\)', raw)
    if not m:
        return raw.decode("utf-8", "ignore")
    a, b, c = [bytes.fromhex(x.decode()) for x in m.groups()]
    cookie = AES.new(a, AES.MODE_CBC, b).decrypt(c).hex()
    req = urllib.request.Request(url, headers={**UA, "Cookie": "__test=" + cookie})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "ignore")


# 上游这两个 lib 下的哈希名 jar 全网都搜不到本体，对应站本身就是 csp_XBPQ，
# 用 cf/jar/xbpq.jar 顶壳；这是唯一一处壳替换，其余一律沿用上游原 jar。
JAR_FALLBACK = {
    "lib/3ce3b1f862df84bf339cd4b4c93e122f.jar": "cf/jar/xbpq.jar",
    "lib/7b43f2d5375a7912a5ab1c154869f837.jar": "cf/jar/xbpq.jar",
}


# 上游这个站要的 drpy2 脚本（🈲hs仓库修复[🈲].js）全网翻遍都没有本体：
# 同源 94 个仓库、整套「纯福利」镜像里 js/ 都没有它。改为同站（黄色仓库 / hsck）
# 的 py 蜘蛛实现——站点、站名、顺序都不动，只换掉拿不到的那个脚本。
SITE_FIX = {
    "hs仓库修复": {"api": CF + "py/hsck.py", "jar": CF + "jar/pg.jar", "ext": ""},
}


def local_of(rel):
    """上游 ./xxx 在本仓库里的落地路径。"""
    return os.path.join("cf", rel[2:] if rel.startswith("./") else rel)


def exists(rel):
    p = local_of(rel)
    return os.path.isfile(p) and os.path.getsize(p) > 0


def main():
    text = fetch_text(MAIN_URL)
    cfg = json.loads(text)

    refs = sorted(set(re.findall(r'"\./([^"]+)"', text)), key=len, reverse=True)
    body = text
    for rel in refs:
        body = body.replace('"./' + rel, '"' + CF + rel)
    body = PROXY.sub("", body)
    cfg = json.loads(body)
    cfg["spider"] = CF + "jar/xyq.jar"

    dead = {}
    alive_idx = []
    for i, s in enumerate(cfg["sites"]):
        for key, fix in SITE_FIX.items():
            if key in (str(s.get("ext") or "") + str(s.get("api") or "") + str(s.get("name") or "")):
                s.update(fix)
                break
        need = []
        if isinstance(s.get("jar"), str) and s["jar"].startswith(CF):
            need.append(s["jar"][len(CF):])
        if isinstance(s.get("ext"), str) and s["ext"].startswith(CF):
            need.append(s["ext"][len(CF):])
        if isinstance(s.get("api"), str) and s["api"].startswith(CF):
            need.append(s["api"][len(CF):])
        jar = s.get("jar")
        if isinstance(jar, str) and jar.startswith(CF):
            jrel = jar[len(CF):]
            if not os.path.isfile(os.path.join("cf", jrel)) and jrel in JAR_FALLBACK:
                s["jar"] = CF + JAR_FALLBACK[jrel][3:]
                need = [n for n in need if n != jrel]
        miss = [n for n in need if not (os.path.isfile(os.path.join("cf", n))
                                        and os.path.getsize(os.path.join("cf", n)) > 0)]
        if miss:
            dead["本体缺失: " + miss[0]] = dead.get("本体缺失: " + miss[0], 0) + 1
        else:
            alive_idx.append(i)

    out = json.dumps(cfg, ensure_ascii=False, indent=1)
    open("cf.json", "w", encoding="utf-8").write(out)

    lite = dict(cfg)
    lite["sites"] = [cfg["sites"][i] for i in alive_idx]
    open("cf_lite.json", "w", encoding="utf-8").write(
        json.dumps(lite, ensure_ascii=False, indent=1))

    missing_refs = [r for r in refs if not exists("./" + r)]
    print(json.dumps({
        "sites_total": len(cfg["sites"]),
        "sites_usable": len(lite["sites"]),
        "refs_total": len(refs),
        "refs_missing_local": missing_refs,
        "relative_left": len(re.findall(r'"\./', out)),
        "proxy_prefix_left": len(PROXY.findall(out)),
        "dead": dead,
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
