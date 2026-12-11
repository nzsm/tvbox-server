#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
三合一云编译（安全版 v9）

原则：V8 素材是唯一可信底座，一个类、一个 assets 都不删。
作者私版 dex 只取「站点爬虫类」，框架核心 / jsoup / js / utils / NanoHTTPD 一律不收。

为什么推倒重写（v8.x 三处致命伤，任一都会让全部源 NoClassDefFoundError）：
  1. 剔除名单里有 com/github/catvod/spider/merge/ —— 那是 jsoup 解析器本体（约 1.8 万类），
     还带「传递删除」，凡是引用它的类一起删。一次删掉 22,773 个 smali 文件。
  2. 打包时 assets 传空字典且 strip_so=True，ffmpeg / 迅雷 SDK / 磁力 SDK / 投屏页面全丢。
  3. 作者 dex 整包覆盖，作者版 Init / Proxy 顶掉基座版，整个 spider 初始化链路换实现。

产出：
  jar/qist_spider.jar      完整版（V8 原样 + 作者独有站点类）
  jar/qist_spider_lite.jar 精简版（同上，仅去掉加壳占位 libstub.so）

用法：python3 build_clean.py all
环境变量：UPSTREAM=on|off（保留兼容，本版不再从网络吸收上游）、AUTHOR_WIN=1|0
"""
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
JAR_DIR = os.path.join(BASE, "jar")

V8_JAR = os.environ.get("V8_JAR") or os.path.join(BASE, "qist_spider_v8.jar")
AUTHOR_DEX = os.environ.get("AUTHOR_DEX") or os.path.join(BASE, "assets", "author_spider.dex")
TOOLS = os.path.join(BASE, "tools_all.jar")
JC = os.path.join(BASE, "jc-1.48.jar")

JAVA = os.environ.get("JAVA", "java")
JAVA_XMX = "-Xmx" + os.environ.get("JAVA_MEM", "1600m")
SMALI_CP = TOOLS + ":" + JC

V8_SIZE_MIN = 22_000_000            # 小于这个数说明素材被截断
AUTHOR_MD5 = "4b58918df0c90420e9d443dd571f9844"
AUTHOR_SIZE = 2_010_736

# 成品必须存在的类（缺一个就失败，不交半成品）
MUST_HAVE = [
    "Lcom/github/catvod/spider/XYQHiker;",
    "Lcom/github/catvod/spider/XBPQ;",
    "Lcom/github/catvod/spider/XPath;",
    "Lcom/github/catvod/spider/XPathMac;",
    "Lcom/github/catvod/spider/Douban;",
    "Lcom/github/catvod/spider/PanCms;",
    "Lcom/github/catvod/spider/Star2;",
    "Lcom/github/catvod/spider/Gz360;",
    "Lcom/github/catvod/spider/MiNO;",
    "Lcom/github/catvod/spider/AppDrama;",
    "Lcom/github/catvod/spider/AppRJ;",
    "Lcom/github/catvod/spider/Jianpian;",
    "Lcom/github/catvod/spider/YunDuo;",
    "Lcom/github/catvod/spider/DongPian;",
    "Lcom/github/catvod/spider/DyXia;",
    "Lcom/github/catvod/spider/JinPai;",
    "Lcom/github/catvod/spider/Dubk;",
    "Lcom/github/catvod/spider/KuKuMusic;",
    "Lcom/github/catvod/spider/AppTd;",
    "Lcom/github/catvod/spider/Bili;",
]

# 作者 dex 里这些是框架核心 / UI 组件，不是站点爬虫。覆盖会让 Init/Proxy 换实现，
# 依赖的类基座里没有，结果是所有源一起失败。只许基座版赢。
AUTHOR_BLOCK = (
    "Init", "Init$1", "Init$Loader", "Proxy", "TvTheme", "TvTheme$1",
    "TvFocus", "Notice", "Market", "Local", "Push", "WebDAV",
    "SearchRank", "Danmaku", "Danmu", "DanmuBridge", "PlayDanmaku",
    "VideoPushSpider", "CookieLoginDialog", "VerificationDialog", "RewardDialog",
)

# 作者 dex 自带整套 jsoup(merge) / js / utils / NanoHTTPD，与基座不是同一版本，
# 混进来就是全源解析崩。整个包直接跳过。
SKIP_PREFIX = (
    "com/github/catvod/spider/merge/",
    "com/github/catvod/js/",
    "com/github/catvod/utils/",
    "fi/",
)

TMP = tempfile.mkdtemp(prefix="spider_build_")
report_lines = []


def log(msg, echo=True):
    report_lines.append(str(msg))
    if echo:
        print(msg)


def fail(msg, code=1):
    log("x " + msg)
    open(os.path.join(BASE, "jar", "build-report.md"), "w", encoding="utf-8").write(
        "# 构建失败\n\n```\n" + "\n".join(report_lines) + "\n```\n")
    sys.exit(code)


def md5f(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------- dex 解析（直接读 class_def，不走 baksmali，秒级） ----------------

def _uleb(b, p):
    v = b[p]
    p += 1
    if v < 0x80:
        return v, p
    r = v & 0x7F
    shift = 7
    while True:
        c = b[p]
        p += 1
        r |= (c & 0x7F) << shift
        shift += 7
        if c < 0x80:
            return r, p


def dex_classes(data):
    """返回该 dex 里所有 .class 定义（描述符形式 Lcom/xx/Yyy;）。"""
    str_n, str_off = struct.unpack_from("<II", data, 0x38)
    typ_n, typ_off = struct.unpack_from("<II", data, 0x40)
    cls_n, cls_off = struct.unpack_from("<II", data, 0x60)
    out = set()
    for i in range(cls_n):
        cidx = struct.unpack_from("<I", data, cls_off + i * 32)[0]
        if cidx >= typ_n:
            continue
        sidx = struct.unpack_from("<I", data, typ_off + 4 * cidx)[0]
        if sidx >= str_n:
            continue
        doff = struct.unpack_from("<I", data, str_off + 4 * sidx)[0]
        ln, p = _uleb(data, doff)
        s = data[p:p + ln].decode("utf-8", "replace")
        if s.startswith("L") and s.endswith(";"):
            out.add(s)
    return out


def jar_classes(jar):
    cls, per_dex, dup = set(), {}, 0
    with zipfile.ZipFile(jar) as z:
        for n in sorted(x for x in z.namelist() if x.endswith(".dex")):
            got = dex_classes(z.read(n))
            per_dex[n] = len(got)
            for c in got:
                if c in cls:
                    dup += 1
                else:
                    cls.add(c)
    return cls, per_dex, dup


# ---------------- 素材检查 ----------------

def check_inputs():
    for p in (V8_JAR, AUTHOR_DEX, TOOLS, JC):
        if not os.path.isfile(p):
            fail("缺少素材 %s（放进仓库根目录 / assets/ 后重跑）" % os.path.basename(p))
    size = os.path.getsize(V8_JAR)
    if size < V8_SIZE_MIN:
        fail("%s 只有 %d B，疑似被截断（应约 22,087,575 B）"
             % (os.path.basename(V8_JAR), size))
    a_md5 = md5f(AUTHOR_DEX)
    if a_md5 != AUTHOR_MD5:
        log("! 作者 dex md5 %s ≠ 预期 %s（继续，但请确认版本）" % (a_md5, AUTHOR_MD5))
    log("OK 素材：%s %.2fMB | %s %d B"
        % (os.path.basename(V8_JAR), size / 1048576,
           os.path.basename(AUTHOR_DEX), os.path.getsize(AUTHOR_DEX)))
    base, per, dup = jar_classes(V8_JAR)
    log("OK V8 底座：%d 类 / %d dex / 重复 %d" % (len(base), len(per), dup))
    if dup:
        fail("V8 素材本身就有重复类 %d 个，不能作为底座" % dup)
    mg = sum(1 for c in base if c.startswith("Lcom/github/catvod/spider/merge/"))
    if mg < 17000:
        fail("V8 素材的 jsoup(merge) 只有 %d 个类，底座不完整" % mg)
    return base


# ---------------- 作者 dex → 站点类 dex ----------------

def build_author_dex(base):
    smali_dir = os.path.join(TMP, "author_smali")
    log("[1] 反汇编作者 dex")
    r = subprocess.run([JAVA, JAVA_XMX, "-cp", SMALI_CP,
                        "org.jf.baksmali.Main", "d", "-o", smali_dir, AUTHOR_DEX],
                       capture_output=True)
    if r.returncode != 0:
        fail("作者 dex 反汇编失败：%s" % r.stderr.decode("utf-8", "ignore")[-300:])

    keep_dir = os.path.join(TMP, "author_keep")
    kept = skipped_lib = blocked = dup_skip = 0
    for dp, _, fs in os.walk(smali_dir):
        for f in fs:
            if not f.endswith(".smali"):
                continue
            src = os.path.join(dp, f)
            rel = os.path.relpath(src, smali_dir).replace(os.sep, "/")
            if rel.startswith(SKIP_PREFIX):
                skipped_lib += 1
                continue
            if any(f[:-6].startswith(b) for b in AUTHOR_BLOCK):
                blocked += 1
                continue
            # 底座已有的类一律不重复加入：dex 里出现两份同名类会直接崩
            if ("L" + rel[:-6] + ";") in base:
                dup_skip += 1
                continue
            dst = os.path.join(keep_dir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            kept += 1
    log("    新增站点类 %d | 底座已有跳过 %d | 跳过自带库 %d | 拦截框架核心 %d"
        % (kept, dup_skip, skipped_lib, blocked))
    if kept < 10:
        fail("只收到 %d 个作者站点类，明显不对" % kept)

    log("[2] 汇编成 classes_author.dex")
    out_dex = os.path.join(TMP, "classes_author.dex")
    r = subprocess.run([JAVA, JAVA_XMX, "-cp", SMALI_CP,
                        "org.jf.smali.Main", "a", keep_dir, "-o", out_dex],
                       capture_output=True)
    if r.returncode != 0:
        fail("作者站点类汇编失败：%s" % r.stderr.decode("utf-8", "ignore")[-300:])
    if not os.path.isfile(out_dex):
        fail("汇编没有产出 dex")
    return out_dex, kept


# ---------------- 打包：V8 原样 + 追加 dex ----------------

def pack(out, extra_dex, drop_stub=False):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp_out = out + ".tmp"
    with zipfile.ZipFile(V8_JAR) as zi:
        ndex = len([n for n in zi.namelist() if n.endswith(".dex")])
        names = zi.infolist()
        with zipfile.ZipFile(tmp_out, "w", zipfile.ZIP_DEFLATED) as zo:
            n_files = 0
            for it in names:
                name = it.filename
                if drop_stub and name.endswith("libstub.so"):
                    continue
                zo.writestr(it, zi.read(name))
                n_files += 1
            zo.write(extra_dex, "classes%d.dex" % (ndex + 1))
    os.replace(tmp_out, out)
    log("    打包 %s：%d 个原有条目 + classes%d.dex → %.2fMB"
        % (os.path.basename(out), n_files, ndex + 1, os.path.getsize(out) / 1048576))


# ---------------- 成品校验 ----------------

def verify(jar, label, min_assets=10):
    cls, per_dex, dup = jar_classes(jar)
    with zipfile.ZipFile(jar) as z:
        names = z.namelist()
        assets = [n for n in names if n.startswith("assets/") and not n.endswith("/")]
    merge = sum(1 for c in cls if c.startswith("Lcom/github/catvod/spider/merge/"))
    spider = sum(1 for c in cls if c.startswith("Lcom/github/catvod/spider/"))
    miss = [c for c in MUST_HAVE if c not in cls]
    log("  [%s] %.2fMB | dex=%d | 类=%d | spider=%d | merge=%d | assets=%d | 重复=%d"
        % (label, os.path.getsize(jar) / 1048576, len(per_dex), len(cls),
           spider, merge, len(assets), dup))

    problems = []
    if dup:
        problems.append("重复类 %d" % dup)
    if merge < 17986:
        problems.append("jsoup 缺类（merge=%d，基线 17986）" % merge)
    if len(assets) < min_assets:
        problems.append("assets 只有 %d 个（基线 16 个）" % len(assets))
    if miss:
        problems.append("缺关键类 %s" % ", ".join(m.rsplit("/", 1)[-1].rstrip(";") for m in miss))
    if len(cls) < 24770:
        problems.append("总类数 %d 低于 V8 底座 24770" % len(cls))
    if problems:
        fail("%s 校验不通过：%s" % (label, "；".join(problems)))
    return {"jar": os.path.basename(jar), "classes": len(cls), "merge": merge,
            "assets": len(assets), "dex": len(per_dex), "md5": md5f(jar)}


def main():
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    if stage not in ("all", "build", "verify"):
        print("用法：python3 build_clean.py [all|build|verify]")
        sys.exit(2)
    log("三合一构建 v9（安全版）  %s" % BASE)
    log("UPSTREAM=%s AUTHOR_WIN=%s（本版不再联网吸收上游）"
        % (os.environ.get("UPSTREAM", "on"), os.environ.get("AUTHOR_WIN", "1")))

    base = check_inputs()
    extra_dex, kept = build_author_dex(base)

    out_full = os.path.join(JAR_DIR, "qist_spider.jar")
    out_lite = os.path.join(JAR_DIR, "qist_spider_lite.jar")
    log("[3] 打包完整版")
    pack(out_full, extra_dex, drop_stub=False)
    log("[4] 打包精简版（去加壳占位 libstub.so）")
    pack(out_lite, extra_dex, drop_stub=True)

    log("[5] 校验")
    r1 = verify(out_full, "完整版", min_assets=10)
    r2 = verify(out_lite, "精简版", min_assets=10)

    for r in (r1, r2):
        open(os.path.join(JAR_DIR, r["jar"] + ".md5"), "w").write(r["md5"] + "\n")
        log("  %-22s MD5 %s" % (r["jar"], r["md5"]))

    log("")
    log("OK 全部通过：V8 底座 %d 类原样保留，追加作者站点类 %d 个，jsoup 与 assets 完整"
        % (len(base), kept))
    open(os.path.join(JAR_DIR, "build-report.md"), "w", encoding="utf-8").write(
        "# 构建报告 %s\n\n```\n%s\n```\n" % (
            __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "\n".join(report_lines)))


if __name__ == "__main__":
    main()