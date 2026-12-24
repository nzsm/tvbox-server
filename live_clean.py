#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直播源自动清洗（保留源，只摘坏条目）

做的事：
  1. 把 rose.json 里每条直播源的上游 m3u 拉下来
  2. 摘掉「不是视频流」的条目（php / html / asp 中转页、空地址），其余原样保留
  3. 把清洗后的列表写进 live/src_N.m3u，rose.json 的 url 指向这份本地文件
  4. 状态记在 live_clean_state.json（本地文件 ↔ 上游地址），下次跑按上游重新清洗

以后新增任何直播源，只要它在 rose.json 的 lives 里，跑一遍就自动清洗。

用法：
  python3 live_clean.py            # 清洗并写盘
  python3 live_clean.py --dry-run  # 只看会摘掉多少条
"""
import json
import os
import re
import sys
import urllib.request

REPO = os.path.dirname(os.path.abspath(__file__))
OUT_CFG = os.path.join(REPO, 'rose.json')
STATE = os.path.join(REPO, 'live_clean_state.json')
LIVE_DIR = os.path.join(REPO, 'live')
# 频道关键词黑名单：一行一个关键词/频道名，# 开头是注释。命中即摘（源本身保留）
BLACKLIST = os.path.join(REPO, 'live_blacklist.txt')
UA = 'okhttp/3.15.0'

# 判定：这算不算「能直接播的视频流地址」
STREAM_SCHEMES = ('http://', 'https://', 'rtmp://', 'rtsp://', 'rtsps://', 'rtp://', 'udp://', 'p3p://', 'mitv://')
STREAM_EXT = ('.m3u8', '.m3u', '.flv', '.mp4', '.ts', '.mkv', '.mpd', '.f4v', '.mov', '.avi')
# 明确是网页/中转页的：出现这些就摘
WEBISH = ('.php', '.html', '.htm', '.asp', '.aspx', '.jsp', '.do', '.cgi')

dry = '--dry-run' in sys.argv


def load_blacklist():
    if not os.path.exists(BLACKLIST):
        return []
    out = []
    for l in open(BLACKLIST, encoding='utf-8'):
        t = l.strip()
        if t and not t.startswith('#'):
            out.append(t)
    return out


BLACK = load_blacklist()
hit_black = lambda name: next((k for k in BLACK if k and k in (name or '')), None)
log = lambda m: print('[live] %s' % m, flush=True)


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    for enc in ('utf-8', 'gbk', 'latin-1'):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode('utf-8', 'ignore')


def url_path(u):
    return re.sub(r'[?#].*$', '', u).lower()


def is_bad(url):
    """坏条目 = 不是视频流：网页/中转页、空地址"""
    u = (url or '').strip()
    if not u:
        return '空地址'
    if not u.lower().startswith(STREAM_SCHEMES):
        return '非流协议'
    p = url_path(u)
    for w in WEBISH:
        if p.endswith(w):
            return '网页/中转页(%s)' % w
    # 明确是流后缀 → 留；没有任何后缀但带 id= 之类的动态页，多数是转码中转，保留由播放器判
    return None


def split_blocks(text):
    """拆成 [头行..., (元信息行列表, 地址), ...]（m3u 格式）"""
    lines = [l.rstrip('\r') for l in text.splitlines()]
    head, items, cur = [], [], None
    for l in lines:
        s = l.strip()
        if not s:
            continue
        if s.startswith('#EXTM3U') and not items and not head:
            head.append(l)
            continue
        if s.startswith('#EXTINF'):
            if cur:
                items.append(cur)
            cur = [l]
        elif s.startswith('#'):
            if cur:
                cur.append(l)
            elif not items:
                head.append(l)
        else:
            if cur is None:
                continue  # 孤立地址，忽略
            cur.append(l)
            items.append(cur)
            cur = None
    if cur:
        items.append(cur)
    return head, items


def is_txt_list(text):
    """不是 m3u，而是「频道名,地址」或 #genre# 分组 的 txt/csv 列表"""
    if '#EXTINF' in text:
        return False
    for l in text.splitlines():
        s = l.strip()
        if not s or s.startswith('#'):
            continue
        if ',' in s and re.match(r'^(https?|rtmp|rtsp|rtp|udp)://', s.split(',', 1)[1].strip()):
            return True
    return False


