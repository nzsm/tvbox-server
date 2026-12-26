#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成「走 Worker 中转」的一套配置。

原理：规则里抓取的地址都是「主域名 + 相对路径」，蜘蛛会把两者拼起来。
      把主域名换成 <worker>/https://主域名，拼出来的每个请求就自动走中转，
      相对路径、分页、搜索全都不用另改。

用法：
  python3 proxy_build.py                          # 用占位符，生成 *_proxy.json
  python3 proxy_build.py --worker https://abc.workers.dev
"""
import json, os, re, shutil, sys

REPO = os.path.dirname(os.path.abspath(__file__))
SELF = "https://raw.githubusercontent.com/nzsm/tvbox-server/main/"
# 地址来源优先级：--worker 参数 > worker/addr.txt > 占位符
WORKER = "https://YOUR-WORKER.workers.dev"
_addr = os.path.join(REPO, "worker", "addr.txt")
if os.path.isfile(_addr) and open(_addr).read().strip().startswith("http"):
    WORKER = open(_addr).read().strip().rstrip("/")
if "--worker" in sys.argv:
    WORKER = sys.argv[sys.argv.index("--worker") + 1].rstrip("/")

PKGS = [("cf.json", "cf", "cf_p"), ("t6.json", "t6", "t6_p"), ("hl6.json", "hl", "hl_p")]
HOST = re.compile(r"https?://(?!(?:%s|raw\.githubusercontent\.com))([A-Za-z0-9][A-Za-z0-9.\-]*\.[A-Za-z]{2,})" %
                  re.escape(WORKER.split("//")[-1]))


def enc_target(u):
    """<worker>/https://host → 保持原样可读；Worker 侧直接取 pathname"""
    return u


def rewrite_text(txt):
    """改写 http(s)://host → <worker>/http(s)://host
    · 跳过 // 注释行（不然「永久地址」注释会被污染）
    · 幂等：已带 worker 前缀的先还原再改，重复跑不会叠加"""
    n = 0
    out = []
    unwrap = re.compile(re.escape(WORKER) + r"/(https?://)")
    for line in txt.splitlines(True):
        line = unwrap.sub(r"\1", line)                      # 先去重
        if not line.lstrip().startswith(("//", "#")):
            line, k = HOST.subn(lambda m: WORKER + "/" + m.group(0), line)
            n += k
        out.append(line)
    return "".join(out), n


def main():
    for cfg_name, pkg, pkg_p in PKGS:
        if not os.path.exists(cfg_name):
            continue
        cfg = json.load(open(cfg_name, encoding="utf-8"))
        touched = urls = skipped = 0
        for s in cfg.get("sites", []):
            api = str(s.get("api") or "")
            ext = str(s.get("ext") or "")
            # 脚本类站（py/js）不动：地址写死在脚本里
            if api.endswith((".py", ".js")) or "/cf/js/" in api:
                skipped += 1
                continue
            # 接口型站：api 本身就是一个 http 地址（maccms 之类），也让它走中转
            if api.startswith("http") and SELF not in api:
                s["api"] = WORKER + "/" + api
                urls += 1
                touched += 1
                continue
            if not ext:
                continue
            head, _, tail = ext.partition("$$$")
            if head.strip().startswith("{"):                      # 内联规则
                new, n = rewrite_text(head)
                s["ext"] = new + (("$$$" + tail) if tail else "")
                urls += n
                touched += 1 if n else 0
            elif head.startswith(SELF + pkg + "/"):                # 本仓规则文件 → 出代理副本
                rel = head[len(SELF + pkg + "/"):]
                rel = __import__("urllib.parse", fromlist=["unquote"]).unquote(rel)
                src = os.path.join(pkg, rel)
                if not os.path.isfile(src):
                    continue
                txt = open(src, encoding="utf-8", errors="ignore").read()
                new, n = rewrite_text(txt)
                dst = os.path.join(pkg_p, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                open(dst, "w", encoding="utf-8").write(new)
                import urllib.parse
                s["ext"] = SELF + pkg_p + "/" + urllib.parse.quote(rel) + (("$$$" + tail) if tail else "")
                urls += n
                touched += 1 if n else 0
        out = cfg_name.replace(".json", "_proxy.json")
        json.dump(cfg, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"{out:18s} {len(cfg.get('sites', []))} 站 | 改写规则 {touched} 个 / 代理地址 {urls} 处 | 跳过脚本站 {skipped}")


if __name__ == "__main__":
    main()
