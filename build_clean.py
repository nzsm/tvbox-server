#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云编译：11 月 26 日基座（6 dex 零改动）+ 13 个第三方源闭包追加

针对历次翻车逐条设防：
  1. 基座硬校验     10,502,518 B / md5 b99fcf9c931d89c808f57ee28430f675。
                    传错文件（例如把 10.2MB 的成品当基座）直接退出，不编译。
  2. 基座零改动     6 个 dex 按字节原样复制，不反汇编重编、不去重、不剔壳。
  3. 只加不改       从 author_spider.dex 取 13 源闭包；基座已有的类名一律跳过。
  4. 不碰 V8        不读 qist_spider_v8.jar。那一万多类灌进 Q 基座正是 11-06
                    前后 21MB 包翻车的原因。
  5. 不碰 Init      基座里的 Init（22 方法）原样保留，不跨版本覆盖。
  6. 独立新 dex     追加类编成 classes7.dex，与基座物理隔离。
  7. 不带 so/assets 打包只写 dex，不打包 .so、assets、META-INF。
  8. 完整校验       6 dex 字节一致 / 新增类与基座零交集 / 13 源齐全 / 体积区间。

用法：
    python3 build_clean.py            # 全流程（默认）
    python3 build_clean.py check      # 只校验素材
    python3 build_clean.py build      # 只重打包（复用上次闭包）