def clean_txt(text):
    """清洗 txt 列表：保留分组行与正常条目，摘掉网页/中转页"""
    keep_lines, drop = [], []
    for l in text.splitlines():
        s = l.rstrip('\r')
        t = s.strip()
        if not t or t.startswith('#genre#') or t.startswith('#'):
            keep_lines.append(s)
            continue
        if ',' in t:
            name, url = t.split(',', 1)
            why = is_bad(url) or (('黑名单(%s)' % hit_black(name)) if hit_black(name) else None)
            if why:
                drop.append((name.strip(), url.strip(), why))
                continue
        keep_lines.append(s)
    return keep_lines, drop


def clean_text(text):
    head, items = split_blocks(text)
    keep, drop = [], []
    for it in items:
        url = it[-1].strip()
        name = it[0].split(',', 1)[1].strip() if ',' in it[0] else ''
        why = is_bad(url) or (('黑名单(%s)' % hit_black(name)) if hit_black(name) else None)
        if why:
            drop.append((name, url, why))
        else:
            keep.append(it)
    return head, keep, drop


def render(head, keep):
    out = list(head) if head else ['#EXTM3U']
    for it in keep:
        out.extend(it)
    return '\n'.join(out) + '\n'


def main():
    cfg = json.load(open(OUT_CFG, encoding='utf-8'))
    lives = [l for l in (cfg.get('lives') or []) if isinstance(l, dict)]
    state = {}
    if os.path.exists(STATE):
        try:
            state = json.load(open(STATE, encoding='utf-8'))
        except Exception:
            state = {}

    by_file = {v['file']: k for k, v in state.items()}  # file -> origin
    used_files = set()
    new_state = {}
    n = 0

    for live in lives:
        url = str(live.get('url') or '')
        if url.startswith('./'):
            rel = url[2:]
            origin = by_file.get(rel)
            if not origin:
                log('跳过（找不到上游记录）：%s -> %s' % (live.get('name'), url))
                continue
        elif url.lower().startswith(('http://', 'https://')):
            origin = url
            rel = None
        else:
            continue  # 已是别处本地文件/其它形式，不动

        if rel is None or rel in used_files:
            n += 1
            rel = 'live/src_%d.m3u' % n
        used_files.add(rel)

        try:
            text = fetch(origin)
        except Exception as e:
            log('抓取失败，保留现状：%s（%s）' % (origin, e))
            if rel in by_file:
                new_state[origin] = {'file': rel, 'name': live.get('name')}
                live['url'] = './' + rel
            continue

        if is_txt_list(text):
            keep_lines, drop = clean_txt(text)
            total = len(keep_lines) + len(drop)
            kept = len(keep_lines)
            rendered = '\n'.join(keep_lines).rstrip('\n') + '\n'
        else:
            head, keep, drop = clean_text(text)
            total = len(keep) + len(drop)
            kept = len(keep)
            rendered = render(head, keep)

        # 异常保护：一条都没解析出来，或大列表里能留的不到六成（多半是上游改版），不写盘
        if total == 0 or (total >= 10 and kept < total * 0.6):
            log('异常保护：%s 共 %d 条、可留 %d 条，比例过低不写盘' % (origin, total, kept))
            if rel in by_file:
                new_state[origin] = {'file': rel, 'name': live.get('name')}
                live['url'] = './' + rel
            continue

        log('%s：共 %d 条，保留 %d，摘除 %d' % (live.get('name'), total, kept, len(drop)))
        for name, u, why in drop[:20]:
            log('   摘除 [%s] %s  ← %s' % (why, name or '(无名)', u[:80]))

        live['url'] = './' + rel
        new_state[origin] = {'file': rel, 'name': live.get('name'), 'kept': kept, 'dropped': len(drop)}
        if not dry:
            os.makedirs(LIVE_DIR, exist_ok=True)
            open(os.path.join(REPO, rel), 'w', encoding='utf-8', newline='\n').write(rendered)

    if dry:
        log('--dry-run，不写盘')
        return
    json.dump(new_state, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=2, sort_keys=True)
    open(STATE, 'a', encoding='utf-8').write('\n')
    open(OUT_CFG, 'w', encoding='utf-8').write(json.dumps(cfg, ensure_ascii=False, indent=2) + '\n')
    log('已写入 rose.json 与 %d 份清洗列表' % len(new_state))


if __name__ == '__main__':
    main()