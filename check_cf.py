#!/usr/bin/env python3
"""cf.json 编译后兜底校验：站数异常就回滚，避免上游抽风写坏配置。"""
import json, os, shutil, sys
BAK, CUR, MIN = "/tmp/cf.bak", "cf.json", 250
if not os.path.exists(CUR):
    sys.exit("cf.json 不存在")
n = len(json.load(open(CUR, encoding="utf-8")).get("sites", []))
if n < MIN and os.path.exists(BAK):
    shutil.copy(BAK, CUR)
    print(f"站数异常 {n} < {MIN}，已回滚")
else:
    print(f"cf.json {n} 站，正常")
