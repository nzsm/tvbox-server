# -*- coding: utf-8 -*-
"""poly_dynamic —— 通用 maccms 采集源「多域名轮询」模板（纯标准库）

用途：把任意 type:1 的苹果CMS（maccms）采集接口，改成带候选域名池的动态源。
APP 骨架不用改，配置里把 type 改 3、api 指到本文件、ext 写候选域名即可。

ext 写法（rose.json 里的 ext 字段）：
{
  "candidates": ["https://a.com", "https://b.com"],
  "api": "/api.php/provide/vod/at/json/",     // 可省略，默认这个；也支持 at/xml 之外的 json 端点
  "name": "🧿某某┃资源"                        // 可省略，仅用于日志
}

逻辑：
  1. init 时并行探测所有候选，谁先返回带 class 的 JSON 就锁定谁；
  2. 之后任何一次请求失败，自动换下一个候选再试（不会一直卡在死域名上）；
  3. 全部候选都挂，返回空列表，让 APP 正常显示"暂无数据"，不抛异常、不弹窗。
"""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    from base.spider import Spider as SpiderBase
except ImportError:
    class SpiderBase(object):
        def getCache(self, key): return None
        def setCache(self, key, value): return 'fail'
        def delCache(self, key): return 'fail'
        def log(self, msg): pass
        def getProxyUrl(self): return 'http://127.0.0.1:9978/proxy?do=py'


