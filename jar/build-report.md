# 构建报告 2026-12-11 13:37 UTC

```
三合一构建 v9（安全版）  /home/runner/work/tvbox-server/tvbox-server
UPSTREAM=on AUTHOR_WIN=1（本版不再联网吸收上游）
OK 素材：qist_spider_v8.jar 21.06MB | author_spider.dex 2010736 B
OK V8 底座：24770 类 / 7 dex / 重复 0
[1] 反汇编作者 dex
    新增站点类 26 | 底座已有跳过 24 | 跳过自带库 807 | 拦截框架核心 73
[2] 汇编成 classes_author.dex
[3] 打包完整版
    打包 qist_spider.jar：23 个原有条目 + classes8.dex → 21.22MB
[4] 打包精简版（去加壳占位 libstub.so）
    打包 qist_spider_lite.jar：21 个原有条目 + classes8.dex → 20.32MB
[5] 校验
  [完整版] 21.22MB | dex=8 | 类=24796 | spider=21070 | merge=17986 | assets=14 | 重复=0
  [精简版] 20.32MB | dex=8 | 类=24796 | spider=21070 | merge=17986 | assets=12 | 重复=0
  qist_spider.jar        MD5 a2d1227375c751a7b5de3fade26c8272
  qist_spider_lite.jar   MD5 d7a6735ff1f7414e5a29c1589dbc4172

OK 全部通过：V8 底座 24770 类原样保留，追加作者站点类 26 个，jsoup 与 assets 完整
```
