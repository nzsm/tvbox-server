# 构建报告 2026-12-11 14:00 UTC

```
三合一构建 v10（依赖闭包版）  /home/runner/work/tvbox-server/tvbox-server
OK 素材：qist_spider_v8.jar 21.06MB | author_spider.dex 2010736 B
OK V8 底座：24770 类 / 7 dex / 重复 0
[1] 反汇编作者 dex
    作者 dex 共 930 个类
    起点站点类 261 个（拦截框架核心 61）
[2] 闭包共 295 个类（含依赖补齐）
[3] 汇编成 classes_author.dex
[4] 打包完整版
    打包 qist_spider.jar：23 个原有条目 + classes8.dex → 21.39MB
[5] 打包精简版（去加壳占位 libstub.so）
    打包 qist_spider_lite.jar：21 个原有条目 + classes8.dex → 20.50MB
[6] 校验
  [完整版] 21.39MB | dex=8 | 类=25065 | spider=21311 | merge=18220 | assets=14 | 重复=0
  [精简版] 20.50MB | dex=8 | 类=25065 | spider=21311 | merge=18220 | assets=12 | 重复=0
  qist_spider.jar        MD5 9e7018870a4f0343f3f4a4c732d3e4ac
  qist_spider_lite.jar   MD5 a6660f49121a77fb4c22590406516fd2

OK 全部通过：V8 底座 24770 类原样保留，追加 295 个类（站点类 + 依赖闭包），引用闭合、jsoup 与 assets 完整
```
