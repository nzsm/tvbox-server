# -*- coding: utf-8 -*-
"""云编译主入口：固定基座 + 依赖闭包追加（原 dex 零改动）

设计原则（这是和旧脚本的根本区别）：
    1. 基座是固定的、已验证可运行的完整包 assets/base11.jar（6 dex）
       它的 6 个 dex 原样复制进产物，**不反汇编、不汇编、不重排**
    2. 只从作者 dex 里取"基座没有的类"，按 13 个源的引用做闭包
    3. 这些新类单独汇编成 classes7.dex 追加
    4. 不覆盖任何基座类，不改 Init，不吸收 V8/上游

为什么这么做：
    旧脚本把整个包拆成 smali 再重编（19,000+ 类全量往返），任何一个混淆类
    在往返中出问题都会拖垮整个包，而且靠"同名类覆盖"决定实现，等于把两个
    版本的代码混装。改成一 dex 一 dex 独立处理，基座字节不变，风险面收敛到
    "新增的那一个 dex"。

素材（必须在仓库里）：
    assets/base11.jar        固定基座，10,502,518 B，md5 b99fcf9c931d89c808f57ee28430f675
    assets/author_spider.dex 作者私版 dex，13 个源的实现来源
    tools_all.jar            baksmali + smali fat jar

用法：
    python3 build_clean.py            全流程
    python3 build_clean.py verify     只校验 jar/qist_spider.jar
"""
import os, sys, re, shutil, subprocess, hashlib, zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(BASE, ".build_tmp")
OUTDIR = os.path.join(BASE, "jar")
JAVA = os.environ.get("JAVA", "java")
JAVA_XMX = "-Xmx" + os.environ.get("JAVA_MEM", "2g")

BASE_JAR = os.path.join(BASE, "assets", "base11.jar")
AUTHOR_DEX = os.path.join(BASE, "assets", "author_spider.dex")
TOOLS = os.path.join(BASE, "tools_all.jar")
JC = os.path.join(BASE, "jc-1.48.jar")
TOOLS_CP = TOOLS + os.pathsep + JC

BASE_MD5 = "b99fcf9c931d89c808f57ee28430f675"
BASE_SIZE = 10502518

OUT_JAR = os.path.join(OUTDIR, "qist_spider.jar")

# 13 个第三方源的类名前缀（作者 dex 里的入口）
SOURCES = ["AppTd", "Bh", "Bi", "DongPian", "Dubk", "DyXia", "HongguoSign",
           "JianSou", "JinPai", "KuKuMusic", "MacCms", "MiNO", "PanCms"]

CLS_RE = re.compile(r"^\.class .*?(L[\w/$]+;)", re.M)
REF_RE = re.compile(r"(L[\w/$]+;)")


def fail(msg, code=1):
    print("FAIL: " + msg)
    sys.exit(code)


def run(args):
    r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        return r.returncode, r.stderr.decode("utf-8", "ignore")
    return 0, ""


def class_of(path):
    try:
        m = CLS_RE.search(open(path, encoding="utf-8", errors="ignore").read(4000))
    except Exception:
        return None
    return m.group(1) if m else None


def index_smali(root):
    """返回 {类描述符: 文件路径}"""
    d = {}
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.endswith(".smali"):
                p = os.path.join(dp, f)
                c = class_of(p)
                if c:
                    d.setdefault(c, p)
    return d


