#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 蜂蜜影视（FongMi TV）原生 Python 蜘蛛 - 57短剧 正式版 (V4.1 分类ID安全命名修复版)
# LOCAL-PATCH: domain-rotation v1 —— 本文件已本地改造（多域名轮询），
# rose_sync.py 检测到此标记会跳过上游覆盖，避免每天同步被还原。

import sys
import os
import re
import json
import base64
import html as html_lib
import urllib.request
import urllib.parse
from urllib.parse import urlparse, quote, unquote
import http.cookiejar
import gzip
import zlib
import ssl

try:
    from base.spider import Spider as SpiderBase
except ImportError:
    class SpiderBase(object):
        def getCache(self, key): return None
        def setCache(self, key, value): return "fail"
        def delCache(self, key): return "fail"

class Spider(SpiderBase):
    # ── 域名候选池 ──────────────────────────────────────────────
    # 按顺序尝试：前一个连不上，自动换下一个，成功就锁定。
    # 以后有新的可用域名，直接往对应列表里加一行即可，其它代码不用动。
    # 也可以在 ext 里传 {"site_candidates":[...]} / {"cg_candidates":[...]} 覆盖。
    SITE_CANDIDATES = [
        "https://57duanju.org",
        "https://57duanju.com",
        "https://57duanju.net",
    ]
    CG_CANDIDATES = [
        "https://57cg4.com",
        "https://57cg6.com",
        "https://57cg9.com",
        "https://57cg8.com",
    ]

    def __init__(self):
        super(Spider, self).__init__()
        self.siteCandidates = list(self.SITE_CANDIDATES)
        self.cgCandidates = list(self.CG_CANDIDATES)
        self.siteUrl = self.siteCandidates[0]
        self.cgUrl = self.cgCandidates[0]
        self.imgReferer = self.cgUrl + "/"
        self.tgGroup = "https://rose.tvdog.top"
        self.brandActor = "玫瑰电视狗"
        self.brandDirector = "玫瑰电视狗"
        self._ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        self.options = {}

        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE

        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cj),
            urllib.request.HTTPSHandler(context=self.ctx)
        )

    def init(self, extend=""):
        if isinstance(extend, dict):
            self.options = extend
        elif extend:
            try:
                self.options = json.loads(extend)
            except Exception:
                self.options = {}

        # 允许在 ext 里临时指定候选域名，不改文件也能换：
        # {"site_candidates":[...], "cg_candidates":[...]}
        if isinstance(self.options, dict):
            for key, attr in (("site_candidates", "siteCandidates"),
                              ("cg_candidates", "cgCandidates")):
                val = self.options.get(key)
                if isinstance(val, list) and val:
                    cleaned = [str(x).strip().rstrip("/") for x in val if str(x).strip()]
                    if cleaned:
                        setattr(self, attr, cleaned)
                        if attr == "siteCandidates":
                            self.siteUrl = cleaned[0]
                        else:
                            self.cgUrl = cleaned[0]
                            self.imgReferer = cleaned[0] + "/"
        return True

    def getName(self):
        return "57短剧"

    def isVideoFormat(self, url):
        low = (url or "").lower()
        return any(k in low for k in (".m3u8", ".mp4", ".flv", ".mkv", ".ts"))

    def manualVideoCheck(self):
        return False

    # ── 域名轮询辅助 ────────────────────────────────────────────
    def _netloc(self, url):
        try:
            return (urlparse(url).netloc or "").lower()
        except Exception:
            return ""

    def _group_of(self, url):
        """这个地址属于哪一组候选域名：site（主站）/ cg（资源站）/ None"""
        nl = self._netloc(url)
        if not nl:
            return None
        for b in self.siteCandidates:
            if self._netloc(b) == nl:
                return "site"
        for b in self.cgCandidates:
            if self._netloc(b) == nl:
                return "cg"
        return None

    def _with_base(self, url, base):
        """保留路径和参数，只把域名换成候选域名"""
        p = urlparse(url)
        nb = urlparse(base)
        q = ("?" + p.query) if p.query else ""
        return "%s://%s%s%s" % (nb.scheme, nb.netloc, p.path or "/", q)

    def _bases(self, group):
        return self.siteCandidates if group == "site" else self.cgCandidates

    def _cur_base(self, group):
        return self.siteUrl if group == "site" else self.cgUrl

    def _lock_base(self, group, base):
        """某个候选域名验证可用后，锁定为主域名"""
        if group == "site":
            self.siteUrl = base
        else:
            self.cgUrl = base
            self.imgReferer = base + "/"

    def _fetch(self, target_url, referer=""):
        if not target_url:
            return {"code": 0, "text": "", "bytes": b"", "err": "", "final_url": ""}
        if target_url.startswith("//"):
            target_url = "https:" + target_url
        elif target_url.startswith("/"):
            target_url = self.siteUrl + target_url

        # 属于候选池的地址：当前域名先试，失败按顺序换下一个
        group = self._group_of(target_url)
        if group:
            cur = self._cur_base(group)
            tries = [cur] + [b for b in self._bases(group)
                             if b.rstrip("/") != cur.rstrip("/")]
        else:
            tries = [None]

        last = None
        for base in tries:
            url = target_url if base is None else self._with_base(target_url, base)
            ref = referer
            if not ref and group == "cg" and base:
                ref = base + "/"
            res = self._fetch_once(url, ref)
            if res.get("code") in (200, 206) and len(res.get("text") or "") > 200:
                if base is not None:
                    self._lock_base(group, base)
                return res
            last = res

        return last or {"code": -1, "text": "", "bytes": b"",
                        "err": "all candidates failed", "final_url": target_url}

    def _fetch_once(self, target_url, referer=""):
        headers = {
            "User-Agent": self._ua,
            "Referer": referer if referer else self.imgReferer,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive"
        }

        # 单次请求不再重试：外层的候选域名轮询本身就是重试，
        # 这里再套 2 次会把单个域名的耗时翻倍（12s×2），三个候选串起来
        # 一次取数最坏 72 秒，APP 早就超时报"取不到信息"了。
        # 超时也从 12s 压到 6s，一个域名卡住就立刻换下一个。
        try:
            req = urllib.request.Request(target_url, headers=headers)
            with self.opener.open(req, timeout=6) as resp:
                code = resp.getcode()
                final_url = resp.geturl()
                raw = resp.read()
                enc = getattr(resp, "headers", {}).get("Content-Encoding", "")
                if raw.startswith(b"\x1f\x8b") or enc == "gzip":
                    raw = gzip.decompress(raw)
                elif enc == "deflate":
                    try:
                        raw = zlib.decompress(raw)
                    except Exception:
                        raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                try:
                    text = raw.decode("utf-8")
                except Exception:
                    text = raw.decode("latin1", errors="ignore")
                return {"code": code, "text": text, "bytes": raw, "err": "", "final_url": final_url}
        except Exception as e:
            return {"code": -1, "text": "", "bytes": b"", "err": str(e), "final_url": target_url}

    def _wrap_pic(self, pic_url):
        if not pic_url:
            return ""
        if pic_url.startswith("//"):
            pic_url = "https:" + pic_url
        elif pic_url.startswith("/"):
            pic_url = self.siteUrl + pic_url
        
        if "s.chigua.media" in pic_url and "@" not in pic_url:
            return "%s@Referer=%s@User-Agent=%s" % (pic_url, self.imgReferer, quote(self._ua))
        return pic_url

    def homeContent(self, filter):
        # 彻底规避 hot / video / root 等底层保留关键字
        classes = [
            {"type_name": "成人AI短剧", "type_id": "cat_aichengduanju"},
            {"type_name": "热门精选", "type_id": "cat_hot"},
            {"type_name": "今日吃瓜", "type_id": "cat_jrcg"},
            {"type_name": "每日大赛", "type_id": "cat_mrds"},
            {"type_name": "网红黑料", "type_id": "cat_wanghong"},
            {"type_name": "网黄合集", "type_id": "cat_video"},
            {"type_name": "出轨劈腿", "type_id": "cat_cheating"},
            {"type_name": "直播擦边", "type_id": "cat_live"},
            {"type_name": "社会事件", "type_id": "cat_society"},
            {"type_name": "明星八卦", "type_id": "cat_star"},
            {"type_name": "全部短剧", "type_id": "cat_all"}
        ]
        
        result = {"class": classes}
        
        if filter:
            sort_filter = [
                {
                    "key": "sort",
                    "name": "排序",
                    "value": [
                        {"n": "最新发布", "v": ""},
                        {"n": "全站最热", "v": "hot"},
                        {"n": "飙升热榜", "v": "trending"}
                    ]
                }
            ]
            filters_dict = {}
            for item in classes:
                filters_dict[item["type_id"]] = sort_filter
            result["filters"] = filters_dict
            
        return result

    def homeVideoContent(self):
        res = self.categoryContent("cat_aichengduanju", 1, False, {})
        return {"list": res.get("list", [])[:12]}

    def _parse_card_list(self, html_text):
        vod_list = []
        seen_ids = set()

        pattern_events = r'<a[^>]+href=["\'](?:https?://[^/]+)?/events/(\d+)/?["\'][^>]*>([\s\S]*?)</a>'
        matches = re.findall(pattern_events, html_text)

        if not matches:
            pattern_all = r'<a[^>]+href=["\'](?:https?://[^/]+)?/(?:events/)?(\d+)/?["\'][^>]*>([\s\S]*?)</a>'
            matches = re.findall(pattern_all, html_text)

        for event_id, inner in matches:
            if event_id in seen_ids or len(event_id) < 2:
                continue
            seen_ids.add(event_id)

            m_t = re.search(r'<h[23][^>]*>([\s\S]*?)</h[23]>', inner)
            if m_t:
                name = re.sub(r'<[^>]+>', '', m_t.group(1)).strip()
            else:
                raw_txt = re.sub(r'<[^>]+>', ' ', inner).strip()
                name = raw_txt[:40] if raw_txt else ("短剧/热点 %s" % event_id)

            pic = ""
            img_matches = re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', inner)
            for src_cand in img_matches:
                if not src_cand.endswith(".svg") and "logo" not in src_cand:
                    pic = src_cand.strip()
                    break

            final_pic = self._wrap_pic(pic)

            vod_list.append({
                "vod_id": event_id,
                "vod_name": name,
                "vod_pic": final_pic,
                "vod_remarks": "",
                "style": {"type": "rect", "ratio": 1.78}
            })

        return vod_list

    def categoryContent(self, tid, pg, filter, extend):
        del filter
        page = int(pg) if pg else 1
        raw_slug = str(tid).strip("/")

        # 去除命名保护前缀
        slug = raw_slug.replace("cat_", "")
        sort_val = extend.get("sort") if isinstance(extend, dict) else ""

        # 构建规范 URL 路由
        if slug == "all":
            base = self.siteUrl
            target_url = ("%s/page/%d/" % (base, page)) if page > 1 else ("%s/" % base)
        elif slug in ("aichengduanju", "hot"):
            base = self.siteUrl
            target_url = ("%s/%s/%d/" % (base, slug, page)) if page > 1 else ("%s/%s/" % (base, slug))
        else:
            base = self.cgUrl
            target_url = ("%s/%s/%d/" % (base, slug, page)) if page > 1 else ("%s/%s/" % (base, slug))

        if sort_val:
            target_url += ("&sort=%s" if "?" in target_url else "?sort=%s") % sort_val

        res = self._fetch(target_url)
        html_text = res.get("text", "")
        vod_list = self._parse_card_list(html_text)

        return {
            "page": page,
            "pagecount": page + 1 if len(vod_list) >= 10 else page,
            "limit": len(vod_list),
            "total": 9999,
            "list": vod_list
        }

    def detailContent(self, ids):
        raw_id = ids[0] if isinstance(ids, (list, tuple)) else str(ids)
        event_id = raw_id.strip("/")
        
        target_url = "%s/events/%s/" % (self.cgUrl, event_id)
        res = self._fetch(target_url)
        detail_html = res.get("text", "")
        if not detail_html or len(detail_html) < 500:
            target_url = "%s/events/%s/" % (self.siteUrl, event_id)
            res = self._fetch(target_url)
            detail_html = res.get("text", "")

        title = "AI短剧/热点 %s" % event_id
        cover = ""
        desc = "暂无详细介绍"

        m_title = re.search(r'<h1[^>]*>([\s\S]*?)</h1>', detail_html)
        if m_title:
            title = re.sub(r'<[^>]+>', '', m_title.group(1)).strip()

        m_desc = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)["\']', detail_html)
        if m_desc:
            desc = m_desc.group(1).strip()

        episodes = []
        
        # 1. 扫描所有 <video> 标签 (优先 data-hls-src，其次 src)
        v_blocks = re.findall(r'<video([^>]+)>', detail_html)
        for idx, attr in enumerate(v_blocks):
            m_hls = re.search(r'data-hls-src=["\']([^"\']+)["\']', attr)
            m_src = re.search(r'src=["\']([^"\']+)["\']', attr)
            stream_url = m_hls.group(1).strip() if m_hls else (m_src.group(1).strip() if m_src else "")
            
            if not cover:
                m_post = re.search(r'poster=["\']([^"\']+)["\']', attr)
                if m_post:
                    cover = m_post.group(1).strip()

            if stream_url:
                ep_name = "片段 %02d" % (len(episodes) + 1)
                episodes.append("%s$%s" % (ep_name, stream_url))

        # 2. 从 JSON-LD 或正则匹配全局 VideoObject
        if not episodes:
            m_schema = re.findall(r'<script\s+type=["\']application/ld\+json["\']>([\s\S]*?)</script>', detail_html)
            for s in m_schema:
                if '"VideoObject"' in s:
                    try:
                        data = json.loads(s)
                        v_list = data.get("video", [])
                        if isinstance(v_list, dict):
                            v_list = [v_list]
                        for idx, v_item in enumerate(v_list):
                            c_url = v_item.get("contentUrl", "")
                            if c_url:
                                ep_name = "第 %02d 集" % (len(episodes) + 1)
                                episodes.append("%s$%s" % (ep_name, c_url))
                                if not cover:
                                    cover = v_item.get("thumbnailUrl", "")
                    except Exception:
                        pass

        # 3. 正则兜底提取页面直链流
        if not episodes:
            all_media = re.findall(r'["\'](https?://[^"\'\s]+\.(?:m3u8|mp4)[^"\'\s]*)["\']', detail_html)
            seen_streams = set()
            for m_url in all_media:
                if m_url in seen_streams:
                    continue
                seen_streams.add(m_url)
                ep_name = "播放 %02d" % (len(episodes) + 1)
                episodes.append("%s$%s" % (ep_name, m_url))

        if not cover:
            m_pic = re.search(r'<meta property=["\']og:image["\'] content=["\']([^"\']+)["\']', detail_html)
            if m_pic:
                cover = m_pic.group(1).strip()

        full_desc = (
            "【🔥 官方网站: %s】\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "本贴为您解析到【%d】个现场视频片段，点击下方片段即可起播！\n\n%s"
        ) % (self.tgGroup, len(episodes), desc)

        # 无流时留空，绝对不能塞 http://127.0.0.1——播放器会拿它去嗅探，
        # 结果就是一直转圈、左上角报"页面不存在"、右上角 0Bps
        play_url = "#".join(episodes) if episodes else ""

        if episodes:
            remarks = "共 %d 个片段" % len(episodes)
        elif detail_html:
            remarks = "源站无视频，可能是图文贴"
        else:
            remarks = "取数据失败，请重试"

        return {
            "list": [{
                "vod_id": event_id,
                "vod_name": title,
                "vod_pic": self._wrap_pic(cover),
                "vod_actor": self.brandActor,
                "vod_director": self.brandDirector,
                "vod_remarks": remarks,
                "vod_content": full_desc,
                "vod_play_from": "电视狗在线播放",
                "vod_play_url": play_url
            }]
        }

    def playerContent(self, flag, id, vipFlags):
        raw_url = str(id).strip()
        headers = {
            "User-Agent": self._ua,
            "Referer": self.imgReferer,
            "Origin": self.imgReferer.rstrip("/")
        }

        return {
            "parse": 0,
            "playUrl": "",
            "url": raw_url,
            "header": headers
        }

    def searchContent(self, key, quick, pg="1"):
        del quick
        page = int(pg) if pg else 1
        search_url = "%s/search/?q=%s" % (self.siteUrl, quote(key))
        if page > 1:
            search_url += "&page=%d" % page

        res = self._fetch(search_url)
        html_text = res.get("text", "")
        vod_list = self._parse_card_list(html_text)

        return {
            "page": page,
            "pagecount": page + 1 if len(vod_list) >= 10 else page,
            "limit": len(vod_list),
            "total": 9999,
            "list": vod_list
        }

    def action(self, action):
        return {"msg": "ok"}

    def liveContent(self):
        return ""

    def localProxy(self, params):
        url = params.get("url", "")
        if not url:
            return [404, "text/plain; charset=utf-8", "Missing url parameter"]
        res = self._fetch(url, referer=self.imgReferer)
        code = res.get("code")
        if code not in (200, 206) or not res.get("bytes"):
            return [502, "text/plain; charset=utf-8", b""]
        return [code, "image/jpeg", res.get("bytes", b"")]

    def destroy(self):
        self.options = {}