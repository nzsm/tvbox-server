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

# 这两个是手工维护的影视接口，上游发布会把 rose.json 整体重写，
# 不锁死的话：上游没有的站直接消失，上游有的站被它的错误定义顶掉。
# 锁定方式 = 每次都按这里的内容强制写回。
KEEP_SITES = [
    {
        "key": "吃瓜",
        "name": "🧿我要┃吃瓜",
        "type": 3,
        "api": "./rose/51chigua.py",
        "searchable": 1,
        "quickSearch": 1,
    },
    {
        "key": "51chigua_dynamic",
        "name": "🧿我要┃吃瓜(51动态版)",
        "type": 3,
        "api": "./rose/51chigua_dynamic.py",
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 1,
    },
    # 艾旦：保持上游原始形态（type:1 原生苹果CMS采集 + https 直连）。
    # 曾经改成 drpy2 规则绕 TLS，结果详情拿不到 id 时退化成全站第一页，
    # 表现为"点哪个条目都播同一部"，已回退，别再往 drpy2 改。
    {
        "key": "艾旦影视",
        "name": "🧿艾旦┃蓝光",
        "type": 1,
        "api": "https://lovedan.net/api.php/provide/vod/",
        "searchable": 1,
        "quickSearch": 1,
        "categories": ["动作片", "喜剧片", "爱情片", "科幻片", "恐怖片", "犯罪片",
                       "战争片", "剧情片", "动画电影", "国产剧", "港台剧", "日韩剧",
                       "欧美剧", "海外剧", "三级伦理", "网红主播", "日韩综艺",
                       "港台综艺", "欧美综艺", "大陆综艺", "国产动漫", "日韩动漫",
                       "欧美动漫", "海外动漫", "海外抖音", "影视解说", "港台三级",
                       "韩国伦理", "西方伦理", "日本伦理", "直播"],
    },
]
ASSET_DIR = os.path.join(REPO, 'rose')
JAR = os.path.join(REPO, 'jar', 'qist_spider.jar')
SPIDER_BASE = ('https://raw.githubusercontent.com/'
               'nzsm/tvbox-server/main/jar/qist_spider.jar')
ASSET_BASE = ('https://raw.githubusercontent.com/'
              'nzsm/tvbox-server/main/')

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


def force_engine(cfg):
    """把对方自带的 drpy2 运行时换成本仓库的版本

    对方那个 40 KB 的 drpy2.min.js 开头是
        import cheerio from "assets://js/lib/cheerio.min.js"
    依赖 App 内置 assets 资源，多数 TVBox 没有这个文件，
    结果就是站点加载不出来、首页空白。
    本仓库的 js/drpy2.min.js（111 KB）自带 drpy-core-lite，hl13 里已验证可用。
    """
    n = 0
    for s in cfg.get('sites', []):
        if not isinstance(s, dict):
            continue
        api = str(s.get('api') or '')
        if api.startswith('./rose/') and api.endswith('drpy2.min.js'):
            s['api'] = './js/drpy2.min.js'
            n += 1
    if n:
        log('把 %d 个站的 drpy2 运行时换成仓库版本 ./js/drpy2.min.js' % n)

    # 规则文件改用绝对地址。
    # 引擎 init(ext) 的分支是 if (ext.startsWith("http") || is_file) 才会去下载解析；
    # 相对路径不满足条件，会被当成规则代码本身直接 eval 一个路径字符串，
    # rule 变成空对象，homeObj.class_name 取不到 → 分类 tab 全丢，只剩主页。
    m = 0
    for s in cfg.get('sites', []):
        if not isinstance(s, dict):
            continue
        ext = str(s.get('ext') or '')
        if ext.startswith('./rose/') and ext.endswith('douban.js'):
            s['ext'] = ASSET_BASE + 'js/douban.js'
            m += 1
    if m:
        log('把 %d 个站的规则文件换成绝对地址 %sjs/douban.js' % (m, ASSET_BASE))

    # 吃瓜站保持上游原样：挂 Python 插件 ./rose/51chigua.py。
    # 走影视仓/FongMi 这类原生 Python 蜘蛛的客户端，直接吃 .py；
    # 文件本身带 LOCAL-PATCH 标记，上面的资源下载循环会跳过覆盖，轮询改造不会丢。

    # 艾旦保持 type:1 原生采集（https 直连），不再改 drpy2、不再降级 http。
    # 2026-12-22 回退：drpy2 版二级拿不到有效 id 时，接口对空 ids 会返回
    # 全站第一页，list[0] 恒为同一部，表现就是"点哪个都播同一个"。
    a = 0
    for s in cfg.get('sites', []):
        if not isinstance(s, dict):
            continue
        if 'lovedan.net' in str(s.get('ext') or ''):
            s.pop('ext', None)
        if s.get('key') != '艾旦影视':
            continue
        s['type'] = 1
        s['api'] = 'https://lovedan.net/api.php/provide/vod/'
        a += 1
    if a:
        log('艾旦站保持 type:1 原生采集（%d 个）' % a)

    return cfg


def load_lenient(path):
    """读 hl13.json 这类带 // 注释的配置"""
    raw = open(path, encoding='utf-8').read()
    raw = '\n'.join(l for l in raw.split('\n') if not l.strip().startswith('//'))
    return json.loads(raw)


