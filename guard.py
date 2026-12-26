#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动同步守卫：任何一套站数比上一版少太多，就恢复该文件，不让一次下载失败把仓库搞瘦。"""
import json, subprocess, sys

MIN = {"cf.json": 250, "t6.json": 40, "hl6.json": 240, "xq.json": 150,
       "cf_proxy.json": 250, "t6_proxy.json": 40, "hl6_proxy.json": 240}
bad = []
for f, floor in MIN.items():
    try:
        n = len(json.load(open(f, encoding="utf-8")).get("sites", []))
    except Exception:
        subprocess.run(["git", "checkout", "HEAD", "--", f])
        bad.append((f, "解析失败，已回滚"))
        continue
    if n < floor:
        subprocess.run(["git", "checkout", "HEAD", "--", f])
        bad.append((f, f"{n} < {floor}，已回滚"))
    else:
        print(f"  {f:16s} {n} 站 ok")
print("守卫结果:", bad or "全部正常")
sys.exit(0)
