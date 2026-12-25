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
    # 艾旦：原 type:1 采集源，中文分类会被当成 t= 参数返回 total=0；
    # 且 lovedan.net 在国内被 DNS 污染，type:1 直连域名会整站失败（分类列表都变空）。
    # 改为 drpy2 + Cloudflare IP + Host 头穿透，规则内联，不依赖 raw 拉 js。
    {
        "key": "艾旦影视",
        "name": "🧿艾旦┃蓝光",
        "type": 1,
        "api": "https://lovedan.net/api.php/provide/vod/",
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 0,
    },
    # 2345：官方影视已停服（kan.2345.com 只剩跳 video.contentchina.com），
    # 改为喜福网短剧 JSON 接口：sp-api.contentchina.com/website/v1/index + /detail
    {
        "key": "csp_SP2345",
        "name": "🧿2345┃影视",
        "type": 3,
        "api": "./js/drpy2.min.js",
        # 内联规则：不走远程 js，避免 raw 拉不动时整站空白
        "ext": "__INLINE_2345_JS__",
        "searchable": 0,
        "quickSearch": 0,
        "filterable": 0,
    },
    {
        "key": "csp_YQKan",
        "name": "🧿一起看┃App",
        "type": 3,
        "api": "./js/drpy2.min.js",
        "ext": "__INLINE_YQK_JS__",
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 0,
    },
    {
        "key": "艾旦影视",
        "name": "🧿艾旦┃蓝光",
        "type": 3,
        "api": "./rose/poly_dynamic.py",
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 0,
        "ext": {"candidates": ["https://lovedan.net", "https://www.lovedan.net"], "api": "/api.php/provide/vod/", "name": "艾旦"}
    },
    {
        "key": "gay",
        "name": "🧿gay┃资源",
        "type": 3,
        "api": "./rose/poly_dynamic.py",
        "ext": {"candidates": ["https://slapibf.com", "https://beiyong.slapibf.com"], "api": "/api.php/provide/vod/", "name": "森林"},
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 1
    },
    {
        "key": "兔兔影院",
        "name": "🧿兔兔┃影视",
        "type": 3,
        "api": "./rose/poly_html.py",
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 1,
        "ext": "{\"candidates\":[\"http://www.hairuiyy.com\",\"http://m.hairuiyy.com\"],\"base\":\"http://www.hairuiyy.com\",\"rule\":{\"请求头\":\"User-Agent$MOBILE_UA\",\"编码\":\"UTF-8\",\"主页url\":\"http://www.hairuiyy.com/\",\"二次截取\":\"\",\"数组\":\"lazyload\\\"&&</li>\",\"标题\":\"title=\\\"&&\\\"\",\"图片\":\"data-original=\\\"&&\\\"\",\"副标题\":\"text-right\\\">&&</span>\",\"链接\":\"href=\\\"&&\\\"\",\"简介\":\"none;\\\"&&<br>\",\"播放数组\":\"playlist clearfix column&&</ul>\",\"播放列表\":\"<a&&a>\",\"播放链接\":\"href=\\\"&&\\\"\",\"播放标题\":\">&&<\",\"线路数组\":\"#playlist&&</li>\",\"线路标题\":\"\\\">&&</a >\",\"搜索url\":\"http://www.hairuiyy.com/search/{wd}----------{pg}---.html\",\"搜索模式\":\"1\",\"搜索后缀\":\"\",\"搜索二次截取\":\"\",\"搜索数组\":\"active clearfix\\\"&&</li>\",\"搜索标题\":\"title=\\\"&&\\\"\",\"搜索图片\":\"data-original=\\\"&&\\\"\",\"搜索副标题\":\"text-right\\\">&&<\",\"搜索链接\":\"href=\\\"&&\\\"\",\"跳转播放链接\":\"var player_*\\\"url\\\":\\\"&&\\\"\",\"分类url\":\"http://www.hairuiyy.com/show/{cateId}-{area}-{by}-{class}-{lang}-{letter}---{catePg}---{year}.html\",\"分类\":\"电影$1#电视剧$2#综艺$3#动漫$4#短剧$36\"}}"
    },
    {
        "key": "lebo",
        "name": "🧿乐播┃资源",
        "type": 3,
        "api": "./rose/poly_dynamic.py",
        "ext": "{\"candidates\":[\"https://lbapi9.com\",\"https://lbapiby.com\"],\"api\":\"/api.php/provide/vod/at/json/\",\"name\":\"乐播\"}",
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 1
    },
    {
        "key": "zp011",
        "name": "🧿正品┃影视",
        "type": 3,
        "api": "./rose/poly_dynamic.py",
        "ext": "{\"candidates\":[\"https://lbapi9.com\",\"https://lbapiby.com\"],\"api\":\"/api.php/provide/vod/at/json/\",\"name\":\"正品\"}",
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 0
    },
    ]
