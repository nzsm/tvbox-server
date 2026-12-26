#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cf_build.py — 以 hxq.xo.je 的「纯福利」配置为上游，编译成本仓库可直接加载的标准写法。

上游现状（实测）：
  · 只托管了那一个 JSON，面板公共目录只允许平铺 TXT/JSON，没有子目录
  · 它引用的 157 个 ./jar ./json ./lib ./PY1 ./py ./plugin 文件在上游一律 404
  · 每个出口 IP 约放行 20 个文件就 429 封约 1 小时，GitHub runner 的共享 IP 直接判死

所以编译策略是「用本仓库已有的壳和脚本顶掉上游缺失的本体」：
  jar  → 全换 jar/qist_spider.jar（含 XBPQ / XYQHiker / Douban / JavBus / JavDb /
         AppYs / Zuise / Netflav / Jable / Eighteen / XMVideo / HiPianZhiBo 等）
  js   → ./js/drpy2.min.js、./lib/drpy2.min.js 换 lib/drpy2.min.js
  其它 → 统一改成本仓库 cf/ 下的绝对地址（上游本就没有，占位不删站）
  顺带 → 剥掉 ghfast.top / gh-proxy.com 等中转前缀，播放器解析不了带前缀的链接

输出：
  cf.json       全量版，253 站，站名与顺序原样不动
  cf_lite.json  可用版，只留编译后确实跑得起来的站
"""

import json
import re
import sys
import urllib.parse
import urllib.request

from Crypto.Cipher import AES

MAIN_URL = "https://hxq.xo.je/files/public/" + urllib.parse.quote("纯福利.json.txt")
RAW = "https://raw.githubusercontent.com/nzsm/tvbox-server/main/"
SPIDER_JAR = RAW + "jar/qist_spider.jar"
DRPY = RAW + "lib/drpy2.min.js"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}

# 中转前缀（按用户既定规矩：一律剥成真实地址）
PROXY = re.compile(
    r"https?://(?:ghfast\.top|gh-proxy\.com|gh-proxy\.net|ghproxy\.net|ghproxy\.cc|"
    r"ghproxy\.com|gh\.llkk\.cc|gh-proxy\.top|ghps\.cc|mirror\.ghproxy\.com|"
    r"ghproxy\.homeboyc\.cn|hubs\.la|ghp\.ci)/"
)

DRPY_SRC = ("js/drpy2.min.js", "lib/drpy2.min.js")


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


def resolve(rel):
    """把上游的 ./xxx 换成本仓库的绝对地址。"""
    p = rel[2:] if rel.startswith("./") else rel
    if p.startswith("jar/"):
        return SPIDER_JAR
    if p in DRPY_SRC:
        return DRPY
    return RAW + "cf/" + p


def classify(s, spider_classes):
    """按原始字段判断这个站编译后有没有可能出数据。"""
    api = str(s.get("api", "")).strip()
    ext = s.get("ext")
    if api.endswith(".py") or "py.doube" in api or "/spider?site=" in api:
        return False, "python 源：引擎与脚本上游都没有"
    if api.endswith(".js"):
        return False, "drpy2 脚本：上游只有 drpy2.min.js 本体，站点 js 缺失"
    if api.startswith("csp_"):
        cls = api[4:].split(".")[0]
        if cls not in spider_classes:
            return False, "壳类不在 qist_spider.jar 内：" + cls
        if isinstance(ext, str) and ext.startswith("./"):
            return False, "ext 配置文件上游不存在"
        if ext is None:
            return False, "无 ext"
        return True, "OK"
    if api.startswith("http"):
        return True, "OK"
    return False, "未知 api"


def main():
    text = fetch_text(MAIN_URL)
    cfg = json.loads(text)

    try:
        spider_classes = {
            line.strip().split(".")[-1]
            for line in open("/tmp/qist_classes.txt", encoding="utf-8")
            if line.strip().startswith("com.github.catvod.spider.")
        }
    except OSError:
        spider_classes = set()
        print("警告：未读到 jar 类清单，可用版将退化为全量", file=sys.stderr)

    killed = {}
    lite = []
    alive_idx = []
    for idx, s in enumerate(cfg.get("sites", [])):
        ok, why = classify(s, spider_classes)
        # jar 统一顶成本仓库的（python 站留着也没用，一并顶掉，避免再出现 ./）
        if isinstance(s.get("jar"), str):
            s["jar"] = SPIDER_JAR
        for k in ("api", "ext"):
            if isinstance(s.get(k), str) and s[k].startswith("./"):
                s[k] = resolve(s[k])
        if ok:
            lite.append(s)
            alive_idx.append(idx)
        else:
            killed[why] = killed.get(why, 0) + 1

    cfg["spider"] = SPIDER_JAR

    # 其余段落（lives/parses/flags/rules/ads/doh）里残留的 ./ 一并绝对化
    body = json.dumps(cfg, ensure_ascii=False, indent=1)
    for rel in sorted(set(re.findall(r'"\./([^"]+)"', body)), key=len, reverse=True):
        body = body.replace('"./' + rel, '"' + resolve("./" + rel))
    body = PROXY.sub("", body)
    cfg = json.loads(body)

    out_full = json.dumps(cfg, ensure_ascii=False, indent=1)
    open("cf.json", "w", encoding="utf-8").write(out_full)

    lite_cfg = dict(cfg)
    # body 往返一趟后站点顺序不变，直接按序号取可用站
    lite_cfg["sites"] = [cfg["sites"][i] for i in alive_idx]
    open("cf_lite.json", "w", encoding="utf-8").write(
        json.dumps(lite_cfg, ensure_ascii=False, indent=1))

    print(json.dumps({
        "sites_total": len(cfg["sites"]),
        "sites_usable": len(lite_cfg["sites"]),
        "killed": killed,
        "relative_left": len(re.findall(r'"\./', out_full)),
        "lives": len(cfg.get("lives", [])),
        "proxy_prefix_left": len(PROXY.findall(out_full)),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
