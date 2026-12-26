#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hl 套收尾：① spider 换成本地 jar（上游 fish2018 的 jar 已 404）
② 取不到的外链规则用同名交叉兜底（纯福利 xq/ / 666tv t6/ / hipy 树）
③ 取到的一律本地化 + 加密解密"""
import base64, gzip, json, os, re, urllib.parse, urllib.request, concurrent.futures as cf

REPO = os.path.dirname(os.path.abspath(__file__))
SELF = "https://raw.githubusercontent.com/nzsm/tvbox-server/main/"
UA = {"User-Agent": "Mozilla/5.0"}
HL_BASE = "https://raw.githubusercontent.com/hailiantian666/tvbox/master/"


def norm(n):
    b = n.rsplit(".", 1)[0]
    return re.sub(r'[_\[\]（）()\s]|密', '', b).lower()


def build_index():
    idx = {}
    for d in ("xq/js", "xq/XYQHike", "t6", "hl"):
        for root, _, fs in os.walk(os.path.join(REPO, d)):
            for f in fs:
                idx.setdefault(norm(f), []).append(os.path.join(root, f))
    return idx


def dec_js(path):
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


cfg = json.load(open(os.path.join(REPO, "hl6.json"), encoding="utf-8"))
idx = build_index()

# ① spider → 本地上游自带 jar
jar_url = HL_BASE + urllib.parse.quote("jar/最新.jar")
p = os.path.join(REPO, "hl", "jar", "最新.jar")
os.makedirs(os.path.dirname(p), exist_ok=True)
open(p, "wb").write(urllib.request.urlopen(urllib.request.Request(jar_url, headers=UA), timeout=120).read())
cfg["spider"] = SELF + "hl/jar/" + urllib.parse.quote("最新.jar")
print("spider → 本地 jar", os.path.getsize(p), "B")

# ② 外链规则兜底 + ③ 本地化解密
fixed = keep = 0
stats = []
def handle(u):
    global fixed, keep
    clean = u.split("$$$")[0]
    base = urllib.parse.unquote(clean.rsplit("/", 1)[-1])
    cands = idx.get(norm(base), [])
    if not cands:
        stats.append((base, "无同名，保留外链")); return u
    src = cands[0]
    tgt_dir = "hl/js" if base.endswith(".js") else "hl/json"
    tgt = os.path.join(REPO, tgt_dir, base)
    os.makedirs(os.path.dirname(tgt), exist_ok=True)
    open(tgt, "wb").write(open(src, "rb").read())
    dec = dec_js(tgt)
    stats.append((base, f"兜底←{os.path.relpath(src, REPO)}" + ("（已解密）" if dec else "")))
    return SELF + tgt_dir + "/" + urllib.parse.quote(base) + u[len(clean):]

for s in cfg["sites"]:
    e = str(s.get("ext") or "")
    if e.startswith("http") and "nzsm/tvbox-server" not in e and not e.rstrip("/").count("/") <= 2:
        s["ext"] = handle(e)
json.dump(cfg, open(os.path.join(REPO, "hl6.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for b, r in stats[:30]: print(f"   {b:34s} {r}")
print(f"兜底 {sum(1 for _,r in stats if r.startswith('兜底'))} / 保留外链 {sum(1 for _,r in stats if '保留' in r)}")