# 上游配置末尾自带两条空接口公告位（key 22 / 18），用户要求去掉，同步时一并剔除
DROP_KEYS = {'22', '18'}
# 直播源不剔除任何条目（A 已按用户要求恢复）
DROP_LIVES = set()
# 直播源以本地清洗版为准（live_clean.py 生成 ./live/src_N.m3u），上游不做覆盖
KEEP_LIVES_LOCAL = True

# ---------------------------------------------------------------- 本地优先合并
# 同步规则（按用户口径）：
#   1) 上游新出现的站 → 追加进配置，只加新的
#   2) 本地已有的站（key 或名称相同）→ 原样保留，不吃上游配置，
#      哪怕上游那份"看起来更新"也不覆盖
#   3) 本地手动删掉的站 → 记进 sync_state.json 的 muted，以后永不同步回来
# 想永久禁某个站也可以直接写进下面两个集合（按 key 或按名称）
MUTED_KEYS = set()
MUTED_NAMES = set()
STATE_FILE = os.path.join(REPO, 'sync_state.json')

# 本次运行解析出来的禁用名单（merge 时填充，锁定/回压时也要绕开）
_MUTED_K = set()
_MUTED_N = set()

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

    # 艾旦不再强制回退 type:1：域名被 DNS 污染，type:1 直连会导致整站不可用。
    # 现由 KEEP_SITES 锁定为 drpy2 + IP/Host 穿透版本。

    return cfg


def load_lenient(path):
    """读 hl13.json 这类带 // 注释的配置"""
    raw = open(path, encoding='utf-8').read()
    raw = '\n'.join(l for l in raw.split('\n') if not l.strip().startswith('//'))
    return json.loads(raw)


