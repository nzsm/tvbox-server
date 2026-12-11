# -*- coding: utf-8 -*-
"""云编译主入口：干净基座 + V8 独有类 -> 双 jar（全量 / 精简）

【自包含版】本文件不再 import merge_engine.py，四个素材也由脚本自己下载并校验。
仓库里只要放这一个 py 文件 + 一个 workflow 就能跑，缺什么自动补什么。
    ★ 外链会过期：素材优先读仓库内 assets/<同名文件>，找不到才走 URL 下载。

素材（自动下载，逐个 dex 比 MD5，不对就失败）：
    qist_spider_v8.jar     V8 全量 (7 dex)      22,087,575 B
    qist_spider_nop.jar    干净基座 (5 dex)     13,454,716 B
    tools_all.jar          baksmali+smali fat   5,086,583 B
    jc-1.48.jar            jcommander 1.48        63,504 B

    author_spider.dex      作者私版 dex（930 类，含 XBPQ 系源实际依赖的实现）
                           仓库内 assets/author_spider.dex，不走外链
                           并入规则：同名类以作者版为准（VIP 配置就是照它写的），
                           设 AUTHOR_WIN=0 可反过来让基座版优先。

为什么必须比 dex MD5、不能只比文件大小：
    仓库里那份 jar/all_qist_spider.jar 同样有 7 个 dex、每个 dex 大小也逐个相同，
    但 MD5 全不一致 —— 它是汇编往返过的版本，混淆类被重排，同名类里装的是另一份
    实现（实测 63 个类方法数对不上：Hxq 少 46 个、merge/J/i 多 16 个）。
    用它编出来的包类名齐全、重复类也是 0，但内容不是同一份。只看大小会漏掉这个。

一条命令跑完全流程：
    python3 build_clean.py

阶段可单跑：
    python3 build_clean.py disasm     # 逐 dex 反汇编
    python3 build_clean.py combine    # 剔加壳 + 按类名合并去重
    python3 build_clean.py build      # 分 dex 汇编 + 打两个 jar
    python3 build_clean.py verify     # 成品自检（重复类必须为 0）

环境变量：
    JAVA_MEM            默认 1600m
    DEX_METHOD_TARGET   默认 22000
    V8_JAR / NOP_JAR / TOOL_ALL / JC_JAR   覆盖素材路径（会先校验，不合格就不用）
"""
import os, sys, re, shutil, subprocess, hashlib, zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(BASE, ".merge_tmp")
OUTDIR = os.path.join(BASE, "jar")

# ---------------- 素材定义：URL + 逐 dex 指纹 ----------------
ASSETS = {
    "qist_spider_v8.jar": (
        "https://aka.doubaocdn.com/s/ZIZVA3J3JH",
        {
            "classes.dex":  (8328632, "f391d1cb9458385802193690adbdda37"),
            "classes2.dex": (5529248, "b256e1b6d44377a72fa6e47bc327d989"),
            "classes3.dex": (3768200, "3861714a1c25df4bd0ff1df055ccf8c9"),
            "classes4.dex": (3767656, "aca8891fac66c30d86ed2916865da262"),
            "classes5.dex": (3977380, "10c6e6d3b2bc7d274e33046288ca3590"),
            "classes6.dex": (3170720, "979f4e06a490027563efd3cd3862cfcc"),
            "classes7.dex": (1963196, "02139bd3379dd1a57b4127df21c33469"),
        },
        None),
    "qist_spider_nop.jar": (
        "https://aka.doubaocdn.com/s/i8b6vM6mUh",
        {
            "classes.dex":  (4815112, "23f09e9f6960b1539cd5fd828f9ef230"),
            "classes2.dex": (6330456, "319a6cec8216dcf8f3ad4493812d095c"),
            "classes3.dex": (6322260, "d9d0c0e11461f8d850004a7864f41b8f"),
            "classes4.dex": (10453960, "14fd2fe996d7415ef9fec0b1d9fde268"),
            "classes5.dex": (8444644, "10041e55889f0fe42966ee427965680c"),
        },
        None),
    "tools_all.jar": ("https://aka.doubaocdn.com/s/TKVwsGvUUn", None, 5086583),
    "jc-1.48.jar": ("https://aka.doubaocdn.com/s/nKRHYdHHiV", None, 63504),
}


