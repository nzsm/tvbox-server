#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""XYQHike 163 条点播规则 + 纯福利 live/ 全量直播源 → 增量接口

产出：
  xq.json          点播增量接口（158 站：148 条 XYQHiker 规则 + 10 条 drpy 规则）
  xq/live.txt      直播精选合并版（裁剪，播放器默认挂这个）
  xq/live/*.txt    每个上游源清洗后的标准 txt（全量分档，想全量就挂某一份）
用法：
  python3 xq_build.py            # 全量重建
  python3 xq_build.py --live-only
"""
import json, os, re, sys, urllib.parse

REPO = os.path.dirname(os.path.abspath(__file__))
CF = "https://raw.githubusercontent.com/nzsm/tvbox-server/main/"
XQ = CF + "xq/"
JAR = CF + "jar/qist_spider.jar"   # 他的根 jar：XYQHiker + JS 引擎都在里面
DIR_JSON = os.path.join(REPO, "xq", "XYQHike")
DIR_JS = os.path.join(REPO, "xq", "js")
DIR_LIVE = os.path.join(REPO, "xq", "live")
BLACKLIST = os.path.join(REPO, "live_blacklist.txt")

SCHEMES = ('http://', 'https://', 'rtmp://', 'rtsp://', 'rtsps://', 'rtp://', 'udp://', 'p3p://', 'mitv://')
PLAY_EXT = ('.m3u8', '.flv', '.ts', '.mp4')
WEBISH = ('.php', '.html', '.htm', '.asp', '.aspx', '.jsp', '.do', '.cgi')
CAP_PER_GROUP = 20          # 精选版每个分组封顶多少条


def stream_ok(u, allow_vod=True):
    u = u.strip()
    if not u.startswith(SCHEMES):
        return False
    low = u.lower().split('?')[0]
    if low.endswith(WEBISH):
        return False
    if any(low.endswith(e) for e in PLAY_EXT):
        return True if allow_vod else any(low.endswith(e) for e in ('.m3u8', '.flv', '.ts'))
    return False


def load_blacklist():
    if not os.path.exists(BLACKLIST):
        return []
    out = []
    for line in open(BLACKLIST, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if line and not line.startswith('#'):
            out.append(line.lower())
    return out


def parse_live(path):
    """返回 [(分组, 频道名, url)]"""
    txt = open(path, 'rb').read().decode('utf-8', 'ignore')
    rows, g, name = [], None, None
    for line in txt.splitlines():
        line = line.strip().lstrip('\ufeff')
        if not line:
            continue
        if line.startswith('#EXTINF'):
            m = re.search(r'group-title="([^"]*)"', line)
            if m:
                g = m.group(1)
            m2 = re.search(r',([^,]*)$', line)
            name = (m2.group(1).strip() if m2 else '') or '未命名'
            continue
        if line.startswith('#'):
            continue
        if line.endswith(',#genre#'):
            g = line[:-7].strip()
            continue
        low = line.lower()
        if low.startswith(('http', 'rtmp', 'rtsp', 'udp', 'rtp', 'p3p', 'mitv')):
            rows.append(((g or '其他').rstrip(',:'), name or '未命名', line))
        elif ',' in line:
            n, u = line.split(',', 1)
            rows.append(((g or '其他').rstrip(',:'), n.strip() or '未命名', u.strip()))
    return rows


def build_sites():
    sites, miss = [], []
    # 1) XYQHiker 规则（json）
    for f in sorted(os.listdir(DIR_JSON)):
        if not f.endswith('.json'):
            continue
        raw = open(os.path.join(DIR_JSON, f), encoding='utf-8', errors='ignore').read()
        m = re.search(r'"规则名"\s*:\s*"([^"]+)"', raw)
        name = m.group(1).strip() if m else f[:-5]
        sites.append({"key": f[:-5], "name": "🧿 " + str(name).strip(), "type": 3,
                      "searchable": 1, "quickSearch": 1, "filterable": 1,
                      "api": "csp_XYQHiker", "jar": JAR,
                      "ext": XQ + "XYQHike/" + urllib.parse.quote(f)})
    # 2) drpy 规则（js，已解成明文）
    for f in sorted(os.listdir(DIR_JS)):
        if not f.endswith('.js'):
            continue
        # 本站写法（同他 rose.json）：api=引擎、ext=规则
        sites.append({"key": f[:-3], "name": "🧿 " + f[:-3], "type": 3,
                      "searchable": 1, "quickSearch": 1, "filterable": 1,
                      "api": CF + "cf/js/drpy2.min.js", "jar": JAR,
                      "ext": XQ + "js/" + urllib.parse.quote(f)})
    return sites, miss


def build_live():
    ok = load_blacklist()
    src_dir = sys.argv[sys.argv.index("--src")+1] if "--src" in sys.argv else os.path.join(REPO, "xq", "_live_src")
    if not os.path.isdir(src_dir):
        print("跳过直播：没有 xq/_live_src（原始源目录）")
        return None
    os.makedirs(DIR_LIVE, exist_ok=True)
    merged, seen = {}, set()
    order, skipped = [], []
    stat = {'raw': 0, 'kept': 0, 'drop_web': 0, 'drop_scheme': 0, 'drop_black': 0, 'dup': 0}
    for f in sorted(os.listdir(src_dir)):
        if not f.lower().endswith(('.txt', '.m3u')):
            continue
        rows, kept, local = parse_live(os.path.join(src_dir, f)), [], set()
        fresh = [0]
        for g, name, u in rows:
            stat['raw'] += 1
            if any(k in (g + name).lower() for k in ok):
                stat['drop_black'] += 1
                continue
            if not u.strip().startswith(SCHEMES):
                stat['drop_scheme'] += 1
                continue
            if not stream_ok(u):
                stat['drop_web'] += 1
                continue
            if u in local:
                stat['dup'] += 1
                continue
            local.add(u)
            kept.append((g, name, u))
            if u not in seen:
                fresh[0] += 1
            if u not in seen:
                seen.add(u)
                merged.setdefault(g, []).append((name, u))
        # 整份复制过来的副本（新条目 <10%）不单独落盘
        if kept and fresh[0] / max(len(kept), 1) < 0.10:
            skipped.append((f, len(kept), fresh[0]))
            stat['kept'] += 0
            continue
        # 分档输出（标准 txt）
        with open(os.path.join(DIR_LIVE, os.path.splitext(f)[0] + ".txt"), 'w', encoding='utf-8') as w:
            cur = None
            for g, name, u in kept:
                if g != cur:
                    w.write(("\n" if cur else "") + g + ",#genre#\n")
                    cur = g
                w.write(f"{name},{u}\n")
        stat['kept'] += len(kept)
    # 精选合并版
    out, n = [], 0
    for g, items in sorted(merged.items(), key=lambda kv: -len(kv[1])):
        take = items[:CAP_PER_GROUP]
        if len(out):
            out.append("")
        out.append(g + ",#genre#")
        for name, u in take:
            out.append(f"{name},{u}")
            n += 1
    open(os.path.join(REPO, "xq", "live.txt"), 'w', encoding='utf-8').write("\n".join(out) + "\n")
    print("跳过整份副本源:", len(skipped), skipped[:6])
    print("直播:", stat, "| 去重合并", len(seen), "条 → 精选", n, "条 /", len(merged), "分组")
    return len(seen)


def main():
    if '--live-only' not in sys.argv:
        sites, _ = build_sites()
        cfg = {"name": "纯福利·增量包（XYQHike 163 规则）",
               "wallpaper": "",
               "spider": JAR,
               "sites": sites,
               "lives": [{"name": "纯福利直播(精选)", "type": 0, "url": XQ + "live.txt",
                          "playerType": 1, "ua": "okhttp/3.15.0", "epg": ""}],
               "parses": [], "flags": [], "rules": [], "ads": []}
        json.dump(cfg, open(os.path.join(REPO, "xq.json"), 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
        print("点播增量站:", len(sites), "→ xq.json")
    build_live()


if __name__ == '__main__':
    main()