# ---------------------------------------------------------------- 字段级锁定
# KEEP_SITES 是「整站替换」，适合上游根本没有的站（吃瓜）。
# 下面这些站上游也有，但上游给的是错地址（几套模板参数拼在一起，站方返回空壳页）：
# 整站替换会连带丢掉上游对简介、排序、图标的更新，所以只锁「我改过的那几个字段」，
# 其余继续跟上游走。key 与上游保持一致，按 key 命中。
LOCK_FIELDS = {
 'csp_河马': {'ext_full': {
                   '主页url': 'https://www.hemayes.com/',
                   '分类url': 'https://www.hemayes.com/tags/{cateId}-{area}-------{catePg}---{year}.html',
                   '分类': '电影&电视剧&动漫&综艺&伦理',
                   '分类值': '1&2&3&4&28',
                   '数组': '<div class="stui-vodlist__box">&&</a>',
                   '标题': 'title="&&"',
                   '图片': 'data-original="&&"',
                   '副标题': 'pic-text text-right">&&</span>',
                   '链接': 'href="&&"',
                   '影片状态': '状态：</span>&&</p>',
                   '影片年代': '年份：</span>&&</p>',
                   '影片地区': '地区：</span>&&</p>',
                   '影片类型': '类型：</span>&&</a>',
                   '导演': '导演：</span>&&</p>',
                   '主演': '主演：</span>&&</p>',
                   '简介': '剧情介绍：&&"',
                   '线路数组': '<div class="stui-vodlist__head"><span class="pull-right1">&&</ul>',
                   '线路标题': 'pull-right1">&&</span>',
                   '播放数组': 'stui-content__playlist clearfix&&</ul>',
                   '播放列表': '<li&&</li>',
                   '播放标题': '>&&</a>',
                   '播放链接': 'href="&&"',
                   '播放链接前缀': 'https://www.hemayes.com',
                   '跳转播放链接': 'var player_data={*"url":"&&"',
                   '直接播放': '1',
                   '嗅探词': '.m3u8#.mp4',
                   }},
'dadi': {'api': 'https://lzizy1.com/api.php/provide/vod/'},
 # zp011 已改为 poly_dynamic 多域名轮询，由 KEEP_SITES 整站锁定，不再单锁 api 字段
 'csp_XBPQ_韩片': {'ext': {'分类url': 'https://www.hanpian.pro/menu/{cateId}/{catePg}/',
                         '搜索url': 'https://www.hanpian.pro/search/{wd}-------------/'}},
 'csp_XBPQ_zhuijuba': {'ext': {'分类url': 'https://www.zjuba4.com/index.php/vod/show/id/{cateId}/page/{catePg}.html',
                               '数组': 'href="/vod/detail/&&</a>',
                               '标题': 'module-poster-item-title">&&<',
                               '图片': 'data-original="&&"',
                               '链接': 'href="&&"'}},
 '大师兄': {'ext_full': {'主页url': 'https://dsxyxa.com/',
                      '分类url': 'https://dsxyxa.com/dqvodtype/{cateId}-{catePg}.html',
                      '分类': '电视剧$2#电影$1#动漫$4#综艺$3',
                      '数组': '<li class="col-lg-8&&</li>',
                      '标题': 'title="&&"',
                      '图片': 'data-original="&&"',
                      '链接': 'href="&&"',
                      '简介': '请勿相信影片中的广告，以免上当受骗❗️+剧情介绍：&&</p >',
                      '线路': '<ul class="myui-content__list&&</ul>',
                      '播放数组': '<li&&</li>',
                      '播放': 'href="&&"'}},
 '多影视': {'ext_full': {'请求头': 'User-Agent$MOBILE_UA',
                      '分类url': 'https://piaoxue.co/vodtype/{cateId}.html',
                      '分类': '电影$1#电视剧$2#综艺$3#动漫$4#短剧$5',
                      '数组': 'module-item-pic&&</div>',
                      '标题': 'title="&&"',
                      '图片': 'data-src="&&"',
                      '链接': 'href="&&"',
                      '主页url': 'https://piaoxue.co/',
                      '线路': 'module-play-list&&</div>',
                      '播放数组': 'module-play-list-link&&</a>',
                      '播放': 'href="&&"'}},
 '时光影视': {'ext': {'分类url': 'https://www.movie02.com/vod/type/id/{cateId}.html',
                  '数组': 'module-item chrono-poster&&</article>',
                  '标题': 'title="&&"',
                  '图片': 'data-src="&&"',
                  '链接': 'href="&&"'}},
 '龛影影视': {'ext_full': {'主页url': 'https://www.kanying.app/',
                       '分类url': 'https://www.kanying.app/menu/{cateId}/{catePg}/',
                       '分类': '电影$movie#电视剧$tv#综艺$variety#动漫$anime',
                       '数组': '<li class="col-lg-8&&</li>',
                       '标题': 'title="&&"',
                       '图片': 'data-original="&&"',
                       '链接': 'href="&&"',
                       '线路': '<ul class="myui-content__list&&</ul>',
                       '播放数组': '<li&&</li>',
                       '播放': 'href="&&"'}},
 '星空影视': {'ext_full': '{"请求头": "User-Agent$okhttp/3.15.0", "主页url": "https://www.xingkong123.com/", "分类url": '
                      '"https://www.xingkong123.com/xktype/{cateId}/page/{catePg}.html", "分类": '
                      '"电影$1#剧集$2#动漫$4#综艺$3#理论片$20", "数组": "stui-vodlist__thumb&&</a>", "标题": "title=\\"&&\\"", "图片": '
                      '"data-original=\\"&&\\"", "链接": "href=\\"&&\\"", "简介": "stui-content__desc col-pd '
                      'clearfix&&</div>", "播放数组": "stui-content__playlist clearfix&&</ul>", "播放列表": "<a&&</a>", '
                      '"播放标题": ">&&<", "播放链接": "href=\\"&&\\""}'},
 'sm影视': {'api': './js/drpy2.min.js',
 'ext_full': 'var rule = {"title": "神马", "host": "https://www.sdinspur.com", "homeUrl": "https://www.sdinspur.com/index.php/ajax/data?mid=1&tid=1&limit=20&page=1", "url": "https://www.sdinspur.com/index.php/ajax/data?mid=1&fypage=1&limit=20&page=fypage&tid=fyclass", "searchUrl": "https://www.sdinspur.com/index.php/ajax/suggest?mid=1&wd=**", "detailUrl": "https://www.sdinspur.com/post/fyid/", "headers": {"User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"}, "timeout": 20000, "limit": 20, "play_parse": true, "searchable": 1, "quickSearch": 1, "filterable": 0, "class_name": "电影&剧集&综艺&动漫&伦理", "class_url": "1&2&3&4&41", "推荐": "js:var H=\'https://www.sdinspur.com\';var r=\'\';try{r=request(input);}catch(e){}var o=[];try{var a=JSON.parse(r).list||[];for(var i=0;i<a.length;i++){var t=a[i],p=String(t.vod_pic||\'\');if(p.charAt(0)==\'/\')p=H+p;o.push({vod_id:t.vod_id,vod_name:t.vod_name,vod_pic:p,vod_remarks:t.vod_remarks||\'\'});}}catch(e){}VODS=o.length?o:[{vod_id:\'c\'+MY_CATE,vod_name:\'神马 c=\'+MY_CATE+\' p=\'+MY_PAGE+\' len=\'+String(r||\'\').length,vod_pic:\'\',vod_remarks:\'空\'}];", "一级": "js:var H=\'https://www.sdinspur.com\';var r=\'\';try{r=request(input);}catch(e){}var o=[];try{var a=JSON.parse(r).list||[];for(var i=0;i<a.length;i++){var t=a[i],p=String(t.vod_pic||\'\');if(p.charAt(0)==\'/\')p=H+p;o.push({vod_id:t.vod_id,vod_name:t.vod_name,vod_pic:p,vod_remarks:t.vod_remarks||\'\'});}}catch(e){}VODS=o.length?o:[{vod_id:\'c\'+MY_CATE,vod_name:\'神马 c=\'+MY_CATE+\' p=\'+MY_PAGE+\' len=\'+String(r||\'\').length,vod_pic:\'\',vod_remarks:\'空\'}];", "二级": "js:var H=\'https://www.sdinspur.com\';var id=(input.match(/\\\\/post\\\\/(\\\\d+)\\\\//)||[])[1]||input;var h=\'\';try{h=request(input);}catch(e){}var nm=((h.match(/<h1[^>]*>([\\\\s\\\\S]*?)<\\\\/h1>/)||[])[1]||\'\').replace(/<[^>]+>/g,\'\').trim()||id,pic=((h.match(/(?:data-src|data-original|src)=\\"([^\\"]*upload[^\\"]*)\\"/)||[])[1]||\'\');if(pic.charAt(0)==\'/\')pic=H+pic;var de=((h.match(/<meta name=\\"description\\" content=\\"([^\\"]*)\\"/)||[])[1]||\'\'),re=/\\\\/pl\\\\/(\\\\d+)-(\\\\d+)-(\\\\d+)\\\\//g,g={},ord=[],m;while((m=re.exec(h))!==null){if(!g[m[2]]){g[m[2]]=[];ord.push(m[2]);}g[m[2]].push([+m[3],H+\'/pl/\'+m[1]+\'-\'+m[2]+\'-\'+m[3]+\'/\']);}var F=[],U=[];for(var i=0;i<ord.length;i++){var L=g[ord[i]];L.sort(function(x,y){return x[0]-y[0];});var ps=[];for(var j=0;j<L.length;j++){var u=L[j][1];try{var p=request(u),k=p.indexOf(\'player_aaaa\');if(k>=0){var um=p.substring(k).match(/\\"url\\":\\"([^\\"]+)\\"/);if(um)u=um[1].replace(/\\\\\\\\\\\\//g,\'/\');}else{var mu=p.match(/https?:[^\\"\'\\\\s]+\\\\.(?:m3u8|mp4)[^\\"\'\\\\s]*/);if(mu)u=mu[0];}}catch(e){}ps.push(\'第\'+L[j][0]+\'集$\'+u);}if(ps.length){F.push(\'线路\'+(i+1));U.push(ps.join(\'#\'));}}VOD={vod_id:id,vod_name:nm,vod_pic:pic,vod_content:de,vod_play_from:F.join(\'$$$\'),vod_play_url:U.join(\'$$$\')};", "搜索": "js:var H=\'https://www.sdinspur.com\';var r=\'\';try{r=request(input);}catch(e){}var o=[];try{var a=JSON.parse(r).list||[];for(var i=0;i<a.length;i++){var t=a[i],p=String(t.pic||\'\');if(p.charAt(0)==\'/\')p=H+p;o.push({vod_id:t.id,vod_name:t.name,vod_pic:p,vod_remarks:\'\'});}}catch(e){}VODS=o;"};'},
 'iysdq': {'ext': {'分类url': 'https://www.iysdq.me/vodtype/1/area/{area}/by/{by}/class/{class}/id/{cateId}/page/{catePg}/year/{year}.html',
                   '图片': 'data-src="&&"'}},
 '322影视': {'ext_full': '{"请求头": "User-Agent$okhttp/3.15.0", "主页url": "https://www.qpgyy5.net/", "分类url": '
                       '"https://www.qpgyy5.net/ty/{cateId}-{catePg}.html", "分类": '
                       '"电影$919797#电视剧$919811#综艺$919820#动漫$919826#体育赛事$919839#影视解说$919842#短剧$919843#预告片$919851", "数组": '
                       '"ewave-vodlist__box&&</li>", "标题": "title=\\"&&\\"", "图片": "src=\\"&&\\"", "链接": '
                       '"href=\\"&&\\"", "简介": "col-pd text-collapse content&&</div>", "播放数组": '
                       '"ewave-content__playlist&&</ul>", "播放列表": "<a&&</a>", "播放标题": ">&&<", "播放链接": '
                       '"href=\\"&&\\""}'},
 'SOAV': {'ext': {'主页url': 'https://soavsp.sbs/',
                  '搜索url': 'https://soavsp.sbs/?s={wd}',
                  '分类url': 'https://soavsp.sbs/category/{cateId}/page/{catePg}/',
                  '数组': 'loop-video&&</a>',
                  '图片': 'src="&&"',
                  '标题': 'title="&&"',
                  '链接': 'href="&&"'}},
 'csp_XBPQ_起看': {'api': './js/drpy2.min.js',
 'ext_full': 'var rule = {"title": "悦享", "host": "https://m.yncmfs.com", "homeUrl": "https://m.yncmfs.com/index.php/ajax/data?mid=1&tid=1&limit=20&page=1", "url": "https://m.yncmfs.com/index.php/ajax/data?mid=1&tid=fyclass&limit=20&page=fypage", "searchUrl": "https://m.yncmfs.com/index.php/ajax/suggest?mid=1&wd=**", "detailUrl": "https://m.yncmfs.com/vssydt/fyid.html", "headers": {"User-Agent": "Mozilla/5.0 (Linux; Android 13) Chrome/120 Mobile Safari/537.36"}, "timeout": 20000, "limit": 20, "play_parse": true, "searchable": 1, "quickSearch": 1, "filterable": 0, "class_name": "电影&电视剧&综艺&动漫&短剧", "class_url": "1&2&3&4&31", "推荐": "js:var H=\'https://m.yncmfs.com\';var r=\'\';try{r=request(input);}catch(e){}var o=[],a;try{a=JSON.parse(r).list||[];}catch(e){a=[];}for(var i=0;i<a.length;i++){var t=a[i],p=String(t.vod_pic||t.pic||\'\');if(p.charAt(0)==\'/\')p=H+p;o.push({vod_id:t.vod_id||t.id,vod_name:t.vod_name||t.name,vod_pic:p,vod_remarks:t.vod_remarks||t.note||\'\'});}VODS=o;", "一级": "js:var H=\'https://m.yncmfs.com\';var r=\'\';try{r=request(input);}catch(e){}var o=[],a;try{a=JSON.parse(r).list||[];}catch(e){a=[];}for(var i=0;i<a.length;i++){var t=a[i],p=String(t.vod_pic||t.pic||\'\');if(p.charAt(0)==\'/\')p=H+p;o.push({vod_id:t.vod_id||t.id,vod_name:t.vod_name||t.name,vod_pic:p,vod_remarks:t.vod_remarks||t.note||\'\'});}VODS=o;", "二级": "js:var H=\'https://m.yncmfs.com\';var id=(input.match(/\\\\/vssydt\\\\/(\\\\d+)/)||[])[1]||input;var h=\'\';try{h=request(input);}catch(e){}var nm=((h.match(/<h1[^>]*>([\\\\s\\\\S]*?)<\\\\/h1>/)||[])[1]||\'\').replace(/<[^>]+>/g,\'\').trim()||id;var pic=((h.match(/data-src=\\"([^\\"]*upload[^\\"]*)\\"/)||[])[1]||\'\');if(pic.charAt(0)==\'/\')pic=H+pic;var de=((h.match(/<meta name=\\"description\\" content=\\"([^\\"]*)\\"/)||[])[1]||\'\').replace(/^[^:]*剧情[:：]/,\'\').trim();var re=/\\\\/vssypy\\\\/\\\\d+-(\\\\d+)-(\\\\d+)\\\\.html/g,g={},ord=[],m,seen={};while((m=re.exec(h))!==null){var L=m[1],E=m[2];if(!g[L]){g[L]=[];ord.push(L);}var k=L+\'-\'+E;if(seen[k])continue;seen[k]=1;g[L].push([+E,L,E]);}var F=[],U=[];for(var i=0;i<ord.length;i++){var arr=g[ord[i]];arr.sort(function(x,y){return x[0]-y[0];});var ps=[];for(var j=0;j<arr.length;j++){ps.push(\'第\'+arr[j][0]+\'集$\'+H+\'/vssypy/\'+id+\'-\'+arr[j][1]+\'-\'+arr[j][2]+\'.html\');}if(ps.length){F.push(\'线路\'+(i+1));U.push(ps.join(\'#\'));}}VOD={vod_id:id,vod_name:nm,vod_pic:pic,vod_content:de,vod_play_from:F.join(\'$$$\'),vod_play_url:U.join(\'$$$\')};", "搜索": "js:var H=\'https://m.yncmfs.com\';var r=\'\';try{r=request(input);}catch(e){}var o=[],a;try{a=JSON.parse(r).list||[];}catch(e){a=[];}for(var i=0;i<a.length;i++){var t=a[i],p=String(t.pic||\'\');if(p.charAt(0)==\'/\')p=H+p;o.push({vod_id:t.id,vod_name:t.name,vod_pic:p,vod_remarks:\'\'});}VODS=o;", "lazy": "js:var u=input;var h=\'\';try{h=request(u);}catch(e){}var m=h.match(/https?:\\\\/\\\\/[^\\"\' ]+\\\\.m3u8[^\\"\' ]*/);if(m){input=m[0];}"}'}}


