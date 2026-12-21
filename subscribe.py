# -*- coding: utf-8 -*-
"""
subscribe.py — TVBox 源全自动订阅管道
======================================
功能：抓取对方云加密配置链接 → TVBoxOS 官方算法解密 → 合并去重
      → 域名黑名单剔除确定死源 → 生成自己的 nzsm_merge.json + nzsm.txt
设计：低频随机延时 + TVBox 伪装请求头 + GitHub Actions 出口（隐身订阅）
用法：
  本地测试:  python3 subscribe.py --local
  Actions:   python3 subscribe.py            （读取 SUB_SOURCES 环境变量）
"""
import os
import sys
import json
import time
import base64
import random
import subprocess
from urllib.request import Request, urlopen

# ============================================================
# 一、订阅源配置（对方加密链接）
#    格式: 标签|链接
#    环境变量 SUB_SOURCES 优先级高于内置（Actions 里用环境变量注入）
# ============================================================
DEFAULT_SOURCES = [
    "XC|https://raw.githubusercontent.com/yoursmile66/TVBox/main/XC.json",
    "宝盒|https://raw.githubusercontent.com/guot55/yg/main/ygbox.json",
]

# 抓取镜像：按顺序尝试，第一个成功即用；空串代表直连。
# 注意 ghfast.top 已于 2026-12 域名失效（DNS 无解析记录），不可再用。
MIRRORS = [
    "",
    "https://gh-proxy.com/",
    "https://ghproxy.net/",
    "https://gh.llkk.cc/",
]

# 已失效的加速前缀。环境变量 SUB_SOURCES 里若还带着这些前缀，
# 会自动剥掉再交给 MIRRORS 重试——这样即使 workflow 文件改不动也能自愈。
DEAD_PROXIES = (
    "https://ghfast.top/",
    "http://ghfast.top/",
    "https://ghproxy.com/",
    "https://gh.api.99988866.xyz/",
)


def strip_dead_proxy(url):
    for p in DEAD_PROXIES:
        if url.startswith(p):
            print(f"   剥掉失效前缀 {p}", flush=True)
            return url[len(p):]
    return url

# 输出文件（相对当前目录；Actions 里即仓库根目录）
OUT_JSON = "nzsm_merge.json"
OUT_TXT = "nzsm.txt"

# 顶层 spider（自己的云 jar——指向全能引擎合并版 qist_spider.jar）
SPIDER = "https://gh-proxy.com/https://raw.githubusercontent.com/nzsm/tvbox-server/main/jar/qist_spider.jar"


def spider_with_md5():
    """spider 地址必须带 ;md5; 校验。

    去掉 md5 后 TVBox 不会重新下载校验，会直接拿不完整的旧缓存，
    表现为一直转圈然后闪退（已实测复现）。md5 从仓库文件动态读，
    这样每天 04:30 云编译换了包也能自动对上。
    """
    try:
        txt = open(os.path.join("jar", "qist_spider.jar.md5"), encoding="utf-8").read().strip()
        md5 = txt.split()[0] if txt else ""
        if len(md5) == 32 and all(c in "0123456789abcdef" for c in md5.lower()):
            return SPIDER + ";md5;" + md5.lower()
    except Exception as e:
        print(f"⚠️ 读取 jar md5 失败({e})，spider 不带校验", flush=True)
    return SPIDER

# 基础池：保留本地手动维护的配置（如 202 源优化版），订阅只做增量
# 首次运行自动把现有 nzsm_merge.json 快照为 nzsm_merge_base.json
BASE_JSON = "nzsm_merge_base.json"

# 域名黑名单（确认整体消失的生态域名，不依赖探测、绝不误杀；探测到新死域名手动加）
DEAD_DOMAINS = [
    "ygbh.site",      # 4K强擎生态，域名整体消失
    "yggbh.site",
    "vabh.site",
]

# ============================================================
# 二、隐身抓取（TVBox 伪装 + 随机延时）
# ============================================================
def tvbox_headers(url):
    """伪装成一台 TVBox 在加载配置"""
    from urllib.parse import urlparse
    host = urlparse(url).netloc
    return {
        "User-Agent": "okhttp/4.9.0",
        "Referer": "https://" + host + "/",
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Connection": "keep-alive",
    }


