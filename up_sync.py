#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三套上游 → 云仓本地化 + 校正 + 编译

上游（全部走 GitHub，不走那个 429 面板）：
  pure  纯福利        镜像 purepoorx/my-favorite-repos : 纯福利/   → cf.json（由 cf_build.py 负责）
  t6    666tv         woshishiq1/hipy-drpy2 : 666tv/sx.json      → t6.json
  hl    fish2018 最新  hailiantian666/tvbox : 最新.txt            → hl6.json

三件事：① ./ 全部改成本地绝对地址、每站/每规则一个文件 ② 加密 js 解成明文
        ③ 按规则实际能力校正 searchable（没定义搜索的站不进搜索流程）

用法：
  python3 up_sync.py --pkg t6
  python3 up_sync.py --pkg hl
  python3 up_sync.py --pkg all
"""
import base64, gzip, json, os, re, sys, urllib.parse, urllib.request, concurrent.futures as cf

REPO = os.path.dirname(os.path.abspath(__file__))
SELF = "https://raw.githubusercontent.com/nzsm/tvbox-server/main/"
UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) Chrome/120 Mobile Safari/537.36"}
UA_OK = {"User-Agent": "okhttp/3.15.0"}

PKG = {
    "t6": {"main": "https://raw.githubusercontent.com/woshishiq1/hipy-drpy2/main/666tv/sx.json",
           "base": "https://raw.githubusercontent.com/woshishiq1/hipy-drpy2/main/666tv/",
           "dir": "t6", "out": "t6.json", "title": "666tv 镜像",
           "repo": "woshishiq1/hipy-drpy2", "branch": "main", "tree_prefix": "666tv/"},
    "hl": {"main": "https://raw.githubusercontent.com/hailiantian666/tvbox/master/最新.txt",
           "base": "https://raw.githubusercontent.com/hailiantian666/tvbox/master/",
           "dir": "hl", "out": "hl6.json", "title": "fish2018 最新套",
           "repo": "hailiantian666/tvbox", "branch": "master", "tree_prefix": ""},
}
# 中转/加速前缀：剥掉取真实地址
STRIP = ("https://gitdl.cn/https://", "https://ghfast.top/https://", "https://gh-proxy.com/https://",
         "https://ghproxy.net/https://")


def strip_proxy(u):
    for p in STRIP:
        if u.startswith(p):
            return u[len(p) - len("https://"):]
    return u


def safe_url(u):
    """把 URL 里的中文/空格等非 ASCII 部分编码，保留结构字符"""
    return urllib.parse.quote(u, safe=":/?&=%#[]@!$'()*+,;~-._")


def fetch(u, timeout=60, ua=UA):
    return urllib.request.urlopen(urllib.request.Request(safe_url(u), headers=ua), timeout=timeout).read()


def split_ref(ref):
    """拆 './a/b.js?type=url&params=./c/d.json$1' → (路径部分, 参数里的相对路径列表)"""
    head = ref.split("?", 1)[0]
    inner = re.findall(r'(?:\./[^\s"\'\\,;#&}]+)', ref[len(head):]) if "?" in ref else []
    return head, inner


def tree_index(repo, branch):
    """{basename: [path,...]}，用于上游路径写错时按同名文件补位"""
    tok = os.environ.get("GH_TOKEN") or ""
    u = f"https://api.github.com/repos/{repo}/git/trees/{branch}?recursive=1"
    req = urllib.request.Request(u, headers={"Authorization": "token " + tok} if tok else {})
    try:
        d = json.load(urllib.request.urlopen(req, timeout=120))
    except Exception:
        return {}
    idx = {}
    for b in d.get("tree", []):
        if b["type"] == "blob":
            idx.setdefault(b["path"].split("/")[-1], []).append(b["path"])
    return idx


def load_main(spec):
    raw = fetch(spec["main"]).decode("utf-8", "ignore")
    raw = re.sub(r'(?m)^\s*//.*$', '', raw)
    try:
        return json.loads(raw)
    except Exception:
        return json.loads(raw, strict=False)


def local_path(dirname, rel):
    return os.path.join(REPO, dirname, urllib.parse.unquote(rel).lstrip("/"))


def save(dirname, rel, data):
    p = local_path(dirname, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").write(data)
    return p


def maybe_decode_js(path):
    """加密 drpy 规则（base64+gzip / base64 明文）→ 解成明文落盘，返回是否解密"""
    if not path.endswith(".js"):
        return False
    s = open(path, "rb").read().strip()
    for fn in (lambda b: gzip.decompress(base64.b64decode(b)).decode("utf-8"),
               lambda b: base64.b64decode(b).decode("utf-8")):
        try:
            t = fn(s)
        except Exception:
            continue
        if "rule" in t or "var " in t:
            open(path, "w", encoding="utf-8").write(t)
            return True
    return False


def has_search(ext_text):
    return any(k in ext_text for k in ('"搜索"', '"搜索url"', '"搜索链接"', '"搜索URL"', "searchUrl", '"搜索数组"'))


FALLBACK = {}


def sync(name):
    spec = PKG[name]
    d = spec["dir"]
    cfg = load_main(spec)
    print(f"\n===== {name} {spec['title']}: {len(cfg.get('sites', []))} 站")

    # 1) 收集需要本地化的文件
    need, ext_rules = set(), []
    FALLBACK = {}          # 相对文件 / 需要下载的外链规则
    def scan(o, key=""):
        if isinstance(o, dict):
            for k, v in o.items():
                scan(v, k)
        elif isinstance(o, list):
            for v in o:
                scan(v, key)
        elif isinstance(o, str):
            for m in re.findall(r'\./[^\s"\'\\,;#}?]+', o):
                need.add(m)
            if o.startswith("http") and re.search(r"\.(json|js)(\?|$)", o.strip()):
                ext_rules.append(o.strip())
    scan(cfg)
    print(f"  相对文件 {len(need)} 个，外链规则 {len(ext_rules)} 个")

    # 2) 下载
    FALLBACK.clear()
    idx = tree_index(spec.get("repo", ""), spec.get("branch", "main")) if spec.get("repo") else {}

    def dl(rel):
        target = rel[2:].lstrip("/")
        base = spec["base"]
        try:
            save(d, target, fetch(base + urllib.parse.quote(target), 60)); return True
        except Exception:
            pass
        # 兜底：同包内同名文件唯一命中就补位，并把目标重定向到真实路径
        cand = [x for x in idx.get(os.path.basename(target), []) if x.startswith(spec.get("tree_prefix", ""))]
        if len(cand) == 1:
            try:
                real = cand[0][len(spec.get("tree_prefix", "")):].lstrip("/")
                save(d, target, fetch(base + urllib.parse.quote(real), 60))
                FALLBACK[target] = real
                return True
            except Exception:
                return False
        return False
    with cf.ThreadPoolExecutor(10) as ex:
        res = list(ex.map(dl, sorted(need)))
    got, miss = sum(res), len(res) - sum(res)
    print(f"  相对文件下载：成功 {got}，缺 {miss}")

    # 外链规则：剥前缀 → 下载到 <pkg>/json/
    ext_map, ext_fail = {}, []
    def dl_ext(u):
        real = strip_proxy(u)
        fn = urllib.parse.unquote(real.split("/")[-1].split("?")[0]) or "rule.json"
        try:
            save(d, "json/" + fn, fetch(real, 45)); return (u, fn)
        except Exception:
            return (u, None)
    if ext_rules:
        with cf.ThreadPoolExecutor(10) as ex:
            for u, fn in ex.map(dl_ext, dict.fromkeys(ext_rules)):
                if fn: ext_map[u] = fn
                else: ext_fail.append(u)
        print(f"  外链规则下载：成功 {len(ext_map)}，失败 {len(ext_fail)}")

    # 3) 解密 js
    dec = 0
    for root, _, files in os.walk(os.path.join(REPO, d)):
        for f in files:
            if f.endswith(".js") and maybe_decode_js(os.path.join(root, f)):
                dec += 1
    print(f"  加密 js 解密：{dec} 个")

    # 4) 改写地址 + 搜索校正
    stat = {"rel": 0, "ext": 0, "search_off": 0, "spider_fixed": 0}
    def fix(o, key=""):
        if isinstance(o, dict):
            for k in list(o.keys()):
                o[k] = fix(o[k], k)
            return o
        if isinstance(o, list):
            return [fix(v, key) for v in o]
        if not isinstance(o, str):
            return o
        if o.startswith("./") and o[2:] in FALLBACK:
            stat["rel"] += 1
            return SELF + d + "/" + urllib.parse.quote(FALLBACK[o[2:]])
        if "./" in o and re.search(r'\./[^\s"\'\\,;#}]+', o):
            stat["rel"] += 1
            def repl(m):
                rel = m.group(0)[2:].lstrip("/")
                return SELF + d + "/" + urllib.parse.quote(urllib.parse.unquote(rel))
            return re.sub(r'\./[^\s"\'\\,;#}?]+', repl, o)
        if o in ext_map:
            stat["ext"] += 1
            return SELF + d + "/json/" + urllib.parse.quote(ext_map[o])
        return o
    cfg = fix(cfg)

    # spider 若是外链 jar，本地化
    sp = str(cfg.get("spider") or "")
    if sp.startswith("http") and sp.endswith(".jar"):
        real = strip_proxy(sp)
        fn = urllib.parse.unquote(real.split("/")[-1])
        try:
            save(d, "jar/" + fn, fetch(real, 120)); cfg["spider"] = SELF + d + "/jar/" + urllib.parse.quote(fn)
            stat["spider_fixed"] = 1
        except Exception:
            pass

    for s in cfg.get("sites", []):
        api = str(s.get("api") or ""); ext = str(s.get("ext") or "")
        rule = ext
        if api.lower() in ("csp_xbpq", "csp_xyqhiker") and ext.startswith("http"):
            try:
                rule = fetch(ext, 30).decode("utf-8", "ignore")
            except Exception:
                rule = ""
        can = has_search(rule) or api in ("csp_XYQHiker",) and has_search(rule)
        if not can and api.lower() in ("csp_xbpq", "csp_xyqhiker"):
            if s.get("searchable") or s.get("quickSearch"):
                stat["search_off"] += 1
            s["searchable"], s["quickSearch"] = 0, 0

    json.dump(cfg, open(os.path.join(REPO, spec["out"]), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"  改写: 相对 {stat['rel']} 处，外链 {stat['ext']} 处 | 关掉搜索的站 {stat['search_off']} 个 | spider 本地化 {stat['spider_fixed']}")
    print(f"  → {spec['out']}（{len(cfg.get('sites', []))} 站）")
    return spec


if __name__ == "__main__":
    which = sys.argv[sys.argv.index("--pkg") + 1] if "--pkg" in sys.argv else "all"
    for n in (["t6", "hl"] if which == "all" else [which]):
        sync(n)
