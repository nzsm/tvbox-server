# -*- coding: utf-8 -*-
# 🌈 Love 
# LOCAL-PATCH: keep-manual v1 —— 本文件为本地手工维护的影视接口，
# rose_sync.py 检测到此标记会跳过上游覆盖，同步时不会被还原或替换。
import json
import random
import re
import sys
import threading
import time
from base64 import b64decode, b64encode
from urllib.parse import urlparse, quote

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
from pyquery import PyQuery as pq
sys.path.append('..')
from base.spider import Spider


class Spider(Spider):

    def init(self, extend=""):
        try:self.proxies = json.loads(extend)
        except:self.proxies = {}
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'Connection': 'keep-alive',
            'Cache-Control': 'no-cache',
        }
        # Use working dynamic URLs directly
        self.host = self.get_working_host()
        self.headers.update({'Origin': self.host, 'Referer': f"{self.host}/"})
        self.log(f"使用站点: {self.host}")
        print(f"使用站点: {self.host}")
        pass

    def getName(self):
        return "🌈 51吸瓜"

    def isVideoFormat(self, url):
        # Treat direct media formats as playable without parsing
        return any(ext in (url or '') for ext in ['.m3u8', '.mp4', '.ts'])

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    def homeContent(self, filter):
        try:
            response = self._get(self.host)
            if response is None:
                return {'class': [], 'list': []}
                
            data = self.getpq(response.text)
            result = {}
            classes = []
            
            # Try to get categories from different possible locations
            category_selectors = [
                '.category-list ul li',
                '.nav-menu li',
                '.menu li',
                'nav ul li'
            ]
            
            for selector in category_selectors:
                for k in data(selector).items():
                    link = k('a')
                    href = (link.attr('href') or '').strip()
                    name = (link.text() or '').strip()
                    # Skip placeholder or invalid entries
                    if not href or href == '#' or not name:
                        continue
                    classes.append({
                        'type_name': name,
                        'type_id': href
                    })
                if classes:
                    break

            # 清洗：只留站内内容分类（/category/ 路径）与首页
            # 原 nav 里混了 30+ 条广告外链（51成人导航/APP/裸聊…）和子菜单拼接的重复项
            if classes:
                # 同一 href 会因父菜单把子菜单文字拼进来而出现长名版本，取最短的那个
                best, order = {}, []
                for c in classes:
                    href, name = c['type_id'], c['type_name']
                    if href != '/' and not href.startswith('/category/'):
                        continue
                    if len(name) > 12:
                        continue
                    if href not in best:
                        best[href] = c; order.append(href)
                    elif len(name) < len(best[href]['type_name']):
                        best[href] = c
                clean = [best[h] for h in order]
                if len(clean) > 1:
                    classes = clean

            # If no categories found, create some default ones
            if not classes:
                classes = [
                    {'type_name': '首页', 'type_id': '/'},
                    {'type_name': '最新', 'type_id': '/latest/'},
                    {'type_name': '热门', 'type_id': '/hot/'}
                ]
            
            result['class'] = classes
            result['list'] = self.getlist(data('#index article a'))
            return result
            
        except Exception as e:
            print(f"homeContent error: {e}")
            return {'class': [], 'list': []}

    def homeVideoContent(self):
        try:
            response = self._get(self.host)
            if response is None:
                return {'list': []}
            data = self.getpq(response.text)
            return {'list': self.getlist(data('#index article a, #archive article a'))}
        except Exception as e:
            print(f"homeVideoContent error: {e}")
            return {'list': []}

    def _get(self, url, retries=2, timeout=15):
        """带重试的 GET：站点会间歇 5xx/超时（实测详情连续 5 条约 1 条失败）"""
        for i in range(retries):
            try:
                r = requests.get(url, headers=self.headers, proxies=self.proxies, timeout=timeout)
                if r.status_code == 200:
                    return r
            except Exception:
                pass
            if i + 1 < retries:
                time.sleep(0.4)
        return None

    def categoryContent(self, tid, pg, filter, extend):
        try:
            if '@folder' in tid:
                fid = tid.replace('@folder', '')
                videos = self.getfod(fid)
            else:
                # Build URL properly
                if tid.startswith('/'):
                    if pg and str(pg) != '1':
                        # 分类页翻页是 /category/xxx/2/，拼成 /category/xxx/page/2/ 会 410 Gone；
                        # 首页翻页才是 /page/2/
                        if tid.startswith('/category/'):
                            url = f"{self.host}{tid.rstrip('/')}/{pg}/"
                        else:
                            url = f"{self.host}{tid}page/{pg}/"
                    else:
                        url = f"{self.host}{tid}"
                else:
                    url = f"{self.host}/{tid}"
                    
                response = self._get(url)
                if response is None:
                    return {'list': [], 'page': pg, 'pagecount': 1, 'limit': 90, 'total': 0}
                    
                data = self.getpq(response.text)
                videos = self.getlist(data('#archive article a, #index article a'), tid)
                
            result = {}
            result['list'] = videos
            result['page'] = pg
            if '@folder' in tid:
                result['pagecount'] = 1
            else:
                try:
                    cur = int(pg)
                except Exception:
                    cur = 1
                # 凑满一页才认为有下一页，避免 99999 让客户端无限往下拉
                result['pagecount'] = cur + 1 if len(videos) >= 10 else cur
            result['limit'] = 90
            result['total'] = 999999
            return result
            
        except Exception as e:
            print(f"categoryContent error: {e}")
            return {'list': [], 'page': pg, 'pagecount': 1, 'limit': 90, 'total': 0}

    def detailContent(self, ids):
        try:
            url = f"{self.host}{ids[0]}" if not ids[0].startswith('http') else ids[0]
            response = self._get(url)
            
            if response is None:
                # 不能把网页地址当播放地址，播放器会拿它去嗅探，一直转圈
                return {'list': [{'vod_play_from': '51吸瓜', 'vod_play_url': '', 'vod_remarks': '页面加载失败，请重试'}]}
                
            data = self.getpq(response.text)
            vod = {'vod_play_from': '51吸瓜'}
            
            # Get content/description
            try:
                clist = []
                if data('.tags .keywords a'):
                    for k in data('.tags .keywords a').items():
                        title = k.text()
                        href = k.attr('href')
                        if title and href:
                            clist.append('[a=cr:' + json.dumps({'id': href, 'name': title}) + '/]' + title + '[/a]')
                vod['vod_content'] = ' '.join(clist) if clist else data('.post-title').text()
            except:
                vod['vod_content'] = data('.post-title').text() or '51吸瓜视频'
            
            # Get video URLs (build episode list when multiple players exist)
            try:
                plist = []
                used_names = set()
                if data('.dplayer'):
                    for c, k in enumerate(data('.dplayer').items(), start=1):
                        config_attr = k.attr('data-config')
                        if config_attr:
                            try:
                                config = json.loads(config_attr)
                                video_url = config.get('video', {}).get('url', '')
                                # Determine a readable episode name from nearby headings if present
                                ep_name = ''
                                try:
                                    parent = k.parents().eq(0)
                                    # search up to a few ancestors for a heading text
                                    for _ in range(3):
                                        if not parent: break
                                        heading = parent.find('h2, h3, h4').eq(0).text() or ''
                                        heading = heading.strip()
                                        if heading:
                                            ep_name = heading
                                            break
                                        parent = parent.parents().eq(0)
                                except Exception:
                                    ep_name = ''
                                base_name = ep_name if ep_name else f"视频{c}"
                                name = base_name
                                count = 2
                                # Ensure the name is unique
                                while name in used_names:
                                    name = f"{base_name} {count}"
                                    count += 1
                                used_names.add(name)
                                if video_url:
                                    self.log(f"解析到视频: {name} -> {video_url}")
                                    print(f"解析到视频: {name} -> {video_url}")
                                    plist.append(f"{name}${video_url}")
                            except:
                                continue
                
                if plist:
                    self.log(f"拼装播放列表，共{len(plist)}个")
                    print(f"拼装播放列表，共{len(plist)}个")
                    vod['vod_play_url'] = '#'.join(plist)
                else:
                    vod['vod_play_url'] = ''
                    vod['vod_remarks'] = '源站无视频，可能是图文贴'
                    
            except Exception as e:
                vod['vod_play_url'] = ''
                vod['vod_remarks'] = '解析失败，请重试'
                
            return {'list': [vod]}
            
        except Exception as e:
            print(f"detailContent error: {e}")
            return {'list': [{'vod_play_from': '51吸瓜', 'vod_play_url': '', 'vod_remarks': '详情页加载失败，请重试'}]}

    def searchContent(self, key, quick, pg="1"):
        try:
            q = quote(str(key), safe='')
            url = f"{self.host}/search/{q}/{pg}" if str(pg) != "1" else f"{self.host}/search/{q}/"
            response = self._get(url)
            
            if response is None:
                return {'list': [], 'page': pg}
                
            data = self.getpq(response.text)
            videos = self.getlist(data('#archive article a, #index article a'))
            return {'list': videos, 'page': pg}
            
        except Exception as e:
            print(f"searchContent error: {e}")
            return {'list': [], 'page': pg}

    def playerContent(self, flag, id, vipFlags):
        url = id
        p = 1
        if self.isVideoFormat(url):
            # m3u8/mp4 direct play; when using proxy setting, wrap to proxy for m3u8
            if '.m3u8' in url:
                url = self.proxy(url)
            p = 0
        self.log(f"播放请求: parse={p}, url={url}")
        print(f"播放请求: parse={p}, url={url}")
        return {'parse': p, 'url': url, 'header': self.headers}

    def localProxy(self, param):
        if param.get('type') == 'img':
            try:
                res = requests.get(param.get('url', ''), headers=self.headers,
                                   proxies=self.proxies, timeout=8)
                if res.status_code != 200 or len(res.content) < 64:
                    return [502, 'text/plain; charset=utf-8', b'']
                return [200, 'image/jpeg', self.aesimg(res.content)]
            except Exception:
                # 源图挂了或返回的不是加密图，别让异常冒到客户端
                return [502, 'text/plain; charset=utf-8', b'']
        elif param.get('type') == 'm3u8':return self.m3Proxy(param['url'])
        else:return self.tsProxy(param['url'])

    def proxy(self, data, type='m3u8'):
        if data and len(self.proxies):return f"{self.getProxyUrl()}&url={self.e64(data)}&type={type}"
        else:return data

    def m3Proxy(self, url):
        url=self.d64(url)
        ydata = requests.get(url, headers=self.headers, proxies=self.proxies, allow_redirects=False, timeout=15)
        data = ydata.content.decode('utf-8')
        if ydata.headers.get('Location'):
            url = ydata.headers['Location']
            data = requests.get(url, headers=self.headers, proxies=self.proxies, timeout=15).content.decode('utf-8')
        lines = data.strip().split('\n')
        last_r = url[:url.rfind('/')]
        parsed_url = urlparse(url)
        durl = parsed_url.scheme + "://" + parsed_url.netloc
        iskey=True
        for index, string in enumerate(lines):
            if iskey and 'URI' in string:
                pattern = r'URI="([^"]*)"'
                match = re.search(pattern, string)
                if match:
                    lines[index] = re.sub(pattern, f'URI="{self.proxy(match.group(1), "mkey")}"', string)
                    iskey=False
                    continue
            if '#EXT' not in string:
                if 'http' not in string:
                    domain = last_r if string.count('/') < 2 else durl
                    string = domain + ('' if string.startswith('/') else '/') + string
                lines[index] = self.proxy(string, string.split('.')[-1].split('?')[0])
        data = '\n'.join(lines)
        return [200, "application/vnd.apple.mpegurl", data]

    def tsProxy(self, url):
        url = self.d64(url)
        data = requests.get(url, headers=self.headers, proxies=self.proxies, timeout=20)
        return [200, data.headers.get('Content-Type', 'video/mp2t'), data.content]

    def e64(self, text):
        try:
            text_bytes = text.encode('utf-8')
            encoded_bytes = b64encode(text_bytes)
            return encoded_bytes.decode('utf-8')
        except Exception as e:
            print(f"Base64编码错误: {str(e)}")
            return ""

    def d64(self, encoded_text):
        try:
            encoded_bytes = encoded_text.encode('utf-8')
            decoded_bytes = b64decode(encoded_bytes)
            return decoded_bytes.decode('utf-8')
        except Exception as e:
            print(f"Base64解码错误: {str(e)}")
            return ""

    def get_working_host(self):
        """Get working host from known dynamic URLs"""
        # Known working URLs from the dynamic gateway
        dynamic_urls = [
            'https://fxvcdtqpvl.ncizyeed.cc', # 51cgf39 入口页当前公布的内容站（12-25 实测 200 / #index 46 条）
            'https://51cgf39.com',            # 永久域名（现只返回跳转壳，留作入口）
            'https://chigua.com',             # 国内域名
            'https://wolcli.rqufbdgw.cc',     # 入口页公布的动态域名（实测 0.5s 可用）
            'https://byrtojl.ijobvgbou.cc',   # 同一份内容，实测 5s 较慢，作备份
            'https://artist.vgwtswi.xyz',     # 原版内置
            'https://ability.vgwtswi.xyz',
            'https://am.vgwtswi.xyz',
            'https://51cg1.com'
        ]
        
        # 动态域名会间歇性 503 / 超时（实测同一域名连测三次：超时、200、200），
        # 串行探测一次抖动就要等满 6s，8 个候选能把 init 拖到 20s+。
        # 改为并行探测，全部候选同时发出，9s 内按优先级取最快可用的那个。
        results = {}
        lock = threading.Lock()

        def _probe(idx, url):
            try:
                r = requests.get(url, headers=self.headers, proxies=self.proxies, timeout=8)
                if r.status_code != 200 or len(r.content) < 2000:
                    return  # 非 200 或跳转壳页
                if len(self.getpq(r.text)('#index article a')) > 0:
                    with lock:
                        results[idx] = url
            except Exception:
                pass

        threads = [threading.Thread(target=_probe, args=(i, u), daemon=True)
                   for i, u in enumerate(dynamic_urls)]
        for t in threads:
            t.start()
        # 一有结果就再收 0.6s（让更靠前的候选有机会返回），然后立即返回，不等慢线程
        deadline = time.time() + 9
        while time.time() < deadline:
            if results:
                time.sleep(0.6)
                break
            time.sleep(0.1)

        if results:
            host = results[min(results)]  # 仍按 dynamic_urls 的顺序优先
            self.log(f"选用可用站点: {host}")
            print(f"选用可用站点: {host}")
            return host

        # 全部探测失败时不要回退到 51cgf39.com / chigua.com——
        # 前者是 307 字节的 JS 跳转壳、后者源站已挂，回退过去只会得到空列表。
        # 退到第一个真实站点域名，后续请求还有机会成功。
        shells = ('51cgf39.com', 'chigua.com')
        real = [u for u in dynamic_urls if not any(x in u for x in shells)]
        fallback = real[0] if real else dynamic_urls[0]
        self.log(f"未检测到可用站点，回退: {fallback}")
        print(f"未检测到可用站点，回退: {fallback}")
        return fallback


    def getlist(self, data, tid=''):
        videos = []
        l = '/mrdg' in tid
        for k in data.items():
            a = k.attr('href')
            b = k('h2').text()
            # Some pages might not include datePublished; use a fallback
            c = k('span[itemprop="datePublished"]').text() or k('.post-meta, .entry-meta, time').text()
            if a and b:
                videos.append({
                    'vod_id': f"{a}{'@folder' if l else ''}",
                    'vod_name': b.replace('\n', ' '),
                    'vod_pic': self.getimg(k('script').text()) or self.getbg(k),
                    'vod_remarks': c or '',
                    'vod_tag': 'folder' if l else '',
                    'style': {"type": "rect", "ratio": 1.33}
                })
        return videos

    def getfod(self, id):
        url = f"{self.host}{id}"
        resp = requests.get(url, headers=self.headers, proxies=self.proxies, timeout=15)
        if resp.status_code != 200:
            return []
        data = self.getpq(resp.text)
        vdata=data('.post-content[itemprop="articleBody"]')
        r=['.txt-apps','.line','blockquote','.tags','.content-tabs']
        for i in r:vdata.remove(i)
        p=vdata('p')
        videos=[]
        for i,x in enumerate(vdata('h2').items()):
            c=i*2
            videos.append({
                'vod_id': p.eq(c)('a').attr('href'),
                'vod_name': p.eq(c).text(),
                'vod_pic': f"{self.getProxyUrl()}&url={p.eq(c+1)('img').attr('data-xkrkllgl')}&type=img",
                'vod_remarks':x.text()
                })
        return videos

    def getbg(self, k):
        """新模板封面：<div class="blog-background" x-bg-loader-url="https://pic.../xxx.jpeg">
        站点会在 x-/z- 等单字母前缀之间轮换该属性名（实测首页 x 和 z 各占一半），故用通配匹配"""
        html = k.html() or ''
        m = re.search(r'[a-z]-bg-loader-url=["\']([^"\']+)', html)
        if m:
            return f"{self.getProxyUrl()}&url={m.group(1)}&type=img"
        return ''

    def getimg(self, text):
        match = re.search(r"loadBannerDirect\('([^']+)'", text)
        if match:
            url = match.group(1)
            return f"{self.getProxyUrl()}&url={url}&type=img"
        else:
            return ''

    def aesimg(self, word):
        key = b'f5d965df75336270'
        iv = b'97b60394abc2fbe1'
        cipher = AES.new(key, AES.MODE_CBC, iv)
        decrypted = unpad(cipher.decrypt(word), AES.block_size)
        return decrypted

    def getpq(self, data):
        try:
            return pq(data)
        except Exception as e:
            print(f"{str(e)}")
            return pq(data.encode('utf-8'))