def check_assets():
    if not os.path.isfile(BASE_JAR):
        fail("缺少基座 assets/base11.jar（应为 11 月原版 10,502,518 B）")
    data = open(BASE_JAR, "rb").read()
    size, md5 = len(data), hashlib.md5(data).hexdigest()
    with zipfile.ZipFile(BASE_JAR) as z:
        dexes = [n for n in z.namelist() if n.endswith(".dex")]
    if size == BASE_SIZE and md5 == BASE_MD5:
        print("OK 基座 %d B md5 %s（11 月原版，6 dex）" % (size, BASE_MD5))
    elif "classes7.dex" in dexes:
        # 幂等：传上来的是已经追加过的成品，直接走直通，不再重复追加
        print("OK 基座 %d B md5 %s" % (size, md5))
        print("   注意：该文件已是 %d dex 成品，本次走直通模式（只校验、不再追加）" % len(dexes))
        return dexes, "final"
    else:
        fail("基座不合法：%d B / md5 %s / %d dex\n"
             "  期望：11 月原版 10,502,518 B md5 %s（6 dex），"
             "或已追加的成品（7 dex，含 classes7.dex）" % (size, md5, len(dexes), BASE_MD5))

    if not os.path.isfile(AUTHOR_DEX):
        fail("缺少 assets/author_spider.dex")
    print("OK 作者 dex %d B" % os.path.getsize(AUTHOR_DEX))

    if not os.path.isfile(TOOLS):
        fail("缺少 tools_all.jar（baksmali+smali）")
    if not os.path.isfile(JC):
        fail("缺少 jc-1.48.jar（jcommander）")
    print("OK 工具 %d B" % os.path.getsize(TOOLS))

    print("OK 基座含 %d 个 dex: %s" % (len(dexes), dexes))
    return dexes, "base"


def disasm(dex_path, outdir):
    shutil.rmtree(outdir, ignore_errors=True)
    os.makedirs(outdir, exist_ok=True)
    rc, err = run([JAVA, JAVA_XMX, "-cp", TOOLS_CP,
                   "org.jf.baksmali.Main", "d", dex_path, "-o", outdir])
    if rc != 0:
        fail("反汇编失败 %s\n%s" % (dex_path, err[-500:]))
    return sum(len(fs) for _, _, fs in os.walk(outdir))


def assemble(srcdir, outdex):
    if os.path.exists(outdex):
        os.remove(outdex)
    rc, err = run([JAVA, JAVA_XMX, "-cp", TOOLS_CP,
                   "org.jf.smali.Main", "a", srcdir, "-o", outdex])
    if rc != 0:
        return err
    return None