def _deepcopy(o):
    return json.loads(json.dumps(o, ensure_ascii=False))


def apply_lock_fields(cfg, stage=''):
    """把 LOCK_FIELDS 里的字段强行覆盖回去

    调用两次：同步写完一次，域名体检之后再一次——
    体检会按 301 改 host、按开关降协议，不压回来的话这里锁的地址照样被改。
    """
    sites = [s for s in (cfg.get('sites') or []) if isinstance(s, dict)]
    by_key = {str(s.get('key') or ''): s for s in sites}
    hit = 0
    for key, spec in LOCK_FIELDS.items():
        if key in _MUTED_K:
            continue          # 已被用户手动剔除的站，不再往配置里塞字段
        s = by_key.get(key)
        if not s:
            continue
        touched = False
        if 'api' in spec and s.get('api') != spec['api']:
            s['api'] = spec['api']
            touched = True
        if 'ext_full' in spec:
            if s.get('ext') != spec['ext_full']:
                s['ext'] = _deepcopy(spec['ext_full'])
                touched = True
        if 'ext' in spec:
            ext = s.get('ext')
            if not isinstance(ext, dict):
                ext = {}
            for k, v in spec['ext'].items():
                if ext.get(k) != v:
                    ext[k] = v
                    touched = True
            s['ext'] = ext
        if touched:
            hit += 1
    if hit:
        log('锁定字段写回 %d 个站%s' % (hit, ('（%s）' % stage) if stage else ''))
    return cfg


