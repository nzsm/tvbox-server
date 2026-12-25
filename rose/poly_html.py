# -*- coding: utf-8 -*-
"""poly_html —— 通用「HTML 抓取站 + 多域名轮询」模板（纯标准库）

给原本用 csp_XBPQ（type:3 + 选择器）的站加一层域名轮询：
规则原样保留，只是把"写死一个域名"换成"一组候选域名，谁通用谁"。

ext 写法：
{
  "candidates": ["http://www.xxx.com", "http://m.xxx.com"],
  "base": "http://www.xxx.com",          // 规则里的旧域名，换域时按它替换
  "rule": { ...原 csp_XBPQ 的字段，原样贴进来... }
}

支持的 XBPQ 字段：主页url 分类 分类url 请求头 二次截取 数组 标题 图片 副标题 链接
搜索url 搜索二次截取 搜索数组 搜索标题 搜索图片 搜索副标题 搜索链接 搜索模式 搜索后缀
简介 播放数组 播放列表 播放链接 播放标题 线路数组 线路标题 跳转播放链接 直接播放

行为：init 并行探测候选域名 → 锁定可用的；之后每次请求失败自动换下一个；
全挂返回空列表，不抛异常、不弹提示。
"""
import json
import re
import threading
import time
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


UA_MOBILE = ('Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) '
             'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 '
             'Mobile/15E148 Safari/604.1')


