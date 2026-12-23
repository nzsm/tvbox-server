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
        "type": 3,
        "api": "./js/drpy2.min.js",
        "searchable": 1,
        "quickSearch": 1,
        "ext": "__INLINE_AIDAN_JS__",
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
LOCK_FIELDS = {'dadi': {'api': 'https://lzizy1.com/api.php/provide/vod/'},
 'zp011': {'api': 'https://lbapi9.com/api.php/provide/vod/at/json/'},
 'csp_XBPQ_韩片': {'ext': {'分类url': 'https://www.hanpian.pro/menu/{cateId}/{catePg}/',
                         '搜索url': 'https://www.hanpian.pro/search/{wd}-------------/'}},
 'csp_XBPQ_zhuijuba': {'ext': {'分类url': 'https://zjuba.vip/index.php/vod/show/id/{cateId}/page/{catePg}.html',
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
 'ext_full': 'var rule = {"title": "神马", "host": "https://www.sdinspur.com", "homeUrl": "/index.php/ajax/data?mid=1&tid=1&limit=20&page=1", "url": "/index.php/ajax/data?mid=1&fypage=1&limit=20&page=fypage&tid=fyclass", "headers": {"User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"}, "timeout": 25000, "limit": 20, "play_parse": true, "searchable": 1, "quickSearch": 1, "filterable": 0, "class_name": "电影&剧集&综艺&动漫&伦理", "class_url": "1&2&3&4&41", "推荐": "js:var H=\'https://www.sdinspur.com\';var UAB=\'Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36\';var UAL=[\'okhttp/3.15.0\',UAB];var LOG=[];var LB=\'\';function ISJ(t){t=String(t||\'\');if(t.length<40)return false;var k=t.indexOf(\'{\');if(k<0||k>200)return false;var hh=t.substring(0,200).toLowerCase();return hh.indexOf(\'<html\')<0&&hh.indexOf(\'<!doctype\')<0&&hh.indexOf(\'<head\')<0;}function TXT(t){var k=t.indexOf(\'{\');return k>0?t.substring(k):t;}function TI(t){var m=String(t||\'\').match(/<title>([^<]{0,40})/i);return m?m[1]:\'\';}function CKS(t){var r=/document\\\\.cookie\\\\s*=\\\\s*[\\"\']([^\\"\']+)[\\"\']/g,m,o=[];while((m=r.exec(String(t||\'\')))!==null){o.push(m[1]);}return o.join(\'; \');}function LOC(t){var s=String(t||\'\');var m=s.match(/location\\\\.(?:href|replace)\\\\s*=?\\\\s*\\\\(?\\\\s*[\\"\']([^\\"\']+)[\\"\']/);if(!m){m=s.match(/http-equiv=[\\"\']refresh[\\"\'][^>]*url=([^\\"\'>\\\\s]+)/i);}return m?m[1]:\'\';}function ONE(u,ua,ck){var hd={\'User-Agent\':ua,\'Accept\':\'*/*\',\'Accept-Language\':\'zh-CN,zh;q=0.9\',\'Referer\':H+\'/\'};if(ck)hd[\'Cookie\']=ck;var t=\'\';try{t=request(u,{headers:hd});}catch(e){LOG.push(\'x:\'+String(e&&e.message?e.message:e).substring(0,10));return \'\';}return String(t||\'\');}function R(u){for(var i=0;i<UAL.length;i++){var t=ONE(u,UAL[i],\'\');if(t.length>20)LB=t;if(ISJ(t))return TXT(t);var ck=CKS(t);var lc=LOC(t);LOG.push(\'u\'+i+\':\'+t.length+(ck?\':ck\':\'\'));if(ck){var t2=ONE(u,UAL[i],ck);if(t2.length>20)LB=t2;if(ISJ(t2))return TXT(t2);LOG.push(\'c\'+i+\':\'+t2.length);}if(lc){var u3=lc.indexOf(\'http\')===0?lc:(lc.charAt(0)===\'/\'?H+lc:u+lc);var t3=ONE(u3,UAL[i],ck);if(t3.length>20)LB=t3;if(ISJ(t3))return TXT(t3);LOG.push(\'l\'+i+\':\'+t3.length);}}return \'\';}function F(p){p=String(p||\'\');if(p.indexOf(\'//\')===0)return \'https:\'+p;if(p.charAt(0)===\'/\')return H+p;return p;}function SET(o){try{if(typeof setResult2===\'function\'){setResult2(o);return;}}catch(e){}try{VODS=o.list;}catch(e){}}function DIAG(msg){var s=String(msg||\'unknown\').replace(/[\\\\r\\\\n\\\\t]+/g,\' \');var arr=[],c;for(c=0;c<s.length&&arr.length<8;c+=26){arr.push(s.substring(c,c+26));}if(!arr.length)arr.push(\'unknown\');var L2=[];for(var i=0;i<arr.length;i++){L2.push({vod_id:\'dg\'+i,vod_name:arr[i],vod_pic:\'\',vod_remarks:\'自检\'+(i+1)+\'/\'+arr.length});}return L2;}function DEC(u){u=String(u||\'\');if(u.indexOf(\'http\')===0||u.indexOf(\'//\')===0)return u;try{var s=u.split(\'\').reverse().join(\'\').replace(/a/g,\'%\').replace(/b/g,\'&\').replace(/c/g,\'=\');return decodeURIComponent(s);}catch(e){return u;}}function RAW(u){var t=\'\';try{t=ONE(u,UAB,\'\');}catch(e){}if(!t||t.length<20){try{t=ONE(u,UAL[0],\'\');}catch(e){}}return String(t||\'\');}var pg=(typeof fypage!==\'undefined\'&&fypage)?fypage:1;var tid=(typeof fyclass!==\'undefined\'&&fyclass)?fyclass:\'1\';var txt=R(H+\'/index.php/ajax/data?mid=1&tid=\'+encodeURIComponent(tid)+\'&limit=20&page=\'+pg);var out=[];try{var dd=JSON.parse(TXT(txt));var arr=(dd&&dd.list)?dd.list:[];for(var i=0;i<arr.length;i++){var t=arr[i];out.push({vod_id:t.vod_id,vod_name:t.vod_name,vod_pic:F(t.vod_pic),vod_remarks:String(t.vod_remarks||\'\')});}}catch(e){LOG.push(\'j\'+String(e&&e.message?e.message:e).substring(0,10));}if(!out.length){out=DIAG(\'c=\'+tid+\' p=\'+pg+\' len=\'+String(txt||\'\').length+\' T=\'+TI(txt)+\' L[\'+LOG.join(\'|\')+\']\');}VODS=out;", "一级": "js:var H=\'https://www.sdinspur.com\';var UAB=\'Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36\';var UAL=[\'okhttp/3.15.0\',UAB];var LOG=[];var LB=\'\';function ISJ(t){t=String(t||\'\');if(t.length<40)return false;var k=t.indexOf(\'{\');if(k<0||k>200)return false;var hh=t.substring(0,200).toLowerCase();return hh.indexOf(\'<html\')<0&&hh.indexOf(\'<!doctype\')<0&&hh.indexOf(\'<head\')<0;}function TXT(t){var k=t.indexOf(\'{\');return k>0?t.substring(k):t;}function TI(t){var m=String(t||\'\').match(/<title>([^<]{0,40})/i);return m?m[1]:\'\';}function CKS(t){var r=/document\\\\.cookie\\\\s*=\\\\s*[\\"\']([^\\"\']+)[\\"\']/g,m,o=[];while((m=r.exec(String(t||\'\')))!==null){o.push(m[1]);}return o.join(\'; \');}function LOC(t){var s=String(t||\'\');var m=s.match(/location\\\\.(?:href|replace)\\\\s*=?\\\\s*\\\\(?\\\\s*[\\"\']([^\\"\']+)[\\"\']/);if(!m){m=s.match(/http-equiv=[\\"\']refresh[\\"\'][^>]*url=([^\\"\'>\\\\s]+)/i);}return m?m[1]:\'\';}function ONE(u,ua,ck){var hd={\'User-Agent\':ua,\'Accept\':\'*/*\',\'Accept-Language\':\'zh-CN,zh;q=0.9\',\'Referer\':H+\'/\'};if(ck)hd[\'Cookie\']=ck;var t=\'\';try{t=request(u,{headers:hd});}catch(e){LOG.push(\'x:\'+String(e&&e.message?e.message:e).substring(0,10));return \'\';}return String(t||\'\');}function R(u){for(var i=0;i<UAL.length;i++){var t=ONE(u,UAL[i],\'\');if(t.length>20)LB=t;if(ISJ(t))return TXT(t);var ck=CKS(t);var lc=LOC(t);LOG.push(\'u\'+i+\':\'+t.length+(ck?\':ck\':\'\'));if(ck){var t2=ONE(u,UAL[i],ck);if(t2.length>20)LB=t2;if(ISJ(t2))return TXT(t2);LOG.push(\'c\'+i+\':\'+t2.length);}if(lc){var u3=lc.indexOf(\'http\')===0?lc:(lc.charAt(0)===\'/\'?H+lc:u+lc);var t3=ONE(u3,UAL[i],ck);if(t3.length>20)LB=t3;if(ISJ(t3))return TXT(t3);LOG.push(\'l\'+i+\':\'+t3.length);}}return \'\';}function F(p){p=String(p||\'\');if(p.indexOf(\'//\')===0)return \'https:\'+p;if(p.charAt(0)===\'/\')return H+p;return p;}function SET(o){try{if(typeof setResult2===\'function\'){setResult2(o);return;}}catch(e){}try{VODS=o.list;}catch(e){}}function DIAG(msg){var s=String(msg||\'unknown\').replace(/[\\\\r\\\\n\\\\t]+/g,\' \');var arr=[],c;for(c=0;c<s.length&&arr.length<8;c+=26){arr.push(s.substring(c,c+26));}if(!arr.length)arr.push(\'unknown\');var L2=[];for(var i=0;i<arr.length;i++){L2.push({vod_id:\'dg\'+i,vod_name:arr[i],vod_pic:\'\',vod_remarks:\'自检\'+(i+1)+\'/\'+arr.length});}return L2;}function DEC(u){u=String(u||\'\');if(u.indexOf(\'http\')===0||u.indexOf(\'//\')===0)return u;try{var s=u.split(\'\').reverse().join(\'\').replace(/a/g,\'%\').replace(/b/g,\'&\').replace(/c/g,\'=\');return decodeURIComponent(s);}catch(e){return u;}}function RAW(u){var t=\'\';try{t=ONE(u,UAB,\'\');}catch(e){}if(!t||t.length<20){try{t=ONE(u,UAL[0],\'\');}catch(e){}}return String(t||\'\');}var pg=(typeof fypage!==\'undefined\'&&fypage)?fypage:1;var tid=(typeof fyclass!==\'undefined\'&&fyclass)?fyclass:\'1\';var txt=R(H+\'/index.php/ajax/data?mid=1&tid=\'+encodeURIComponent(tid)+\'&limit=20&page=\'+pg);var out=[];try{var dd=JSON.parse(TXT(txt));var arr=(dd&&dd.list)?dd.list:[];for(var i=0;i<arr.length;i++){var t=arr[i];out.push({vod_id:t.vod_id,vod_name:t.vod_name,vod_pic:F(t.vod_pic),vod_remarks:String(t.vod_remarks||\'\')});}}catch(e){LOG.push(\'j\'+String(e&&e.message?e.message:e).substring(0,10));}if(!out.length){out=DIAG(\'c=\'+tid+\' p=\'+pg+\' len=\'+String(txt||\'\').length+\' T=\'+TI(txt)+\' L[\'+LOG.join(\'|\')+\']\');}VODS=out;", "二级": "js:var H=\'https://www.sdinspur.com\';var UAB=\'Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36\';var UAL=[\'okhttp/3.15.0\',UAB];var LOG=[];var LB=\'\';function ISJ(t){t=String(t||\'\');if(t.length<40)return false;var k=t.indexOf(\'{\');if(k<0||k>200)return false;var hh=t.substring(0,200).toLowerCase();return hh.indexOf(\'<html\')<0&&hh.indexOf(\'<!doctype\')<0&&hh.indexOf(\'<head\')<0;}function TXT(t){var k=t.indexOf(\'{\');return k>0?t.substring(k):t;}function TI(t){var m=String(t||\'\').match(/<title>([^<]{0,40})/i);return m?m[1]:\'\';}function CKS(t){var r=/document\\\\.cookie\\\\s*=\\\\s*[\\"\']([^\\"\']+)[\\"\']/g,m,o=[];while((m=r.exec(String(t||\'\')))!==null){o.push(m[1]);}return o.join(\'; \');}function LOC(t){var s=String(t||\'\');var m=s.match(/location\\\\.(?:href|replace)\\\\s*=?\\\\s*\\\\(?\\\\s*[\\"\']([^\\"\']+)[\\"\']/);if(!m){m=s.match(/http-equiv=[\\"\']refresh[\\"\'][^>]*url=([^\\"\'>\\\\s]+)/i);}return m?m[1]:\'\';}function ONE(u,ua,ck){var hd={\'User-Agent\':ua,\'Accept\':\'*/*\',\'Accept-Language\':\'zh-CN,zh;q=0.9\',\'Referer\':H+\'/\'};if(ck)hd[\'Cookie\']=ck;var t=\'\';try{t=request(u,{headers:hd});}catch(e){LOG.push(\'x:\'+String(e&&e.message?e.message:e).substring(0,10));return \'\';}return String(t||\'\');}function R(u){for(var i=0;i<UAL.length;i++){var t=ONE(u,UAL[i],\'\');if(t.length>20)LB=t;if(ISJ(t))return TXT(t);var ck=CKS(t);var lc=LOC(t);LOG.push(\'u\'+i+\':\'+t.length+(ck?\':ck\':\'\'));if(ck){var t2=ONE(u,UAL[i],ck);if(t2.length>20)LB=t2;if(ISJ(t2))return TXT(t2);LOG.push(\'c\'+i+\':\'+t2.length);}if(lc){var u3=lc.indexOf(\'http\')===0?lc:(lc.charAt(0)===\'/\'?H+lc:u+lc);var t3=ONE(u3,UAL[i],ck);if(t3.length>20)LB=t3;if(ISJ(t3))return TXT(t3);LOG.push(\'l\'+i+\':\'+t3.length);}}return \'\';}function F(p){p=String(p||\'\');if(p.indexOf(\'//\')===0)return \'https:\'+p;if(p.charAt(0)===\'/\')return H+p;return p;}function SET(o){try{if(typeof setResult2===\'function\'){setResult2(o);return;}}catch(e){}try{VODS=o.list;}catch(e){}}function DIAG(msg){var s=String(msg||\'unknown\').replace(/[\\\\r\\\\n\\\\t]+/g,\' \');var arr=[],c;for(c=0;c<s.length&&arr.length<8;c+=26){arr.push(s.substring(c,c+26));}if(!arr.length)arr.push(\'unknown\');var L2=[];for(var i=0;i<arr.length;i++){L2.push({vod_id:\'dg\'+i,vod_name:arr[i],vod_pic:\'\',vod_remarks:\'自检\'+(i+1)+\'/\'+arr.length});}return L2;}function DEC(u){u=String(u||\'\');if(u.indexOf(\'http\')===0||u.indexOf(\'//\')===0)return u;try{var s=u.split(\'\').reverse().join(\'\').replace(/a/g,\'%\').replace(/b/g,\'&\').replace(/c/g,\'=\');return decodeURIComponent(s);}catch(e){return u;}}function RAW(u){var t=\'\';try{t=ONE(u,UAB,\'\');}catch(e){}if(!t||t.length<20){try{t=ONE(u,UAL[0],\'\');}catch(e){}}return String(t||\'\');}var id=String(input);var h=RAW(H+\'/post/\'+id+\'/\');var nm=\'\';var q=h.match(/<h1[^>]*>([\\\\s\\\\S]*?)<\\\\/h1>/);if(q)nm=q[1].replace(/<[^>]+>/g,\'\').trim();var pic=\'\';var q2=h.match(/<img[^>]+(?:data-original|data-src|src)=\\"([^\\"]+)\\"/);if(q2&&String(q2[1]).indexOf(\'load.gif\')<0)pic=F(q2[1]);var desc=\'\';var q3=h.match(/<meta name=\\"description\\" content=\\"([^\\"]*)\\"/);if(q3)desc=q3[1];var re=/href=\\"\\\\/pl\\\\/(\\\\d+)-(\\\\d+)-(\\\\d+)\\\\/\\"[^>]*>([^<]*)</g,m;var sid=[],eps={};while((m=re.exec(h))!==null){var s=m[2],e=parseInt(m[3],10),en=String(m[4]||\'\').replace(/<[^>]+>/g,\'\').trim()||(\'第\'+e+\'集\'),pu=H+\'/pl/\'+m[1]+\'-\'+s+\'-\'+e+\'/\';if(!eps[s]){eps[s]=[];sid.push(s);}eps[s].push([e,en,pu]);}var from=[],sg=[],t0=Date.now(),cnt=0;for(var i=0;i<sid.length;i++){var list=eps[sid[i]];list.sort(function(a,b){return a[0]-b[0];});var parts=[];for(var j=0;j<list.length;j++){var en2=list[j][1],pu2=list[j][2],vu=pu2;if(Date.now()-t0<30000&&cnt<24){cnt++;try{var ph=RAW(pu2);var kk=ph.indexOf(\'player_aaaa\');if(kk>=0){var um=ph.substring(kk).match(/\\"url\\":\\"([^\\"]+)\\"/);if(um&&um[1]){vu=DEC(um[1].replace(/\\\\\\\\\\\\//g,\'/\'));}}else{var um2=ph.match(/https?:\\\\/\\\\/[^\\"\'\\\\s]+?\\\\.(?:m3u8|mp4)[^\\"\'\\\\s]*/);if(um2)vu=um2[0].replace(/\\\\\\\\\\\\//g,\'/\');}}catch(e){}}parts.push(en2+\'$\'+vu);}if(parts.length){from.push(\'线路\'+(i+1));sg.push(parts.join(\'#\'));}}if(!sg.length){VOD={vod_id:id,vod_name:\'详情 len=\'+h.length+\' T=\'+TI(h)+\' pl\'+cnt,vod_pic:\'\',vod_content:\'\',vod_play_from:\'\',vod_play_url:\'\'};}else{VOD={vod_id:id,vod_name:nm||(\'id\'+id),vod_pic:pic,vod_content:desc,vod_play_from:from.join(\'$$$\'),vod_play_url:sg.join(\'$$$\')};}", "搜索": "js:var H=\'https://www.sdinspur.com\';var UAB=\'Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36\';var UAL=[\'okhttp/3.15.0\',UAB];var LOG=[];var LB=\'\';function ISJ(t){t=String(t||\'\');if(t.length<40)return false;var k=t.indexOf(\'{\');if(k<0||k>200)return false;var hh=t.substring(0,200).toLowerCase();return hh.indexOf(\'<html\')<0&&hh.indexOf(\'<!doctype\')<0&&hh.indexOf(\'<head\')<0;}function TXT(t){var k=t.indexOf(\'{\');return k>0?t.substring(k):t;}function TI(t){var m=String(t||\'\').match(/<title>([^<]{0,40})/i);return m?m[1]:\'\';}function CKS(t){var r=/document\\\\.cookie\\\\s*=\\\\s*[\\"\']([^\\"\']+)[\\"\']/g,m,o=[];while((m=r.exec(String(t||\'\')))!==null){o.push(m[1]);}return o.join(\'; \');}function LOC(t){var s=String(t||\'\');var m=s.match(/location\\\\.(?:href|replace)\\\\s*=?\\\\s*\\\\(?\\\\s*[\\"\']([^\\"\']+)[\\"\']/);if(!m){m=s.match(/http-equiv=[\\"\']refresh[\\"\'][^>]*url=([^\\"\'>\\\\s]+)/i);}return m?m[1]:\'\';}function ONE(u,ua,ck){var hd={\'User-Agent\':ua,\'Accept\':\'*/*\',\'Accept-Language\':\'zh-CN,zh;q=0.9\',\'Referer\':H+\'/\'};if(ck)hd[\'Cookie\']=ck;var t=\'\';try{t=request(u,{headers:hd});}catch(e){LOG.push(\'x:\'+String(e&&e.message?e.message:e).substring(0,10));return \'\';}return String(t||\'\');}function R(u){for(var i=0;i<UAL.length;i++){var t=ONE(u,UAL[i],\'\');if(t.length>20)LB=t;if(ISJ(t))return TXT(t);var ck=CKS(t);var lc=LOC(t);LOG.push(\'u\'+i+\':\'+t.length+(ck?\':ck\':\'\'));if(ck){var t2=ONE(u,UAL[i],ck);if(t2.length>20)LB=t2;if(ISJ(t2))return TXT(t2);LOG.push(\'c\'+i+\':\'+t2.length);}if(lc){var u3=lc.indexOf(\'http\')===0?lc:(lc.charAt(0)===\'/\'?H+lc:u+lc);var t3=ONE(u3,UAL[i],ck);if(t3.length>20)LB=t3;if(ISJ(t3))return TXT(t3);LOG.push(\'l\'+i+\':\'+t3.length);}}return \'\';}function F(p){p=String(p||\'\');if(p.indexOf(\'//\')===0)return \'https:\'+p;if(p.charAt(0)===\'/\')return H+p;return p;}function SET(o){try{if(typeof setResult2===\'function\'){setResult2(o);return;}}catch(e){}try{VODS=o.list;}catch(e){}}function DIAG(msg){var s=String(msg||\'unknown\').replace(/[\\\\r\\\\n\\\\t]+/g,\' \');var arr=[],c;for(c=0;c<s.length&&arr.length<8;c+=26){arr.push(s.substring(c,c+26));}if(!arr.length)arr.push(\'unknown\');var L2=[];for(var i=0;i<arr.length;i++){L2.push({vod_id:\'dg\'+i,vod_name:arr[i],vod_pic:\'\',vod_remarks:\'自检\'+(i+1)+\'/\'+arr.length});}return L2;}function DEC(u){u=String(u||\'\');if(u.indexOf(\'http\')===0||u.indexOf(\'//\')===0)return u;try{var s=u.split(\'\').reverse().join(\'\').replace(/a/g,\'%\').replace(/b/g,\'&\').replace(/c/g,\'=\');return decodeURIComponent(s);}catch(e){return u;}}function RAW(u){var t=\'\';try{t=ONE(u,UAB,\'\');}catch(e){}if(!t||t.length<20){try{t=ONE(u,UAL[0],\'\');}catch(e){}}return String(t||\'\');}var wd=\'\';try{wd=String((typeof KEY!==\'undefined\'&&KEY)?KEY:input);}catch(e){wd=\'\';}var txt=R(H+\'/index.php/ajax/suggest?mid=1&wd=\'+encodeURIComponent(wd));var out=[];try{var dd=JSON.parse(txt);if(dd&&dd.list){for(var i=0;i<dd.list.length;i++){var t=dd.list[i];out.push({vod_id:t.id,vod_name:t.name,vod_pic:F(t.pic),vod_remarks:\'\'});}}}catch(e){LOG.push(\'s\'+String(e&&e.message?e.message:e).substring(0,10));}if(!out.length){out=DIAG(\'搜索 len=\'+String(txt||\'\').length+\' T=\'+TI(txt)+\' L[\'+LOG.join(\'|\')+\']\');}VODS=out;"};'},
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
                 'ext_full': 'var rule = {"title": "悦享", "host": "https://m.yncmfs.com", "homeUrl": '
                             '"/index.php/ajax/data?mid=1&tid=1&limit=10&page=1", "url": '
                             '"/index.php/ajax/data?mid=1&fypage=1&limit=10&page=fypage&tid=fyclass", "headers": '
                             '{"User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, '
                             'like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"}, "timeout": 25000, "limit": 10, '
                             '"play_parse": true, "searchable": 1, "quickSearch": 1, "filterable": 0, "class_name": '
                             '"电影&电视剧&综艺&动漫&短剧", "class_url": "1&2&3&4&31", "推荐": "js:var '
                             "H='https://m.yncmfs.com';var UAB='Mozilla/5.0 (Linux; Android 13; SM-S9080) "
                             "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36';var "
                             "UAL=['okhttp/3.15.0',UAB];var LOG=[];var LB='';function "
                             "ISJ(t){t=String(t||'');if(t.length<40)return false;var "
                             "k=t.indexOf('{');if(k<0||k>200)return false;var "
                             'hh=t.substring(0,200).toLowerCase();return '
                             "hh.indexOf('<html')<0&&hh.indexOf('<!doctype')<0&&hh.indexOf('<head')<0;}function "
                             "TXT(t){var k=t.indexOf('{');return k>0?t.substring(k):t;}function TI(t){var "
                             "m=String(t||'').match(/<title>([^<]{0,40})/i);return m?m[1]:'';}function CKS(t){var "
                             'r=/document\\\\.cookie\\\\s*=\\\\s*[\\"\']([^\\"\']+)[\\"\']/g,m,o=[];while((m=r.exec(String(t||\'\')))!==null){o.push(m[1]);}return '
                             "o.join('; ');}function LOC(t){var s=String(t||'');var "
                             'm=s.match(/location\\\\.(?:href|replace)\\\\s*=?\\\\s*\\\\(?\\\\s*[\\"\']([^\\"\']+)[\\"\']/);if(!m){m=s.match(/http-equiv=[\\"\']refresh[\\"\'][^>]*url=([^\\"\'>\\\\s]+)/i);}return '
                             "m?m[1]:'';}function ONE(u,ua,ck){var "
                             "hd={'User-Agent':ua,'Accept':'*/*','Accept-Language':'zh-CN,zh;q=0.9','Referer':H+'/'};if(ck)hd['Cookie']=ck;var "
                             "t='';try{t=request(u,{headers:hd});}catch(e){LOG.push('x:'+String(e&&e.message?e.message:e).substring(0,10));return "
                             "'';}return String(t||'');}function R(u){for(var i=0;i<UAL.length;i++){var "
                             "t=ONE(u,UAL[i],'');if(t.length>20)LB=t;if(ISJ(t))return TXT(t);var ck=CKS(t);var "
                             "lc=LOC(t);LOG.push('u'+i+':'+t.length+(ck?':ck':''));if(ck){var "
                             't2=ONE(u,UAL[i],ck);if(t2.length>20)LB=t2;if(ISJ(t2))return '
                             "TXT(t2);LOG.push('c'+i+':'+t2.length);}if(lc){var "
                             "u3=lc.indexOf('http')===0?lc:(lc.charAt(0)==='/'?H+lc:u+lc);var "
                             't3=ONE(u3,UAL[i],ck);if(t3.length>20)LB=t3;if(ISJ(t3))return '
                             "TXT(t3);LOG.push('l'+i+':'+t3.length);}}return '';}function "
                             "F(p){p=String(p||'');if(p.indexOf('//')===0)return "
                             "'https:'+p;if(p.charAt(0)==='/')return H+p;return p;}function SET(o){try{if(typeof "
                             "setResult2==='function'){setResult2(o);return;}}catch(e){}try{VODS=o.list;}catch(e){}}function "
                             "DIAG(msg){var s=String(msg||'unknown').replace(/[\\\\r\\\\n\\\\t]+/g,' ');var "
                             "arr=[],c;for(c=0;c<s.length&&arr.length<8;c+=26){arr.push(s.substring(c,c+26));}if(!arr.length)arr.push('unknown');var "
                             'L2=[];for(var '
                             "i=0;i<arr.length;i++){L2.push({vod_id:'dg'+i,vod_name:arr[i],vod_pic:'',vod_remarks:'自检'+(i+1)+'/'+arr.length});}return "
                             "L2;}var txt=R(H+'/index.php/ajax/data?mid=1&tid=1&limit=10&page=1');var L=[];var "
                             'dd=null;try{dd=JSON.parse(txt);}catch(e){}if(dd&&dd.list){for(var '
                             'i=0;i<dd.list.length;i++){var '
                             "t=dd.list[i];L.push({vod_id:t.vod_id,vod_name:t.vod_name,vod_pic:F(t.vod_pic),vod_remarks:t.vod_remarks||''});}}VODS=L.length?L.slice(0,20):DIAG('rec "
                             'T=\'+TI(LB)+\' len=\'+(txt?txt.length:0)+\' L[\'+LOG.join(\'|\')+\']\');", "一级": "js:var '
                             "H='https://m.yncmfs.com';var UAB='Mozilla/5.0 (Linux; Android 13; SM-S9080) "
                             "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36';var "
                             "UAL=['okhttp/3.15.0',UAB];var LOG=[];var LB='';function "
                             "ISJ(t){t=String(t||'');if(t.length<40)return false;var "
                             "k=t.indexOf('{');if(k<0||k>200)return false;var "
                             'hh=t.substring(0,200).toLowerCase();return '
                             "hh.indexOf('<html')<0&&hh.indexOf('<!doctype')<0&&hh.indexOf('<head')<0;}function "
                             "TXT(t){var k=t.indexOf('{');return k>0?t.substring(k):t;}function TI(t){var "
                             "m=String(t||'').match(/<title>([^<]{0,40})/i);return m?m[1]:'';}function CKS(t){var "
                             'r=/document\\\\.cookie\\\\s*=\\\\s*[\\"\']([^\\"\']+)[\\"\']/g,m,o=[];while((m=r.exec(String(t||\'\')))!==null){o.push(m[1]);}return '
                             "o.join('; ');}function LOC(t){var s=String(t||'');var "
                             'm=s.match(/location\\\\.(?:href|replace)\\\\s*=?\\\\s*\\\\(?\\\\s*[\\"\']([^\\"\']+)[\\"\']/);if(!m){m=s.match(/http-equiv=[\\"\']refresh[\\"\'][^>]*url=([^\\"\'>\\\\s]+)/i);}return '
                             "m?m[1]:'';}function ONE(u,ua,ck){var "
                             "hd={'User-Agent':ua,'Accept':'*/*','Accept-Language':'zh-CN,zh;q=0.9','Referer':H+'/'};if(ck)hd['Cookie']=ck;var "
                             "t='';try{t=request(u,{headers:hd});}catch(e){LOG.push('x:'+String(e&&e.message?e.message:e).substring(0,10));return "
                             "'';}return String(t||'');}function R(u){for(var i=0;i<UAL.length;i++){var "
                             "t=ONE(u,UAL[i],'');if(t.length>20)LB=t;if(ISJ(t))return TXT(t);var ck=CKS(t);var "
                             "lc=LOC(t);LOG.push('u'+i+':'+t.length+(ck?':ck':''));if(ck){var "
                             't2=ONE(u,UAL[i],ck);if(t2.length>20)LB=t2;if(ISJ(t2))return '
                             "TXT(t2);LOG.push('c'+i+':'+t2.length);}if(lc){var "
                             "u3=lc.indexOf('http')===0?lc:(lc.charAt(0)==='/'?H+lc:u+lc);var "
                             't3=ONE(u3,UAL[i],ck);if(t3.length>20)LB=t3;if(ISJ(t3))return '
                             "TXT(t3);LOG.push('l'+i+':'+t3.length);}}return '';}function "
                             "F(p){p=String(p||'');if(p.indexOf('//')===0)return "
                             "'https:'+p;if(p.charAt(0)==='/')return H+p;return p;}function SET(o){try{if(typeof "
                             "setResult2==='function'){setResult2(o);return;}}catch(e){}try{VODS=o.list;}catch(e){}}function "
                             "DIAG(msg){var s=String(msg||'unknown').replace(/[\\\\r\\\\n\\\\t]+/g,' ');var "
                             "arr=[],c;for(c=0;c<s.length&&arr.length<8;c+=26){arr.push(s.substring(c,c+26));}if(!arr.length)arr.push('unknown');var "
                             'L2=[];for(var '
                             "i=0;i<arr.length;i++){L2.push({vod_id:'dg'+i,vod_name:arr[i],vod_pic:'',vod_remarks:'自检'+(i+1)+'/'+arr.length});}return "
                             "L2;}var pg=parseInt(MY_PAGE)||1;var cate=String(MY_CATE||'');var "
                             "txt=R(H+'/index.php/ajax/data?mid=1&tid='+cate+'&limit=10&page='+pg);var L=[];var "
                             'dd=null;var '
                             "e3='';try{dd=JSON.parse(txt);}catch(e){e3=String(e&&e.message?e.message:e).substring(0,24);}if(dd&&dd.list){for(var "
                             'i=0;i<dd.list.length;i++){var '
                             "t=dd.list[i];L.push({vod_id:t.vod_id,vod_name:t.vod_name,vod_pic:F(t.vod_pic),vod_remarks:t.vod_remarks||''});}}if(L.length){SET({page:pg,pagecount:parseInt(dd.pagecount)||pg,limit:L.length,total:parseInt(dd.total)||0,list:L});}else{SET({page:1,pagecount:1,limit:8,total:8,list:DIAG('c='+cate+' "
                             "p='+pg+' T='+TI(LB)+' len='+(txt?txt.length:0)+' L['+LOG.join('|')+'] "
                             '\'+e3)});}", "二级": "js:var H=\'https://m.yncmfs.com\';var UAB=\'Mozilla/5.0 (Linux; '
                             'Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile '
                             "Safari/537.36';var UAL=['okhttp/3.15.0',UAB];var LOG=[];var LB='';function "
                             "ISJ(t){t=String(t||'');if(t.length<40)return false;var "
                             "k=t.indexOf('{');if(k<0||k>200)return false;var "
                             'hh=t.substring(0,200).toLowerCase();return '
                             "hh.indexOf('<html')<0&&hh.indexOf('<!doctype')<0&&hh.indexOf('<head')<0;}function "
                             "TXT(t){var k=t.indexOf('{');return k>0?t.substring(k):t;}function TI(t){var "
                             "m=String(t||'').match(/<title>([^<]{0,40})/i);return m?m[1]:'';}function CKS(t){var "
                             'r=/document\\\\.cookie\\\\s*=\\\\s*[\\"\']([^\\"\']+)[\\"\']/g,m,o=[];while((m=r.exec(String(t||\'\')))!==null){o.push(m[1]);}return '
                             "o.join('; ');}function LOC(t){var s=String(t||'');var "
                             'm=s.match(/location\\\\.(?:href|replace)\\\\s*=?\\\\s*\\\\(?\\\\s*[\\"\']([^\\"\']+)[\\"\']/);if(!m){m=s.match(/http-equiv=[\\"\']refresh[\\"\'][^>]*url=([^\\"\'>\\\\s]+)/i);}return '
                             "m?m[1]:'';}function ONE(u,ua,ck){var "
                             "hd={'User-Agent':ua,'Accept':'*/*','Accept-Language':'zh-CN,zh;q=0.9','Referer':H+'/'};if(ck)hd['Cookie']=ck;var "
                             "t='';try{t=request(u,{headers:hd});}catch(e){LOG.push('x:'+String(e&&e.message?e.message:e).substring(0,10));return "
                             "'';}return String(t||'');}function R(u){for(var i=0;i<UAL.length;i++){var "
                             "t=ONE(u,UAL[i],'');if(t.length>20)LB=t;if(ISJ(t))return TXT(t);var ck=CKS(t);var "
                             "lc=LOC(t);LOG.push('u'+i+':'+t.length+(ck?':ck':''));if(ck){var "
                             't2=ONE(u,UAL[i],ck);if(t2.length>20)LB=t2;if(ISJ(t2))return '
                             "TXT(t2);LOG.push('c'+i+':'+t2.length);}if(lc){var "
                             "u3=lc.indexOf('http')===0?lc:(lc.charAt(0)==='/'?H+lc:u+lc);var "
                             't3=ONE(u3,UAL[i],ck);if(t3.length>20)LB=t3;if(ISJ(t3))return '
                             "TXT(t3);LOG.push('l'+i+':'+t3.length);}}return '';}function "
                             "F(p){p=String(p||'');if(p.indexOf('//')===0)return "
                             "'https:'+p;if(p.charAt(0)==='/')return H+p;return p;}function SET(o){try{if(typeof "
                             "setResult2==='function'){setResult2(o);return;}}catch(e){}try{VODS=o.list;}catch(e){}}function "
                             "DIAG(msg){var s=String(msg||'unknown').replace(/[\\\\r\\\\n\\\\t]+/g,' ');var "
                             "arr=[],c;for(c=0;c<s.length&&arr.length<8;c+=26){arr.push(s.substring(c,c+26));}if(!arr.length)arr.push('unknown');var "
                             'L2=[];for(var '
                             "i=0;i<arr.length;i++){L2.push({vod_id:'dg'+i,vod_name:arr[i],vod_pic:'',vod_remarks:'自检'+(i+1)+'/'+arr.length});}return "
                             "L2;}var id=String(input);var h=R(H+'/vssydt/'+id+'.html');var nm='';var "
                             "q=h.match(/<h1[^>]*>([\\\\s\\\\S]*?)<\\\\/h1>/);if(q)nm=q[1].replace(/<[^>]+>/g,'').trim();var "
                             'pic=\'\';var q2=h.match(/<img[^>]*data-src=\\"([^\\"]+)\\"/);if(q2)pic=F(q2[1]);var '
                             'desc=\'\';var q3=h.match(/<meta name=\\"description\\" '
                             'content=\\"([^\\"]*)\\"/);if(q3)desc=q3[1];var names=[];var '
                             'rn=/data-dropdown-value=\\"([^\\"]*)\\"/g,mn;while((mn=rn.exec(h))!==null){if(names.indexOf(mn[1])<0)names.push(mn[1]);}var '
                             'blk=h.split(\'id=\\"sort-item-\');var from=[],eps=[];for(var b=1;b<blk.length;b++){var '
                             'seg=blk[b];var '
                             're=/href=\\"(\\\\/vssypy\\\\/[^\\"]+)\\"[\\\\s\\\\S]{0,200}?<span>([^<]*)<\\\\/span>/g,m,e2=[];while((m=re.exec(seg))!==null){e2.push([m[2].trim()||(\'第\'+(e2.length+1)+\'集\'),H+m[1]]);}if(!e2.length)continue;from.push(names[b-1]||(\'线路\'+b));eps.push(e2);}var '
                             't0=Date.now(),sg=[],cnt=0;for(var i=0;i<eps.length;i++){var parts=[];for(var '
                             'j=0;j<eps[i].length;j++){var '
                             'en=eps[i][j][0],pu=eps[i][j][1],vu=pu;if(Date.now()-t0<30000&&cnt<24){cnt++;try{var '
                             "ph=R(pu);var kk=ph.indexOf('player_aaaa');if(kk>=0){var "
                             'um=ph.substring(kk).match(/\\"url\\":\\"([^\\"]+)\\"/);if(um&&um[1]){vu=um[1].replace(/\\\\\\\\\\\\//g,\'/\');}}}catch(e){}}parts.push(en+\'$\'+vu);}sg.push(parts.join(\'#\'));}if(!sg.length){VOD={vod_id:id,vod_name:\'详情 '
                             "len='+h.length+' "
                             'T=\'+TI(h),vod_pic:\'\',vod_content:\'\',vod_play_from:\'\',vod_play_url:\'\'};}else{VOD={vod_id:id,vod_name:nm||(\'id\'+id),vod_pic:pic,vod_content:desc,vod_play_from:from.join(\'$$$\'),vod_play_url:sg.join(\'$$$\')};}", '
                             '"搜索": "js:var H=\'https://m.yncmfs.com\';var UAB=\'Mozilla/5.0 (Linux; Android 13; '
                             'SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile '
                             "Safari/537.36';var UAL=['okhttp/3.15.0',UAB];var LOG=[];var LB='';function "
                             "ISJ(t){t=String(t||'');if(t.length<40)return false;var "
                             "k=t.indexOf('{');if(k<0||k>200)return false;var "
                             'hh=t.substring(0,200).toLowerCase();return '
                             "hh.indexOf('<html')<0&&hh.indexOf('<!doctype')<0&&hh.indexOf('<head')<0;}function "
                             "TXT(t){var k=t.indexOf('{');return k>0?t.substring(k):t;}function TI(t){var "
                             "m=String(t||'').match(/<title>([^<]{0,40})/i);return m?m[1]:'';}function CKS(t){var "
                             'r=/document\\\\.cookie\\\\s*=\\\\s*[\\"\']([^\\"\']+)[\\"\']/g,m,o=[];while((m=r.exec(String(t||\'\')))!==null){o.push(m[1]);}return '
                             "o.join('; ');}function LOC(t){var s=String(t||'');var "
                             'm=s.match(/location\\\\.(?:href|replace)\\\\s*=?\\\\s*\\\\(?\\\\s*[\\"\']([^\\"\']+)[\\"\']/);if(!m){m=s.match(/http-equiv=[\\"\']refresh[\\"\'][^>]*url=([^\\"\'>\\\\s]+)/i);}return '
                             "m?m[1]:'';}function ONE(u,ua,ck){var "
                             "hd={'User-Agent':ua,'Accept':'*/*','Accept-Language':'zh-CN,zh;q=0.9','Referer':H+'/'};if(ck)hd['Cookie']=ck;var "
                             "t='';try{t=request(u,{headers:hd});}catch(e){LOG.push('x:'+String(e&&e.message?e.message:e).substring(0,10));return "
                             "'';}return String(t||'');}function R(u){for(var i=0;i<UAL.length;i++){var "
                             "t=ONE(u,UAL[i],'');if(t.length>20)LB=t;if(ISJ(t))return TXT(t);var ck=CKS(t);var "
                             "lc=LOC(t);LOG.push('u'+i+':'+t.length+(ck?':ck':''));if(ck){var "
                             't2=ONE(u,UAL[i],ck);if(t2.length>20)LB=t2;if(ISJ(t2))return '
                             "TXT(t2);LOG.push('c'+i+':'+t2.length);}if(lc){var "
                             "u3=lc.indexOf('http')===0?lc:(lc.charAt(0)==='/'?H+lc:u+lc);var "
                             't3=ONE(u3,UAL[i],ck);if(t3.length>20)LB=t3;if(ISJ(t3))return '
                             "TXT(t3);LOG.push('l'+i+':'+t3.length);}}return '';}function "
                             "F(p){p=String(p||'');if(p.indexOf('//')===0)return "
                             "'https:'+p;if(p.charAt(0)==='/')return H+p;return p;}function SET(o){try{if(typeof "
                             "setResult2==='function'){setResult2(o);return;}}catch(e){}try{VODS=o.list;}catch(e){}}function "
                             "DIAG(msg){var s=String(msg||'unknown').replace(/[\\\\r\\\\n\\\\t]+/g,' ');var "
                             "arr=[],c;for(c=0;c<s.length&&arr.length<8;c+=26){arr.push(s.substring(c,c+26));}if(!arr.length)arr.push('unknown');var "
                             'L2=[];for(var '
                             "i=0;i<arr.length;i++){L2.push({vod_id:'dg'+i,vod_name:arr[i],vod_pic:'',vod_remarks:'自检'+(i+1)+'/'+arr.length});}return "
                             "L2;}var wd='';try{wd=String((typeof "
                             "KEY!=='undefined'&&KEY)?KEY:input);}catch(e){wd='';}var "
                             "txt=R(H+'/index.php/ajax/suggest?mid=1&wd='+encodeURIComponent(wd));var out=[];try{var "
                             'dd=JSON.parse(txt);if(dd&&dd.list){for(var i=0;i<dd.list.length;i++){var '
                             't=dd.list[i];out.push({vod_id:t.id,vod_name:t.name,vod_pic:F(t.pic),vod_remarks:\'\'});}}}catch(e){}VODS=out;"};'}}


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
    def _resolve(k):
        k = dict(k)
        if k.get('ext') == '__INLINE_AIDAN_JS__':
            f = os.path.join(REPO, 'js', 'aidan.js')
            try:
                k['ext'] = open(f, encoding='utf-8').read()
            except Exception as e:
                log('读取 aidan.js 失败：%s' % e)
                k.pop('ext', None)
        return k

    sites = [s for s in (cfg.get('sites') or []) if isinstance(s, dict)]
    keep_by_key = {str(k['key']): _resolve(k) for k in KEEP_SITES}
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