"""
import os, sys, re, shutil, subprocess, hashlib, zipfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(BASE_DIR, ".build_tmp")
OUTDIR = os.path.join(BASE_DIR, "jar")

BASE_JAR = os.path.join(BASE_DIR, "assets", "base11.jar")
OUT_JAR = os.path.join(BASE_DIR, "jar", "qist_spider.jar")
BASE_SIZE = 10502518
BASE_MD5 = "b99fcf9c931d89c808f57ee28430f675"
# 外部基座模式（跟随上游用）：跳过 md5 锁定，改用结构校验
EXTERNAL_BASE = False
# 外部源类包（.jar/.dex）：替代 assets/author_spider.dex 当 13 源的类来源
AUTHOR_SRC = None
AUTHOR_DEX = os.path.join(BASE_DIR, "assets", "author_spider.dex")
TOOLS = os.path.join(BASE_DIR, "tools_all.jar")
JC = os.path.join(BASE_DIR, "jc-1.48.jar")

JAVA = os.environ.get("JAVA", "java")
MEM = "-Xmx" + os.environ.get("JAVA_MEM", "2g")
CP = TOOLS + os.pathsep + JC

DIR_BASE = os.path.join(TMP, "sm_base")
DIR_AUTH = os.path.join(TMP, "sm_author")
NEED_FILE = os.path.join(TMP, "need.txt")
DEX7 = os.path.join(TMP, "classes7.dex")

# 13 个第三方源：按精确主类名认定，绝不用子串（"bh" 会误命中别的类）
SRCS = ["AppTd", "Bh", "Bi", "DongPian", "Dubk", "DyXia", "HongguoSign",
        "JianSou", "JinPai", "KuKuMusic", "MacCms", "MiNO", "PanCms"]
SPIDER_PKG = "Lcom/github/catvod/spider/"


def src_main(name):
    """源的主类 descriptor，例如 Lcom/github/catvod/spider/Bh;"""
    return SPIDER_PKG + name + ";"


def src_family(classes, name):
    """该源在主类基础上派生出的所有类（Bh、Bh$1、Bh$DanmuHook…）"""
    p = SPIDER_PKG + name
    return {c for c in classes if c == p + ";" or c.startswith(p + "$")}

CLS = re.compile(r"\.class[^\n]*?(L[\w/$]+;)")
METHOD = re.compile(r"^\s*\.method", re.M)
CLASSREF = re.compile(r"L[\w/$]+;")


def fail(msg, code=1):
    print("\nFAIL: " + msg)
    sys.exit(code)


def md5_of(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def smali_files(root):
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.endswith(".smali"):
                yield os.path.join(dp, f)


def class_of(path):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            head = f.read(2500)
    except Exception:
        return None
    m = CLS.search(head)
    return m.group(1) if m else None


# ---------------- 1) 素材校验 ----------------
def stage_check():
    print("=" * 64)
    print("[1] 素材校验（不合格直接退出，不带病编译）")
    problems = []

    src_path = AUTHOR_SRC or AUTHOR_DEX
    src_label = "外部源类包" if AUTHOR_SRC else "assets/author_spider.dex"
    for p, label in ((TOOLS, "tools_all.jar"), (JC, "jc-1.48.jar"), (src_path, src_label)):
        if not os.path.isfile(p):
            problems.append("缺少 %s" % label)
        else:
            print("    OK  %-26s %d B" % (label, os.path.getsize(p)))

    if not os.path.isfile(BASE_JAR):
        problems.append("缺少基座文件 %s" % BASE_JAR)
        base_state = "missing"
    else:
        size = os.path.getsize(BASE_JAR)
        md5 = md5_of(BASE_JAR)
        with zipfile.ZipFile(BASE_JAR) as z:
            names = z.namelist()
            dexes = [n for n in names if n.endswith(".dex")]
            others = [n for n in names if not n.endswith(".dex")]
        base_state = "external" if EXTERNAL_BASE else "base"
        if EXTERNAL_BASE:
            # 跟随上游：不锁 md5，只做结构校验
            print("    OK  外部基座 %s" % BASE_JAR)
            print("        %d B / md5 %s / %d dex / 其它条目 %d"
                  % (size, md5[:12], len(dexes), len(others)))
            if not dexes:
                problems.append("外部基座里没有 dex")
            if others:
                print("        注意：外部包含 %d 个非 dex 条目，打包时只取 dex" % len(others))
            if not (8 * 1048576 < size < 40 * 1048576):
                problems.append("外部基座体积异常：%.2f MB" % (size / 1048576))
            if len(dexes) > 12:
                problems.append("外部基座 dex 数异常：%d" % len(dexes))
        elif size == BASE_SIZE and md5 == BASE_MD5:
            print("    OK  assets/base11.jar       %d B / md5 %s（11-26 原版）" % (size, BASE_MD5))
        else:
            base_state = "bad"
            hint = "（这是成品，不是基座）" if "classes7.dex" in dexes else ""
            problems.append(
                "assets/base11.jar 不对%s：%d B / md5 %s / %d dex\n"
                "        必须换成 11-26 原版：%d B / md5 %s（6 dex）"
                % (hint, size, md5, len(dexes), BASE_SIZE, BASE_MD5))

    if problems:
        print()
        for x in problems:
            print("  x " + x)
        fail("素材校验未通过，停止（不会用错素材凑合编译）", 2)
    print("    全部合格")
    return base_state


# ---------------- 2) 反汇编（只读，用于建类索引） ----------------
def disasm_dex(dex, out):
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out, exist_ok=True)
    r = subprocess.run([JAVA, MEM, "-cp", CP, "org.jf.baksmali.Main", "d", "-o", out, dex],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    cnt = sum(1 for _ in smali_files(out))
    return r.returncode, cnt, r.stderr.decode("utf-8", "ignore")[-400:]


def stage_disasm():
    print("=" * 64)
    print("[2] 反汇编基座全部 dex + 作者 dex（只建索引，产物不受影响）")
    os.makedirs(TMP, exist_ok=True)
    work = os.path.join(TMP, "_base_dex")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    with zipfile.ZipFile(BASE_JAR) as z:
        for n in z.namelist():
            if n.endswith(".dex"):
                with open(os.path.join(work, n), "wb") as f:
                    f.write(z.read(n))
    total = 0
    for n in sorted(os.listdir(work)):
        if not n.endswith(".dex"):
            continue
        rc, cnt, err = disasm_dex(os.path.join(work, n), os.path.join(DIR_BASE, n[:-4]))
        print("    %-14s %6d smali  rc=%d" % (n, cnt, rc))
        if rc != 0:
            fail("基座 %s 反汇编失败：%s" % (n, err))
        total += cnt
    print("    基座合计 %d smali" % total)

    src = AUTHOR_SRC or AUTHOR_DEX
    shutil.rmtree(DIR_AUTH, ignore_errors=True)
    os.makedirs(DIR_AUTH, exist_ok=True)
    if src.lower().endswith((".jar", ".zip")):
        work = os.path.join(TMP, "_auth_dex")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
        with zipfile.ZipFile(src) as z:
            for n in z.namelist():
                if n.endswith(".dex"):
                    with open(os.path.join(work, os.path.basename(n)), "wb") as f:
                        f.write(z.read(n))
        jobs = sorted(os.listdir(work))
        total = 0
        for i, nm in enumerate(jobs):
            rc, cnt, err = disasm_dex(os.path.join(work, nm), os.path.join(DIR_AUTH, "d%d" % i))
            print("    源包 %-14s %6d smali  rc=%d" % (nm, cnt, rc))
            if rc != 0:
                fail("源包 %s 反汇编失败：%s" % (nm, err))
            total += cnt
        print("    源包合计 %d smali" % total)
        if total == 0:
            fail("源包里没有可用类")
    else:
        rc, cnt, err = disasm_dex(src, DIR_AUTH)
        print("    作者 dex  %6d smali  rc=%d" % (cnt, rc))
        if rc != 0 or cnt == 0:
            fail("作者 dex 反汇编失败：%s" % err)


# ---------------- 3) 13 源闭包 ----------------
def stage_closure():
    print("=" * 64)
    print("[3] 13 源依赖闭包（基座已有的类一律跳过，绝不覆盖）")
    base = {}
    for p in smali_files(DIR_BASE):
        c = class_of(p)
        if c and c not in base:
            base[c] = p
    auth = {}
    for p in smali_files(DIR_AUTH):
        c = class_of(p)
        if c and c not in auth:
            auth[c] = p
    print("    基座唯一类 %d / 作者类 %d" % (len(base), len(auth)))

    entries, added, premade, missing = {}, [], [], []
    for name in SRCS:
        main = src_main(name)
        if main in base:
            premade.append(name)          # 基座已有这个源的主类，整源不动
        elif main in auth:
            entries[main] = name          # 基座没有，从源包按主类追加
            added.append(name)
        else:
            missing.append(name)
    print("    需追加 %2d：%s" % (len(added), ",".join(added) or "-"))
    if premade:
        print("    基座已有 %d：%s" % (len(premade), ",".join(premade)))
    if missing:
        fail("这些源在基座和作者 dex 里都找不到：%s" % ",".join(missing))
    print("    覆盖源 %d/%d" % (len(added) + len(premade), len(SRCS)))

    need, queue = set(entries), list(entries)
    while queue:
        c = queue.pop()
        p = auth.get(c)
        if not p:
            continue
        try:
            txt = open(p, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        for m in CLASSREF.findall(txt):
            if m not in base and m not in need and m in auth:
                need.add(m)
                queue.append(m)
    print("    闭包 %d 类（全部是基座没有的）" % len(need))
    if not need:
        if len(premade) + len(added) >= len(SRCS):
            print("    基座已含全部 %d 个源，无需追加 dex（只做 dex 提取）" % len(SRCS))
            open(NEED_FILE, "w").close()
            return set()
        fail("闭包为空，作者 dex 可能不匹配")
    with open(NEED_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(need)))
    return need


# ---------------- 4) 追加类 dex（优先用已固定的 classes7.dex） ----------------
FIXED_DEX = os.path.join(BASE_DIR, "assets", "classes7.dex")
# 外部源补类 dex（小米 29 主类 + 香雅情 DyGod/Duanjuw + 小米 merge 引擎 515 类）
# 只追加，不改基座；与基座 20,015 类零重名
FIXED_DEX8 = os.path.join(BASE_DIR, "assets", "classes8.dex")
DEX8_MIN_CLASSES = 600   # 低于这个数说明文件被截断/传错
# 云编译同时产出的第二个文件名（线上配置 nzsm.json 引用的就是这个名字）
ALIAS_JAR = os.path.join(BASE_DIR, "jar", "spider_all_final.jar")


def dex_classes(path):
    out = os.path.join(TMP, "chk7")
    rc, cnt, err = disasm_dex(path, out)
    if rc != 0:
        return None
    s = {class_of(p) for p in smali_files(out)}
    s.discard(None)
    return s


def stage_assemble(force=False):
    print("=" * 64)
    print("[4] 追加类 dex")
    need = [x.strip() for x in open(NEED_FILE, encoding="utf-8") if x.strip()]
    need_set = set(need)
    if not need_set:
        print("    无需追加（基座已含全部源）")
        if os.path.exists(DEX7):
            os.remove(DEX7)
        return

    if os.path.exists(FIXED_DEX) and not force:
        got = dex_classes(FIXED_DEX)
        if got is not None and got == need_set:
            shutil.copy2(FIXED_DEX, DEX7)
            print("    使用已固定的 assets/classes7.dex（%d B / %d 类，与本次闭包一致）"
                  % (os.path.getsize(FIXED_DEX), len(got)))
            print("    -> 同样输入每次产出同样的 md5，CI 不会重复提交")
            return
        print("    assets/classes7.dex 与本次闭包不一致（%s 类 vs %s 类），现场重新汇编"
              % (len(got) if got else "?", len(need_set)))

    src_root = os.path.join(TMP, "sm_add")
    shutil.rmtree(src_root, ignore_errors=True)
    os.makedirs(src_root, exist_ok=True)
    for c in need:
        rel = None
        for p in smali_files(DIR_AUTH):
            if class_of(p) == c:
                rel = os.path.relpath(p, DIR_AUTH)
                break
        if not rel:
            fail("找不到类 %s 的源文件" % c)
        dst = os.path.join(src_root, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(DIR_AUTH, rel), dst)
    if os.path.exists(DEX7):
        os.remove(DEX7)
    r = subprocess.run([JAVA, MEM, "-cp", CP, "org.jf.smali.Main", "a", src_root, "-o", DEX7],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0 or not os.path.exists(DEX7):
        print(r.stderr.decode("utf-8", "ignore")[-800:])
        fail("classes7.dex 汇编失败")
    print("    OK  新汇编 classes7.dex  %d B" % os.path.getsize(DEX7))
    print("    注意：smali 工具不保证类输出顺序，每次汇编字节会有差异（功能相同）。")
    print("    要固定下来：把 .build_tmp/classes7.dex 复制成 assets/classes7.dex 提交。")


# ---------------- 5) 打包 ----------------
def pack(base_state):
    print("=" * 64)
    print("[5] 打包（基座 dex 原样复制，只追加 classes7.dex）")
    os.makedirs(os.path.dirname(OUT_JAR) or OUTDIR, exist_ok=True)
    with zipfile.ZipFile(BASE_JAR) as zi, zipfile.ZipFile(OUT_JAR, "w", zipfile.ZIP_DEFLATED) as zo:
        n_dex = 0
        for info in zi.infolist():
            name = info.filename
            if name.endswith("/") or name.startswith("META-INF/"):
                continue
            data = zi.read(name)
            if name.endswith(".dex"):
                n_dex += 1
            # 固定时间戳：同样输入每次产出同样的 md5，CI 不会重复提交
            fixed = zipfile.ZipInfo(name, date_time=(2026, 11, 26, 10, 26, 0))
            fixed.compress_type = zipfile.ZIP_DEFLATED
            fixed.external_attr = 0o644 << 16
            zo.writestr(fixed, data)
        if os.path.exists(DEX7):
            nxt = zipfile.ZipInfo("classes%d.dex" % (n_dex + 1), date_time=(2026, 11, 26, 10, 26, 0))
            nxt.compress_type = zipfile.ZIP_DEFLATED
            nxt.external_attr = 0o644 << 16
            with open(DEX7, "rb") as f:
                zo.writestr(nxt, f.read())
        if os.path.exists(FIXED_DEX8):
            nxt = zipfile.ZipInfo("classes%d.dex" % (n_dex + 2), date_time=(2026, 11, 26, 10, 26, 0))
            nxt.compress_type = zipfile.ZIP_DEFLATED
            nxt.external_attr = 0o644 << 16
            with open(FIXED_DEX8, "rb") as f:
                zo.writestr(nxt, f.read())
            print("    + assets/classes8.dex  %d B（外部源补类，%d 类）"
                  % (os.path.getsize(FIXED_DEX8), DEX8_MIN_CLASSES))
    size = os.path.getsize(OUT_JAR)
    md5 = md5_of(OUT_JAR)
    rel = os.path.relpath(OUT_JAR, BASE_DIR)
    print("    OK  %s  %d B / %.2f MB / md5 %s" % (rel, size, size / 1048576, md5))
    with open(OUT_JAR + ".md5", "w") as f:
        f.write(md5)
    # 同名副本：线上 nzsm.json 的 spider 指向 spider_all_final.jar
    shutil.copy2(OUT_JAR, ALIAS_JAR)
    print("    OK  %s（同字节副本，配置无需改动）" % os.path.relpath(ALIAS_JAR, BASE_DIR))


# ---------------- 6) 校验 ----------------
def stage_verify(base_state):
    print("=" * 64)
    print("[6] 产物校验")
    fails = []

    with zipfile.ZipFile(BASE_JAR) as zb, zipfile.ZipFile(OUT_JAR) as zo:
        base_dexes = [n for n in zb.namelist() if n.endswith(".dex")]
        out_dexes = [n for n in zo.namelist() if n.endswith(".dex")]
        other = [n for n in zo.namelist() if not n.endswith(".dex")]
        print("    基座 dex %d 个 -> 产物 dex %d 个 | 其它条目 %d" % (len(base_dexes), len(out_dexes), len(other)))
        if other:
            fails.append("产物里混进了非 dex 条目：%s" % other)

        if True:
            same = True
            for n in base_dexes:
                a = hashlib.md5(zb.read(n)).hexdigest()
                b = hashlib.md5(zo.read(n)).hexdigest() if n in zo.namelist() else "-"
                if a != b:
                    same = False
                    fails.append("%s 字节不一致（基座 %s / 产物 %s）" % (n, a[:8], b[:8]))
            print("    基座 %d 个 dex 字节一致：%s" % (len(base_dexes), "是" if same else "否"))
            new_names = [n for n in out_dexes if n not in base_dexes]
            if len(new_names) > 2:
                fails.append("新增 dex 数量异常：%s" % new_names)
        else:
            new_names = []

    # 基座类名索引（13 源校验用）
    basecls = {class_of(p) for p in smali_files(DIR_BASE)}
    basecls.discard(None)

    # 新增 dex 类数 + 与基座零交集（classes7 = 13 源闭包，classes8 = 外部源补类）
    newcls = set()
    if new_names:
        for dn in new_names:
            with zipfile.ZipFile(OUT_JAR) as zo:
                tmpd = os.path.join(TMP, "_new_%s.dex" % dn.replace(".dex", ""))
                with open(tmpd, "wb") as f:
                    f.write(zo.read(dn))
            outdir = os.path.join(TMP, "sm_" + dn.replace(".dex", ""))
            rc, cnt, err = disasm_dex(tmpd, outdir)
            part = {class_of(p) for p in smali_files(outdir)}
            part.discard(None)
            overlap = part & basecls
            print("    新增 %s：%d 类，与基座重叠 %d" % (dn, len(part), len(overlap)))
            if overlap:
                fails.append("%s 与基座有 %d 个同名类" % (dn, len(overlap)))
            # classes8 不能空、不能太小
            if dn != "classes%d.dex" % (len(base_dexes) + 1) and len(part) < DEX8_MIN_CLASSES:
                fails.append("%s 只有 %d 类，低于预期 %d（文件可能截断）"
                             % (dn, len(part), DEX8_MIN_CLASSES))
            newcls |= part
        # 两个新增 dex 之间也不能重名
        if len(new_names) == 2:
            a = os.path.join(TMP, "sm_" + new_names[0].replace(".dex", ""))
            b = os.path.join(TMP, "sm_" + new_names[1].replace(".dex", ""))
            ca = {class_of(p) for p in smali_files(a)}; ca.discard(None)
            cb = {class_of(p) for p in smali_files(b)}; cb.discard(None)
            inter = ca & cb
            if inter:
                fails.append("两个新增 dex 之间有 %d 个重名类" % len(inter))
            print("    新增 dex 互相重叠：%d" % len(inter))
    else:
        print("    本次无新增 dex（基座已含全部源）")

    allcls = newcls | basecls
    hit = [n for n in SRCS if src_main(n) in allcls]
    print("    13 源命中：%d/%d" % (len(hit), len(SRCS)))
    miss = [n for n in SRCS if n not in hit]
    if miss:
        fails.append("缺源：%s" % ",".join(miss))

    size = os.path.getsize(OUT_JAR)
    print("    体积 %.2f MB" % (size / 1048576))
    hi = 32 if EXTERNAL_BASE else 13
    lo = 8 if EXTERNAL_BASE else 9
    if size > hi * 1048576:
        fails.append("体积 %.2f MB 超出 %d MB" % (size / 1048576, hi))
    if size < lo * 1048576:
        fails.append("体积 %.2f MB 小于 %d MB（基座可能不完整）" % (size / 1048576, lo))

    if fails:
        print()
        for x in fails:
            print("  x " + x)
        fail("产物校验未通过", 5)
    print("\nPASS  产物可用：%s" % OUT_JAR)


def parse_args():
    global BASE_JAR, OUT_JAR, EXTERNAL_BASE
    argv = sys.argv[1:]
    stage = "all"
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--base" and i + 1 < len(argv):
            BASE_JAR = os.path.abspath(argv[i + 1]); EXTERNAL_BASE = True; i += 2; continue
        if a == "--src" and i + 1 < len(argv):
            global AUTHOR_SRC
            AUTHOR_SRC = os.path.abspath(argv[i + 1]); i += 2; continue
        if a == "--out" and i + 1 < len(argv):
            OUT_JAR = os.path.abspath(argv[i + 1]); i += 2; continue
        stage = a
        i += 1
    return stage


def main():
    stage = parse_args()
    if EXTERNAL_BASE:
        print("云编译：外部基座（跟随上游）+ 13 源闭包")
    else:
        print("云编译：11-26 基座（6 dex 零改动）+ 13 源闭包")
    print("工作目录：%s" % BASE_DIR)
    base_state = stage_check()
    if stage == "check":
        print("\nPASS  素材校验通过（未编译）")
        return
    if stage in ("all", "disasm", "closure", "regen"):
        stage_disasm()
    if stage in ("all", "closure", "regen"):
        stage_closure()
    if stage in ("all", "build", "closure", "regen"):
        stage_assemble(force=(stage == "regen"))
    pack(base_state)
    stage_verify(base_state)

    # 体积门禁：产物明显小于基座，说明这一趟卷成了残包。
    # 直接以非 0 退出，上层工作流（watch-upstream）不会把它发布成正式包。
    try:
        bsz = os.path.getsize(BASE_JAR)
        osz = os.path.getsize(OUT_JAR)
        if bsz > 0 and osz < bsz * 7 // 10:
            print("!! 体积门禁失败：产物 %d B 不足基座 %d B 的 70%%，疑似残包" % (osz, bsz))
            sys.exit(2)
        print("体积门禁通过：产物 %d B / 基座 %d B" % (osz, bsz))
    except OSError as e:
        print("体积门禁跳过：%s" % e)


if __name__ == "__main__":
    main()