def stealth_fetch(url, timeout=25):
    """抓取，带随机延时（0~900s，打破固定时间规律）"""
    delay = random.uniform(0, 900)
    if "--local" not in sys.argv:
        time.sleep(delay)          # Actions 里延时；本地测试跳过
    req = Request(url, headers=tvbox_headers(url))
    with urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def fetch_any(url, timeout=25):
    """依次尝试直连与各个镜像，第一个成功即返回 (文本, 实际使用的地址)。

    用 curl 而不是 urlopen：urlopen 的 timeout 管不住 DNS 解析，
    遇到失效域名会卡到系统 getaddrinfo 超时（实测卡了 7 分钟导致整条流水线挂掉）。
    curl 的 --max-time 是硬超时，到点直接杀。
    """
    from urllib.parse import urlparse
    last = "未知错误"
    for m in MIRRORS:
        target = (m + url) if m else url
        host = urlparse(target).netloc
        try:
            r = subprocess.run(
                ["curl", "-sL", "--connect-timeout", "12",
                 "--max-time", str(timeout),
                 "-A", "okhttp/4.9.0",
                 "-H", "Referer: https://" + host + "/",
                 "-H", "Accept: */*",
                 target],
                capture_output=True, timeout=timeout + 8,
            )
        except subprocess.TimeoutExpired:
            last = "curl 硬超时"
            print(f"   镜像 {m or '直连'} 超时", flush=True)
            continue
        body = r.stdout or b""
        if r.returncode == 0 and len(body) > 200:
            return body.decode("utf-8", errors="ignore"), target
        last = f"curl rc={r.returncode} size={len(body)}"
        print(f"   镜像 {m or '直连'} 失败（{last}）", flush=True)
    raise RuntimeError(last)


# ============================================================
# 三、TVBoxOS 官方解密（2423 格式，与 ApiConfig.FindResult 一致）
# ============================================================
def tvbox_decrypt(content):
    """解密 TVBox 云加密配置。返回解密文本；明文直接返回原内容"""
    try:
        content = content.strip()
        if content.startswith("{") or content.startswith("//"):
            return content          # 明文/带注释明文
        # 可能带 8位+** 前缀（图片 jar 型）——本管道主要为 2423 hex 格式
        content = content.replace("\\s+", "")
        if not content.startswith("2423"):
            raise ValueError("未知加密格式: " + content[:12])
        data_hex = content[content.index("2324") + 4: len(content) - 26]
        full = bytes.fromhex(content).decode("utf-8", errors="ignore").lower()
        k0 = full[full.index("$#") + 2: full.index("#$")]
        key = (k0 + "0" * 16)[:16]
        iv0 = full[-13:]
        iv = (iv0 + "0" * 16)[:16]
        from Crypto.Cipher import AES
        cipher = AES.new(key.encode(), AES.MODE_CBC, iv.encode())
        plain = cipher.decrypt(bytes.fromhex(data_hex))
        pad = plain[-1]
        if pad and pad < 16 and plain[-pad:] == bytes([pad]) * pad:
            plain = plain[:-pad]
        return plain.decode("utf-8", errors="ignore")
    except Exception as e:
        raise ValueError(f"解密失败: {e}")


def strip_comments(txt):
    """去掉 // 注释行后解析 JSON"""
    lines = [l for l in txt.split("\n") if not l.strip().startswith("//")]
    return json.loads("\n".join(lines))


# ============================================================
# 四、合并 + 域名黑名单剔除 + 生成
# ============================================================
def merge_sources(decoded_list, base_cfg=None):
    """订阅源 + 基础池 合并去重（按 key，订阅优先），统一剔除黑名单域名"""
    merged = {"spider": spider_with_md5(), "sites": []}
    seen = set()
    pools = []
    for tag, cfg in decoded_list:
        pools.append((tag, cfg.get("sites", [])))
    if base_cfg:
        pools.append(("基础池", base_cfg.get("sites", [])))
    for tag, sites in pools:
        for s in sites:
            # 先过黑名单再占 key：否则带死域名的同名站会先占住 key，
            # 随后被剔除，基础池里那份正常版本反而被跳过，白丢站点
            raw = json.dumps(s, ensure_ascii=False)
            if any(d in raw for d in DEAD_DOMAINS):
                continue
            key = s.get("key") or s.get("name")
            if key in seen:
                continue
            seen.add(key)
            merged["sites"].append(s)
    return merged


