import base64
import zlib
# -*- coding: utf-8 -*-
# Pornhub (https://www.pornhub.com) TVBox Python 源（通用壳）
#
# 站点结构（2026-12-15 实测，flashvars JSON 型）：
#   热门：/video?o=mv，最新：/video?o=cm，翻页加 &page=<页>（从 2 起）。
#   分类：/video?c=<id>，翻页 &page=<页>。栏目从 /categories 页
#         <a href="/video?c=<id>" alt="名"> 动态取（实测上百个），
#         取不到时用内置搜索词兜底栏目。
#   搜索：/video/search?search=<词>，翻页 &page=<页>；多词用 + 连接。
#   列表：li.pcVideoListItem 块，data-video-vkey 是视频 id，
#         标题在 view_video 链接 title 属性，封面 img src，
#         var.duration 时长、views 里 var 观看量、usernameWrap 上传者。
#   详情：og:title/og:image，categoriesWrapper 里分类链接进 type_name。
#   播放：详情页 var flashvars_<id> = {...} JSON，mediaDefinitions 数组
#         每项 format=hls、quality=1080/720/480/240、videoUrl 明文 m3u8，
#         本源按清晰度做多条线路（如 1080P$$$720P$$$480P$$$240P），
#         直链缓存 10 分钟，拿不到时 parse:1 交壳子嗅探。
#   vod_id 只存 viewkey，详情 URL 固定拼 /view_video.php?viewkey=<id>，
#   换域名收藏不失效。
# 自动换域名：候选 www.pornhub.com > cn.pornhub.com > pornhub.com >
#   www.pornhub.net，页面校验不过（小页面/被跳回首页）自动切下一个，
#   失败域名冷却 10 分钟。注意该站偶尔把列表页 302 跳回首页，
#   本源把「请求非首页却落在首页」判无效并重试/换域名。
# extend 可传 JSON {"host": "https://新域名", "hosts": ["https://备用"]}
# 或直接传域名 URL 字符串；extend 域名优先于内置候选。
import sys
import re
import json
import time
import html as _html
import urllib.request
import urllib.error
import urllib.parse
import gzip as _gzip


SITE = 'https://www.pornhub.com'
DEFAULT_HOSTS = [
    'https://www.pornhub.com',
    'https://cn.pornhub.com',
    'https://pornhub.com',
    'https://www.pornhub.net',
]
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')
FALLBACK_CATEGORIES = [
    ('best', '热门'),
    ('new', '最新'),
    ('search:asian', '亚洲'),
    ('search:japanese', '日本'),
    ('search:korean', '韩国'),
    ('search:chinese', '中国'),
    ('search:amateur', '素人'),
    ('search:massage', '按摩'),
    ('search:mature', '熟女'),
    ('search:cosplay', 'Cosplay'),
]


BAD = re.compile(r'萝莉|幼女|未成年|少女|loli|preteen|underage|schoolgirl|\bteen\b', re.I)


try:
    from base.spider import Spider as _BaseSpider
except Exception:
    _BaseSpider = object