def enforce_keep_sites(cfg):
    """把 KEEP_SITES 强制写回配置，防上游同步冲掉

    - 上游有同 key 的站：原地替换成本地版本（保住位置，不吃上游的错误定义）
    - 上游没有：追加到末尾（上游整体重写时补回）
    """
    _SENTINELS = {
        '__INLINE_AIDAN_JS__': os.path.join(REPO, 'js', 'aidan.js'),
        '__INLINE_2345_JS__': os.path.join(REPO, 'libs', 'js', '2345.js'),
        '__INLINE_YQK_JS__': os.path.join(REPO, 'libs', 'js', 'yqk.js'),
    }

    def _resolve(k):
        k = dict(k)
        _ext = k.get('ext')
        f = _SENTINELS.get(_ext) if isinstance(_ext, str) else None
        if f:
            try:
                k['ext'] = open(f, encoding='utf-8').read()
            except Exception as e:
                log('读取 %s 失败：%s' % (os.path.basename(f), e))
                k.pop('ext', None)
        return k

    sites = [s for s in (cfg.get('sites') or []) if isinstance(s, dict)]
    # 用户手动删掉的站，即使写在这张锁定表里也不再补回
    keep_list = [k for k in KEEP_SITES if str(k.get('key')) not in _MUTED_K]
    keep_by_key = {str(k['key']): _resolve(k) for k in keep_list}
    order = [str(k['key']) for k in keep_list]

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