def enforce_keep_sites(cfg):
    """把 KEEP_SITES 强制写回配置，防上游同步冲掉

    - 上游有同 key 的站：原地替换成本地版本（保住位置，不吃上游的错误定义）
    - 上游没有：追加到末尾（上游整体重写时补回）
    """
    sites = [s for s in (cfg.get('sites') or []) if isinstance(s, dict)]
    keep_by_key = {str(k['key']): k for k in KEEP_SITES}
    order = [str(k['key']) for k in KEEP_SITES]

    used = set()
    out = []
    for s in sites:
        k = str(s.get('key') or '')
        if k in keep_by_key:
            if k in used:
                continue
            out.append(dict(keep_by_key[k]))
            used.add(k)
        else:
            out.append(s)

    # 缺失的站按 KEEP_SITES 顺序补回，插到它前一个锁定站后面，
    # 不是无脑追加到末尾——否则站会从第 3 位漂到最后一位
    added = [k for k in order if k not in used]
    for k in added:
        pos = None
        for prev in reversed(order[:order.index(k)]):
            for j, x in enumerate(out):
                if str(x.get('key') or '') == prev:
                    pos = j + 1
                    break
            if pos is not None:
                break
        if pos is None:
            pos = 0
        out.insert(pos, dict(keep_by_key[k]))

    cfg['sites'] = out
    log('锁定本地影视接口 %d 个%s'
        % (len(keep_by_key), ('（补回：%s）' % '、'.join(added)) if added else ''))
    return cfg


def rebuild_merged(dry=False):
    """把 hl13.json（主配置）和 rose.json 合成一份 hlrose.json

    - hl13 的站点排在前面，rose 的接在后面
    - 按 key+api 去重，按 url 去重直播源
    - 两边的相对路径都在本仓库内（./js ./69 ./rose），合并不影响解析
    """
    hl = os.path.join(REPO, 'hl13.json')
    merged_path = os.path.join(REPO, 'hlrose.json')
    if not (os.path.exists(hl) and os.path.exists(OUT)):
        log('缺少 hl13.json 或 rose.json，跳过合并')
        return

    try:
        a = load_lenient(hl)
        b = json.load(open(OUT, encoding='utf-8'))
    except Exception as e:
        log('合并读取失败，保留现有 hlrose.json：%s' % str(e)[:80])
        return

    sa = [s for s in (a.get('sites') or []) if isinstance(s, dict)]
    sb = [s for s in (b.get('sites') or []) if isinstance(s, dict)]

    seen = set()
    sites = []
    for s in sa + sb:
        k = (str(s.get('key') or s.get('name') or '').strip(),
             str(s.get('api') or '').strip())
        if k in seen:
            continue
        seen.add(k)
        sites.append(s)

    seen_l = set()
    lives = []
    for l in (a.get('lives') or []) + (b.get('lives') or []):
        if not isinstance(l, dict):
            continue
        k = str(l.get('url') or l.get('api') or '').strip()
        if not k or k in seen_l:
            continue
        seen_l.add(k)
        lives.append(l)

    out = {'spider': b.get('spider') or a.get('spider'),
           'lives': lives, 'sites': sites}
    text = json.dumps(out, ensure_ascii=False, indent=1) + '\n'

    old = ''
    if os.path.exists(merged_path):
        old = open(merged_path, encoding='utf-8').read()
    if old == text:
        log('合并文件无变化（%d 站 / %d 直播）' % (len(sites), len(lives)))
        return

    log('合并结果：%d 站 / %d 直播（hl13 %d + rose %d，去重 %d）'
        % (len(sites), len(lives), len(sa), len(sb), len(sa) + len(sb) - len(sites)))
    if not dry:
        with open(merged_path, 'w', encoding='utf-8') as f:
            f.write(text)
        log('已写入 %s' % merged_path)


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
        # 本地改造过的文件（例如加了多域名轮询的 51chigua.py）不能被上游原版覆盖
        if os.path.exists(dst):
            try:
                head = open(dst, 'rb').read(2048)
                if b'LOCAL-PATCH' in head:
                    log('  本地已改造，跳过上游覆盖：%s' % rel)
                    continue
            except Exception:
                pass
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
    cfg = force_engine(cfg)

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

    cfg = enforce_keep_sites(cfg)
    text = json.dumps(cfg, ensure_ascii=False, indent=2) + '\n'

    # 4) 和现有文件比差异
    old = open(OUT, encoding='utf-8').read() if os.path.exists(OUT) else ''
    changed = old != text
    log('内容%s（新 %d B / 旧 %d B，资源更新 %d 个）'
        % ('有变化' if changed else '无变化', len(text.encode()), len(old.encode()), downloaded))

    if dry:
        rebuild_merged(dry=True)
        log('--dry-run，不写盘')
        return 0

    if changed:
        with open(OUT, 'w', encoding='utf-8') as f:
            f.write(text)
        log('已写入 %s' % OUT)
    else:
        log('跳过写入')

    # 域名体检：上游换域名的换成新域名、https 被掐的降成 http
    # 只在「确认能取到数据」时动手，路径模板一个字不改，站名不碰
    try:
        import domain_health
        rep = domain_health.run(OUT, dry=dry, quiet=True)
        st = rep.get('stat') or {}
        log('域名体检：保持 %s / 降协议 %s / 换域名 %s / 暂不可用 %s'
            % (st.get('keep', 0), st.get('to_http', 0),
               st.get('to_host', 0), st.get('dead', 0)))
        if rep.get('changes'):
            changed = True
            log('地址已修正 %d 处' % len(rep['changes']))
    except Exception as e:
        log('域名体检跳过：%s' % str(e)[:120])

    # 同步重建「hl13 + rose」的合并配置
    rebuild_merged()

    if commit and (changed or downloaded):
        try:
            subprocess.run(['git', 'add', '-f', 'rose.json', 'rose', 'hlrose.json',
                            'domain_health.json'],
                           cwd=REPO, check=True)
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