class Spider(_BaseSpider):
    def __init__(self):
        self.hosts = list(DEFAULT_HOSTS)
        self.host = self.hosts[0]
        self.siteUrl = self.host
        self._ua = UA
        self._bad_until = {}
        self._classes = None
        self._home_items = None
        self._play_cache = {}  # viewkey -> (ts, [(quality, url), ...])
        self._meta_cache = {}
        self._list_cache = {}
        self._last_err = ''

    # ------------------------------------------------------------ 基础
    def init(self, extend=''):
        if isinstance(extend, dict):
            extend = json.dumps(extend)
        try:
            extra = []
            if isinstance(extend, str) and extend.strip():
                ext = extend.strip()
                if ext.startswith('{'):
                    cfg = json.loads(ext)
                    if isinstance(cfg, dict):
                        if cfg.get('host'):
                            extra.append(str(cfg['host']))
                        for h in cfg.get('hosts') or []:
                            extra.append(str(h))
                elif ext.startswith('http'):
                    extra.append(ext)
            extra = [h.rstrip('/') for h in extra if h.startswith('http')]
            if extra:
                self.hosts = extra + [h for h in self.hosts if h not in extra]
                self.host = self.hosts[0]
                self.siteUrl = self.host
        except Exception:
            pass

    def getName(self):
        return 'Pornhub'

    @staticmethod
    def _valid(page, path, final_path):
        if not page or len(page) < 100000:
            return False
        if 'Just a moment' in page or 'cf_chl' in page:
            return False
        # 列表/详情页偶尔被 302 跳回首页，判无效重试
        if path not in ('/', '') and final_path in ('/', ''):
            return False
        return ('pcVideoListItem' in page or 'flashvars' in page
                or 'viewkey=' in page)

    def _fetch_once(self, host, path, timeout=6):
        req = urllib.request.Request(host + path, headers={
            'User-Agent': self._ua,
            'Accept': 'text/html,application/xhtml+xml,*/*',
            'Accept-Language': 'en-US,en;q=0.8,zh-CN;q=0.6',
            'Referer': host + '/',
            'Cookie': 'age_verified=1; platform=pc',
            'Accept-Encoding': 'gzip',
        })
        with urllib.request.urlopen(req, timeout=timeout) as r:
            final = r.geturl()
            data = r.read()
            charset = r.headers.get_content_charset() or 'utf-8'
            if (r.headers.get('Content-Encoding') or '').lower() == 'gzip':
                try:
                    data = _gzip.decompress(data)
                except Exception:
                    pass
        page = data.decode(charset, 'ignore')
        real_host, final_path = host, ''
        try:
            u = urllib.parse.urlparse(final)
            if u.netloc:
                real_host = u.scheme + '://' + u.netloc
            final_path = u.path
        except Exception:
            pass
        return real_host, final_path, page

    def _get(self, url, referer=''):
        """GET 提速版：gzip(1.45MB->224KB)+双域名错峰竞速取先到有效页
        +单请求7秒+总时限12秒。该站约1/3请求把列表页302跳回首页、
        偶有单请求卡死，属随机事件：错峰竞速绕开，内容无效不拉黑域名
        (旧版串行试4域名含 pornhub.net 25秒超时，是分类25秒的主因)，
        只有网络异常才冷却120秒。失败抛带原因的异常。"""
        import threading
        import queue as _queue
        if str(url).startswith('http'):
            u = urllib.parse.urlparse(url)
            path = u.path + (('?' + u.query) if u.query else '')
        else:
            path = str(url)
        if not path.startswith('/'):
            path = '/' + path
        now = time.time()
        order = [self.host] + [h for h in self.hosts if h != self.host]
        order.sort(key=lambda h: 1 if self._bad_until.get(h, 0) > now else 0)
        pairs = [order[:2], [order[0]] + order[2:3]]
        deadline = now + 12
        reason = '无可用域名'
        for pair in pairs:
            pair = [h for h in pair if h]
            if not pair:
                continue
            remain = deadline - time.time()
            if remain < 1.5:
                reason = '超时(12秒内未拿到有效页面)'
                break
            q = _queue.Queue()

            def worker(host):
                try:
                    real_host, final_path, page = self._fetch_once(
                        host, path, timeout=min(7, max(2, deadline - time.time())))
                    if self._valid(page, path, final_path):
                        q.put(('ok', real_host, page))
                    else:
                        q.put(('bad', host, '页面无效(被跳回首页或小页面)'))
                except Exception as e:
                    q.put(('err', host, '%s: %s' % (type(e).__name__, e)))

            # 错峰竞速：先发一个，2.5秒没回来或回无效才发第二个，
            # 避免每次双请求触发站点限流
            launched = 0
            done = 0
            stagger_at = time.time() + 2.5
            while done < len(pair):
                if launched < len(pair) and (launched == 0 or done >= launched
                                             or time.time() >= stagger_at):
                    threading.Thread(target=worker, args=(pair[launched],),
                                     daemon=True).start()
                    launched += 1
                    stagger_at = time.time() + 2.5
                    continue
                remain = deadline - time.time()
                if remain <= 0:
                    reason = '超时(12秒内未拿到有效页面)'
                    break
                wait = remain
                if launched < len(pair):
                    wait = min(wait, max(0.05, stagger_at - time.time()))
                try:
                    kind, host, payload = q.get(timeout=wait)
                except Exception:
                    if time.time() >= deadline:
                        reason = '超时(12秒内未拿到有效页面)'
                        break
                    continue
                done += 1
                if kind == 'ok':
                    self.host = host
                    self.siteUrl = host
                    if host not in self.hosts:
                        self.hosts.insert(0, host)
                    self._bad_until.pop(host, None)
                    self._last_err = ''
                    return payload
                reason = payload
                if kind == 'err':
                    self._bad_until[host] = time.time() + 120
            if time.time() >= deadline:
                break
        self._last_err = reason
        raise RuntimeError(reason)

    @staticmethod
    def _clean(s):
        s = re.sub(r'<[^>]+>', ' ', s or '')
        s = _html.unescape(s)
        return re.sub(r'\s+', ' ', s).strip()

    def _abs(self, url):
        url = _html.unescape(str(url or '')).strip()
        if url.startswith('//'):
            return 'https:' + url
        if url.startswith('/'):
            return self.host + url
        return url

    @staticmethod
    def _fail_item(reason):
        return {'vod_id': 'err', 'vod_name': '加载失败: ' + str(reason)[:80],
                'vod_pic': '', 'vod_remarks': '点此重试/换分类', 'vod_actor': ''}

    # ------------------------------------------------------------ 列表解析
    def _parse_list(self, page):
        items = []
        seen = set()
        for block in (page or '').split('pcVideoListItem')[1:]:
            m = re.search(r'data-video-vkey="([A-Za-z0-9]+)"', block)
            if not m:
                m = re.search(r'viewkey=([A-Za-z0-9]+)', block)
            if not m:
                continue
            vkey = m.group(1)
            if vkey in seen:
                continue
            tm = re.search(r'href="/view_video\.php\?viewkey=%s"[^>]*title="([^"]*)"' % vkey, block)
            if not tm:
                tm = re.search(r'<span class="title">\s*<a[^>]*title="([^"]*)"', block)
            title = self._clean(tm.group(1)) if tm else ''
            if BAD.search(title):
                continue
            pm = re.search(r'<img[^>]+src="([^"]+)"', block)
            pic = self._abs(pm.group(1)) if pm else ''
            parts = []
            dm = re.search(r'class="[^"]*duration[^"]*"[^>]*>([^<]+)<', block)
            if dm:
                parts.append(dm.group(1).strip())
            vm = re.search(r'class="views"[^>]*>(.*?)</span>', block, re.S)
            if vm:
                vn = re.search(r'([0-9][0-9.,]*[KM]?)', self._clean(vm.group(1)))
                if vn:
                    parts.append(vn.group(1) + ' views')
            am = re.search(r'class="usernameWrap"[^>]*>.*?<a[^>]*>([^<]+)<',
                           block, re.S)
            actor = self._clean(am.group(1)) if am else ''
            seen.add(vkey)
            item = {
                'vod_id': vkey,
                'vod_name': title or vkey,
                'vod_pic': pic,
                'vod_remarks': ' · '.join(parts),
                'vod_actor': actor,
            }
            items.append(item)
            self._meta_cache[vkey] = item
        return items

    def _search_path(self, key, pg):
        term = '+'.join(str(key).strip().split())
        path = '/video/search?search=' + urllib.parse.quote(term, safe='+')
        if pg > 1:
            path += '&page=%d' % pg
        return path

    # ------------------------------------------------------------ 首页/分类
    def _load_home(self):
        page = self._get(self.host + '/')
        self._home_items = self._parse_list(page)
        classes = [{'type_id': 'best', 'type_name': '热门'},
                   {'type_id': 'new', 'type_name': '最新'}]
        found = []
        seen = set()
        try:
            cat_page = self._get(self.host + '/categories')
        except Exception:
            cat_page = page
        for m in re.finditer(r'href="/video\?c=(\d+)" alt="([^"]+)"',
                             cat_page or ''):
            cid, name = m.group(1), self._clean(m.group(2))
            if cid in seen or not name or BAD.search(name):
                continue
            seen.add(cid)
            found.append({'type_id': 'cat:' + cid, 'type_name': name})
        if len(found) >= 5:
            classes.extend(found)
        else:
            classes.extend({'type_id': t, 'type_name': n}
                           for t, n in FALLBACK_CATEGORIES[2:])
        self._classes = classes

    def homeContent(self, filter=None):
        try:
            if self._classes is None:
                self._load_home()
        except Exception:
            self._classes = [{'type_id': t, 'type_name': n}
                             for t, n in FALLBACK_CATEGORIES]
            self._home_items = self._home_items or []
        return {'class': self._classes, 'filters': {}, 'list': self.homeVideoContent().get('list') or []}

    def homeVideoContent(self):
        try:
            if self._home_items is None:
                self._load_home()
            return {'list': self._home_items or []}
        except Exception:
            return {'list': []}

    def categoryContent(self, tid, pg=1, filter=None, extend=None):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        tid = str(tid or '')
        ckey = (tid, pg)
        cached = self._list_cache.get(ckey)
        if cached and time.time() - cached[0] < 180:
            items = list(cached[1])
            return {'list': items, 'page': pg, 'pagecount': 9999,
                    'limit': len(items), 'total': 999999}
        try:
            if tid == 'best':
                path = '/video?o=mv'
            elif tid == 'new':
                path = '/video?o=cm'
            elif tid.startswith('cat:'):
                path = '/video?c=' + tid[4:]
            elif tid.startswith('search:'):
                return self.searchContent(tid[7:], False, pg)
            else:
                path = '/video'
            if pg > 1:
                path += '&page=%d' % pg
            items = self._parse_list(self._get(self.host + path))
            if not items:
                raise RuntimeError('列表为空')
            self._list_cache[ckey] = (time.time(), list(items))
        except Exception as e:
            items = [self._fail_item(e)]
        return {'list': items, 'page': pg, 'pagecount': 9999,
                'limit': len(items), 'total': 999999}

    def searchContent(self, key, quick=False, pg='1'):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        try:
            items = self._parse_list(
                self._get(self.host + self._search_path(key, pg)))
            if not items:
                raise RuntimeError('列表为空')
        except Exception as e:
            items = [self._fail_item(e)]
        return {'list': items, 'page': pg, 'pagecount': 9999,
                'limit': len(items), 'total': 999999}

    # ------------------------------------------------------------ 详情/播放
    def _detail_url(self, vid):
        vid = str(vid or '').strip()
        if vid.startswith('http'):
            return vid
        m = re.search(r'viewkey=([A-Za-z0-9]+)', vid)
        if m:
            vid = m.group(1)
        return self.host + '/view_video.php?viewkey=' + vid

    @staticmethod
    def _viewkey(vid):
        m = re.search(r'viewkey=([A-Za-z0-9]+)', str(vid or ''))
        if m:
            return m.group(1)
        return str(vid or '').strip().strip('/')

    def _streams(self, page):
        """flashvars mediaDefinitions -> [(quality, url)] 清晰度降序。"""
        m = re.search(r'var flashvars_\d+ = (\{.*?\});\s*\n', page or '', re.S)
        if not m:
            m = re.search(r'flashvars_\d+ = (\{.*?\});', page or '', re.S)
        out = []
        if m:
            try:
                fv = json.loads(m.group(1))
                for d in fv.get('mediaDefinitions') or []:
                    if not isinstance(d, dict):
                        continue
                    url = d.get('videoUrl') or ''
                    if not url:
                        continue
                    q = str(d.get('quality') or '')
                    out.append((q, url))
            except Exception:
                pass
        if not out:
            for url in re.findall(r'https?://[^"\']+\.m3u8[^"\']*', page or ''):
                out.append(('', _html.unescape(url)))
                break

        def qnum(q):
            n = re.search(r'\d+', q or '')
            return int(n.group(0)) if n else 0

        # 无清晰度的 get_media 中转项在有明确清晰度时丢弃
        if any(q for q, _ in out):
            out = [(q, u) for q, u in out if q]
        out.sort(key=lambda x: -qnum(x[0]))
        # 同清晰度只留一条
        dedup, seen = [], set()
        for q, url in out:
            if q in seen:
                continue
            seen.add(q)
            dedup.append((q, url))
        return dedup

    def _fetch_streams(self, vkey):
        cached = self._play_cache.get(vkey)
        if cached and time.time() - cached[0] < 600:
            return cached[1]
        streams = []
        for _ in range(2):
            try:
                page = self._get(self._detail_url(vkey))
            except Exception:
                break
            streams = self._streams(page)
            if streams:
                break
        if streams:
            self._play_cache[vkey] = (time.time(), streams)
        return streams

    def detailContent(self, ids):
        vid = ids[0] if ids else ''
        if str(vid) == 'err':
            return {'list': [{'vod_id': 'err', 'vod_name': '加载失败，请返回重试', 'vod_pic': '', 'type_name': '', 'vod_year': '', 'vod_area': '', 'vod_remarks': '', 'vod_actor': '', 'vod_director': '', 'vod_content': self._last_err, 'vod_play_from': 'HLS', 'vod_play_url': '播放$err'}]}
        vkey = self._viewkey(vid)
        url = self._detail_url(vid)
        meta = self._meta_cache.get(vkey) or {}
        title = meta.get('vod_name') or vkey
        pic = meta.get('vod_pic') or ''
        actor = meta.get('vod_actor') or ''
        type_name = ''
        content = ''
        streams = []
        try:
            page = self._get(url)
            m = re.search(r'property="og:title" content="([^"]+)"', page)
            if m:
                title = self._clean(m.group(1)) or title
            m = re.search(r'property="og:image" content="([^"]+)"', page)
            if m:
                pic = self._abs(m.group(1))
            m = re.search(r'property="og:description" content="([^"]+)"', page)
            if m:
                content = self._clean(m.group(1))
            ci = page.find('categoriesWrapper')
            if ci >= 0:
                cats = [self._clean(x) for x in re.findall(
                    r'<a[^>]+href="(?:/video\?c=\d+|/categories/[^"]+)"[^>]*>([^<]+)</a>',
                    page[ci:ci + 4000])]
                cats = [c for c in cats if c]
                if cats:
                    type_name = cats[0]
                    if len(cats) > 1:
                        content = (content + '\n分类：' + ' / '.join(cats)).strip()
            streams = self._streams(page)
            if streams:
                self._play_cache[vkey] = (time.time(), streams)
        except Exception:
            pass
        if streams:
            lines = '$$$'.join((q + 'P') if q else 'HLS' for q, _ in streams)
            episodes = '$$$'.join('播放$' + vkey for _ in streams)
        else:
            lines = 'HLS'
            episodes = '播放$' + vkey
        vod = {
            'vod_id': vkey,
            'vod_name': title,
            'vod_pic': pic,
            'type_name': type_name,
            'vod_year': '',
            'vod_area': '',
            'vod_remarks': meta.get('vod_remarks') or '',
            'vod_actor': actor,
            'vod_director': '',
            'vod_content': content,
            'vod_play_from': lines,
            'vod_play_url': episodes,
        }
        return {'list': [vod]}

    def playerContent(self, flag, id, vipFlags=None):
        vkey = self._viewkey(id)
        url = self._detail_url(id)
        header = {'User-Agent': self._ua, 'Referer': url}
        streams = self._fetch_streams(vkey)
        if streams:
            want = re.search(r'\d+', str(flag or ''))
            chosen = ''
            if want:
                for q, u in streams:
                    if q == want.group(0):
                        chosen = u
                        break
            if not chosen:
                chosen = streams[0][1]
            return {'parse': 0, 'jx': 0, 'playUrl': '', 'url': chosen, 'header': header, 'format': 'application/x-mpegURL' if '.m3u8' in str(chosen) else 'video/mp4'}
        return {'parse': 1, 'jx': 0, 'playUrl': '', 'url': url, 'header': header, 'format': 'application/x-mpegURL' if '.m3u8' in str(url) else 'video/mp4'}

    # ------------------------------------------------------------ 壳子杂项
    def isVideoFormat(self, url):
        return bool(re.search(r'\.(m3u8|mp4)(\?|$)', str(url or '')))

    def manualVideoCheck(self):
        return False

    def getDependence(self):
        return []

    def action(self, action):
        return {}

    def destroy(self):
        return None

    def localProxy(self, param):
        return [404, 'text/plain', b'Not Found', {}]


# ---- 首屏快照：栏目秒出，后台预热首页列表 ----
_SNAP_B64 = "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"
_OrigSpider = Spider


class Spider(_OrigSpider):
    def homeContent(self, filter=None):
        # 不再后台预热：预热会抓首页+/categories 两张大页，与用户点分类抢带宽
        try:
            snap = json.loads(zlib.decompress(base64.b64decode(_SNAP_B64)).decode())
            classes = [c for c in snap.get("class", []) if not BAD.search(str(c.get("type_name") or ""))]
            lst = [v for v in snap.get("list", []) if not BAD.search(str(v.get("vod_name") or ""))]
            return {"class": classes, "filters": snap.get("filters", {}), "list": lst}
        except Exception:
            return super().homeContent(filter)
