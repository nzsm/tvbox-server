#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""写 .upstream-state.json，记录本次跟随结果。

用法: python3 scripts/write_state.py ok|failed
"""
import json, os, sys, datetime

result = sys.argv[1] if len(sys.argv) > 1 else "ok"
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

state = {
    "src_url": os.environ.get("SRC_URL", ""),
    "src_md5": os.environ.get("SRC_MD5", ""),
    "src_size": int(os.environ.get("SRC_SIZE", "0") or 0),
    "checked_at": now,
    "result": result,
}

if result == "ok":
    state["next"] = {
        "path": "jar/qist_spider_next.jar",
        "size": int(os.environ.get("NEXT_SIZE", "0") or 0),
        "md5": os.environ.get("NEXT_MD5", ""),
    }
    state["auto_promote"] = os.environ.get("AUTO_PROMOTE", "false") == "true"
else:
    state["note"] = "新源包校验未通过，正式包未动；详见 Actions 日志"

with open(".upstream-state.json", "w", encoding="utf-8") as f:
    json.dump(state, f, ensure_ascii=False, indent=1)
print(json.dumps(state, ensure_ascii=False, indent=1))