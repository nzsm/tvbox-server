#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
三合一云编译（安全版 v10 · 依赖闭包版）

原则：V8 素材是唯一可信底座，一个类、一个 assets 都不删。
作者私版 dex 先挑「站点爬虫类」，再按引用关系补全它们的依赖闭包，
缺谁补谁，绝不覆盖基座已有类（尤其是 Init / Proxy）。

v9 为什么还不够（2026-12-11 实测）：
  只收 26 个站点类就打包，结果是 11 个新源引用的 com/github/catvod/utils/Str、
  作者版 merge/a、merge/j、merge/O、NanoHTTPD 等 214 个类全都不在包里，
  一打开就 NoClassDefFoundError。类收进来了，依赖没跟进来，等于没修。

v10 的做法：
  1. 起点：作者 dex 里「基座没有、且不是框架核心」的站点类。
  2. 闭包：从这些类的 smali 里递归抓所有 Lxxx; 引用，凡基座没有、
     且作者 dex 里有的，一律跟进（这是它们能跑起来的最小集合）。
  3. 框架核心（Init / Proxy / TvTheme ...）永不覆盖：若闭包里出现，
     说明该站点类与基座不兼容，直接剔除该起点并报警，绝不硬塞。
  4. 打包后做「引用闭合校验」：新 dex 里任何一个 Lcom/... 引用，
     如果成品里既没有定义、也不是系统类，立即 fail，不提交产物。

产出：
  jar/qist_spider.jar      完整版（V8 原样 + 作者站点类及其依赖）
  jar/qist_spider_lite.jar 精简版（同上，仅去掉加壳占位 libstub.so）

