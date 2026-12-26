#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纯福利 → cf.json，跟随 GitHub 完整镜像（不走 hxq 面板：AES 校验 + 429 封 IP）

上游镜像：purepoorx/my-favorite-repos : github.com_yuanwangokk-1_TV-BOX_main/纯福利/
做法：只补缺、不删已有；./ 全部改本地绝对；SITE_FIX 固定替换；最后按规则能力校正搜索。
"""
import gzip, base64, json, os, re, sys, urllib.parse, urllib.request, concurrent.futures as cf

REPO = os.path.dirname(os.path.abspath(__file__))
SELF = "https://raw.githubusercontent.com/nzsm/tvbox-server/main/"
REPO_SLUG, BRANCH = "purepoorx/my-favorite-repos", "main"
PREFIX = "github.com_yuanwangokk-1_TV-BOX_main/纯福利/"
DIR, OUT = "cf", "cf_mirror.json"   # 只补文件、只出对照，绝不覆盖 cf.json（面板版才是准的）
UA = {"User-Agent": "Mozilla/5.0"}
# 上游要的脚本全网没有本体 → 固定换同站实现（不随上游更新回退）
SITE_FIX = {"hs仓库修复": {"api": SELF + "cf/py/hsck.py", "jar": SELF + "cf/jar/pg.jar", "ext": ""}}


def safe(u):
    return urllib.parse.quote(u, safe=":/?&=%#[]@!$'()*+,;~-._")


def get(u, t=90):
    return urllib.request.urlopen(urllib.request.Request(safe(u), headers=UA), timeout=t).read()


def tree():
    tok = os.environ.get("GH_TOKEN", "")
    h = {"Authorization": "token " + tok} if tok else {}
    u = f"https://api.github.com/repos/{REPO_SLUG}/git/trees/{BRANCH}?recursive=1"
    d = json.load(urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=180))
    return [b["path"] for b in d["tree"] if b["type"] == "blob" and b["path"].startswith(PREFIX)]


def main():
    paths = tree()
    print(f"镜像文件 {len(paths)} 个")
    files = {p[len(PREFIX):]: p for p in paths}
    main_name = "纯福利.json"
    raw = get("https://raw.githubusercontent.com/%s/%s/%s" % (REPO_SLUG, BRANCH,
              urllib.parse.quote(PREFIX + main_name))).decode("utf-8", "ignore")
    cfg = json.loads(re.sub(r'(?m)^\s*//.*$', '', raw))
    print(f"上游站 {len(cfg.get('sites', []))}")

    need = set()
    def scan(o):
        if isinstance(o, dict):
            [scan(v) for v in o.values()]
        elif isinstance(o, list):
            [scan(v) for v in o]
        elif isinstance(o, str):
            need.update(re.findall(r'\./[^\s"\'\\,;#}?]+', o))
    scan(cfg)
    miss = [n for n in need if n[2:].lstrip("/") not in files]
    print(f"相对引用 {len(need)}，镜像缺 {len(miss)}")

    def dl(rel):
        r = rel[2:].lstrip("/")
        dst = os.path.join(REPO, DIR, urllib.parse.unquote(r))
        if os.path.exists(dst):
            return True
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            open(dst, "wb").write(get("https://raw.githubusercontent.com/%s/%s/%s" % (
                REPO_SLUG, BRANCH, urllib.parse.quote(files[r])), 120))
            return True
        except Exception:
            return False
    with cf.ThreadPoolExecutor(10) as ex:
        res = list(ex.map(dl, sorted(need)))
    print(f"补齐文件 {sum(res)}/{len(res)}")

    # 加密 js 解密
    dec = 0
    for root, _, fs in os.walk(os.path.join(REPO, DIR)):
        for f in fs:
            if not f.endswith(".js"):
                continue
            p = os.path.join(root, f)
            s = open(p, "rb").read().strip()
            for fn in (lambda b: gzip.decompress(base64.b64decode(b)).decode("utf-8"),
                       lambda b: base64.b64decode(b).decode("utf-8")):
                try:
                    t = fn(s)
                except Exception:
                    continue
                if "rule" in t or "var " in t:
                    open(p, "w", encoding="utf-8").write(t)
                    dec += 1
                    break
    print(f"加密 js 解密 {dec}")

    stat = {"rel": 0, "search_off": 0}
    def fix(o):
        if isinstance(o, dict):
            return {k: fix(v) for k, v in o.items()}
        if isinstance(o, list):
            return [fix(v) for v in o]
        if not isinstance(o, str):
            return o
        if "./" in o and re.search(r'\./[^\s"\'\\,;#}?]+', o):
            stat["rel"] += 1
            return re.sub(r'\./[^\s"\'\\,;#}?]+',
                          lambda m: SELF + DIR + "/" + urllib.parse.quote(urllib.parse.unquote(m.group(0)[2:].lstrip("/"))), o)
        return o
    cfg = fix(cfg)

    for s in cfg.get("sites", []):
        for key, f in SITE_FIX.items():
            if key in (str(s.get("ext")) + str(s.get("api")) + str(s.get("name"))):
                s.update(f)
                break

    # 搜索校正：规则里没有搜索定义 → 关掉（规则取不到则不动）
    for s in cfg.get("sites", []):
        api = str(s.get("api") or ""); ext = str(s.get("ext") or "")
        if api not in ("csp_XBPQ", "csp_xBPQ", "csp_XYQHiker"):
            continue
        body = ext
        if ext.startswith("http"):
            rel = urllib.parse.unquote(ext.split("/main/")[-1])
            p = os.path.join(REPO, rel)
            if not os.path.exists(p):
                continue
            body = open(p, encoding="utf-8", errors="ignore").read()
        if not any(k in body for k in ('"搜索"', '"搜索url"', '"搜索链接"', '"搜索URL"', "searchUrl")):
            if s.get("searchable") or s.get("quickSearch"):
                stat["search_off"] += 1
            s["searchable"], s["quickSearch"] = 0, 0

    json.dump(cfg, open(os.path.join(REPO, OUT), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"改写 {stat['rel']} 处 | 关搜索 {stat['search_off']} 站 | → {OUT} {len(cfg.get('sites', []))} 站")


if __name__ == "__main__":
    main()