def load_base():
    """基础池：base 快照 + 现有产物 取并集。

    只增不减——订阅源被对方删站、或某一版抓少了，都不能把已有站点弄丢。
    """
    pools = []
    for path, label in ((BASE_JSON, "基础池"), (OUT_JSON, "现有产物")):
        if not os.path.exists(path):
            continue
        try:
            cfg = json.load(open(path, encoding="utf-8"))
            if cfg.get("sites"):
                pools.append((label, cfg))
        except Exception as e:
            print(f"⚠️ {label} 读取失败({e})，跳过", flush=True)

    if not pools:
        return None

    sites, seen = [], set()
    for label, cfg in pools:
        added = 0
        for s in cfg.get("sites", []):
            k = s.get("key") or s.get("name")
            if k in seen:
                continue
            seen.add(k)
            sites.append(s)
            added += 1
        print(f"   {label}：{len(cfg.get('sites', []))} 源，新增 {added}", flush=True)
    return {"sites": sites}


def build_txt(cfg):
    """生成 TVBox txt 版（去掉 json 注释性字段，TVBox 也支持全量 JSON）"""
    return json.dumps(cfg, ensure_ascii=False)


def run():
    # 1. 读取订阅源
    env = os.environ.get("SUB_SOURCES", "")
    sources = []
    if env:
        for item in env.split(";"):
            if "|" in item:
                tag, url = item.split("|", 1)
                sources.append((tag.strip(), strip_dead_proxy(url.strip())))
    else:
        for item in DEFAULT_SOURCES:
            if "|" in item:
                tag, url = item.split("|", 1)
                sources.append((tag, strip_dead_proxy(url)))
    if not sources:
        print("❌ 没有订阅源：请设置 SUB_SOURCES 环境变量或填 DEFAULT_SOURCES")
        sys.exit(1)

    # 2. 逐源抓取+解密（单源失败不中断整条流水线）
    decoded = []
    for tag, url in sources:
        if "--local" not in sys.argv:
            d = random.uniform(0, 900)   # 隐身：打破固定抓取时间规律
            print(f"[{tag}] 随机延时 {d:.0f}s", flush=True)
            time.sleep(d)
        print(f"[{tag}] 抓取 {url[:60]}...", flush=True)
        try:
            raw, used = fetch_any(url)
        except Exception as e:
            print(f"[{tag}] ❌ 所有镜像都失败，跳过：{e}", flush=True)
            continue
        print(f"[{tag}] 抓到 {len(raw)} 字符（走 {used[:40]}），解密...", flush=True)
        try:
            txt = tvbox_decrypt(raw)
            cfg = strip_comments(txt)
        except Exception as e:
            print(f"[{tag}] ❌ 解密/解析失败，跳过：{e}", flush=True)
            continue
        n = len(cfg.get("sites", []))
        if n < 5:
            print(f"[{tag}] ❌ 站点数异常（{n}），疑似降级页面，跳过", flush=True)
            continue
        decoded.append((tag, cfg))
        print(f"[{tag}] ✅ {n} 个源", flush=True)

    if not decoded:
        # 全挂时绝不能用空数据覆盖线上文件，保留上一版直接退出（退出码 0，不把流水线标红）
        print("⚠️ 所有订阅源都抓取失败，保留现有文件不覆盖", flush=True)
        return

    # 3. 合并（订阅源 + 基础池）
    base = load_base()
    merged = merge_sources(decoded, base)
    n_all = len(merged["sites"])
    print(f"合并后: {n_all} 个源（含基础池，已剔除黑名单域名源）", flush=True)

    # 4. 写文件
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=1)
    with open(OUT_TXT, "w", encoding="utf-8") as f:
        f.write(build_txt(merged))
    print(f"✅ 已生成 {OUT_JSON}（{os.path.getsize(OUT_JSON)}B） + {OUT_TXT}", flush=True)

    # 5. 报告
    spider_ok = "/main/jar/" in merged.get("spider", "")
    print(f"顶层 spider: {merged.get('spider')}", flush=True)
    print(f"spider 地址校验: {'✅ 含 main/jar/ 路径' if spider_ok else '⚠️ 检查地址'}",
          flush=True)
    print("完成", flush=True)


if __name__ == "__main__":
    # 先同步 rose.tvdog.top 的镜像（独立文件，失败不影响主流程）
    # 放在 run() 前面，避免订阅源全挂时 run() 里 sys.exit(1) 把这一步跳过
    try:
        import rose_sync
        auto = ["--commit"] if os.environ.get("GITHUB_ACTIONS") == "true" else []
        rose_sync.main(auto)
    except Exception as e:
        print(f"rose 镜像同步跳过: {e}", flush=True)

    # 再生成「全」聚合配置（影视 + 直播一体），失败同样不影响主流程
    try:
        import quan_build
        quan_build.main([])
    except Exception as e:
        print(f"quan 聚合同步跳过: {e}", flush=True)

    run()
