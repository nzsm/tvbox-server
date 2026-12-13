#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""缺失资源自动提取（支持多配置文件，每个配置按自己所在目录解析 ./ 路径）

用法:
    python3 scripts/fetch_missing.py --config . --upstream upstream-sources.txt
    python3 scripts/fetch_missing.py --config nzsm.json tvbox.json --upstream upstream-sources.txt
    python3 scripts/fetch_missing.py --config . --upstream upstream-sources.txt --dry-run

关键规则（很多人栽在这里）:
    配置里的 "./js/x.js" 永远相对于「这份配置文件自己所在的目录」。
      nzsm.json       里的 ./js/x.js  →  js/x.js
      json/CZKT.json  里的 ./js/x.js  →  json/js/x.js
    所以多份配置不能共用一套路径，本脚本逐份按自己的目录算。

它做三件事:
    1. 扫描所有配置文件（目录会递归找 .json/.txt，能解析成带 sites 的 JSON 才算）
    2. 把每份配置里的 ./ 路径按它的目录换成仓库内真实路径，看文件在不在
    3. 缺的，去上游清单里找同名文件，找到就按原路径写回，并按配置分组出报告

只下载、只新增，不覆盖已有文件、不改配置、不碰 .jar（编译产物）。
"""
import argparse, json, os, sys, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "Mozilla/5.0 (compatible; tvbox-mirror/1.0)"
TIMEOUT = 30
SKIP_DIRS = {".git", ".github", "node_modules", "assets", "scripts", "__pycache__"}


def http_get(url, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def fetch_text(url):
    try:
        code, data = http_get(url)
        return data.decode("utf-8", "ignore") if code == 200 else None
    except Exception:
        return None


def _q(path):
    """中文/空格路径必须 percent-encode，否则 raw 直接 400 或抛异常"""
    return urllib.parse.quote(path, safe="/%._-~!$&'()*+,;=:@")


def core_path(v):
    if not isinstance(v, str):
        return None
    t = v.strip()
    if not (t.startswith("./") or t.startswith("../")):
        return None
    t = t.split("$$$")[0].split("?")[0].strip()
    if t.startswith("../"):
        return None
    return t


def collect_rel(cfg):
    out = []

    def add(v):
        c = core_path(v)
        if c and c not in out:
            out.append(c)

    for k in ("spider", "wallpaper", "logo"):
        add(cfg.get(k))
    for s in cfg.get("sites") or []:
        if not isinstance(s, dict):
            continue
        for k in ("api", "ext", "jar", "logo", "wallpaper"):
            add(s.get(k))
        e = s.get("ext")
        if isinstance(e, dict):
            add(e.get("url"))
    return out


def load_cfg(path):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            data = json.load(f)
    except Exception:
        return None
    if isinstance(data, dict) and isinstance(data.get("sites"), list):
        return data
    return None


def iter_config_paths(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".git")]
        for fn in filenames:
            if fn.lower().endswith((".json", ".txt")):
                yield os.path.join(dirpath, fn)


def build_upstream_index(up_urls):
    by_name, bases = {}, []
    for u in up_urls:
        u = u.strip()
        if not u:
            continue
        if u.endswith("/"):
            bases.append((u, u))
            print(f"  上游目录：{u}")
            continue
        base = urllib.parse.urljoin(u, ".")
        bases.append((u, base))
        txt = fetch_text(u)
        if not txt:
            print(f"  上游配置取不到（仍按目录尝试）：{u}")
            continue
        try:
            cfg = json.loads(txt)
        except Exception:
            print(f"  上游非明文 JSON（仍按目录尝试）：{u}")
            continue
        rels = collect_rel(cfg)
        for rel in rels:
            by_name.setdefault(os.path.basename(rel),
                               urllib.parse.urljoin(base, _q(rel[2:])))
        print(f"  上游已索引：{u}（{len(rels)} 条相对路径）")
    return by_name, bases


def try_download(url):
    try:
        code, data = http_get(url)
        if code == 200 and data:
            return data
    except Exception:
        pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", nargs="+", default=["."], help="配置文件或目录，可多个")
    ap.add_argument("--upstream", default="upstream-sources.txt")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--jobs", type=int, default=6)
    args = ap.parse_args()

    # 1) 收集配置
    configs = []
    for c in args.config:
        if os.path.isdir(c):
            for p in iter_config_paths(c):
                cfg = load_cfg(p)
                if cfg:
                    configs.append((p, cfg))
        elif os.path.isfile(c):
            cfg = load_cfg(c)
            if cfg:
                configs.append((c, cfg))
            else:
                print(f"⚠️ 不是有效配置（无 sites 数组）：{c}")
    if not configs:
        print("❌ 没找到任何有效配置")
        return 2

    print(f"发现有效配置 {len(configs)} 份")

    # 2) 逐份按自己目录解析：rel -> {target}；target -> [引用它的配置]
    rel_to_targets, target_to_cfgs = {}, {}
    skipped_jar = set()
    for p, cfg in configs:
        base = os.path.dirname(p)
        rels = collect_rel(cfg)
        miss = 0
        for rel in rels:
            target = os.path.normpath(os.path.join(base, rel[2:]))
            if os.path.isfile(target):
                continue
            if target.lower().endswith(".jar"):
                skipped_jar.add(target)
                continue
            rel_to_targets.setdefault(rel, set()).add(target)
            target_to_cfgs.setdefault(target, []).append(p)
            miss += 1
        print(f"  {p:42} 站点 {len(cfg.get('sites') or []):4}  相对 {len(rels):3}  缺 {miss:3}")

    if skipped_jar:
        print(f"  跳过 .jar（编译产物，不由本流程补）：{len(skipped_jar)} 个")

    if not rel_to_targets:
        print("\n✅ 所有相对路径都在，无需处理")
        return 0
    print(f"\n去重后缺 {len(target_to_cfgs)} 个落点，按相对路径去重 {len(rel_to_targets)} 个待取")

    ups = []
    if os.path.isfile(args.upstream):
        for line in open(args.upstream, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#"):
                ups.append(line)
    if not ups:
        print("⚠️ upstream-sources.txt 没有可用地址，只报告不下载")
        for t in sorted(target_to_cfgs)[:50]:
            print(f"   缺：{t}")
        return 0

    print("\n索引上游仓库…")
    by_name, bases = build_upstream_index(ups)

    def work(rel):
        for _, base in bases:
            url = urllib.parse.urljoin(base, _q(rel[2:]))
            data = try_download(url)
            if data:
                return rel, url, data
        url = by_name.get(os.path.basename(rel))
        if url:
            data = try_download(url)
            if data:
                return rel, url, data
        return rel, None, None

    ok_files, ok_bytes, fail = 0, 0, []
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for rel, url, data in ex.map(work, sorted(rel_to_targets)):
            if data is None:
                fail.append(rel)
                continue
            for target in sorted(rel_to_targets[rel]):
                if not args.dry_run:
                    d = os.path.dirname(target)
                    if d:
                        os.makedirs(d, exist_ok=True)
                    if not os.path.exists(target):
                        with open(target, "wb") as f:
                            f.write(data)
                ok_files += 1
                ok_bytes += len(data)
            print(f"  ✓ {rel} → {len(rel_to_targets[rel])} 处  {len(data)} B  ← {url}")

    fail_targets = {}
    for rel in fail:
        for t in rel_to_targets[rel]:
            fail_targets[t] = target_to_cfgs[t]
    print(f"\n补齐 {ok_files} 个落点（{ok_bytes} B），仍缺 {len(fail_targets)} 个落点")

    by_cfg = {}
    if fail_targets:
        print("\n仍缺（上游也没有）—— 按配置分组：")
        for target, cfgs in fail_targets.items():
            for c in cfgs:
                by_cfg.setdefault(c, []).append(target)
        for c in sorted(by_cfg):
            print(f"  【{c}】{len(by_cfg[c])} 个")
            for t in sorted(by_cfg[c])[:12]:
                print(f"      {t}")
            if len(by_cfg[c]) > 12:
                print(f"      … 另有 {len(by_cfg[c]) - 12} 个")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### 缺失资源自动提取\n\n")
            f.write(f"- 有效配置：{len(configs)} 份\n- 去重后缺失：{len(target_to_cfgs)} 个\n")
            f.write(f"- 本次补齐落点：{ok_files} 个（{ok_bytes} B）\n- 仍缺：{len(fail_targets)} 个\n\n")
            if by_cfg:
                f.write("| 配置 | 仍缺 |\n|---|---|\n")
                for c in sorted(by_cfg):
                    f.write(f"| `{c}` | {len(by_cfg[c])} |\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())