用法：python3 build_clean.py all
"""
import hashlib
import os
import re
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

V8_SIZE_MIN = 20_000_000            # 小于这个数说明素材被截断
V8_CLASS_MIN = 24_000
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
    "Lcom/github/catvod/utils/Str;",
]

# 启动入口类：只许基座版赢。闭包里若出现，说明该站点类与基座不兼容。
CORE_NEVER = (
    "Lcom/github/catvod/spider/Init;",
    "Lcom/github/catvod/spider/Proxy;",
)

# 作者 dex 里这些是框架核心 / UI 组件，不是站点爬虫，不能当起点收。
AUTHOR_BLOCK = (
    "Init", "Init$1", "Init$Loader", "Proxy", "TvTheme", "TvTheme$1",
    "TvFocus", "Notice", "Market", "Local", "Push", "WebDAV",
    "SearchRank", "Danmaku", "Danmu", "DanmuBridge", "PlayDanmaku",
    "VideoPushSpider", "CookieLoginDialog", "VerificationDialog", "RewardDialog",
)

# 系统 / 第三方框架包：不算缺失依赖
SYS_PREFIX = (
    "Ljava/", "Ljavax/", "Landroid/", "Landroidx/", "Lkotlin", "Ldalvik/",
    "Lokhttp3/", "Lokio/", "Lorg/json/", "Lorg/xml/", "Lorg/w3c/",
    "Lorg/slf4j/", "Lcom/google/", "Ljunit/", "Lorg/intellij/",
    "Lorg/jetbrains/", "Lorg/apache/",
)

REF_RE = re.compile(r"L[A-Za-z0-9_$/]+;")

TMP = tempfile.mkdtemp(prefix="spider_build_")
report_lines = []


def log(msg, echo=True):
    report_lines.append(str(msg))
    if echo:
        print(msg)


def fail(msg, code=1):
    log("x " + msg)
    try:
        open(os.path.join(JAR_DIR, "build-report.md"), "w", encoding="utf-8").write(
            "# 构建失败\n\n```\n" + "\n".join(report_lines) + "\n```\n")
    except OSError:
        pass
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
        p = cls_off + i * 32
        cidx = struct.unpack_from("<I", data, p)[0]
        if cidx >= typ_n:
            continue
        sidx = struct.unpack_from("<I", data, typ_off + 4 * cidx)[0]
        if sidx >= str_n:
            continue
        doff = struct.unpack_from("<I", data, str_off + 4 * sidx)[0]
        ln, q = _uleb(data, doff)
        s = data[q:q + ln].decode("utf-8", "replace")
        if s.startswith("L") and s.endswith(";"):
            out.add(s)
    return out


def dex_types(data):
    """返回该 dex 的 type_ids（所有引用到的类型）。"""
    str_n, str_off = struct.unpack_from("<II", data, 0x38)
    typ_n, typ_off = struct.unpack_from("<II", data, 0x40)
    out = set()
    for i in range(typ_n):
        sidx = struct.unpack_from("<I", data, typ_off + 4 * i)[0]
        if sidx >= str_n:
            continue
        doff = struct.unpack_from("<I", data, str_off + 4 * sidx)[0]
        ln, q = _uleb(data, doff)
        out.add(data[q:q + ln].decode("utf-8", "replace"))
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
        fail("%s 只有 %d B，疑似被截断（应约 22MB）"
             % (os.path.basename(V8_JAR), size))
    a_md5 = md5f(AUTHOR_DEX)
    if a_md5 != AUTHOR_MD5:
        log("! 作者 dex md5 %s != 预期 %s（继续，但请确认版本）" % (a_md5, AUTHOR_MD5))
    log("OK 素材：%s %.2fMB | %s %d B"
        % (os.path.basename(V8_JAR), size / 1048576,
           os.path.basename(AUTHOR_DEX), os.path.getsize(AUTHOR_DEX)))
    base, per, dup = jar_classes(V8_JAR)
    log("OK V8 底座：%d 类 / %d dex / 重复 %d" % (len(base), len(per), dup))
    if dup:
        fail("V8 素材本身就有重复类 %d 个，不能作为底座" % dup)
    if len(base) < V8_CLASS_MIN:
        fail("V8 素材只有 %d 个类，底座不完整（基线 24000+）" % len(base))
    mg = sum(1 for c in base if c.startswith("Lcom/github/catvod/spider/merge/"))
    if mg < 17000:
        fail("V8 素材的 jsoup(merge) 只有 %d 个类，底座不完整" % mg)
    return base


# ---------------- 作者 dex → 站点类 + 依赖闭包 ----------------

def build_author_dex(base):
    smali_dir = os.path.join(TMP, "author_smali")
    log("[1] 反汇编作者 dex")
    r = subprocess.run([JAVA, JAVA_XMX, "-cp", SMALI_CP,
                        "org.jf.baksmali.Main", "d", "-o", smali_dir, AUTHOR_DEX],
                       capture_output=True)
    if r.returncode != 0:
        fail("作者 dex 反汇编失败：%s" % r.stderr.decode("utf-8", "ignore")[-300:])

    # 建索引：类名 -> smali 路径
    idx = {}
    for dp, _, fs in os.walk(smali_dir):
        for f in fs:
            if not f.endswith(".smali"):
                continue
            src = os.path.join(dp, f)
            rel = os.path.relpath(src, smali_dir).replace(os.sep, "/")
            idx["L" + rel[:-6] + ";"] = src
    log("    作者 dex 共 %d 个类" % len(idx))

    ref_cache = {}

    def refs_of(cls):
        if cls in ref_cache:
            return ref_cache[cls]
        s = open(idx[cls], encoding="utf-8", errors="ignore").read()
        got = set(REF_RE.findall(s))
        ref_cache[cls] = got
        return got

    # 起点：基座没有、且不是框架核心的站点类
    starts = []
    blocked = 0
    for cls in idx:
        short = cls[1:-1].rsplit("/", 1)[-1]
        if cls in base:
            continue
        if any(short.startswith(b) for b in AUTHOR_BLOCK):
            blocked += 1
            continue
        if not cls.startswith("Lcom/github/catvod/"):
            continue
        starts.append(cls)
    log("    起点站点类 %d 个（拦截框架核心 %d）" % (len(starts), blocked))

    # 依赖闭包：凡基座没有、作者 dex 里有的引用一律跟进
    chosen = set()
    rejected = []
    for s in starts:
        seen = {s}
        q = [s]
        ok = True
        while q:
            c = q.pop()
            for r2 in refs_of(c):
                if r2 in base or r2 in seen:
                    continue
                if r2 in idx:
                    seen.add(r2)
                    q.append(r2)
        if any(c in CORE_NEVER for c in seen):
            rejected.append(s)
            continue
        if ok:
            chosen |= seen
    if rejected:
        log("    ! 剔除与基座核心冲突的起点 %d 个：%s"
            % (len(rejected), ", ".join(c.rsplit("/", 1)[-1].rstrip(";") for c in rejected)))

    kept = 0
    for cls in chosen:
        rel = cls[1:-1] + ".smali"
        dst = os.path.join(TMP, "author_keep", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(idx[cls], dst)
        kept += 1
    log("[2] 闭包共 %d 个类（含依赖补齐）" % kept)
    if kept < 10:
        fail("只收到 %d 个类，明显不对" % kept)

    out_dex = os.path.join(TMP, "classes_author.dex")
    log("[3] 汇编成 classes_author.dex")
    r = subprocess.run([JAVA, JAVA_XMX, "-cp", SMALI_CP,
                        "org.jf.smali.Main", "a", os.path.join(TMP, "author_keep"), "-o", out_dex],
                       capture_output=True)
    if r.returncode != 0:
        fail("作者类汇编失败：%s" % r.stderr.decode("utf-8", "ignore")[-400:])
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
        n_files = 0
        with zipfile.ZipFile(tmp_out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zo:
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

def verify(jar, label, extra_dex_name, min_assets=10):
    cls, per_dex, dup = jar_classes(jar)
    with zipfile.ZipFile(jar) as z:
        names = z.namelist()
        assets = [n for n in names if n.startswith("assets/") and not n.endswith("/")]
        missing_refs = []
        if extra_dex_name in names:
            for t in dex_types(z.read(extra_dex_name)):
                if not t.startswith("L"):
                    continue
                if t in cls:
                    continue
                if t.startswith(SYS_PREFIX):
                    continue
                missing_refs.append(t)
    merge = sum(1 for c in cls if c.startswith("Lcom/github/catvod/spider/merge/"))
    spider = sum(1 for c in cls if c.startswith("Lcom/github/catvod/spider/"))
    miss = [c for c in MUST_HAVE if c not in cls]
    log("  [%s] %.2fMB | dex=%d | 类=%d | spider=%d | merge=%d | assets=%d | 重复=%d"
        % (label, os.path.getsize(jar) / 1048576, len(per_dex), len(cls),
           spider, merge, len(assets), dup))

    problems = []
    if dup:
        problems.append("重复类 %d" % dup)
    if merge < 17000:
        problems.append("jsoup 缺类（merge=%d，基线 17986）" % merge)
    if len(assets) < min_assets:
        problems.append("assets 只有 %d 个（基线 13+）" % len(assets))
    if miss:
        problems.append("缺关键类 %s" % ", ".join(m.rsplit("/", 1)[-1].rstrip(";") for m in miss))
    if missing_refs:
        problems.append("新 dex 有 %d 个引用找不到定义（%s）"
                        % (len(missing_refs),
                           ", ".join(sorted(x.rsplit("/", 1)[-1].rstrip(";") for x in missing_refs)[:6])))
    if problems:
        fail("%s 校验不通过：%s" % (label, "；".join(problems)))
    return {"jar": os.path.basename(jar), "classes": len(cls), "merge": merge,
            "assets": len(assets), "dex": len(per_dex), "md5": md5f(jar)}


def main():
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    if stage not in ("all", "build", "verify"):
        print("用法：python3 build_clean.py [all|build|verify]")
        sys.exit(2)
    log("三合一构建 v10（依赖闭包版）  %s" % BASE)

    base = check_inputs()
    extra_dex, kept = build_author_dex(base)

    out_full = os.path.join(JAR_DIR, "qist_spider.jar")
    out_lite = os.path.join(JAR_DIR, "qist_spider_lite.jar")
    log("[4] 打包完整版")
    pack(out_full, extra_dex, drop_stub=False)
    log("[5] 打包精简版（去加壳占位 libstub.so）")
    pack(out_lite, extra_dex, drop_stub=True)

    ndex = len([n for n in zipfile.ZipFile(V8_JAR).namelist() if n.endswith(".dex")])
    extra_name = "classes%d.dex" % (ndex + 1)
    log("[6] 校验")
    r1 = verify(out_full, "完整版", extra_name, min_assets=10)
    r2 = verify(out_lite, "精简版", extra_name, min_assets=10)

    for r in (r1, r2):
        open(os.path.join(JAR_DIR, r["jar"] + ".md5"), "w").write(r["md5"] + "\n")
        log("  %-22s MD5 %s" % (r["jar"], r["md5"]))

    log("")
    log("OK 全部通过：V8 底座 %d 类原样保留，追加 %d 个类（站点类 + 依赖闭包），"
        "引用闭合、jsoup 与 assets 完整" % (len(base), kept))
    open(os.path.join(JAR_DIR, "build-report.md"), "w", encoding="utf-8").write(
        "# 构建报告 %s\n\n```\n%s\n```\n" % (
            __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "\n".join(report_lines)))


if __name__ == "__main__":
    main()