#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rose_sync.py —— 把 rose.tvdog.top 的订阅镜像成自己仓库里的独立配置

【为什么能镜像】
  对方站点按 UA 分流：浏览器 UA 拿到的是 HTML 落地页（5 KB），
  okhttp UA 拿到的才是真正的配置（约 31 KB 明文 JSON，没有任何加密）。
  所以不需要解密，只要带对 UA 就是原始配置。

【对方的依赖项】
  配置里有 3 处资源挂在对方域名下，必须一起镜像，否则对方一改一挂就断：
      /private/lib/drpy2.min.js
      /private/lib/douban.js
      /51chigua.py
  镜像到本地后，配置里改写成 ./rose/<原路径>，跟着配置地址自动解析。

【jar 用谁的】
  42 个站点里 28 个是 csp_XBPQ，只需要 XBPQ 一个类，
  本仓库的 qist_spider.jar 已完整覆盖，因此 spider 指向自己的 jar，
  不再引用对方的 pg.jar。

用法：
    python3 rose_sync.py             抓取并写盘
    python3 rose_sync.py --dry-run   只看差异，不写盘
    python3 rose_sync.py --commit    写盘后自己提交推送（供 Actions 调用）
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

SRC = 'https://rose.tvdog.top'
UA = 'okhttp/3.15.0'
REPO = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(REPO, 'rose.json')
ASSET_DIR = os.path.join(REPO, 'rose')
JAR = os.path.join(REPO, 'jar', 'qist_spider.jar')
SPIDER_BASE = ('https://gh-proxy.com/https://raw.githubusercontent.com/'
               'nzsm/tvbox-server/main/jar/qist_spider.jar')

# 抓不到就别写盘的门槛
MIN_SITES = 10


def log(msg):
    print('[rose] %s' % msg, flush=True)


def fetch(url, retries=3, timeout=30):
    """带 okhttp UA 抓取，失败重试"""
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                'User-Agent': UA,
                'Accept': '*/*',
                'Referer': SRC + '/',
            })
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            if data:
                return data
            last = 'empty body'
        except Exception as e:
            last = str(e)[:120]
        if i < retries - 1:
            time.sleep(2 + i * 2)
    log('抓取失败 %s (%s)' % (url, last))
    return None


def jar_md5():
    if not os.path.exists(JAR):
        return None
    return hashlib.md5(open(JAR, 'rb').read()).hexdigest()


def collect_assets(node, found):
    """找出所有指向对方域名的资源，返回 [(url, 相对路径)]"""
    if isinstance(node, dict):
        for v in node.values():
            collect_assets(v, found)
    elif isinstance(node, list):
        for v in node:
            collect_assets(v, found)
    elif isinstance(node, str):
        m = re.match(r'^https?://rose\.tvdog\.top/([^?#]+)$', node)
        if m:
            rel = m.group(1).lstrip('/')
            if rel and rel not in [f[1] for f in found]:
                found.append((node, rel))


def rewrite(node, mapping):
    """把指向对方的资源地址换成 ./rose/<路径>"""
    if isinstance(node, dict):
        return {k: rewrite(v, mapping) for k, v in node.items()}
    if isinstance(node, list):
        return [rewrite(v, mapping) for v in node]
    if isinstance(node, str):
        for url, rel in mapping:
            if node == url:
                return './rose/' + rel
    return node


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    dry = '--dry-run' in args
    commit = '--commit' in args

    log('抓取源配置 %s' % SRC)
    raw = fetch(SRC)
    if not raw:
        log('源站未返回内容，保留现有配置不动')
        return 1

    try:
        cfg = json.loads(raw.decode('utf-8', 'ignore'))
    except Exception as e:
        log('返回内容不是合法 JSON（%s），可能是 UA 被拦或对方改了分流规则，保留现有配置' % str(e)[:80])
        return 1

    sites = cfg.get('sites') or []
    if len(sites) < MIN_SITES:
        log('站点数 %d 低于门槛 %d，判定为异常返回，不覆盖' % (len(sites), MIN_SITES))
        return 1
    if not cfg.get('spider'):
        log('配置缺少 spider 字段，判定为异常返回，不覆盖')
        return 1

    log('拿到配置：%d 个站点 / %d 条直播' % (len(sites), len(cfg.get('lives') or [])))

    # 1) 收集并镜像对方域名下的资源
    assets = []
    collect_assets(cfg, assets)
    log('对方域名资源 %d 个' % len(assets))

    downloaded = 0
    for url, rel in assets:
        dst = os.path.join(ASSET_DIR, rel)
        blob = fetch(url)
        if not blob:
            log('  资源抓取失败，保留本地已有版本：%s' % rel)
            continue
        if os.path.exists(dst) and open(dst, 'rb').read() == blob:
            continue
        if not dry:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, 'wb') as f:
                f.write(blob)
        downloaded += 1
        log('  资源更新：%s (%d B)' % (rel, len(blob)))

    # 2) 改写配置：资源本地化 + spider 指自己的 jar
    cfg = rewrite(cfg, assets)

    md5 = jar_md5()
    if md5:
        cfg['spider'] = '%s;md5;%s' % (SPIDER_BASE, md5)
    else:
        cfg['spider'] = SPIDER_BASE
        log('警告：本地没有 qist_spider.jar，spider 不带 md5')

    # 3) 直播源名字去掉对方标识
    for i, live in enumerate(cfg.get('lives') or []):
        if isinstance(live, dict):
            name = str(live.get('name') or '')
            if 'rose' in name.lower() or 'tvdog' in name.lower():
                live['name'] = '直播源 %s' % 'ABC'[i] if i < 3 else '直播源 %d' % (i + 1)

    text = json.dumps(cfg, ensure_ascii=False, indent=2) + '\n'

    # 4) 和现有文件比差异
    old = open(OUT, encoding='utf-8').read() if os.path.exists(OUT) else ''
    changed = old != text
    log('内容%s（新 %d B / 旧 %d B，资源更新 %d 个）'
        % ('有变化' if changed else '无变化', len(text.encode()), len(old.encode()), downloaded))

    if dry:
        log('--dry-run，不写盘')
        return 0

    if changed:
        with open(OUT, 'w', encoding='utf-8') as f:
            f.write(text)
        log('已写入 %s' % OUT)
    else:
        log('跳过写入')

    if commit and (changed or downloaded):
        try:
            subprocess.run(['git', 'add', '-f', 'rose.json', 'rose'], cwd=REPO, check=True)
            diff = subprocess.run(['git', 'diff', '--cached', '--quiet'], cwd=REPO)
            if diff.returncode == 0:
                log('git 无暂存改动')
            else:
                subprocess.run(['git', '-c', 'user.name=nzsm-sub-bot',
                                '-c', 'user.email=nzsm-sub-bot@users.noreply.github.com',
                                'commit', '-m',
                                'auto: rose 镜像同步 %s' % time.strftime('%Y%m%d-%H%M')],
                               cwd=REPO, check=True)
                for i in range(3):
                    p = subprocess.run(['git', 'push'], cwd=REPO)
                    if p.returncode == 0:
                        log('已推送')
                        break
                    log('推送失败，先 rebase 再重试 %d' % (i + 1))
                    subprocess.run(['git', 'pull', '--rebase'], cwd=REPO)
                    time.sleep(8)
        except Exception as e:
            log('提交失败（不影响文件本身）：%s' % str(e)[:120])

    return 0


if __name__ == '__main__':
    sys.exit(main())