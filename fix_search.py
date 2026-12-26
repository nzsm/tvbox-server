#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按规则实际能力校正 searchable：规则里没有搜索定义的站，不进搜索流程。

背景：上游大量 XBPQ 站标了 searchable=1，但规则里根本没有「搜索url/搜索链接」，
播放器点搜索会去挨个请求这些站，全部返回空 —— 看起来就是「搜不到」。

用法： python3 fix_search.py [cf.json t6.json hl6.json ...]   默认全部
"""
import json, os, re, sys, urllib.parse

KEYS = ('"搜索"', '"搜索url"', '"搜索链接"', '"搜索URL"', '"搜索数组"', "searchUrl", "searchUrl2")
TYPES = ("csp_XBPQ", "csp_xBPQ", "csp_XYQHiker")


def rule_body(ext):
    """返回规则文本；取不到返回 None（不可判定时不改动）"""
    if not ext:
        return None
    if ext.strip().startswith("{"):
        return ext
    if ext.startswith("http"):
        rel = urllib.parse.unquote(ext.split("/main/")[-1])
        p = rel if os.path.exists(rel) else os.path.join(".", rel)
        if os.path.exists(p):
            return open(p, encoding="utf-8", errors="ignore").read()
        return None
    return None


def main(files):
    for f in files:
        if not os.path.exists(f):
            continue
        cfg = json.load(open(f, encoding="utf-8"))
        off = keep = unknown = 0
        for s in cfg.get("sites", []):
            api = str(s.get("api") or "")
            if api not in TYPES:
                continue
            body = rule_body(str(s.get("ext") or ""))
            if body is None:
                unknown += 1
                continue
            if any(k in body for k in KEYS):
                keep += 1
                continue
            if s.get("searchable") or s.get("quickSearch"):
                off += 1
            s["searchable"], s["quickSearch"] = 0, 0
        json.dump(cfg, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        tot = len(cfg.get("sites", []))
        print(f"{f:16s} {tot:3d} 站 | 能搜保留 {keep:3d} | 关掉 {off:3d} | 规则取不到未动 {unknown:3d}")


if __name__ == "__main__":
    main(sys.argv[1:] or ["cf.json", "t6.json", "hl6.json", "xq.json"])