class Spider(SpiderBase):
    def __init__(self):
        super(Spider, self).__init__()
        self.rule = {}
        self.candidates = []
        self.base = ''
        self.host = ''
        self.ua = UA_MOBILE

    def getName(self):
        return 'poly_html'

    def isVideoFormat(self, url):
        return any(x in (url or '').lower() for x in ('.m3u8', '.mp4', '.flv', '.mkv'))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    def init(self, extend=''):
        cfg = extend if isinstance(extend, dict) else {}
        if isinstance(extend, str) and extend.strip():
            try:
                cfg = json.loads(extend)
            except Exception:
                cfg = {}
        self.rule = cfg.get('rule') or {}
        self.candidates = [str(x).strip().rstrip('/') for x in (cfg.get('candidates') or []) if str(x).strip()]
        self.base = (cfg.get('base') or self.rule.get('主页url') or '').rstrip('/')
        hd = self.rule.get('请求头') or ''
        if isinstance(hd, dict):
            hd = hd.get('User-Agent') or ''
        m = re.search(r'User-Agent\$([^$\n]+)', str(hd))
        if m and 'MOBILE_UA' not in m.group(1):
            self.ua = m.group(1).strip()
        if not self.candidates and self.base:
            self.candidates = [self.base]
        self.host = self._pick() or (self.candidates[0] if self.candidates else self.base)

    # ---------- 网络 ----------
    def _get(self, url, timeout=10):
        req = urllib.request.Request(url, headers={
            'User-Agent': self.ua,
            'Accept': 'text/html,application/xhtml+xml,*/*',
            'Accept-Language': 'zh-CN,zh;q=0.9',
        })
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(1200000)
        try:
            txt = body.decode('utf-8')
        except Exception:
            txt = body.decode('gbk', 'ignore')
        return r.geturl() or url, txt

    def _rewrite(self, url):
        """把规则里的旧域名换成本次选中的域名"""
        url = (url or '').strip()
        if not url:
            return ''
        if self.base and self.host and self.base != self.host and self.base in url:
            return url.replace(self.base, self.host)
        return url

    def _probe(self, base):
        try:
            _, txt = self._get(base + '/', timeout=8)
            if len(txt) < 3000:
                return False
            low = txt[:400].lower()
            return 'upstream connect error' not in low
        except Exception:
            return False

    def _pick(self):
        res, lock = {}, threading.Lock()

        def go(i, b):
            if self._probe(b):
                with lock:
                    res[i] = b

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
            return res[min(res)] if res else ''

    def _fetch(self, url):
        """按候选顺序尝试，失败自动换域名；返回 (final_url, html)"""
        tried = 0
        for base in [self.host] + [c for c in self.candidates if c != self.host]:
            if not base:
                continue
            u = url
            if self.host and base != self.host:
                u = u.replace(self.host, base)
            tried += 1
            try:
                final, txt = self._get(u, timeout=12)
                if txt and len(txt) > 200:
                    if base != self.host:
                        self.host = base
                        self.log('切到 %s' % base)
                    return final, txt
            except Exception:
                continue
        return url, ''

    # ---------- 切片 ----------
    @staticmethod
    def _find(s, pre):
        if '*' in pre:
            pat = re.escape(pre).replace(r'\*', '.*?')
            m = re.search(pat, s, re.S)
            return (m.start(), m.end()) if m else (-1, -1)
        i = s.find(pre)
        return (i, i + len(pre)) if i >= 0 else (-1, -1)

    def cut(self, s, pat, default=''):
        """XBPQ 的 '前&&后' 语法"""
        if not s or not pat or '&&' not in str(pat):
            return default
        pre, _, post = str(pat).partition('&&')
        a, b = self._find(s, pre)
        if a < 0:
            return default
        rest = s[b:]
        if not post:
            return rest
        c, _d = self._find(rest, post)
        return rest[:c] if c >= 0 else default

    def cut_all(self, s, pat):
        """数组：'前&&后' 循环取出每一项"""
        out = []
        if not s or not pat or '&&' not in str(pat):
            return out
        pre, _, post = str(pat).partition('&&')
        pos = 0
        guard = 0
        while guard < 400:
            guard += 1
            a, b = self._find(s[pos:], pre)
            if a < 0:
                break
            start = pos + b
            if post:
                c, _d = self._find(s[start:], post)
                if c < 0:
                    break
                out.append(s[start:start + c])
                pos = start + c + len(post)
            else:
                out.append(s[start:])
                break
        return out

    @staticmethod
    def _abs(base_url, href):
        href = (href or '').strip()
        if not href:
            return ''
        return urllib.parse.urljoin(base_url, href)

    def _parse_list(self, html, page_url, rule, prefix=''):
        arr = rule.get(prefix + '数组') or rule.get('数组')
        if not arr:
            return []
        block = html
        sec = rule.get(prefix + '二次截取') or ''
        if sec:
            piece = self.cut(html, sec)
            if piece:
                block = piece
        items = []
        for it in self.cut_all(block, arr):
            name = self.cut(it, rule.get(prefix + '标题') or rule.get('标题'))
            pic = self.cut(it, rule.get(prefix + '图片') or rule.get('图片'))
            link = self.cut(it, rule.get(prefix + '链接') or rule.get('链接'))
            note = self.cut(it, rule.get(prefix + '副标题') or rule.get('副标题'))
            if not name or not link:
                continue
            items.append({
                'vod_id': self._abs(page_url, link),
                'vod_name': self._clean(name),
                'vod_pic': self._abs(page_url, pic),
                'vod_remarks': self._clean(note),
            })
        return items

    @staticmethod
    def _clean(t):
        t = re.sub(r'<[^>]+>', '', t or '')
        return t.replace('&nbsp;', ' ').replace('&amp;', '&').strip()

    # ---------- 接口 ----------
    def _classes(self):
        raw = self.rule.get('分类') or ''
        out = []
        for part in re.split(r'[#\n]', raw):
            part = part.strip()
            if not part:
                continue
            if '$' in part:
                nm, tid = part.split('$', 1)
                out.append({'type_id': str(tid).strip(), 'type_name': nm.strip()})
            elif '&' in part:
                nm, tid = part.split('&', 1)
                out.append({'type_id': str(tid).strip(), 'type_name': nm.strip()})
        return out

    def homeContent(self, filter=False):
        return {'class': self._classes()}

    def homeVideoContent(self):
        url = self._rewrite(self.rule.get('主页url') or (self.host + '/'))
        final, html = self._fetch(url)
        if not html:
            return {'list': []}
        return {'list': self._parse_list(html, final, self.rule)[:20]}

    def categoryContent(self, tid, pg, filter=False, extend=None):
        tpl = self.rule.get('分类url') or ''
        if not tpl:
            return {'page': int(pg or 1), 'pagecount': int(pg or 1), 'limit': 0, 'total': 0, 'list': []}
        url = tpl
        for k, v in (('{cateId}', str(tid)), ('{catePg}', str(pg or 1)),
                     ('{area}', ''), ('{by}', ''), ('{class}', ''),
                     ('{lang}', ''), ('{letter}', ''), ('{year}', '')):
            url = url.replace(k, v)
        url = self._rewrite(url)
        final, html = self._fetch(url)
        lst = self._parse_list(html, final, self.rule) if html else []
        p = int(pg or 1)
        return {'page': p, 'pagecount': p + 1 if len(lst) >= 15 else p,
                'limit': len(lst), 'total': len(lst), 'list': lst}

    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, (list, tuple)) else ids
        url = self._rewrite(str(vid))
        final, html = self._fetch(url)
        if not html:
            return {'list': []}
        name = self.cut(html, self.rule.get('详情标题') or '<h1&&</h1>')
        if '>' in name:
            name = name.rsplit('>', 1)[-1]
        if not name:
            m = re.search(r'<title>([^<|]+)', html)
            name = m.group(1) if m else ''
        desc = self.cut(html, self.rule.get('简介') or '')
        pic = self.cut(html, self.rule.get('详情图片') or '')
        play_from, play_url = self._parse_play(html, final)
        out = {
            'vod_id': vid,
            'vod_name': self._clean(name),
            'vod_pic': self._abs(final, pic),
            'vod_remarks': '',
            'vod_content': self._clean(desc)[:500],
            'vod_play_from': '$$$'.join(play_from) or '线路1',
            'vod_play_url': '$$$'.join(play_url),
        }
        return {'list': [out]}

    def _parse_play(self, html, page_url):
        r = self.rule
        if r.get('直接播放'):
            u = self.cut(html, r.get('跳转播放链接') or '')
            if not u:
                m = re.search(r'https?://[^\s"\'<>]+?\.m3u8[^\s"\'<>]*', html)
                u = m.group(0) if m else ''
            return ['线路1'], [('正片$' + self._abs(page_url, u)).replace('$/', '$')] if u else []

        block = html
        if r.get('播放数组'):
            piece = self.cut(html, r.get('播放数组'))
            if piece:
                block = piece
        if not r.get('播放列表'):
            m = re.search(r'https?://[^\s"\'<>]+?\.m3u8[^\s"\'<>]*', html)
            return ['线路1'], [('正片$' + m.group(0))] if m else []
        eps = []
        for it in self.cut_all(block, r.get('播放列表')):
            title = self._clean(self.cut(it, r.get('播放标题') or '>&&<')) or ('第%d集' % (len(eps) + 1))
            link = self.cut(it, r.get('播放链接') or 'href="&&"')
            if not link:
                continue
            eps.append('%s$%s' % (title, self._abs(page_url, link)))
        return ['线路1'], ['#'.join(eps)] if eps else []

    def searchContent(self, key, quick=False, pg='1'):
        tpl = self.rule.get('搜索url') or ''
        if not tpl:
            return {'list': []}
        url = (tpl.replace('{wd}', urllib.parse.quote(key or ''))
                  .replace('{pg}', str(pg or 1))
                  .replace('{cateId}', '').replace('{catePg}', str(pg or 1)))
        sfx = self.rule.get('搜索后缀') or ''
        if sfx and not url.endswith(sfx):
            url = url + sfx
        url = self._rewrite(url)
        final, html = self._fetch(url)
        if not html:
            return {'list': []}
        return {'list': self._parse_list(html, final, self.rule, prefix='搜索')}

    def playerContent(self, flag, id, vipFlags=None):
        url = self._rewrite(str(id or ''))
        if self.isVideoFormat(url):
            return {'parse': 0, 'url': url,
                    'header': {'User-Agent': self.ua, 'Referer': (self.host or '') + '/'}}
        # 播放页：进页面取真实地址
        try:
            final, html = self._fetch(url)
            u = self.cut(html, self.rule.get('跳转播放链接') or '')
            if not u:
                m = re.search(r'(?:url|source)\s*[:=]\s*["\'](https?://[^"\']+?\.(?:m3u8|mp4)[^"\']*)', html)
                u = m.group(1) if m else ''
            if u:
                u = u.replace('\\/', '/').replace('\\u002F', '/')
                if u.startswith('//'):
                    u = 'https:' + u
                elif u.startswith('/'):
                    u = urllib.parse.urljoin(final, u)
                return {'parse': 0, 'url': u,
                        'header': {'User-Agent': self.ua, 'Referer': final}}
        except Exception:
            pass
        return {'parse': 1, 'url': url,
                'header': {'User-Agent': self.ua, 'Referer': (self.host or '') + '/'}}

    def localProxy(self, param):
        return None