def _download(url, dst):
    r = subprocess.run(["curl", "-fL", "--retry", "3", "--retry-delay", "2",
                        "--connect-timeout", "20", "-o", dst, url],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return r.returncode == 0


def _check(p, dexexp, size_only):
    """返回 (ok, 说明)"""
    if not os.path.exists(p):
        return False, "文件不存在"
    if dexexp:
        try:
            with zipfile.ZipFile(p) as z:
                bad = []
                for dn, (sz, md5) in dexexp.items():
                    if dn not in z.namelist():
                        bad.append("%s 缺失" % dn); continue
                    d = z.read(dn)
                    if (len(d), hashlib.md5(d).hexdigest()) != (int(sz), md5):
                        bad.append("%s 指纹不符(%s)" % (dn, hashlib.md5(d).hexdigest()[:10]))
                if bad:
                    return False, "; ".join(bad[:3])
                return True, "%d dex 指纹全对（原始素材）" % len(dexexp)
        except Exception as e:
            return False, "不是合法 jar: %s" % e
    got = os.path.getsize(p)
    if abs(got - size_only) > size_only * 0.2:
        return False, "尺寸 %d，期望 %d" % (got, size_only)
    return True, "%d B" % got


def ensure_assets():
    """确保四件素材存在且指纹正确。不合格就重新下载；再不合格就退出。"""
    paths = {}
    ok_all = True
    for fname, (url, dexexp, size_only) in ASSETS.items():
        p = os.environ.get({"qist_spider_v8.jar": "V8_JAR",
                            "qist_spider_nop.jar": "NOP_JAR",
                            "tools_all.jar": "TOOL_ALL",
                            "jc-1.48.jar": "JC_JAR"}[fname])
        if not p:
            p = os.path.join(BASE, fname)
        ok, msg = _check(p, dexexp, size_only)
        if ok:
            print("OK   %s %s" % (fname, msg))
            paths[fname] = p
            continue
        # 先找仓库里自带的素材（assets/ 或仓库根目录）。仓库内文件永久有效，
        # 不依赖任何外链 —— 外链会过期，本次四个 /s/ 短链就是全部 "url is expired"。
        for cand in (os.path.join(BASE, "assets", fname), os.path.join(BASE, fname)):
            if os.path.abspath(cand) == os.path.abspath(p):
                continue
            ok2, msg2 = _check(cand, dexexp, size_only)
            if ok2:
                print("OK   %s 用仓库内副本 %s（%s）" % (fname, os.path.relpath(cand, BASE), msg2))
                paths[fname] = cand
                ok = True
                break
        if ok:
            continue
        print("     %s %s -> 尝试下载 %s" % (fname, msg, url))
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception:
                pass
        if not _download(url, p):
            print("FAIL %s 下载失败（链接过期/网络不通）；"
                  "可把素材放进仓库 assets/ 目录后重跑" % fname)
            ok_all = False
            continue
        ok, msg = _check(p, dexexp, size_only)
        if not ok:
            print("FAIL %s 下载后仍不对: %s" % (fname, msg))
            ok_all = False
        else:
            print("OK   %s %s" % (fname, msg))
            paths[fname] = p
    if not ok_all:
        print("x 素材校验未通过，停止（不会用错素材凑合编译）")
        print("  修复：把 4 个素材放进仓库 assets/（永久有效），或更新 ASSETS 里的下载地址")
        sys.exit(2)
    return paths


PATHS = ensure_assets()
NOP_JAR = PATHS["qist_spider_nop.jar"]
V8_JAR = PATHS["qist_spider_v8.jar"]
TOOL_ALL = PATHS["tools_all.jar"]
JC_JAR = PATHS["jc-1.48.jar"]

JAVA = os.environ.get("JAVA", "java")
JAVA_MEM = os.environ.get("JAVA_MEM", "1600m")
JAVA_XMX = "-Xmx" + JAVA_MEM
DEX_METHOD_TARGET = int(os.environ.get("DEX_METHOD_TARGET", "22000"))
SMALI_CP = TOOL_ALL + ":" + JC_JAR

DIR_NOP = os.path.join(TMP, "smali_nop")
DIR_V8 = os.path.join(TMP, "smali_v8")
DIR_CLEAN = os.path.join(TMP, "smali_clean")
DIR_COMB = os.path.join(TMP, "smali_combined")
DIR_SRC = os.path.join(TMP, "smali_src")
DIR_AUTH = os.path.join(TMP, "smali_author")

# 作者私版 dex：唯一不走外链的素材，必须放在仓库 assets/ 里（永久有效）
AUTHOR_DEX = os.environ.get("AUTHOR_DEX") or os.path.join(BASE, "assets", "author_spider.dex")
AUTHOR_MD5 = "4b58918df0c90420e9d443dd571f9844"
# 1=同名类用作者版（默认，VIP 源依赖它）；0=同名类用基座版
AUTHOR_WIN = os.environ.get("AUTHOR_WIN", "1").strip().lower() not in ("0", "false", "no", "off")

# 成品必须存在的类（构建完逐项断言，缺一个就失败，不交半成品）
MUST_HAVE = [
    # XBPQ / 香雅情系：中文键名 + && 分隔那套源的执行类
    "Lcom/github/catvod/spider/XYQHiker;",
    "Lcom/github/catvod/spider/XBPQ;",
    # csp_XPath 系
    "Lcom/github/catvod/spider/XPath;",
    "Lcom/github/catvod/spider/XPathMac;",
    # VIP 配置 62 条 type:3 实际用到的 16 个类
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

# 上游活源：每次构建都重新下载最新版，谁更新了就自动吸收进来。
# 只吸收 Lcom/github/catvod/ 开头的类（爬虫/解析器/工具），不碰框架支撑类，避免版本冲突。
UPSTREAM = [
    ("qist",      "https://raw.githubusercontent.com/qist/tvbox/master/jar/spider.jar"),
    ("baohe",     "https://gitee.com/baohe2025/bh/raw/master/spider.jar"),
    ("yoursmile", "https://jihulab.com/yoursmile77/TVBox/-/raw/master/Yoursmile.jar"),
    ("666pg",     "https://raw.githubusercontent.com/666tv/69/main/jar/pg.jar"),
    ("666tv",     "https://raw.githubusercontent.com/666tv/69/main/jar/66tv.jar"),
    ("gaopg",     "https://raw.githubusercontent.com/gaotianliuyun/gao/master/jar/pg.jar"),
    ("XBPQ",      "https://raw.githubusercontent.com/gaotianliuyun/gao/master/jar/XBPQ.jar"),
    ("XYQ",       "https://raw.githubusercontent.com/gaotianliuyun/gao/master/jar/XYQ.jar"),
]
UPSTREAM_PREFIX = "Lcom/github/catvod/"

CLS_RE = re.compile(r'^\.class\s+(?:[^\n]*?\s)?(L[^;]+;)\s*$', re.M)
KILL_PREFIX = ("np/", "com/github/catvod/parser/merge/",
               "com/github/catvod/spider/merge/",
               "com/github/catvod/spider/mergeguard/")
KILL_REF = re.compile(
    r'L(?:np/|com/github/catvod/parser/merge/'
    r'|com/github/catvod/spider/merge/|com/github/catvod/spider/mergeguard/)[^;]*;')


def smali_files(root):
    for dp, _, fn in os.walk(root):
        for f in fn:
            if f.endswith(".smali"):
                yield os.path.join(dp, f)


def class_of(p):
    try:
        with open(p, encoding="utf-8", errors="ignore") as fh:
            head = fh.read(3000)
    except Exception:
        return None
    m = CLS_RE.search(head)
    return m.group(1) if m else None


# 框架硬入口：绝不允许被作者私版 / 上游源覆盖，否则 Init 方法数掉到 13，
# 全部源一起转圈（缺 interceptActivityStart / getConfigActivity / saveConfig / startGoProxy / post）
CORE_CLASSES = {
    "com/github/catvod/spider/Init",
    "com/github/catvod/spider/Init$1",
    "com/github/catvod/spider/Init$Loader",
    "com/github/catvod/spider/Proxy",
}


def is_core_class(c):
    if not c:
        return False
    s = c.replace(";", "")
    if s.startswith("L"):
        s = s[1:]
    return s in CORE_CLASSES


def preflight():
    print("输入就绪：")
    print("   nop   %s (%.2f MB)" % (NOP_JAR, os.path.getsize(NOP_JAR) / 1048576))
    print("   v8    %s (%.2f MB)" % (V8_JAR, os.path.getsize(V8_JAR) / 1048576))
    print("   tools %s / %s" % (os.path.basename(TOOL_ALL), os.path.basename(JC_JAR)))


# ---------------- 1) 逐 dex 反汇编 ----------------------------
def disasm_one(jar, outdir, strict=True):
    if os.path.exists(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir, exist_ok=True)
    dexdir = os.path.join(TMP, "_dex_" + os.path.basename(outdir))
    shutil.rmtree(dexdir, ignore_errors=True)
    os.makedirs(dexdir, exist_ok=True)
    with zipfile.ZipFile(jar) as z:
        dexes = sorted([n for n in z.namelist() if n.endswith(".dex")])
        for n in dexes:
            z.extract(n, dexdir)
    print("  %s: %d 个 dex -> 逐个反汇编" % (os.path.basename(jar), len(dexes)))
    ok = 0
    for i, n in enumerate(dexes, 1):
        d = os.path.join(dexdir, n)
        o = os.path.join(outdir, "dex%d" % i)
        r = subprocess.run([JAVA, JAVA_XMX, "-cp", SMALI_CP,
                            "org.jf.baksmali.Main", "d", "-o", o, d],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        cnt = sum(len(fs) for _, _, fs in os.walk(o)) if os.path.isdir(o) else 0
        print("    dex%d -> %d smali rc=%d" % (i, cnt, r.returncode))
        if r.returncode != 0:
            print("    x %s" % r.stderr.decode("utf-8", "ignore")[-400:])
        else:
            ok += 1
    if ok != len(dexes):
        print("x 反汇编不全：%d/%d 成功" % (ok, len(dexes)))
        if strict:
            sys.exit(3)
        return False
    total = sum(len(fs) for _, _, fs in os.walk(outdir))
    print("  %s 合计 %d smali" % (os.path.basename(outdir), total))
    return True


def disasm_dex(dex, outdir):
    """单个 dex 反汇编（作者素材是裸 dex，不是 jar）"""
    if os.path.exists(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir, exist_ok=True)
    r = subprocess.run([JAVA, JAVA_XMX, "-cp", SMALI_CP,
                        "org.jf.baksmali.Main", "d", "-o", outdir, dex],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    cnt = sum(len(fs) for _, _, fs in os.walk(outdir))
    print("  author: %d smali rc=%d" % (cnt, r.returncode))
    if r.returncode != 0:
        print("  x %s" % r.stderr.decode("utf-8", "ignore")[-400:])
        return False
    return True


def check_author_dex():
    if not os.path.exists(AUTHOR_DEX):
        print("x 缺少作者素材 %s" % AUTHOR_DEX)
        print("  修复：把作者 dex（2,010,736 B / md5 %s）放到仓库 assets/author_spider.dex"
              % AUTHOR_MD5)
        return False
    md5 = hashlib.md5(open(AUTHOR_DEX, "rb").read()).hexdigest()
    got = os.path.getsize(AUTHOR_DEX)
    if md5 != AUTHOR_MD5:
        print("x 作者素材指纹不符：%d B / md5 %s（期望 2010736 B / %s）"
              % (got, md5, AUTHOR_MD5))
        return False
    print("OK   author_spider.dex %d B / md5 %s（930 类）" % (got, md5))
    return True


def stage_disasm():
    os.makedirs(TMP, exist_ok=True)
    disasm_one(NOP_JAR, DIR_NOP)
    disasm_one(V8_JAR, DIR_V8)
    if check_author_dex():
        if not disasm_dex(AUTHOR_DEX, DIR_AUTH):
            print("x 作者 dex 反汇编失败")
            sys.exit(3)
    else:
        print("x 作者素材不可用，停止（本轮不产出缺类的成品）")
        sys.exit(3)


def _count_methods(p):
    try:
        with open(p, encoding="utf-8", errors="ignore") as fh:
            return sum(1 for ln in fh if ln.lstrip().startswith(".method"))
    except Exception:
        return 0


def stage_upstream():
    """从上游活源拉最新 jar 并反汇编。失败的源跳过，不阻塞整体。"""
    if os.environ.get("UPSTREAM", "on").strip().lower() in ("off", "0", "no", "false"):
        print("UPSTREAM=off：跳过上游并入，只编基座 + V8（稳定模式）")
        shutil.rmtree(DIR_SRC, ignore_errors=True)
        return
    shutil.rmtree(DIR_SRC, ignore_errors=True)
    os.makedirs(DIR_SRC, exist_ok=True)
    got = []
    for name, url in UPSTREAM:
        p = os.path.join(TMP, "src_%s.jar" % name)
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception:
                pass
        if not _download(url, p):
            print("SKIP %-10s 下载失败" % name)
            continue
        try:
            with zipfile.ZipFile(p) as z:
                dexes = [n for n in z.namelist() if n.endswith(".dex")]
            if not dexes:
                print("SKIP %-10s 不含 dex" % name)
                continue
        except Exception as e:
            print("SKIP %-10s 不是合法 jar (%s)" % (name, e))
            continue
        print("OK   %-10s %.2f MB / %d dex" % (name, os.path.getsize(p) / 1048576, len(dexes)))
        if not disasm_one(p, os.path.join(DIR_SRC, name), strict=False):
            print("SKIP %-10s 反汇编不全，整源丢弃" % name)
            shutil.rmtree(os.path.join(DIR_SRC, name), ignore_errors=True)
            continue
        got.append(name)
    print("上游可用源 %d/%d: %s" % (len(got), len(UPSTREAM),
                                ", ".join(got) if got else "无"))


# ---------------- 2) 剔加壳 + 合并去重 ---------------------------
def stage_combine():
    if not (os.path.isdir(DIR_NOP) and os.path.isdir(DIR_V8)):
        print("x 缺少反汇编结果，先跑 disasm")
        sys.exit(3)

    print("[1] 复制 V8 并删除加壳目录")
    shutil.rmtree(DIR_CLEAN, ignore_errors=True)
    shutil.copytree(DIR_V8, DIR_CLEAN)
    killed = 0
    for dp, dn, fn in list(os.walk(DIR_CLEAN)):
        rel = os.path.relpath(dp, DIR_CLEAN).replace(os.sep, "/")
        if rel == ".":
            continue
        for pre in KILL_PREFIX:
            pre = pre.rstrip("/")
            if rel == pre or rel.startswith(pre + "/"):
                shutil.rmtree(dp, ignore_errors=True)
                killed += 1
                break
    print("   删除加壳目录数: %d" % killed)

    print("[2] 传递删除引用了加壳类的文件")
    it = 0
    while True:
        it += 1
        n = 0
        for p in list(smali_files(DIR_CLEAN)):
            rel = os.path.relpath(p, DIR_CLEAN).replace(os.sep, "/")
            if any(rel.startswith(x) for x in KILL_PREFIX):
                continue
            try:
                txt = open(p, encoding="utf-8", errors="ignore").read()
            except Exception:
                continue
            if KILL_REF.search(txt):
                os.remove(p)
                n += 1
        print("   第 %d 轮删除 %d" % (it, n))
        if n == 0 or it >= 10:
            break

    print("[3] 干净基座 + V8 独有类 -> 合并区")
    shutil.rmtree(DIR_COMB, ignore_errors=True)
    shutil.copytree(DIR_NOP, DIR_COMB)
    nop_cls = set()
    for p in smali_files(DIR_NOP):
        c = class_of(p)
        if c:
            nop_cls.add(c)
    added = 0
    for p in smali_files(DIR_CLEAN):
        c = class_of(p)
        if not c or c in nop_cls:
            continue
        rel = os.path.relpath(p, DIR_CLEAN)
        dst = os.path.join(DIR_COMB, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(p, dst)
        nop_cls.add(c)
        added += 1
    print("   补入 V8 独有类: %d" % added)

    print("[3.5] 并入上游活源（同名类留方法数更多的实现）")
    if not os.path.isdir(DIR_SRC) or not os.listdir(DIR_SRC):
        print("   上游无可用源，跳过（本次只编基座+V8）")
    else:
        idx = {}
        for p in smali_files(DIR_COMB):
            c = class_of(p)
            if c:
                idx[c] = (p, _count_methods(p))
        up_added = up_repl = up_skip = 0
        for name, _ in UPSTREAM:
            d = os.path.join(DIR_SRC, name)
            if not os.path.isdir(d):
                continue
            a = r = s = 0
            for p in smali_files(d):
                c = class_of(p)
                if not c or not c.startswith(UPSTREAM_PREFIX):
                    continue
                m = _count_methods(p)
                if c in idx:
                    op, om = idx[c]
                    if m > om:
                        shutil.copy2(p, op)
                        idx[c] = (op, m)
                        r += 1
                    else:
                        s += 1
                else:
                    rel = os.path.relpath(p, d)
                    dst = os.path.join(DIR_COMB, rel)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(p, dst)
                    idx[c] = (dst, m)
                    a += 1
            print("   %-10s 新增 %d / 覆盖 %d / 保留原 %d" % (name, a, r, s))
            up_added += a; up_repl += r; up_skip += s
        print("   上游合计：新增 %d / 覆盖 %d / 保留原 %d" % (up_added, up_repl, up_skip))

    print("[3.6] 作者私版类先并入合并区（占位，真正覆盖在 [4] 之后做）")
    if os.path.isdir(DIR_AUTH) and os.listdir(DIR_AUTH):
        add = 0
        for pth in smali_files(DIR_AUTH):
            if is_core_class(class_of(pth)):
                continue
            rel = os.path.relpath(pth, DIR_AUTH)
            dst = os.path.join(DIR_COMB, "_author", rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(pth, dst)
            add += 1
        print("   作者类 暂存 %d 个（_author/ 下，去重后统一覆盖）" % add)
    else:
        print("   无作者反汇编结果，跳过")

    print("[4] 按类名全局去重（同名只留一份）")
    seen = {}
    removed = 0
    for p in list(smali_files(DIR_COMB)):
        c = class_of(p)
        if not c:
            continue
        if c in seen:
            os.remove(p)
            removed += 1
        else:
            seen[c] = p
    print("   去重删除: %d | 最终唯一类: %d" % (removed, len(seen)))

    print("[5] 作者私版最终覆盖（必须在去重之后，否则会被同名的第 2、3 份顶掉）")
    if os.path.isdir(DIR_AUTH) and os.listdir(DIR_AUTH):
        idx = {}
        for pth in smali_files(DIR_COMB):
            c = class_of(pth)
            if c:
                idx[c] = pth
        cover = add = keep = 0
        for pth in smali_files(DIR_AUTH):
            c = class_of(pth)
            if not c:
                continue
            if is_core_class(c):
                keep += 1
                continue
            if c in idx and "/_author/" not in idx[c].replace(os.sep, "/"):
                if AUTHOR_WIN:
                    shutil.copy2(pth, idx[c])
                    cover += 1
                else:
                    keep += 1
        print("   作者类 %s：覆盖同名 %d / 保留基座版 %d / 最终唯一类 %d"
              % ("优先" if AUTHOR_WIN else "让位", cover, keep, len(idx)))
    # [6] 22 版 Init 家族强制覆盖（作者增强版：关键词过滤 + 云盘名称替换）
    init22 = os.path.join(BASE, "assets", "init22")
    if os.path.isdir(init22) and os.listdir(init22):
        hit = 0
        # 合并区真实结构是 smali_combined/dex1..dexN/com/...，必须写进带 Init 的那个 dex 子目录
        for sub in sorted(os.listdir(DIR_COMB)):
            sp = os.path.join(DIR_COMB, sub, "com", "github", "catvod", "spider")
            if not os.path.isdir(sp) or not os.path.isfile(os.path.join(sp, "Init.smali")):
                continue
            for f in sorted(os.listdir(init22)):
                if f.endswith(".smali"):
                    shutil.copy2(os.path.join(init22, f), os.path.join(sp, f))
            hit += 1
        # 清掉误放在合并区根部的那份（会与 dex 里的重名，导致汇编报错后被当毒类删掉）
        stray = os.path.join(DIR_COMB, "com", "github", "catvod", "spider")
        if os.path.isdir(stray):
            shutil.rmtree(os.path.join(DIR_COMB, "com"), ignore_errors=True)
        print("[6] 22版 Init 家族覆盖 %d 处（Init 22 方法）" % hit)
    print("OK combine 完成")


# ---------------- 3) 分 dex 汇编 + 打包 ---------------------------
def _methods_in(d):
    out = []
    for root, _, fs in os.walk(d):
        for f in fs:
            if f.endswith(".smali"):
                rel = os.path.relpath(os.path.join(root, f), d).replace("\\", "/")
                m = sum(1 for ln in open(os.path.join(root, f), encoding="utf-8", errors="ignore")
                        if ln.lstrip().startswith(".method"))
                out.append((rel, m))
    return out


def assemble_group(gdir, outdex):
    for attempt in range(1, 7):
        r = subprocess.run([JAVA, JAVA_XMX, "-cp", SMALI_CP,
                            "org.jf.smali.Main", "assemble", "-o", outdex, gdir],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if r.returncode == 0 and os.path.exists(outdex):
            return True
        err = r.stderr.decode("utf-8", "ignore")
        # 一次清掉本轮错误里出现的所有毒类，避免每轮只删一个导致重试轮耗尽
        poisons = set(re.findall(r"Lcom/[\w/$]+;", err))
        removed = 0
        for pcls in poisons:
            poison = os.path.join(gdir, pcls.replace("L", "", 1).replace(";", ".smali"))
            if os.path.isfile(poison):
                print("  ! 删除毒类 %s" % pcls)
                os.remove(poison)
                removed += 1
        if removed:
            continue
        print("  x 汇编失败(第%d轮): %s" % (attempt, err[-500:]))
        break
    return False


def build_dex(rel_list, merged_smali, prefix, tag, override=None):
    """把 rel_list 里的类按方法数分组并汇编为 dex，返回 dex 路径列表。

    override: {rel: 绝对路径}，指定某些类从别的目录取源文件（精简体并入作者私版用）。
    """
    override = override or {}
    methods = dict(_methods_in(merged_smali))
    for rel, absf in override.items():
        if rel not in methods and os.path.isfile(absf):
            methods[rel] = sum(1 for ln in open(absf, encoding="utf-8", errors="ignore")
                               if ln.lstrip().startswith(".method"))
    files = [(rel, methods[rel]) for rel in rel_list if rel in methods]
    files.sort()
    groups, cur, cm = [], [], 0
    for rel, m in files:
        if cur and cm + m > DEX_METHOD_TARGET:
            groups.append(cur); cur = []; cm = 0
        cur.append((rel, m)); cm += m
    if cur:
        groups.append(cur)
    print("  %s: %d 类 / %d 方法，分 %d 组 %s" % (
        tag, len(files), sum(m for _, m in files), len(groups),
        [sum(m for _, m in g) for g in groups]))
    dex_files = []
    for gi, g in enumerate(groups, 1):
        gdir = os.path.join(TMP, "%sg%d" % (prefix, gi))
        # 必须先清空旧组目录，否则上一轮残留的类会被一起汇编进 dex
        if os.path.isdir(gdir):
            shutil.rmtree(gdir, ignore_errors=True)
        os.makedirs(gdir, exist_ok=True)
        for rel, _ in g:
            dst = os.path.join(gdir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy(override.get(rel) or os.path.join(merged_smali, rel), dst)
        outdex = os.path.join(TMP, "%sclasses%s.dex" % (prefix, "" if gi == 1 else str(gi)))
        if assemble_group(gdir, outdex):
            dex_files.append(outdex)
    return dex_files


def pack_jar(out, dex_files, assets, strip_so=False):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        # dex 统一标准命名 classes.dex / classes2.dex ...（TVBox/Android 只认这套）
        for i, df in enumerate(dex_files, 1):
            z.write(df, "classes.dex" if i == 1 else "classes%d.dex" % i)
        for n, d in assets.items():
            if strip_so and (".so" in n.lower() or n.endswith(".so")):
                continue
            z.writestr(n, d)
    md5 = hashlib.md5(open(out, "rb").read()).hexdigest()
    print("  OK %s: %.2fMB | %d dex | MD5 %s%s" % (
        os.path.basename(out), os.path.getsize(out) / 1048576, len(dex_files), md5,
        " | 已去.so" if strip_so else ""))
    open(out + ".md5", "w").write(md5)


def stage_build():
    if not os.path.isdir(DIR_COMB):
        print("x 缺少合并结果，先跑 combine")
        sys.exit(3)

    # 精简版：干净基座 + 作者私版（不吸收 V8 / 上游第三方）
    seen = {}
    for p in smali_files(DIR_NOP):
        c = class_of(p)
        if c and c not in seen:
            seen[c] = os.path.relpath(p, DIR_NOP).replace(os.sep, "/")
    nop_rels = list(seen.values())
    # 精简体同样要并入作者私版：同名用作者版，基座没有的补进来
    override = {}
    author_cls = {}
    for p in smali_files(DIR_AUTH):
        c = class_of(p)
        if c and c not in author_cls:
            author_cls[c] = p
    rep = new = 0
    for c, p in author_cls.items():
        if is_core_class(c):
            # 框架入口只认 nop/V8 基座版本，作者版 Init(13) 会把功能砍掉
            continue
        rel = "_author/" + os.path.relpath(p, DIR_AUTH).replace(os.sep, "/")
        if c in seen:
            nop_rels.remove(seen[c])
            rep += 1
        else:
            new += 1
        nop_rels.append(rel)
        override[rel] = p
    print("精简版并入作者类: 覆盖 %d / 新增 %d" % (rep, new))
    print("精简版基座类: %d" % len(nop_rels))
    dex_lite = build_dex(set(nop_rels), DIR_NOP, "l_", "精简版", override=override)
    if not dex_lite:
        print("x 精简版汇编失败")
        sys.exit(4)
    os.makedirs(OUTDIR, exist_ok=True)
    pack_jar(os.path.join(OUTDIR, "qist_spider_lite.jar"), dex_lite, {}, strip_so=True)

    # 全量版：合并区全部类
    all_rels = [os.path.relpath(p, DIR_COMB).replace(os.sep, "/")
                for p in smali_files(DIR_COMB)]
    print("全量版类: %d" % len(all_rels))
    dex_full = build_dex(set(all_rels), DIR_COMB, "f_", "全量版")
    if not dex_full:
        print("x 全量版汇编失败")
        sys.exit(4)
    pack_jar(os.path.join(OUTDIR, "qist_spider.jar"), dex_full, {}, strip_so=True)
    print("OK build 完成")


# ---------------- 4) 成品自检（重复类必须为 0）---------------
def _dex_classes(data):
    """直接解析 dex 的 class_def，返回 {类描述符: 方法数}。不依赖 baksmali，秒级。"""
    import struct

    def uleb(b, o):
        r = sh = 0
        while True:
            x = b[o]; o += 1
            r |= (x & 0x7f) << sh
            if not x & 0x80:
                return r, o
            sh += 7

    assert data[:4] == b"dex\n", "不是 dex"
    str_off = struct.unpack_from("<I", data, 0x3C)[0]
    type_off = struct.unpack_from("<I", data, 0x44)[0]
    n_type = struct.unpack_from("<I", data, 0x40)[0]
    cls_size, cls_off = struct.unpack_from("<II", data, 0x60)

    def gs(i):
        off = struct.unpack_from("<I", data, str_off + i * 4)[0]
        _, o = uleb(data, off)
        return data[o:data.index(b"\x00", o)].decode("utf-8", "replace")

    types = [gs(struct.unpack_from("<I", data, type_off + i * 4)[0]) for i in range(n_type)]
    out = {}
    for i in range(cls_size):
        p0 = cls_off + i * 32
        cidx = struct.unpack_from("<I", data, p0)[0]
        cdo = struct.unpack_from("<I", data, p0 + 24)[0]
        if not cdo:
            out.setdefault(types[cidx], 0)
            continue
        o = cdo
        _, o = uleb(data, o)
        _, o = uleb(data, o)
        dm, o = uleb(data, o)
        vm, o = uleb(data, o)
        out.setdefault(types[cidx], dm + vm)
    return out


def verify_jar(jar):
    print("=" * 60)
    print("%s  %.2f MB" % (os.path.basename(jar), os.path.getsize(jar) / 1048576))
    with zipfile.ZipFile(jar) as z:
        dexes = [n for n in z.namelist() if n.endswith(".dex")]
        so = [n for n in z.namelist() if n.lower().endswith(".so")]
        tmp = os.path.join(TMP, "_verify_" + os.path.basename(jar).replace(".jar", ""))
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        allcls = {}
        dup = 0
        for d in dexes:
            p = os.path.join(tmp, d)
            with open(p, "wb") as fh:
                fh.write(z.read(d))
            o = p + "_smali"
            r = subprocess.run([JAVA, JAVA_XMX, "-cp", SMALI_CP,
                                "org.jf.baksmali.Main", "d", "-o", o, p],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            if r.returncode != 0:
                print("  x %s 反汇编失败: %s" % (d, r.stderr.decode("utf-8", "ignore")[-200:]))
                continue
            cnt = 0
            for dp, _, fn in os.walk(o):
                for f in fn:
                    if not f.endswith(".smali"):
                        continue
                    cnt += 1
                    c = class_of(os.path.join(dp, f))
                    if not c:
                        continue
                    if c in allcls:
                        dup += 1
                    else:
                        allcls[c] = True
            print("  %s: %d smali" % (d, cnt))
    sp = sum(1 for c in allcls if c.startswith("Lcom/github/catvod/spider/"))
    print("  dex=%d | .so=%s | 唯一类=%d | 重复类=%d | spider 包类=%d"
          % (len(dexes), so if so else "无", len(allcls), dup, sp))
    # 作者私版一致性：光"类存在"不算数，方法数必须和作者原始 dex 完全对上
    adiff = []
    if os.path.isfile(AUTHOR_DEX):
        try:
            acls = _dex_classes(open(AUTHOR_DEX, "rb").read())
            got = {}
            with zipfile.ZipFile(jar) as z:
                for d in sorted(n for n in z.namelist() if n.endswith(".dex")):
                    for k, v in _dex_classes(z.read(d)).items():
                        got.setdefault(k, v)
            adiff = [c for c in acls
                     if got.get(c) != acls[c] and not is_core_class(c)]
            if adiff:
                print("  x 作者类被顶掉 %d 个，例：%s" % (len(adiff), "、".join(
                    "%s %s≠%s" % (c.split("/")[-1].rstrip(";"), got.get(c), acls[c])
                    for c in adiff[:6])))
            else:
                print("  OK 作者私版 %d 类方法数全部一致（未被同名类顶掉）" % len(acls))
        except Exception as e:
            print("  ! 作者类校验异常：%s" % e)
            adiff = ["ERR"]
    miss = [c for c in MUST_HAVE if c not in allcls]
    if miss:
        print("  x 缺关键类 %d 个：%s"
              % (len(miss), ", ".join(m.split("/")[-1].rstrip(";") for m in miss)))
    else:
        print("  OK 关键类全在：XYQHiker / XBPQ / XPath / XPathMac + VIP 所需 16 类")
    return {"jar": os.path.basename(jar), "dex": len(dexes), "so": len(so), "adiff": adiff,
            "classes": len(allcls), "dup": dup, "spider": sp, "miss": miss}


def stage_verify():
    report = []
    for f in ("qist_spider_lite.jar", "qist_spider.jar"):
        p = os.path.join(OUTDIR, f)
        if not os.path.exists(p):
            print("x 缺少产物 %s" % p)
            sys.exit(5)
        report.append(verify_jar(p))
    bad = [r for r in report if r["dup"] > 0]
    if bad:
        print("x 去重不彻底：%s" % ", ".join(
            "%s 重复 %d" % (r["jar"], r["dup"]) for r in bad))
        sys.exit(6)
    lack = [r for r in report if r["miss"]]
    if lack:
        print("x 成品缺关键类：%s" % ", ".join(
            "%s 缺 %d" % (r["jar"], len(r["miss"])) for r in lack))
        sys.exit(7)
    ad = [r for r in report if r.get("adiff")]
    if ad:
        print("x 作者私版类被同名类顶掉：%s" % ", ".join(
            "%s %d 个" % (r["jar"], len(r["adiff"])) for r in ad))
        sys.exit(8)
    print("OK 两个 jar 均通过：重复类 0、关键类齐、作者类方法数一致")
    print("OK 两个 jar 重复类均为 0")


STAGES = {"disasm": stage_disasm, "upstream": stage_upstream, "combine": stage_combine,
          "build": stage_build, "verify": stage_verify}


def main():
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    preflight()
    if stage == "all":
        for s in ("disasm", "upstream", "combine", "build", "verify"):
            print("\n########## %s ##########" % s)
            STAGES[s]()
    else:
        STAGES[stage]()


if __name__ == "__main__":
    main()