def load_state():
    try:
        st = json.load(open(STATE_FILE, encoding='utf-8'))
        return st if isinstance(st, dict) else {}
    except Exception:
        return {}


def save_state(cfg):
    """把「永不同步名单」+ 本次最终站表落盘，供下次判断手动剔除"""
    try:
        sites = [s for s in (cfg.get('sites') or []) if isinstance(s, dict)]
        st = {
            'muted_keys': sorted(k for k in _MUTED_K if k),
            'muted_names': sorted(n for n in _MUTED_N if n),
            'last_keys': {str(s.get('key')): str(s.get('name') or '')
                          for s in sites if s.get('key')},
        }
        with open(STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
            f.write('\n')
        log('同步状态已记录：永不同步 %d 个 / 站表 %d 条'
            % (len(st['muted_keys']) + len(st['muted_names']), len(st['last_keys'])))
    except Exception as e:
        log('同步状态写入失败：%s' % str(e)[:80])


def merge_local_first(cfg, dry=False):
    """本地优先合并：只增、不改、不删

    - 本地已有（key 相同 或 名称相同）→ 保留本地版本，上游同站配置一律不覆盖
    - 上次同步时本地还有、这次本地没有了 → 认定用户手动删了，记进永不同步名单
    - 上游新站（key 和名称都新）→ 追加到末尾
    """
    global _MUTED_K, _MUTED_N
    up_sites = [s for s in (cfg.get('sites') or []) if isinstance(s, dict)]

    local_cfg = None
    if os.path.exists(OUT):
        try:
            local_cfg = json.load(open(OUT, encoding='utf-8'))
        except Exception as e:
            log('本地 rose.json 读取失败（%s），本次按上游原样写' % str(e)[:60])
    if not local_cfg:
        log('本地还没有 rose.json，首次同步按上游原样落盘')
        return cfg

    local_sites = [s for s in (local_cfg.get('sites') or []) if isinstance(s, dict)]
    st = load_state()
    _MUTED_K = set(MUTED_KEYS) | {str(x) for x in (st.get('muted_keys') or [])}
    _MUTED_N = set(MUTED_NAMES) | {str(x) for x in (st.get('muted_names') or [])}

    # 手动删除检测：上次同步终点还在、现在本地没有 → 用户手删
    last = st.get('last_keys') or {}
    cur_keys = {str(s.get('key') or '') for s in local_sites}
    gone = [k for k in last if k and k not in cur_keys]
    for k in gone:
        _MUTED_K.add(str(k))
        nm = str(last.get(k) or '')
        if nm:
            _MUTED_N.add(nm)
    if gone:
        log('检测到手动剔除 %d 个站，已记入永不同步名单：%s'
            % (len(gone), '、'.join(gone)))

    out = [dict(s) for s in local_sites]
    have_k = {str(s.get('key') or '') for s in out}
    have_n = {str(s.get('name') or '') for s in out}

    added, kept, banned = [], 0, 0
    for s in up_sites:
        k = str(s.get('key') or '')
        nm = str(s.get('name') or '')
        if (k and k in _MUTED_K) or (nm and nm in _MUTED_N):
            banned += 1
            continue
        if (k and k in have_k) or (nm and nm in have_n):
            kept += 1          # 本地已有：名称/key 一样就不动，配置不同也不覆盖
            continue
        out.append(dict(s))
        if k:
            have_k.add(k)
        if nm:
            have_n.add(nm)
        added.append(nm or k or '(无名)')

    cfg['sites'] = out
    log('本地优先合并：保留本地 %d 站（吃掉上游同站 %d 个）/ 新增 %d 站 / 禁用跳过 %d 个'
        % (len(local_sites), kept, len(added), banned))
    if added:
        log('  新增站点：%s' % '、'.join(added))
    return cfg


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
    dropped = [str(s.get('key')) for s in sites if isinstance(s, dict) and str(s.get('key') or '') in DROP_KEYS]
    if dropped:
        sites = [s for s in sites if not (isinstance(s, dict) and str(s.get('key') or '') in DROP_KEYS)]
        cfg['sites'] = sites
        log('按 DROP_KEYS 剔除 %d 个占位站：%s' % (len(dropped), ','.join(dropped)))
    if len(sites) < MIN_SITES:
        log('站点数 %d 低于门槛 %d，判定为异常返回，不覆盖' % (len(sites), MIN_SITES))
        return 1
    if not cfg.get('spider'):
        log('配置缺少 spider 字段，判定为异常返回，不覆盖')
        return 1

    log('拿到配置：%d 个站点 / %d 条直播' % (len(sites), len(cfg.get('lives') or [])))

    # 本地优先：只加新站、不覆盖本地同站、手动删掉的永不回来
    cfg = merge_local_first(cfg, dry=dry)
    sites = cfg.get('sites') or []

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

    # 3.1) 按完整 URL 剔除指定直播源（DROP_LIVES）
    cfg['lives'] = [
        l for l in (cfg.get('lives') or [])
        if str((l or {}).get('url', '')).strip().rstrip('/') not in DROP_LIVES
    ]

    # 3.2) 直播源一律以本地为准（live_clean.py 清洗后的 ./live/src_N.m3u），不让上游改回去
    if KEEP_LIVES_LOCAL and os.path.exists(OUT):
        try:
            prev = json.load(open(OUT, encoding='utf-8'))
            prev_lives = [l for l in (prev.get('lives') or []) if isinstance(l, dict)]
            if prev_lives:
                cfg['lives'] = prev_lives
                log('直播源沿用本地清洗版 %d 条' % len(prev_lives))
        except Exception as e:
            log('保留本地直播源失败：%s' % e)

    cfg = enforce_keep_sites(cfg)
    cfg = apply_lock_fields(cfg, '同步')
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

    # 体检会按 301 改 host、按开关降协议，把锁定字段再压回去；
    # 不压回来，这里锁的地址会被它改掉，等于白锁
    try:
        cfg2 = json.load(open(OUT, encoding='utf-8'))
        before = json.dumps(cfg2, ensure_ascii=False, sort_keys=True)
        cfg2 = apply_lock_fields(cfg2, '体检后')
        after = json.dumps(cfg2, ensure_ascii=False, sort_keys=True)
        if before != after:
            with open(OUT, 'w', encoding='utf-8') as f:
                json.dump(cfg2, f, ensure_ascii=False, indent=2)
            changed = True
            log('体检改动了锁定字段，已压回 %s' % os.path.basename(OUT))
    except Exception as e:
        log('锁定回压失败：%s' % str(e)[:100])

    # 记录本次最终站表 + 永不同步名单，下次据此判断「用户手动删了哪个站」
    if not dry:
        try:
            final = json.load(open(OUT, encoding='utf-8'))
            save_state(final)
        except Exception as e:
            log('同步状态记录跳过：%s' % str(e)[:80])

    # 同步重建「hl13 + rose」的合并配置
    rebuild_merged()

    if commit and (changed or downloaded):
        try:
            subprocess.run(['git', 'add', '-f', 'rose.json', 'rose', 'hlrose.json',
                            'domain_health.json', 'sync_state.json', 'rose_sync.py'],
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