def main_build():
    print("=" * 60)
    print("[1] 素材校验")
    base_dexes, mode = check_assets()

    if mode == "final":
        print("[直通] 基座已是成品，直接产出并校验")
        os.makedirs(OUTDIR, exist_ok=True)
        shutil.copy2(BASE_JAR, OUT_JAR)
        print("OK %s  %.2f MB" % (os.path.basename(OUT_JAR),
                                  os.path.getsize(OUT_JAR) / 1048576))
        verify()
        return

    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP, exist_ok=True)

    print("[2] 反汇编基座，建类索引")
    base_idx = {}
    raw = os.path.join(TMP, "raw")
    os.makedirs(raw, exist_ok=True)
    with zipfile.ZipFile(BASE_JAR) as z:
        for dn in base_dexes:
            with open(os.path.join(raw, dn), "wb") as f:
                f.write(z.read(dn))
    for i, dn in enumerate(base_dexes, 1):
        out = os.path.join(TMP, "base%d" % i)
        n = disasm(os.path.join(raw, dn), out)
        print("    %s -> %d smali" % (dn, n))
        base_idx.update(index_smali(out))
    print("    基座类总数: %d" % len(base_idx))

    print("[3] 反汇编作者 dex")
    auth_dir = os.path.join(TMP, "author")
    n = disasm(AUTHOR_DEX, auth_dir)
    auth_idx = index_smali(auth_dir)
    print("    作者类: %d" % len(auth_idx))

    print("[4] 从 13 个源做依赖闭包（只取基座没有的类）")
    roots = [c for c in auth_idx
             if any(c.startswith("Lcom/github/catvod/spider/%s" % s) for s in SOURCES)]
    seen = set(roots)
    queue = list(roots)
    while queue:
        c = queue.pop()
        p = auth_idx.get(c)
        if not p:
            continue
        try:
            txt = open(p, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        for r in REF_RE.findall(txt):
            if r in auth_idx and r not in base_idx and r not in seen:
                seen.add(r)
                queue.append(r)
    add = sorted(c for c in seen if c not in base_idx)
    print("    源入口 %d 个 / 需要追加 %d 个类" % (len(roots), len(add)))
    if not add:
        print("    警告：没有需要追加的类，产物将与基座相同")

    print("[5] 汇编追加类 -> classes7.dex")
    add_dir = os.path.join(TMP, "add")
    for c in add:
        dst = os.path.join(add_dir, c[1:-1] + ".smali")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(auth_idx[c], dst)
    dex7 = os.path.join(TMP, "classes7.dex")
    err = assemble(add_dir, dex7) if add else None
    if err:
        fail("追加类汇编失败：\n%s" % err[-800:])
    if add:
        print("    classes7.dex %.1f KB" % (os.path.getsize(dex7) / 1024))

    print("[6] 打包（基座 dex 原始字节 + classes7）")
    os.makedirs(OUTDIR, exist_ok=True)
    with zipfile.ZipFile(BASE_JAR) as src, \
            zipfile.ZipFile(OUT_JAR, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for dn in base_dexes:
            z.writestr(dn, src.read(dn))       # 原始字节，不经任何处理
        if add:
            z.write(dex7, "classes7.dex")
    md5 = hashlib.md5(open(OUT_JAR, "rb").read()).hexdigest()
    print("OK %s  %.2f MB  md5 %s" % (
        os.path.basename(OUT_JAR), os.path.getsize(OUT_JAR) / 1048576, md5))

    verify()


def verify():
    print("=" * 60)
    print("[7] 产物自检")
    if not os.path.isfile(OUT_JAR):
        fail("产物不存在")

    with zipfile.ZipFile(BASE_JAR) as a, zipfile.ZipFile(OUT_JAR) as b:
        base_dexes = [n for n in a.namelist() if n.endswith(".dex")]
        out_dexes = [n for n in b.namelist() if n.endswith(".dex")]

        bad = []
        for dn in base_dexes:
            if dn not in b.namelist():
                bad.append("%s 丢失" % dn)
            elif hashlib.md5(a.read(dn)).hexdigest() != hashlib.md5(b.read(dn)).hexdigest():
                bad.append("%s 被改动" % dn)
        if bad:
            fail("基座 dex 校验失败: " + ", ".join(bad))
        print("    OK 基座 %d 个 dex 字节一致（未被重编）" % len(base_dexes))

        extra = [n for n in out_dexes if n not in base_dexes]
        print("    追加 dex: %s" % (extra or "无"))
        if len(extra) > 1:
            fail("追加 dex 超过 1 个：%s" % extra)

        blob = b"".join(b.read(n) for n in out_dexes)
        miss = [s for s in SOURCES
                if ("Lcom/github/catvod/spider/%s;" % s).encode() not in blob]
        if miss:
            # DongPian 等可能本来就在基座里，用基座单独再查一次
            base_blob = b"".join(a.read(n) for n in base_dexes)
            miss = [s for s in miss
                    if ("Lcom/github/catvod/spider/%s;" % s).encode() not in base_blob]
        if miss:
            fail("缺源: " + ", ".join(miss))
        print("    OK 13 个源齐全")

        for m in ["interceptActivityStart", "getConfigActivity", "saveConfig",
                  "startGoProxy", "replaceCloudDiskNames"]:
            if m.encode() not in blob:
                fail("Init 缺 22 版方法 %s" % m)
        print("    OK Init 22 版入口齐全")

        print("    体积 %.2f MB / %d dex" % (
            os.path.getsize(OUT_JAR) / 1048576, len(out_dexes)))
    print("PASS")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    if cmd == "verify":
        verify()
    else:
        main_build()