class Spider(SpiderBase):
    DEFAULT_API = '/api.php/provide/vod/at/json/'
    UA = 'okhttp/3.15.0'

    def __init__(self):
        super(Spider, self).__init__()
        self.candidates = []
        self.apiPath = self.DEFAULT_API
        self.host = ''
        self.lock = threading.Lock()
        self.dead = set()

    # ---------- 基础 ----------
    def getName(self):
        return 'poly'

    def isVideoFormat(self, url):
        return any(x in (url or '').lower() for x in ('.m3u8', '.mp4', '.flv', '.mkv'))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    def _norm(self, u):
        u = (u or '').strip()
        if not u:
            return ''
        if not u.startswith('http'):
            u = 'https://' + u.lstrip('/')
        return u.rstrip('/')

    def init(self, extend=''):
        cfg = {}
        if isinstance(extend, dict):
            cfg = extend
        elif extend:
            try:
                cfg = json.loads(extend)
            except Exception:
                cfg = {}
        self.apiPath = cfg.get('api') or self.DEFAULT_API
        self.candidates = [self._norm(x) for x in (cfg.get('candidates') or []) if str(x).strip()]
        if not self.candidates:
            return
        self.host = self._pick() or self.candidates[0]

    def _probe(self, base):
        """候选是否可用：ac=list 能返回带 class 的 JSON"""
        url = '%s%s%s' % (base, self.apiPath, '?ac=list' if '?' not in self.apiPath else '&ac=list')
        try:
            req = urllib.request.Request(url, headers={'User-Agent': self.UA})
            with urllib.request.urlopen(req, timeout=8) as r:
                body = r.read(300000)
            if r.status != 200 or len(body) < 80:
                return False
            low = body[:300].decode('utf-8', 'ignore').lower()
            if 'upstream connect error' in low:
                return False
            j = json.loads(body.decode('utf-8', 'ignore'))
            return bool(j.get('class') or j.get('list'))
        except Exception:
            return False

    def _pick(self):
        """并行探测，返回第一个可用的（不阻塞太久）"""
        res = {}
        lock = threading.Lock()

        def go(idx, base):
            if self._probe(base):
                with lock:
                    res[idx] = base

        ths = []
        for i, b in enumerate(self.candidates):
            t = threading.Thread(target=go, args=(i, b), daemon=True)
            t.start()
            ths.append(t)
        deadline = time.time() + 10
        while time.time() < deadline:
            with lock:
                if res:
                    break
            if not any(t.is_alive() for t in ths):
                break
            time.sleep(0.2)
        with lock:
            if res:
                return res[min(res)]
        return ''

    # ---------- 请求 ----------
    def _get_json(self, query):
        """按当前 host 请求；失败自动换候选"""
        order = [self.host] + [c for c in self.candidates if c != self.host]
        for base in order:
            if not base:
                continue
            url = '%s%s%s' % (base, self.apiPath, query)
            try:
                req = urllib.request.Request(url, headers={'User-Agent': self.UA})
                with urllib.request.urlopen(req, timeout=10) as r:
                    body = r.read(400000)
                if r.status != 200 or len(body) < 40:
                    continue
                j = json.loads(body.decode('utf-8', 'ignore'))
                if not isinstance(j, dict):
                    continue
                if base != self.host:
                    self.host = base          # 换到能用的，后续都用它
                return j
            except Exception:
                continue
        return {}

    # ---------- 接口 ----------
    def homeContent(self, filter=False):
        j = self._get_json('?ac=list')
        classes = []
        for c in (j.get('class') or []):
            tid = c.get('type_id') if c.get('type_id') is not None else c.get('id')
            name = c.get('type_name') or c.get('name') or str(tid)
            if tid is not None:
                classes.append({'type_id': str(tid), 'type_name': str(name)})
        return {'class': classes}

    def homeVideoContent(self):
        j = self._get_json('?ac=detail&pg=1')
        return {'list': self._map_list(j.get('list') or [])[:20]}

    def categoryContent(self, tid, pg, filter=False, extend=None):
        q = '?ac=detail&t=%s&pg=%s' % (urllib.parse.quote(str(tid)), pg or 1)
        j = self._get_json(q)
        lst = self._map_list(j.get('list') or [])
        page = int(pg or 1)
        return {'page': page,
                'pagecount': page + 1 if len(lst) >= 15 else page,
                'limit': len(lst), 'total': len(lst),
                'list': lst}

    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, (list, tuple)) else ids
        j = self._get_json('?ac=detail&ids=%s' % urllib.parse.quote(str(vid)))
        raw = j.get('list') or []
        if not raw:
            return {'list': []}
        v = raw[0]
        play_from = (v.get('vod_play_from') or '').split('$$$')
        play_url = (v.get('vod_play_url') or '').split('$$$')
        out = {
            'vod_id': v.get('vod_id'),
            'vod_name': v.get('vod_name'),
            'vod_pic': v.get('vod_pic'),
            'vod_remarks': v.get('vod_remarks') or '',
            'vod_year': v.get('vod_year') or '',
            'vod_area': v.get('vod_area') or '',
            'vod_actor': v.get('vod_actor') or '',
            'vod_director': v.get('vod_director') or '',
            'vod_content': re.sub(r'<[^>]+>', '', v.get('vod_content') or '')[:400],
            'vod_play_from': '$$$'.join([x or '线路%d' % (i + 1) for i, x in enumerate(play_from)][:len(play_url)]),
            'vod_play_url': '$$$'.join(play_url),
        }
        if not out['vod_play_from']:
            out['vod_play_from'] = '线路1'
        return {'list': [out]}

    def searchContent(self, key, quick=False, pg='1'):
        q = '?ac=detail&wd=%s&pg=%s' % (urllib.parse.quote(key or ''), pg or 1)
        j = self._get_json(q)
        return {'list': self._map_list(j.get('list') or [])}

    def playerContent(self, flag, id, vipFlags=None):
        url = id or ''
        parse = 0 if self.isVideoFormat(url) else 1
        return {'parse': parse, 'url': url,
                'header': {'User-Agent': self.UA, 'Referer': (self.host or '') + '/'}}

    # ---------- 工具 ----------
    def _map_list(self, raw):
        out = []
        for v in raw:
            out.append({
                'vod_id': v.get('vod_id'),
                'vod_name': v.get('vod_name'),
                'vod_pic': v.get('vod_pic'),
                'vod_remarks': v.get('vod_remarks') or '',
            })
        return out

    def localProxy(self, param):
        return None