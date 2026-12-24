#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
qist_spider 自动增量构建
=========================
原理（叠加式，能力只增不减）：
  1. 抓 configs.txt 里所有配置，提取全部 csp_XXX 类名 -> 目标清单
  2. 下载 sources.txt 里所有 jar（源池，只增不减）
  3. 把 spider/base/classes.dex.gz 解压成基座类库
  4. 拿源池和基座求差，只补基座里没有的类（含闭包）
  5. 汇编单 dex -> jar/qist_spider.jar
  6. 把新 dex 压回 spider/base/classes.dex.gz，下次接着用

为什么能叠加：
  基座 dex 每次被新结果覆盖，而且只加不减，
  所以第 N 次构建一定包含第 N-1 次的全部能力。

硬约束：
  单 dex 方法上限 65536。超了拒绝发布，旧 jar 原样保留。
"""

import os, sys, re, json, gzip, zipfile, struct, shutil, subprocess, io
import urllib.request, urllib.parse, base64, time, hashlib

ROOT      = os.path.dirname(os.path.abspath(__file__))
REPO      = os.path.dirname(ROOT)
BASE_GZ   = os.path.join(ROOT, 'base', 'classes.dex.gz')
WORK      = os.path.join(ROOT, '.work')
TOOLS     = os.path.join(WORK, 'tools')
BASE_SMALI= os.path.join(WORK, 'base_smali')
SRC       = os.path.join(WORK, 'src')
OUTJAR    = os.path.join(REPO, 'jar', 'qist_spider.jar')
OUTDEX    = os.path.join(WORK, 'classes.dex')

METHOD_CAP = 60000
SP = 'com/github/catvod/spider/'
DEX_LIMIT  = 65536

SKIP_PREFIX = ('cibntest/', 'com/github/catvod/spider/merge/')

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36'

MAVEN = 'https://repo1.maven.org/maven2'
# 同一套工具在多个镜像上都有，单个域名被限/瞬断时换下一个，避免编译第一步就 exit 3
MAVEN_MIRRORS = [
    'https://repo1.maven.org/maven2',
    'https://repo.maven.apache.org/maven2',
    'https://maven.aliyun.com/repository/public',
    'https://mirrors.cloud.tencent.com/nexus/repository/maven-public',
]
TOOL_JARS = [
    ('org/smali/smali/2.5.2/smali-2.5.2.jar',                 'smali.jar'),
    ('org/smali/baksmali/2.5.2/baksmali-2.5.2.jar',           'baksmali.jar'),
    ('org/smali/dexlib2/2.5.2/dexlib2-2.5.2.jar',             'dexlib2.jar'),
    ('org/smali/util/2.5.2/util-2.5.2.jar',                   'util.jar'),
    ('org/antlr/antlr-runtime/3.5.2/antlr-runtime-3.5.2.jar', 'antlr.jar'),
    ('com/google/guava/guava/18.0/guava-18.0.jar',            'guava.jar'),
    ('com/beust/jcommander/1.72/jcommander-1.72.jar',         'jcommander.jar'),
]


# ============================================================
# 配置区（全部内嵌，改这里就行，不用额外 txt 文件）
# ============================================================

# --- jar 源池：只增不减。找到新 jar 加一行 ---
SOURCES = '''
gitea://106.75.45.236:3000/pz/yx/master/XBPQ.jar
gitea://106.75.45.236:3000/pz/yx/master/xyqxbpq.jar
gitea://106.75.45.236:3000/pz/yx/master/dokilwss.jar
gitea://106.75.45.236:3000/pz/yx/master/fmd.jar
gitea://106.75.45.236:3000/pz/yx/master/spider.jar
gitea://106.75.45.236:3000/pz/yx/master/yt.jar
gitea://106.75.45.236:3000/pz/yx/master/ymz_0509.jar
gitea://106.75.45.236:3000/pz/yx/master/lib/pg.jar
gitea://106.75.45.236:3000/pz/yx/master/lib/fan.txt
gitea://106.75.45.236:3000/pz/yx/master/lib/fana.txt
https://gitee.com/lb778899/tvbox/raw/master/spider.jar
https://gitee.com/lb778899/tvbox/raw/master/jar/spider.jar
https://gitee.com/yuxiaotian3061/tvbox/raw/master/spider.jar
https://gitee.com/andyszou/tvbox/raw/master/jar/PandaQ250828.jar
https://gitee.com/andyszou/mitv/raw/master/FongMi.jar
https://gitee.com/jwlangzi/zonghe/raw/master/se/candymuj.jar
https://raw.githubusercontent.com/nzsm/tvbox-server/main/jar/all_qist_spider.jar
https://raw.githubusercontent.com/nzsm/tvbox-server/main/jar/qist_spider.jar
https://raw.githubusercontent.com/nzsm/tvbox-server/main/jar/baohe_spider.jar
'''

# --- 配置地址：脚本从这些配置里抠出所有 csp_ 类名 ---
# 【2026-12-15 收敛说明】
#   原来这里挂 4 个配置、加上 79 个 EXTRA_TARGETS，目标合集需要 2 万多个类，
#   单 dex 65536 方法根本装不下 —— 当初就是为了绕这个上限才改成多 dex，
#   而多 dex 在 TVBox（DexClassLoader 只读 classes.dex）上等于残包。
#   现在只保留当前真正在用的 69.json，其余原样注释备查，需要时解开即可。
CONFIGS = '''
https://raw.githubusercontent.com/nzsm/tvbox-server/main/hl13.json
'''
# 原清单（备查，不要删）：
# https://raw.githubusercontent.com/nzsm/tvbox-server/main/tvbox.json
# https://raw.githubusercontent.com/nzsm/tvbox-server/main/merged_config.txt
# https://raw.githubusercontent.com/guxiangbin/tvbox2/main/johnjackson.txt
# https://raw.githubusercontent.com/c120487/00/main/00wh0515.txt

# 明确排除的类：它们的 jsoup（merge 包）版本与主包 XBPQ 不兼容，
# 一个 JavDb 就能拖出 274 个缺失类、一个 Youtube 缺 39 个 merge 类。
# 强行并入只会把本来干净的包搅坏，所以单独留给别的 jar，不进主包。
SKIP_TARGETS = '''
XMVideo
JavDb
'''

# --- 额外点名要的类（配置没写但你想要），一行一个 ---
EXTRA_TARGETS = '''
'''

# --- 手工别名表：假名 真类名（一般不用填，脚本会自动发现）---
ALIASES = '''
XBPQ_            XBPQ
XBPQ_6           XBPQ
XBPQ_6V          XBPQ
XBPQ_91          XBPQ
XBPQ_AV          XBPQ
XBPQ_JAV         XBPQ
XBPQ_WakuWaku    XBPQ
XBPQ_vstv        XBPQ
XBPQ_zhuijuba    XBPQ
HBPQ             XBPQ
xBPQ_            xBPQ
xBPQ_91          xBPQ
xBPQ_tt          xBPQ
XYQHiker_        XYQHiker
XYQHiker_777     XYQHiker
XYQHiker_91      XYQHiker
XPath_           XPath
XPath_555        XPath
XPath_77         XPath
XPath_888        XPath
XPath_91         XPath
AList_2          AList
Live2Vod_1       Live2Vod
AiPanSou         AiPanSo
Bili_meishi      Bili
Bili_youer       Bili
WoGG_2           WoGG
'''

# 文件覆盖：如果 spider/ 目录下存在同名 txt，优先用文件内容
FILES = {
    'sources.txt': 'SOURCES',
    'configs.txt': 'CONFIGS',
    'targets.txt': 'EXTRA_TARGETS',
    'aliases.txt': 'ALIASES',
    'bridges.txt': 'BRIDGES',
    'patch.txt':   'FULL_PATCH_JARS',
    'skip_targets.txt': 'SKIP_TARGETS',
}


def log(*a):
    print(*a, flush=True)


def fetch(url, retries=3, timeout=120):
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            if i == retries - 1:
                log('    下载失败 %s (%s)' % (url[:80], str(e)[:50]))
                return None
            time.sleep(3 * (i + 1))
    return None


def read_list(name):
    """优先读 spider/ 下的 txt；没有就用脚本里的内嵌常量"""
    p = os.path.join(ROOT, name)
    if os.path.exists(p):
        src = open(p, encoding='utf-8').read()
    else:
        src = globals().get(FILES.get(name, ''), '')
    out = []
    for line in src.splitlines():
        line = line.split('#')[0].strip()
        if line:
            out.append(line)
    return out


def dex_classes(data):
    u32 = lambda o: struct.unpack_from('<I', data, o)[0]
    if len(data) < 112 or data[:4] != b'dex\n':
        return set()
    so, ts, to, cs, co = u32(60), u32(64), u32(68), u32(96), u32(100)

    def rs(off):
        p = off
        while p < len(data) and data[p] & 0x80:
            p += 1
        p += 1
        return data[p:data.index(b'\x00', p)].decode('utf-8', 'replace')

    td = []
    for i in range(ts):
        di = u32(to + i * 4)
        if so + di * 4 + 4 > len(data):
            break
        td.append(rs(u32(so + di * 4)))

    out = set()
    for i in range(cs):
        ci = u32(co + i * 32)
        if ci >= len(td):
            continue
        n = td[ci]
        if n.startswith('Lcom/github/catvod/spider/') and n.endswith(';') and '$' not in n:
            out.add(n[1:-1])
    return out


def dex_all_classes(data):
    """返回 dex 里定义的全部类名（不带 L; 包裹，含 $ 内部类、含所有包前缀）。
    注意：dex_classes() 只返回 com/github/catvod/spider 下的类，判断
    "某个类是否已存在" 必须用这个，否则非 spider 包的依赖会被误判为缺失，
    导致同一个类被重复塞进补丁 dex，运行时类冲突。"""
    u32 = lambda o: struct.unpack_from('<I', data, o)[0]
    if len(data) < 112 or data[:4] != b'dex\n':
        return set()
    so, ts, to, cs, co = u32(60), u32(64), u32(68), u32(96), u32(100)

    def rs(off):
        p = off
        while p < len(data) and data[p] & 0x80:
            p += 1
        p += 1
        return data[p:data.index(b'\x00', p)].decode('utf-8', 'replace')

    td = []
    for i in range(ts):
        di = u32(to + i * 4)
        if so + di * 4 + 4 > len(data):
            break
        td.append(rs(u32(so + di * 4)))

    out = set()
    for i in range(cs):
        ci = u32(co + i * 32)
        if ci >= len(td):
            continue
        n = td[ci]
        if n.startswith('L') and n.endswith(';'):
            out.add(n[1:-1])
    return out


def dex_stat(data):
    u32 = lambda o: struct.unpack_from('<I', data, o)[0]
    return u32(88), u32(96)


def scan_smali_root(root):
    """扫 smali 树 -> {类路径: 文件路径}
    注意：baksmali 多 dex 输出是 d00/com/... d01/com/...，
    必须把前缀截掉，否则和 base 的 com/... 对不上。
    """
    idx = {}
    if not os.path.isdir(root):
        return idx
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.endswith('.smali'):
                p = os.path.join(dp, f)
                rel = os.path.relpath(p, root).replace(os.sep, '/')[:-6]
                k = rel.find('com/github/catvod/')
                if k > 0:
                    rel = rel[k:]
                idx[rel] = p
    return idx


def setup_tools():
    os.makedirs(TOOLS, exist_ok=True)
    local = os.path.join(ROOT, 'tools')          # 仓库内预置的工具（有就不联网）
    for path, name in TOOL_JARS:
        dst = os.path.join(TOOLS, name)
        if os.path.exists(dst) and os.path.getsize(dst) > 10000:
            continue
        cand = os.path.join(local, name)
        if os.path.exists(cand) and os.path.getsize(cand) > 10000:
            shutil.copy2(cand, dst)
            log('    用仓库内工具', name)
            continue
        ok = False
        for m in MAVEN_MIRRORS:
            log('    取工具 %s  <- %s' % (name, m.split('/')[2]))
            d = fetch(m + '/' + path, retries=2, timeout=90)
            if d and len(d) > 10000:
                open(dst, 'wb').write(d)
                ok = True
                break
        if not ok:
            log('!! 工具下载失败:', name)
            sys.exit(3)


def classpath():
    names = ['antlr.jar', 'baksmali.jar', 'dexlib2.jar', 'guava.jar',
             'jcommander.jar', 'smali.jar', 'util.jar']
    return ':'.join(os.path.join(TOOLS, n) for n in names)


# ---------------------------------------------------------------- 基座

def load_base():
    if os.path.exists(BASE_GZ):
        # 缓存必须与当前 gz 内容对应，否则会沿用上一次的旧类集
        # （曾因此把 880 类的基座跑成 872 类，丢掉了 SpiderApi/Notify 等补丁类）
        stamp = os.path.join(BASE_SMALI, '.base_md5')
        gz_md5 = hashlib.md5(open(BASE_GZ, 'rb').read()).hexdigest()
        if (os.path.isdir(BASE_SMALI) and os.path.exists(stamp)
                and open(stamp, encoding='utf-8').read().strip() == gz_md5
                and any(f.endswith('.smali') for _, _, fs in os.walk(BASE_SMALI) for f in fs)):
            log('    复用已解压的基座（md5 一致）')
            return scan_smali_root(BASE_SMALI)
        if os.path.isdir(BASE_SMALI):
            log('    基座内容已变更，清掉旧缓存重建')
            shutil.rmtree(BASE_SMALI, ignore_errors=True)

        raw = gzip.decompress(open(BASE_GZ, 'rb').read())
        tmp = os.path.join(WORK, 'base.dex')
        open(tmp, 'wb').write(raw)
        log('    baksmali 基座 (%.1f MB)...' % (len(raw) / 1048576.0))
        subprocess.run(['java', '-Xmx3000m', '-cp', classpath(),
                        'org.jf.baksmali.Main', 'd', tmp, '-o', BASE_SMALI],
                       check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.exists(tmp):
            os.remove(tmp)
        idx = scan_smali_root(BASE_SMALI)
        os.makedirs(BASE_SMALI, exist_ok=True)
        open(os.path.join(BASE_SMALI, '.base_md5'), 'w', encoding='utf-8').write(gz_md5)
        log('    基座解出 %d 个类' % len(idx))
        return idx

    # 基座不存在：用线上 qist_spider.jar 的 classes.dex 起步。
    # 原因：那个包是 8 dex，TVBox 只用 classes.dex 里的四千多个类，
    # 这些类是长期验证过能用的，直接继承下来，起步就不是空的。
    log('    基座不存在，用线上 qist_spider.jar 的 classes.dex 起步')
    url = None
    for s in read_list('sources.txt'):
        if s.rstrip('/').endswith('qist_spider.jar'):
            url = s
            break
    if url:
        raw = fetch(url)
        if raw:
            jar = os.path.join(WORK, 'boot.jar')
            open(jar, 'wb').write(raw)
            try:
                with zipfile.ZipFile(jar) as z:
                    if 'classes.dex' in z.namelist():
                        dex = os.path.join(WORK, 'boot.dex')
                        open(dex, 'wb').write(z.read('classes.dex'))
                        if os.path.isdir(BASE_SMALI):
                            shutil.rmtree(BASE_SMALI)
                        log('    baksmali 起步基座...')
                        subprocess.run(['java', '-Xmx3000m', '-cp', classpath(),
                                        'org.jf.baksmali.Main', 'd', dex, '-o', BASE_SMALI],
                                       check=False, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
                        os.remove(dex)
                        idx = scan_smali_root(BASE_SMALI)
                        log('    起步基座 %d 个类' % len(idx))
                        return idx
            except Exception as e:
                log('    起步基座解包失败: %s' % str(e)[:60])
    log('    起步源不可用，从空开始')
    return {}


def save_base(dexpath):
    os.makedirs(os.path.dirname(BASE_GZ), exist_ok=True)
    raw = open(dexpath, 'rb').read()
    with gzip.open(BASE_GZ, 'wb', compresslevel=9) as f:
        f.write(raw)
    log('    基座已更新 %.1f MB' % (os.path.getsize(BASE_GZ) / 1048576.0))


# ---------------------------------------------------------------- 清单

def collect_targets():
    targets = set(read_list('targets.txt'))
    configs_seen = set()
    queue = list(read_list('configs.txt'))
    guard = 0

    while queue and guard < 400:
        guard += 1
        url = queue.pop(0)
        if url in configs_seen:
            continue
        configs_seen.add(url)
        raw = fetch(url, retries=2, timeout=60)
        if not raw:
            continue
        txt = raw.decode('utf-8', 'ignore')

        for m in re.finditer(r'"sourceUrl"\s*:\s*"([^"]+)"', txt):
            sub = m.group(1)
            if sub.startswith('http') and sub not in configs_seen:
                queue.append(sub)

        # 只认 "api" 字段的值——那才是真正的类名。
        # 注意：配置里 "key": "csp_XXX" 只是站点标识，不是类名。
        # 比如 {"key":"csp_XYBQ","api":"csp_XBPQ"}，真类名是 XBPQ。
        # 早先版本把 key 也算进清单，凭空多出一批"缺失"。
        for m in re.finditer(r'"api"\s*:\s*"([A-Za-z0-9_]{2,60})"', txt):
            v = m.group(1)
            if v.startswith('http'):
                continue
            if v.startswith('csp_'):
                v = v[4:]
            if v and not v.isdigit():
                targets.add(v)

    # 统一去掉 csp_ 前缀（清单里存裸类名）
    norm = set()
    for t in targets:
        if t.startswith('csp_'):
            t = t[4:]
        norm.add(t)

    bad = {'', 'csp', 'js', 'py', 'http', 'https', 'drpy2.min',
           'app_', 'appysv2_', 'bendi', 'csp_4kzhinan'}
    targets = {t for t in norm
               if t not in bad
               and not t.startswith('drpy')
               and '.' not in t
               and len(t) >= 2}
    # 统一补成完整类路径：jar 里存的是 com/github/catvod/spider/Xxx，
    # 和配置里的裸类名对不上会导致"基座已覆盖 0"这种假象。
    targets = {SP + t for t in targets}
    # 排除与主包 merge 版本冲突的类（XMVideo / JavDb 等），
    # 否则 plan() 会把它们的闭包一起拖进来，方法数瞬间超限。
    skip = {SP + t.strip() for t in read_list('skip_targets.txt') if t.strip()}
    if skip:
        hit = targets & skip
        if hit:
            log('    按 SKIP_TARGETS 排除 %d 个类: %s'
                % (len(hit), ' '.join(sorted(x.split('/')[-1] for x in hit))))
        targets -= skip
    return targets, configs_seen


# ---------------------------------------------------------------- 源池

def download_sources():
    out = []
    urls = read_list('sources.txt')
    os.makedirs(SRC, exist_ok=True)
    for i, u in enumerate(urls, 1):
        data = _fetch_gitea(u) if u.startswith('gitea://') else fetch(u)
        if not data:
            continue
        if data[:2] != b'PK':
            log('    [%02d/%02d] 非 zip，跳过' % (i, len(urls)))
            continue
        p = os.path.join(SRC, '%02d.jar' % i)
        open(p, 'wb').write(data)
        try:
            with zipfile.ZipFile(p) as z:
                n = len([x for x in z.namelist() if x.endswith('.dex')])
        except Exception:
            n = 0
        if n == 0:
            os.remove(p)
            continue
        log('    [%02d/%02d] %8d B  %d dex  %s'
            % (i, len(urls), len(data), n, u[-52:]))
        out.append(p)
    return out


def _fetch_gitea(u):
    """gitea://host:port/owner/repo/ref/path
    例：gitea://106.75.45.236:3000/pz/yx/master/lib/pg.jar
    -> host=106.75.45.236:3000 owner=pz repo=yx ref=master path=lib/pg.jar
    """
    body = u[len('gitea://'):]
    parts = body.split('/')
    if len(parts) < 6:
        return None
    host, owner, repo = parts[0], parts[1], parts[2]
    ref = parts[3]
    path = '/'.join(parts[4:])
    api = ('http://%s/api/v1/repos/%s/%s/contents/%s?ref=%s'
           % (host, owner, repo, urllib.parse.quote(path), urllib.parse.quote(ref)))
    raw = fetch(api, retries=2, timeout=180)
    if not raw:
        return None
    try:
        j = json.loads(raw)
        if isinstance(j, list):
            return None
        return base64.b64decode(j.get('content', ''))
    except Exception:
        return None


def baksmali_jar(jarpath, outdir):
    if os.path.isdir(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir, exist_ok=True)
    try:
        z = zipfile.ZipFile(jarpath)
    except Exception:
        return
    n = 0
    for name in z.namelist():
        if not name.endswith('.dex'):
            continue
        tmp = os.path.join(outdir, '_x.dex')
        open(tmp, 'wb').write(z.read(name))
        dst = os.path.join(outdir, 'd%02d' % n)
        subprocess.run(['java', '-Xmx1800m', '-cp', classpath(),
                        'org.jf.baksmali.Main', 'd', tmp, '-o', dst],
                       check=False, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        os.remove(tmp)
        n += 1


# ---------------------------------------------------------------- 规划

def auto_alias(targets, base_short):
    """
    自动发现别名：配置里出现 Base_xxx，而 Base 在基座里 ->
    说明这是同一个类的另一个马甲，直接桥接。

    例：XPath_135kan -> XPath, xBPQ_100 -> xBPQ, XYQBiu_17klive -> XYQBiu
    """
    out = []
    for t in targets:
        if t in base_short:
            continue
        if '_' not in t:
            continue
        parts = t.split('_')
        for i in range(len(parts) - 1, 0, -1):
            prefix = '_'.join(parts[:i])
            if prefix in base_short:
                out.append((t, prefix))
                break
    return out


def plan(base_idx, srcidx, targets, aliases):
    base_short = {p.split('/')[-1] for p in base_idx}
    need = [t for t in targets if t.split('/')[-1] not in base_short]

    queue, seen, added, missing = [], set(), [], []

    # 注：不做"源池全收"。源池共 3 万+ 类，全收方法数远超 65536 上限。
    # 清单里的类名 = 配置里所有源的 api，
    # 闭包再把它们直接引用的类递归补上，运行时按类名加载不会漏。

    queue, seen, added, missing = [], set(), [], []

    for c in need:
        # collect_targets 返回的已经是完整路径，这里不能再拼一次前缀
        rel = c if c.startswith('com/') else 'com/github/catvod/spider/' + c
        for d, idx in srcidx.items():
            if rel in idx:
                queue.append((rel, idx[rel]))
                break
        else:
            missing.append(c)

    while queue:
        rel, path = queue.pop()
        if rel in seen:
            continue
        seen.add(rel)
        if rel in base_idx:
            continue
        added.append((rel, path))
        try:
            txt = open(path, encoding='utf-8', errors='ignore').read()
        except Exception:
            continue
        for m in re.finditer(r'L(com/github/catvod/spider/[A-Za-z0-9_$/]+);', txt):
            dep = m.group(1)
            if any(dep.startswith(x) for x in SKIP_PREFIX):
                continue
            if dep in seen or dep in base_idx:
                continue
            for d, idx in srcidx.items():
                if dep in idx:
                    queue.append((dep, idx[dep]))
                    break

    # 1) 手工别名表
    alias_made = []
    for fake, real in aliases.items():
        if fake in base_short:
            continue
        if ('com/github/catvod/spider/' + real) in base_idx:
            alias_made.append((fake, real))

    # 2) 自动别名：清单里 Base_xxx 且 Base 已存在
    #    注意要把本轮刚补进来的类也算作"已存在"，
    #    否则 XYQBiu_17klive 这种要等下一轮才桥得上。
    effective = set(base_short) | {p.split('/')[-1] for p, _ in added}
    have = set(f for f, _ in alias_made)
    for fake, real in auto_alias(targets, effective):
        if fake in have:
            continue
        alias_made.append((fake, real))
        have.add(fake)

    # 3) 已经被别名救回来的类，从 missing 里剔除
    rescued = set(f for f, _ in alias_made)
    missing = [m for m in missing if m not in rescued]

    return added, missing, alias_made


def write_alias(fake, real):
    body = (
        '.class public Lcom/github/catvod/spider/%s;\n'
        '.super Lcom/github/catvod/spider/%s;\n'
        '.source "%s.java"\n\n\n'
        '# direct methods\n'
        '.method public constructor <init>()V\n'
        '    .registers 1\n\n'
        '    invoke-direct {p0}, Lcom/github/catvod/spider/%s;-><init>()V\n\n'
        '    return-void\n'
        '.end method\n'
    ) % (fake, real, fake, real)
    p = os.path.join(BASE_SMALI, 'com/github/catvod/spider', fake + '.smali')
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'w', encoding='utf-8').write(body)


# ---------------------------------------------------------------- 编译

def assemble():
    if os.path.exists(OUTDEX):
        os.remove(OUTDEX)
    r = subprocess.run(['java', '-Xmx3500m', '-cp', classpath(),
                        'org.jf.smali.Main', 'a', BASE_SMALI, '-o', OUTDEX],
                       capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(OUTDEX):
        log('!! 汇编失败')
        log((r.stderr or '')[-1500:])
        return False
    return True


def package():
    os.makedirs(os.path.dirname(OUTJAR), exist_ok=True)
    tmp = os.path.join(WORK, 'pkg')
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    os.makedirs(tmp)
    dex_bytes = open(OUTDEX, 'rb').read()
    if os.path.exists(OUTJAR):
        os.remove(OUTJAR)
    # 关键：时间戳固定为 1980-01-01，属性固定 0644，
    # 使「同样的类集」每次都压出逐字节相同的 jar（md5 恒定），
    # 这样每天自动编译也不会让 69.json 里的 ;md5; 漂移。
    zi = zipfile.ZipInfo('classes.dex', date_time=(1980, 1, 1, 0, 0, 0))
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16
    zi.create_system = 3
    with zipfile.ZipFile(OUTJAR, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(zi, dex_bytes)

    # 兼容旧产物名：仓库里原有配置可能指向 spider_all_final.jar
    # 但绝不允许用小的单 dex 产物覆盖已有的多 dex 全量包，
    # 否则 11MB 基座会被一次汇编永久毁掉（历史上就是这样缩成 3MB 的）。
    alias = os.path.join(REPO, 'jar', 'spider_all_final.jar')
    new_size = os.path.getsize(OUTJAR)
    if os.path.exists(alias) and os.path.getsize(alias) > new_size * 2:
        log('    跳过覆盖 %s：已有 %.2f MB 全量包，本次产物仅 %.2f MB'
            % ('spider_all_final.jar', os.path.getsize(alias) / 1048576.0,
               new_size / 1048576.0))
    else:
        shutil.copy2(OUTJAR, alias)

    # md5 文件（沿用仓库原有习惯）
    md5 = hashlib.md5(open(OUTJAR, 'rb').read()).hexdigest()
    open(OUTJAR + '.md5', 'w').write(md5 + '\n')

    return os.path.getsize(OUTJAR)


# ---------------------------------------------------------------- 多 dex
# TVBox 的 JarLoader 会依次加载 classes.dex、classes2.dex … classes8.dex，
# 一共 8 个。单 dex 方法上限 65536，全量类库远超这个数，
# 所以按方法数把 smali 分组、每组汇编成一个 dex，最多 8 个。

FULL_MAX_DEX = 8


def baksmali_all_dex(jarpath, outdir):
    """把 jar 里所有 classes*.dex 反编译到同一个 smali 目录。"""
    if os.path.isdir(outdir):
        shutil.rmtree(outdir, ignore_errors=True)
    os.makedirs(outdir, exist_ok=True)
    with zipfile.ZipFile(jarpath) as z:
        names = [n for n in z.namelist() if re.match(r'classes(\d*)\.dex$', n)]
        names.sort(key=lambda s: (0 if s == 'classes.dex' else 1, s))
        for n in names:
            tmp = os.path.join(WORK, 'xd_' + n)
            open(tmp, 'wb').write(z.read(n))
            subprocess.run(['java', '-Xmx3000m', '-cp', classpath(),
                            'org.jf.baksmali.Main', 'd', tmp, '-o', outdir],
                           check=False, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            if os.path.exists(tmp):
                os.remove(tmp)
    return scan_smali_root(outdir)


def split_smali(src_dir, max_methods=METHOD_CAP, max_dex=FULL_MAX_DEX):
    """按方法数把 smali 贪心分组，返回 [[绝对路径...], ...]，组数不超过 max_dex。"""
    files = []
    for r, _, fs in os.walk(src_dir):
        for f in fs:
            if f.endswith('.smali'):
                files.append(os.path.join(r, f))
    stats = []
    for p in files:
        try:
            t = open(p, encoding='utf-8', errors='ignore').read()
        except Exception:
            t = ''
        stats.append((p, t.count('\n.method ')))
    stats.sort(key=lambda x: -x[1])

    groups, cur, cur_m = [], [], 0
    for p, m in stats:
        if cur_m + m > max_methods and cur:
            groups.append(cur)
            cur, cur_m = [], 0
        cur.append(p)
        cur_m += m
    if cur:
        groups.append(cur)

    if len(groups) > max_dex:
        log('!! 需要 %d 个 dex，超过上限 %d，无法完整装下' % (len(groups), max_dex))
        return None
    return groups


def assemble_groups(groups, outdir):
    """逐组汇编成 classes.dex / classes2.dex … / classes8.dex。"""
    os.makedirs(outdir, exist_ok=True)
    dexes = []
    for i, g in enumerate(groups):
        d = os.path.join(WORK, 'grp%d' % i)
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
        for p in g:
            rel = os.path.relpath(p, BASE_SMALI)
            dst = os.path.join(d, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(p, dst)
        name = 'classes.dex' if i == 0 else 'classes%d.dex' % (i + 1)
        out = os.path.join(outdir, name)
        if os.path.exists(out):
            os.remove(out)
        log('    汇编 %s（%d 个类）...' % (name, len(g)))
        r = subprocess.run(['java', '-Xmx3500m', '-cp', classpath(),
                            'org.jf.smali.Main', 'a', d, '-o', out],
                           capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(out):
            log('!! %s 汇编失败' % name)
            log((r.stderr or '')[-1200:])
            return None
        dexes.append(out)
        shutil.rmtree(d, ignore_errors=True)
    return dexes


def package_multi(dex_paths, outjar=None):
    """把多个 dex 打进同一个 jar，时间戳固定，保证 md5 可复现。"""
    out = outjar or OUTJAR
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.exists(out):
        os.remove(out)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for i, p in enumerate(dex_paths):
            name = 'classes.dex' if i == 0 else 'classes%d.dex' % (i + 1)
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zi.create_system = 3
            z.writestr(zi, open(p, 'rb').read())
    md5 = hashlib.md5(open(out, 'rb').read()).hexdigest()
    open(out + '.md5', 'w').write(md5 + '\n')
    return os.path.getsize(out)


def build_multi_dex(full_jar):
    """逐个 dex 反编译再汇编回去，重建整包。

    为什么不是「全部类重新分组」：
    dex 的硬限制不只是 65536 个方法，还有字符串/类型/字段/方法四个引用池各 65536。
    1.8 万个类混在一起重新分组，必然把某个引用池撑爆
    （实测报 Unsigned short value out of range: 68288）。
    原始全量包的 8 个 dex 是别人按引用池分好的，每个都在限内，
    所以保持分组不变、每个 dex 各自往返一遍，才是能跑通的正编译。
    """
    with zipfile.ZipFile(full_jar) as z:
        names = [n for n in z.namelist() if re.match(r'classes(\d*)\.dex$', n)]
    names.sort(key=lambda s: (0 if s == 'classes.dex' else 1, s))

    tmpdir = os.path.join(WORK, 'dexes')
    if os.path.isdir(tmpdir):
        shutil.rmtree(tmpdir, ignore_errors=True)
    os.makedirs(tmpdir)

    outs = []
    for i, n in enumerate(names):
        d = os.path.join(WORK, 'rb_%d' % i)
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
        src = os.path.join(WORK, 'rbsrc.dex')
        with zipfile.ZipFile(full_jar) as z:
            open(src, 'wb').write(z.read(n))

        subprocess.run(['java', '-Xmx3000m', '-cp', classpath(),
                        'org.jf.baksmali.Main', 'd', src, '-o', d],
                       check=False, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)

        out = os.path.join(tmpdir, n)
        log('    %s 反编译后重新汇编...' % n)
        r = subprocess.run(['java', '-Xmx3500m', '-cp', classpath(),
                            'org.jf.smali.Main', 'a', d, '-o', out],
                           capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(out):
            log('!! %s 汇编失败' % n)
            log((r.stderr or '')[-1000:])
            return None
        shutil.rmtree(d, ignore_errors=True)
        outs.append(out)

    if os.path.exists(src):
        os.remove(src)
    size = package_multi(outs)
    log('    打包完成：%d 个 dex / %d B' % (len(outs), size))
    return size


def sync_config_md5(md5):
    """把新产物的 md5 回写进所有带 spider 的配置。

    宿主 JarLoader 对「带 ;md5; 的 jar」做缓存校验：缓存文件 md5 与配置不符就重下，
    配置里那串过期就直接判 jar err。以前只回写 69.json（现在不存在），等于没回写，
    rose.json / hlrose.json / demo.json 全靠手工，迟早漂移，所以这里逐个文件对齐。
    """
    targets = ['69.json', 'rose.json', 'hlrose.json', 'demo.json']
    hit = 0
    for name in targets:
        cfg = os.path.join(REPO, name)
        if not os.path.exists(cfg):
            continue
        try:
            raw = open(cfg, encoding='utf-8').read()
            m = re.search(r'("spider"\s*:\s*"[^"]*?qist_spider\.jar)(;md5;[0-9a-fA-F]{32})?(")', raw)
            if not m:
                continue
            if (m.group(2) or '').lower() == ';md5;' + md5.lower():
                log('    %s：md5 已一致' % name)
                hit += 1
                continue
            new = m.group(1) + ';md5;' + md5 + m.group(3)
            open(cfg, 'w', encoding='utf-8').write(raw[:m.start()] + new + raw[m.end():])
            log('    %s：md5 已回写 %s' % (name, md5[:12]))
            hit += 1
        except Exception as e:
            log('    %s：md5 回写失败（忽略）%s' % (name, str(e)[:60]))
    if not hit:
        log('    没有任何配置带 qist_spider.jar 的 spider 行，跳过')


def _dex_class_names(blob):
    """从 dex 的 class_defs 里取出全部 descriptor，用于门禁判定（不看字符串引用）。"""
    if blob[:4] != b'dex\n':
        return []
    def u32(o):
        return struct.unpack_from('<I', blob, o)[0]
    sids_size, sids_off = u32(0x38), u32(0x3C)
    tids_size, tids_off = u32(0x40), u32(0x44)
    cds_size, cds_off = u32(0x60), u32(0x64)
    out = []
    for i in range(cds_size):
        try:
            t_idx = u32(cds_off + 32 * i)
            if t_idx >= tids_size:
                continue
            s_idx = u32(tids_off + 4 * t_idx)
            if s_idx >= sids_size:
                continue
            p = u32(sids_off + 4 * s_idx)
            while blob[p] & 0x80:      # 跳过 uleb128 长度前缀
                p += 1
            p += 1
            end = blob.index(b'\x00', p)
            out.append(blob[p:end].decode('utf-8', 'replace'))
        except Exception:
            continue
    return out


def verify_loadable(jar_path):
    """硬门禁：DexClassLoader 只读 classes.dex，多 dex 或主 dex 无 XBPQ 一律拒发。

    这道检查存在的理由：曾经因为误信「多 dex 会被全部加载」，
    发出过一个 8 dex 的包，XBPQ 落在 classes2.dex，
    结果 TVBox 上所有 csp_XBPQ 站都加载不出来。加这道门就是不让它再发生。
    """
    z = zipfile.ZipFile(jar_path)
    dexes = _dex_order([n for n in z.namelist() if re.match(r'classes\d*\.dex$', n)])
    if len(dexes) != 1 or dexes[0] != 'classes.dex':
        log('!! 门禁失败：jar 里有 %d 个 dex %s' % (len(dexes), dexes))
        log('   DexClassLoader 只读 classes.dex，多出来的在 TVBox 上等同于不存在')
        return False
    blob = z.read('classes.dex')
    methods = struct.unpack_from('<I', blob, 0x58)[0]
    if methods > DEX_LIMIT:
        log('!! 门禁失败：方法数 %d 超过单 dex 上限 %d' % (methods, DEX_LIMIT))
        return False
    names = set(_dex_class_names(blob))
    if 'Lcom/github/catvod/spider/XBPQ;' not in names:
        log('!! 门禁失败：classes.dex 的 class_def 里没有 XBPQ')
        log('   （仅被别处引用不算，必须真的定义了该类）')
        return False
    log('    单 dex ✓  %d 类 / %d 方法 / XBPQ 在主 dex ✓' % (len(names), methods))
    return True


# ============================================================
# 全量模式（已废弃，FULL_MODE 恒为 False，保留只为兼容旧调用）
# ============================================================
# 【2026-12-15 更正 · 原注释是错的，别再打开】
#   原注释写的是「classes.dex / classes2.dex … 会被 DexClassLoader 全部加载」。
#   这是错的，实测和源码都可以否定它：
#     · Android BaseDexClassLoader 运行时加载外部 jar，走 DexFile.loadDex()，
#       它只从 zip 里取 classes.dex 这一个条目，classes2.dex 及以后根本不读；
#     · MultiDex 那套只作用于 APK 安装时由 MultiDex.install() 展开的场景，
#       对 DexClassLoader 加载的任意 jar 不生效；
#     · 所以 65536 方法上限在 jar 场景下依然成立，绕不过去。
#   后果：all_qist_spider.jar 是 7 dex 且 XBPQ 落在 classes2.dex，
#   以它做基座产出的 8 dex 包，在 TVBox 上 classes.dex 里根本没有 XBPQ，
#   16 个 csp_XBPQ 站全部加载失败 —— 这就是首页一直转圈的直接原因。
#   结论：只走 main() 的单 dex 路径，FULL_MODE 永久关闭。
FULL_MODE = False

FULL_BASE = 'https://raw.githubusercontent.com/nzsm/tvbox-server/main/jar/all_qist_spider.jar'

# 补丁源：基座里没有的类，从这些 jar 里找
FULL_PATCH_JARS = '''
https://raw.githubusercontent.com/nzsm/tvbox-server/main/jar/qist_spider.jar
'''

# 桥接表：缺的类名 -> 基座里已有的等价实现
# 只写一行 "假名 真名"。真名必须真的在基座里，否则这一行自动跳过。
BRIDGES = '''
Smb4nas        Samba
TianQuanGuard  TQdjAmns
AppFerr        AppFQ
'''

# 内嵌补丁 dex：Wexduanjuvmp / Wexduanjuvop / WexYinyuetai / Yinyuetai 桥接
# 这几个类所在的 ext_u_wex.jar 没有稳定外链，直接固化进脚本，换机器也能复现
WEX_PATCH_B64 = (
    'ZGV4CjAzNQBBl9MXZh1EjLJPdl3N5vf8sdBvPO22qE2MAgEAcAAAAHhWNBIAAAAAAAAAANQBAQAmAgAAcAAAAHoAAAAICQAAoAAAAPAKAAAVAAAAcBIAALABAAAYEwAABwAAAJggAAAU4QAAeCEAAHghAAB6IQAAjCEAAI8hAACTIQAApSEAAIYiAACiIgAAvCIAAAgj'
    'AAASIwAAICMAADYjAAA8IwAAViMAAMQjAABLJAAA2iQAAG8lAAACJgAAcCYAAPcmAACKJwAAWygAALcoAABcKQAA2ikAAOopAAD0KQAA/CkAAAYqAAASKgAAIioAAGIqAABwKgAAhCoAAJQqAACuKgAAvioAAMgqAADYKgAA3ioAAPAqAAAMKwAAEisAAEgrAABOKwAA'
    'ZisAAIIrAACKKwAAlCsAAKArAACwKwAAwisAAOArAAD2KwAABCwAABAsAAAgLAAAJCwAAFgsAABcLAAAtiwAALosAADCLAAA0iwAAOAsAADsLAAA8CwAAPQsAAD4LAAA/iwAAAQtAAAILQAADi0AABQtAAAYLQAAHi0AACQtAAAqLQAALi0AADItAAA2LQAAOi0AAGIt'
    'AACKLQAAsi0AANotAADoLQAA9i0AAAQuAAASLgAAIC4AAC4uAAA8LgAASi4AAFguAABmLgAAdC4AAIIuAACQLgAAni4AAKwuAAC6LgAAyC4AANYuAADkLgAA8i4AAAAvAAAOLwAAGC8AABsvAAAlLwAALS8AADEvAAA2LwAARC8AAFIvAABgLwAAbi8AAHwvAAD2LwAA'
    'BDAAABIwAAAgMAAALjAAADwwAABWMAAAZDAAAHIwAACAMAAAjjAAAJwwAACqMAAAADEAAA4xAAAjMQAAPTEAAEAxAABEMQAAVzEAAFoxAABeMQAAYTEAAGUxAABrMQAAdTEAAHgxAAB8MQAAmDEAAJsxAACfMQAApjEAAKoxAACvMQAAtTEAALwxAADAMQAAxTEAAMox'
    'AADQMQAA1jEAAN0xAADkMQAA6TEAAO8xAADzMQAADjIAACgyAAA/MgAAYzIAAIMyAACkMgAAxTIAAOcyAAAIMwAAMTMAAFozAACDMwAApjMAAMszAADpMwAABzQAACU0AABDNAAAaTQAAKM0AADnNAAAKzUAAFI1AAB5NQAAoTUAAMg1AADuNQAAFDYAADo2AABiNgAA'
    'iTYAALA2AADXNgAA/jYAACU3AABNNwAAdDcAAJs3AADCNwAA6TcAABA4AAA3OAAAXTgAAIM4AADHOAAACzkAAE85AACTOQAA1zkAABs6AABfOgAAozoAAOc6AAArOwAAbzsAALM7AAD3OwAAOzwAAH88AACmPAAAzTwAAPM8AAAZPQAAPz0AAGU9AACLPQAAsT0AANg9'
    'AAD+PQAAGz4AADo+AABYPgAAdT4AAJQ+AACrPgAAxT4AANk+AADwPgAAAz8AABg/AAAuPwAAQD8AAFQ/AABoPwAAgz8AAJc/AACuPwAAxT8AAOM/AAD6PwAADkAAACZAAAA4QAAATEAAAGFAAAB3QAAAkkAAAKNAAAC1QAAAxUAAANZAAADnQAAAAkEAAB1BAAAtQQAA'
    'SUEAAF1BAABwQQAAiEEAAKNBAAC2QQAAzUEAAOFBAAD5QQAAD0IAACZCAAA4QgAASkIAAFxCAABuQgAAdkIAAIJCAACFQgAAiUIAAI1CAACRQgAAlUIAAJxCAACgQgAApUIAAKtCAACyQgAAtUIAALlCAAC+QgAAwkIAANdCAADsQgAA70IAAPNCAAD3QgAA+0IAAP9C'
    'AAAEQwAAEUMAABVDAAAZQwAAHUMAACFDAAAlQwAAKUMAAC1DAAAxQwAAQkMAAEZDAABKQwAATkMAAFJDAABaQwAAXkMAAGJDAABmQwAAbkMAAHJDAAB2QwAAekMAAH5DAACCQwAAhkMAAIpDAACNQwAAkUMAAJVDAACZQwAAnUMAAKFDAAClQwAAqUMAAK1DAACxQwAA'
    'tUMAALlDAAC9QwAAwUMAAN1DAADhQwAA5UMAAOtDAADvQwAA80MAAPdDAAD7QwAA/0MAAANEAAAKRAAADkQAABJEAAAWRAAAGkQAAB5EAAAhRAAAJUQAADZEAAA6RAAAPkQAAEJEAABGRAAASkQAAE5EAABSRAAAVkQAAFpEAABeRAAAYkQAAGpEAAB0RAAAeEQAAHxE'
    'AACARAAAkkQAAJZEAACaRAAAnUQAAKFEAAClRAAArUQAALxEAADARAAAxEQAAMhEAADMRAAA0EQAANNEAADXRAAA20QAAN9EAADjRAAA60QAAPVEAAD5RAAA/UQAAAZFAAAJRQAAEUUAABRFAAAZRQAAJ0UAADFFAABBRQAAUkUAAF9FAABtRQAAfEUAAIdFAACgRQAA'
    'o0UAAKhFAACwRQAAuUUAAMZFAAAORgAAKEYAAEJGAABFRgAAS0YAAFhGAABfRgAAaUYAAGxGAAByRgAAdUYAAH1GAACARgAAmEYAAKBGAACjRgAApkYAAK9GAACyRgAAxEYAANZGAADoRgAA+kYAAAxHAAAeRwAAMEcAAEJHAABURwAAZkcAAHhHAACKRwAAjkcAAJ1H'
    'AACoRwAArUcAALBHAAC6RwAAx0cAANNHAADdRwAA7EcAAPJHAAD7RwAAAEgAAAhIAAALSAAADkgAAC1IAAA1SAAAPUgAAEBIAABPSAAAVUgAAFxIAABkSAAAZ0gAAG5IAAB6SAAAhEgAAIdIAACdSAAApEgAAKlIAACsSAAAs0gAALxIAADESAAAx0gAAMpIAADNSAAA'
    '0EgAANpIAADiSAAA6kgAAPJIAAD6SAAAAkkAAAhJAAAQSQAAGEkAACBJAAAoSQAAMEkAADhJAAA+SQAARkkAAE5JAABWSQAAYEkAAGhJAABwSQAAeEkAAH5JAACGSQAAjkkAAJZJAACeSQAApkkAAK5JAAC2SQAAvkkAAMZJAADOSQAA1EkAANxJAADkSQAA7EkAAPRJ'
    'AAD8SQAABEoAAAxKAAAUSgAAHEoAACRKAAAsSgAANEoAADpKAABASgAARkoAAE5KAABWSgAAXkoAAGZKAACJAAAAjAAAAI4AAACSAAAApgAAAKcAAACoAAAAqQAAAKoAAACrAAAArAAAAK0AAACuAAAArwAAALAAAACxAAAAsgAAALMAAAC0AAAAtQAAALYAAAC3AAAA'
    'uAAAALkAAAC6AAAAuwAAALwAAAC9AAAAvgAAAL8AAADAAAAAwQAAAMIAAADDAAAAxAAAAMUAAADGAAAAxwAAAMgAAADJAAAAygAAAMsAAADMAAAAzQAAAM4AAADPAAAA0AAAANEAAADSAAAA0wAAANQAAADVAAAA1gAAANcAAADYAAAA2QAAANoAAADbAAAA3AAAAN0A'
    'AADeAAAA3wAAAOAAAADhAAAA4gAAAOMAAADkAAAA5QAAAOYAAADnAAAA6AAAAOkAAADqAAAA6wAAAOwAAADtAAAA7gAAAO8AAADwAAAA8QAAAPIAAADzAAAA9AAAAPUAAAD2AAAA9wAAAPgAAAD5AAAA+gAAAPsAAAD8AAAA/QAAAP4AAAD/AAAAAAEAAAEBAAACAQAA'
    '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'
    'MgAbAL4BAAAyAIUAxgEAADMASQC+AQAAMwBdAMQBAAAzAB0AyAEAADQAWwDIAQAANQBMAMgBAAA2AFEAyAEAADcAkQC+AQAAOAAIAL4BAAA5AIYAcAAAADkAlABwAAAAOQCRABoBAAA5AJEAGwEAADkAkQAdAQAAOQCRAL0BAAA5AJEAwAEAADkAkQDCAQAAOQCRAMMB'
    'AAA5AJEAxAEAADoAhgBwAAAAOgBSABwBAAA6AB0AvwEAADoAHADAAQAAOgAfAMIBAAA6AEEAxQEAADoAHgDHAQAAOgA0AOQBAAA7AJMAcAAAADwASADIAQAAPQBZAMgBAAA+AFgAyAEAAD8AOwAwAQAAQAACADsBAABAAEcAUAEAAEEAKQClAQAAQgACAFABAABCAEcA'
    'hAEAAEMAKQCYAQAARAACAD0BAABEAAMAbAEAAEQAVgB+AQAARABHAIwBAABEAJsAkAEAAEQAmwCRAQAARACaAJoBAABFAEAANwEAAEYAmwAyAQAARgCOADgBAABGAAIAUAEAAEYAmwBgAQAARgBnAGkBAABGAAMAeAEAAEYAYAB5AQAARgCOAH8BAABGAEMAgwEAAEYA'
    'gwCSAQAARgCaAJgBAABHAD0AUAEAAEgATQC2AQAASQCGAHAAAABJACIAmwEAAEkAXwCxAQAASgCYAJwBAABKAAIAnQEAAEoAJgCfAQAASgA0AKABAABKADQA5AEAAEsAkgA2AQAASwAlAJsBAABLACEAngEAAEsAKQCfAQAASwCcAKYBAABLACUA2gEAAEwAPgCHAQAA'
    'TgCHANQBAABOAIgA1AEAAE4AiQDUAQAATgCOANQBAABOAJEA1AEAAFAAKgCHAQAAUAAAAM8BAABSAAEA0AEAAFIAKwDrAQAAUwAtAIcBAABTAAUA0QEAAFMALADrAQAAUwAtAOsBAABVAC4A6wEAAFcAlwBwAAAAVwCZAH0BAABXAJwAlAEAAFcAUACZAQAAVwCfAN8B'
    'AABYAIYAcAAAAFgAWABEAQAAWAA0AOQBAABaAJEAcAAAAFsARwCTAQAAXACRAHAAAABdAIYAcAAAAF0AmgA1AQAAXQACAN4BAABeAGIASAEAAGAAhgBwAAAAYACKAHAAAABhAIYAcAAAAGEAMACbAQAAYQAyANUBAABhAJYA1gEAAGEAAgDeAQAAYwCGAHAAAABjAGUA'
    'tQEAAGMAWgDsAQAAZAAvAJsBAABkAAIA3gEAAGUAMgDVAQAAZQACAN4BAABpAHgAlwEAAGoAhgBwAAAAagBrADUBAABqAGwAaAEAAGwAcADJAQAAbABjAOMBAABtAGkAuwEAAG4AhgBwAAAAbgB2AGgBAABuAHQAqAEAAG4AdQDTAQAAbgBzAOgBAABxAHsAYQEAAHEA'
    'RwCnAQAAcQBuAKgBAAByADQA4AEAAHMAgACiAQAAcwACALgBAAB0AIYAcAAAAHQAkQBwAAAAdAB9AKEBAAB0AIQAogEAAHQARwCjAQAAdACEAMoBAAB0AEcAywEAAAoAAAABAAAABwAAAAAAAAD/////BE0AAET+AAAAAAAADAAAAAEAAAAIAAAAAAAAAP////8AAAAA'
    'Mv8AAAAAAAANAAAAAQAAAAcAAAAAAAAA/////zRNAABN/wAAAAAAAA4AAAABAAAABwAAAAAAAAD/////ZE0AAIX/AAAAAAAADwAAAAEAAAAHAAAAAAAAAP////+UTQAAuv8AAAAAAAAQAAAAAQAAAAgAAAAAAAAA/////8RNAADt/wAAAAAAABEAAAABAAAACAAAAAAA'
    'AAD/////5E0AALEAAQAAAAAAAAAQJnBhZ2U9MSZzX3R5cGU9MgABKAACKCkAEC9zZWFyY2g/a2V5d29yZD0A3gEwNDE4MEUxMzJBMTUyODU4NDE1NDc2NTk2MTIwMUQxNDIyMTYzRTA0NTQzNDEyNTk3ODQ3NUE0QTdENTkxRTFFMUE0QzcyNDI2OTBGNDI0RTZGNTkw'
    'ODA3MDQxNjIzMkUyQzE1M0YxMzMyNTY3QzQ0NDM1NDc1NEY2OTVGM0YzMjEyMzQwNTVCNTQxNjJGMTIyQzU3MzMxRjI1MTIyNjVFNTQzOTJFMEIyNjFBMTE1NTc3NDg3RTU5NDQ1NDc2NTc3OTU3MjcxQjIwMTgzQjFFNUI0Rjc1NEU2NzQ0NDIAGjA4MDIwMDEyMjkw'
    'QjIwMEQxNTBFMkYxNjI3ABgwRDE2MTgwQzJGMTI2NjQ1NUE0QjY4NDkASjEyMTY0OTE5MzQ0MzMyNTUxRDFFNjQ0MzZCNTIwNzU4NkE1QjI3MTYxOTFGNjQ0MzZCNTIwNzU4M0I1NjE0NTIwNzIxNjkxODE0AAgxNTBCMjgwNgAMMTU1MzI4NUUxQTVEABQxQzA0MTEw'
    'ODZCMzgyRTEyMUEwRQAEMjAxMwAYMjAxOTAwMDgyOTFEM0MxNDAwMTMyOTE3AGwyMTAzMDAwQTM1NDM2NjU4MDAwQzI0MTYzMTU5MEMxNDZCNTQ3RDFDMDU0Qzc0MDM3QzA1MTYwMzc0MDgzQzA3MDU0MzMzMUI2NzBGMEQwMDY5MEUyQzBGMTIxNDMxNTYyRDAyMTUx'
    'NDJDMEMAhAEyMTAzMDAwQTM1NDM2NjU4MDAwQzI0MTYzMTU5MEMxNDZCNTQ3RDFDMDU0Qzc0MDM3QzA1MTYwMzc0MDgzQzA3MDU0MzMzMUI2NzBGMEQwMDY5MEUyQzBGMTIxNDMxNTYyRDAyMTUxNDJDMEM2NjA0MUI1NDM2MTEzOTQ4MUYxRjNGNDQAjAEyMTAzMDAw'
    'QTM1NDM2NjU4MDAwQzI0MTYzMTU5MEMxNDZCNTQ3RDFDMDU0Qzc0MDM3QzA1MTYwMzc0MDgzQzA3MDU0MzMzMUI2NzBGMEQwMDY5MEUyQzBGMTIxNDMxNTYyRDAyMTUxNDJDMEM2NjA3MTgxQjNGNTczOTFGMDQ0NTMwMTYyRDFFMTA0NwCSATIxMDMwMDBBMzU0MzY2'
    'NTgwMDBDMjQxNjMxNTkwQzE0NkI1NDdEMUMwNTRDNzQwMzdDMDUxNjAzNzQwODNDMDcwNTQzMzMxQjY3MEYwRDAwNjkwRTJDMEYxMjE0MzE1NjJEMDIxNTE0MkMwQzY2MTMxMTBFMjcxMDI1MDE1QTBBMkUwOTc2MDExQjFFMkYxRDc0AJABMjEwMzAwMEEzNTQzNjY1'
    'ODAwMEMyNDE2MzE1OTBDMTQ2QjU0N0QxQzA1NEM3NDAzN0MwNTE2MDM3NDA4M0MwNzA1NDMzMzFCNjcwRjBEMDA2OTBFMkMwRjEyMTQzMTU2MkQwMjE1MTQyQzBDNjYxMzExMEUyNzEwMjU1OTA0MTIzNjQ2M0YxODEwMTMyMjQ0AGwyMTAzMDAwQTM1NDM2NjU4MDAw'
    'QzI0MTYzMTU5MEMxNDZCNTQ3RDFDMDU0Qzc0MDM3QzA1MTYwMzc0MDgzQzA3MDU0MzMzMUI2NzBGMEQwMDY5MEUyQzBGMTIxNDMxNTYyRDE4MUExRDJBMTAAhAEyMTAzMDAwQTM1NDM2NjU4MDAwQzI0MTYzMTU5MEMxNDZCNTQ3RDFDMDU0Qzc0MDM3QzA1MTYwMzc0'
    'MDgzQzA3MDU0MzMzMUI2NzBGMEQwMDY5MEUyQzBGMTIxNDMxNTYyRDE4MUExRDJBMTA2NjA0MUI1NDM2MTEzOTQ4MUYxRjNGNDQAkAEyMTAzMDAwQTM1NDM2NjU4MDAwQzI0MTYzMTU5MEMxNDZCNTQ3RDFDMDU0Qzc0MDM3QzA1MTYwMzc0MDgzQzA3MDU0MzMzMUI2'
    'NzBGMEQwMDY5MEUyQzBGMTIxNDMxNTYyRDE4MUExRDJBMTA2NjEzMTEwRTI3MTAyNTU5MDQxMjM2NDYzRjE4MTAxMzIyNDQAzgEyMTAzMDAwQTM1NDM2NjU4MDIxMzIyMUMyNjVBMTUwQTJGNTczMDFFMUEwMzMzMUMzRDE2MUQ1NDI1MTYyNDU4MDIxMzIyMUMyNjU4'
    'MTEwMjM2MTUyNjA1MTE1NTI1MTEyODE5MUExRjJBMkYyMDEzMTExNTM1NDYyQTFGMTUxNDI4MUMyNTNFMTA0NzYzMEE2RjEzMTEwRTI3MTAyNTIzMEQwQTIzNDQ3QjUxMDcxMzNDMUM3NDQ1NDQ1QzI5MUYyRjA0MTEwRTdCNUMzQQBaMjEwMzAwMEEzNTQzNjY1ODAy'
    'MTMyMjFDMjY1QTE1MEEyRjU3MzAxRTFBMDMzMzFDM0QxNjFENTQyNTE2MjQ1ODAyMTMyMjFDMjY1ODEzMUYzMjQ2MjAxMzQ5AKIBMjEwMzAwMEEzNTQzNjY1ODAyMTMyMjFDMjY1QTE1MEEyRjU3MzAxRTFBMDMzMzFDM0QxNjFENTQyNTE2MjQ1ODAyMTMyMjFDMjY1'
    'ODE4MTMzNTBEMEIwRTM1MDgzMjEwM0EwMzRCMUIzNDBEMjAwNDAwMzMyMjQ0NkMwNDUyMDkyRjE3MkExMjNEMUU3QjQ5NkYwNDFEMDAyMzQ0NzA0RTREAHwyMTAzMDAwQTM1NDM2NjU4MDcxRjI3MEIyQTFGNTkxQjM2MTA2NzBFMUQxNDNGMEMyQzAzMTUxMzY4MUEy'
    'NjFBNUIwOTIzMTgzQjE0MUM1NTIxMUMzRDI4MDcxRjI3MEIyQTFGMkIwODIzMEEzQzFCMDA1NDJDMEEyNjE5AA4yMTEyMTUxRTBGMTQyRQAIMjUxRTA3MEUABjI3MDIxOQAIMjcxNjE5MUYACjI3MTgyMjEzMzYADjI4MDUwMDEzMzUwRDNBAD4yODA3MDQxNjJGMUEy'
    'ODAzMUQxNTI4NTYyMzA0MUIxNDdENTkyQTFGMTUwODM1MUMzRDRBMDEwRTIwNTQ3MQAMMkExNjAwMUYwRjFEABIyQTE4MDIxRjM0MjYzQzA1MTgADjJBMTgxQTBFMjMxNzNEABgyQTE4MUEwRTIzMTczRDVBMDAwMzM2MUMADjJDMDcxRDA5MjkxRDJDAAgyRDE2MDAx'
    'QgAOMkQxRTA3MEEyQTE4MzAABDJFMTAAEDJGMDIxODE2MDUxNTIwMDcAGjJGMTYxRDE2MjMxRDE2MDUxMTA5MzMxNTNEAAQzMjBBADQzMjU1MDcxRjI3MEIyQTFGMjAwMzM2MUM2QjRENTYzNzEwNUI2NTU1MUYxRjNGNUI3MzU1AAQzNTBCABYzQTEyMTUwODI1MTEx'
    'NjEzMTUwRTI3ABozQTE4MUEyNTMwMTAyRDEyMUIyNTMzMEIyNQAGM0MwNTE4AAgzQzA1MTgwOQAKM0QxRTAwMTYyMwAOM0QxRjExMUIzMjFDM0IAEDNEMUYxMTFCMzIxQzNCMDQAHDNGMTgxMDI1MzUxNjNDMDUxNzFGMDgxODI0MTIAFDNGMTgxMDI4MjMxNDI4MDUx'
    'RjA5AAwzRjE4MTAyQTJGMUEACjNGMTgxMDMzMjIADjNGMTgxMDM0MjcxNDJDAAI2NQAyNjYxQjFEMDkzMjU3MzkxRjA0NDUzMjAwMzkxMjFEMUU3QjVDM0E1MTA0MUQ3QjVDM0EAAjZBAFg2QjVCNTYwOTJGMTcyQTEyM0QxRTY0NDM3OTVCNTYwOTJGMDMyQzU1NEU0'
    'ODc2NTU2QjA1MTEwQjMzMUMzQTAzMjAxQjIxMkIyNjAwMDc1ODdDMjIxNDBBAAI2RAAGNkQ1MzUwAA42RDUzNTAwMTM2MUUzNAAMNkQ1MzUwMUIyNTBEAAo2RjE5MDExNzdCAAI3MAACNzEAAjc4AAQ3ODQwAAQ3ODQyAAI3OQAEN0E0NAAEN0E0NwACN0IABDdCNDEA'
    'BDdCNDIABDdCNDMAAjdDAAI3RAACN0UAAjdGACY3RjRFNDE0QjcyNEM3MDQ2NEQ0RDc2NEY3ODRFNEM0RTc0NEM3RgAmN0Y0RTRENDI3MjQwNzA0MDQ2NDI3RTRGN0I0NDQ3NEU3RjRFN0YAJjdGNEU0RDQyNzI0RTdDNDE0NzQ5NzU0Rjc4NEY0NDRGNzU0ODdCACY3'
    'RjRFNEQ0RDdFNEM3QzQ2NDc0Mjc3NEM3QTQ3NEQ0Rjc3NEY3MQAMOTJEMEFGREU5REQxAAw5MkQwQUZERjlEREEADDkyRDBBRkU1OUREQQAMOTJEMUFGRDk5RERBAAw5MkQzQUZEQTlEREUADDkyRDNBRkRCOUREQgAMOTJEM0FGREQ5REU2AAw5MkQzQUZERjlERTYA'
    'DDkyRDRBRkRCOUREMQAMOTJENUFGRDk5RERDAAw5MkQ1QUZEQzlERDkADDkyRDZBRkQ5OUREMQAMOTJENkFGREM5RERCAAw5MkQ3QUZEODlEREUADDkyRDdBRkREOURFNgAMOTJEN0FGREY5REU2AAw5MkRGQUZERTlEREEADDkyREZBRkU1OUREMQAMOTJFOEFGRDI5'
    'REQ5AAw5MkU4QUZEMjlEREUADDkyRThBRkQ4OURERgAMOTJFOEFGREI5RERGAAg5MkU4QUZERQABPAAIPGNsaW5pdD4ABjxpbml0PgACPjsAAz47KQAMQTBFOEREOTJFOUQ0AAxBMEYwRjk5REQyRTYADEEwRjRDOTlGRkVGQgAMQTBGN0YyOTJFNEQ0AAxBMUMyRUM5'
    'RkVGQzYAeEExRDhEMTkzRERGRkFFREFGRDlFRkVEREFDRDNERDlGQzBGNEFFRUJGRjlGRDZERUE2Q0JGNTlDRDJDRkExQzNDRDlERENGRDFEM0EzMDk1RkFGOEE2Q0JGNTk1RkFGOEE2Q0JGNTk1RkFGOEE2Q0JGNTk1RkFGOAAMQTFERkY0OUNDNUZDAAxBMUU3Rjg5'
    'RkU4RTQADEExRUVFNDlDQzdGMgAMQUNGOEQwOTJFNUZDAAxBQ0ZBRkE5MkU5RDQAGEFEQ0ZGRTlGRTJDREFFRThEOTlGQ0ZERQAMQUVEMkVBOUZDQUMyAAxBRURFQ0I5MkYwRjMADEFFRTNFODlGRThEOQAMQUZEQkQzOURGOEY3AAxBRkUwRDE5MkU5RDQADEFGRTFD'
    'NDlGQ0ZERQBUQUZFNUQ5OUNEMkM3QUVFMkY4OTNEQkRCQUNDN0ZCOUREQ0ZEQTFEOEU5OTJGNkZBQUZGRkU0OTJFNUY4QUNGRURFOTVGQUY4QTZDQkY1OTVGQUY4AAxBRkZGRUM5REUzRTcAE0FxTVhqbnR4czRCeWhOUXo1V0QAGEMwOVhvUkVhazlPcVh3ZGhCTDFC'
    'NnlPbwABRAACREwAEUUwV1ZjSTJhaEtmb0UyeXMzAAFGAAJGTAABSQACSUwABElMTEkACElMTExMTElJAAFKAAJKTAAaS2ZuZkpjYVhPcmtHS0lFZFllNkpGbll4M3QAAUwAAkxJAAVMSUlJSQACTEoAA0xKTAAETEpMTAAFTEpMTEoAAkxMAANMTEkAA0xMTAAETExM'
    'SQAETExMTAAFTExMTEwABUxMTFpMAANMTFoABExMWkwAAkxaABlMYW5kcm9pZC9jb250ZW50L0NvbnRleHQ7ABhMYW5kcm9pZC90ZXh0L1RleHRVdGlsczsAFUxhbmRyb2lkL3V0aWwvQmFzZTY0OwAiTGNvbS9naXRodWIvY2F0dm9kL2NyYXdsZXIvU3BpZGVyOwAe'
    'TGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9BbGk7AB9MY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL0luaXQ7AB9MY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL01ndHY7ACBMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL1F1YXJrOwAfTGNvbS9naXRodWIvY2F0dm9k'
    'L3NwaWRlci9VcHlzOwAnTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9XZXhZaW55dWV0YWk7ACdMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL1dleGR1YW5qdXZtcDsAJ0xjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvV2V4ZHVhbmp1dm9wOwAhTGNvbS9naXRodWIv'
    'Y2F0dm9kL3NwaWRlci9ZaW5nc287ACNMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL1l1bnBhbjRrOwAcTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9hOwAcTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9iOwAcTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9jOwAc'
    'TGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9kOwAkTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9DbWU7ADVMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL09vT28wbzBPbzBvTzBvMG8v26XbqNujOwBCTGNvbS9naXRodWIvY2F0dm9kL3NwaWRl'
    'ci9tZXJnZS9Pb09vTzBvMG9PME8wTzBPL29Pb08wbzBvT28wb08wT287AEJMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL09vT29PMG8wb08wTzBPME8vb09vT29PbzBvT28wbzBvTzsAJUxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvYWMvYTsA'
    'JUxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvYWYvYzsAJkxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvYW4vYWs7ACVMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL2FuL3c7ACRMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdl'
    'L2IvZDsAJExjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvYi9xOwAkTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9iL3Q7ACZMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL2JxL2FpOwAlTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9t'
    'ZXJnZS9idi9iOwAlTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9iei9nOwAlTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9jYy9kOwAlTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9jYy9nOwAlTGNvbS9naXRodWIvY2F0dm9kL3Nw'
    'aWRlci9tZXJnZS9jZi9hOwAmTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9jZi9hZTsAJUxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvY2YvYzsAJUxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvY2gvYTsAJUxjb20vZ2l0aHViL2Nh'
    'dHZvZC9zcGlkZXIvbWVyZ2UvY2gvYzsAJUxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvY2svZDsAJUxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvY2svZzsAJUxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvY20vbTsAJExjb20vZ2l0'
    'aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvZC9iOwAkTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9qL2I7AEJMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL29PbzBvT28wT28wb08wT28vT29PbzBvTzBvMG8wb09vMDsAQkxjb20vZ2l0aHViL2Nh'
    'dHZvZC9zcGlkZXIvbWVyZ2Uvb09vMG9PbzBPbzBvTzBPby9vT28wb08wbzBPME8wT28wOwBCTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9vT29PME9vTzBvT28wb09vL29Pb09vME8wT28wbzBPb087AEJMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21l'
    'cmdlL29Pb08wbzBvT28wb08wT28vb09vT29Pb09vT29Pb08wbzsAQkxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2Uvb09vT28wTzBPbzBPMG8wby9vT29Pb09vME8wTzBvTzBvOwBCTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9vT29PbzBPME9v'
    'ME8wbzBvL29Pb09vT28wb09vMG8wb087AEJMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL29Pb09vME8wT28wTzBvMG8vb09vT29Pb09vT29Pb08wbzsAQkxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2Uvb09vT29PME9vMG9PMG8wTy9Pb09vTzBP'
    'MG8wb09vTzBPOwBCTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9vT29Pb08wT28wb08wbzBPL09vT29PbzBPMG8wb08wbzA7AEJMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL29Pb09vT28wb09vMG8wb08vT29PbzBvTzBvMG8wb09vMDsAQkxj'
    'b20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2Uvb09vT29PbzBvT28wbzBvTy9Pb09vT28wTzBvMG9PMG8wOwBCTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9vT29Pb09vMG9PbzBvMG9PL29Pb09vT29Pb09vT29PMG87AEJMY29tL2dpdGh1Yi9jYXR2'
    'b2Qvc3BpZGVyL21lcmdlL29Pb09vT29Pb09vT29PMG8vT29PbzBvTzBvMG8wb09vMDsAQkxjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2Uvb09vT29Pb09vT29Pb08wby9vT28wb09vME9vMG9PME9vOwBCTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJn'
    'ZS9vT29Pb09vT29Pb09vTzBvL29Pb09vT29Pb09vT29PMG87ACVMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL3AvYmI7ACVMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL3EvYWI7ACRMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL3Ev'
    'YjsAJExjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2UvcS9sOwAkTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9xL207ACRMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL3EvbzsAJExjb20vZ2l0aHViL2NhdHZvZC9zcGlkZXIvbWVyZ2Uv'
    'cS92OwAkTGNvbS9naXRodWIvY2F0dm9kL3NwaWRlci9tZXJnZS9xL3c7ACVMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL3cvYWU7ACRMY29tL2dpdGh1Yi9jYXR2b2Qvc3BpZGVyL21lcmdlL3ovZzsAG0xjb20vZ29vZ2xlL2dzb24vSnNvbkFycmF5OwAd'
    'TGNvbS9nb29nbGUvZ3Nvbi9Kc29uRWxlbWVudDsAHExjb20vZ29vZ2xlL2dzb24vSnNvbk9iamVjdDsAG0xjb20vd2V4Zm53L2xpYnNvL0xvYWROaU1hOwAdTGRhbHZpay9hbm5vdGF0aW9uL1NpZ25hdHVyZTsAFUxqYXZhL2lvL1ByaW50U3RyZWFtOwAYTGphdmEv'
    'bGFuZy9DaGFyU2VxdWVuY2U7ABJMamF2YS9sYW5nL0RvdWJsZTsAFUxqYXZhL2xhbmcvRXhjZXB0aW9uOwARTGphdmEvbGFuZy9GbG9hdDsAE0xqYXZhL2xhbmcvSW50ZWdlcjsAFExqYXZhL2xhbmcvSXRlcmFibGU7ABBMamF2YS9sYW5nL0xvbmc7ABJMamF2YS9s'
    'YW5nL09iamVjdDsAEkxqYXZhL2xhbmcvU3RyaW5nOwAZTGphdmEvbGFuZy9TdHJpbmdCdWlsZGVyOwASTGphdmEvbGFuZy9TeXN0ZW07ABVMamF2YS9sYW5nL1Rocm93YWJsZTsAFUxqYXZhL25ldC9VUkxFbmNvZGVyOwAcTGphdmEvdGV4dC9TaW1wbGVEYXRlRm9y'
    'bWF0OwAVTGphdmEvdXRpbC9BcnJheUxpc3Q7ABJMamF2YS91dGlsL0FycmF5czsAFkxqYXZhL3V0aWwvQ29sbGVjdGlvbjsAEExqYXZhL3V0aWwvRGF0ZTsAEkxqYXZhL3V0aWwvSGFzaE1hcAATTGphdmEvdXRpbC9IYXNoTWFwOwAUTGphdmEvdXRpbC9JdGVyYXRv'
    'cjsAGUxqYXZhL3V0aWwvTGlua2VkSGFzaE1hcDsAD0xqYXZhL3V0aWwvTGlzdAAQTGphdmEvdXRpbC9MaXN0OwAOTGphdmEvdXRpbC9NYXAAD0xqYXZhL3V0aWwvTWFwOwAPTGphdmEvdXRpbC9TZXQ7ABlMamF2YS91dGlsL3JlZ2V4L01hdGNoZXI7ABlMamF2YS91'
    'dGlsL3JlZ2V4L1BhdHRlcm47AA5Mb2todHRwMy9DYWxsOwAaTG9raHR0cDMvRm9ybUJvZHkkQnVpbGRlcjsAEkxva2h0dHAzL0Zvcm1Cb2R5OwARTG9raHR0cDMvSGVhZGVyczsAFkxva2h0dHAzL09rSHR0cENsaWVudDsAGUxva2h0dHAzL1JlcXVlc3QkQnVpbGRl'
    'cjsAEUxva2h0dHAzL1JlcXVlc3Q7ABVMb2todHRwMy9SZXF1ZXN0Qm9keTsAEkxva2h0dHAzL1Jlc3BvbnNlOwAWTG9raHR0cDMvUmVzcG9uc2VCb2R5OwAUTG9yZy9qc29uL0pTT05BcnJheTsAFUxvcmcvanNvbi9KU09OT2JqZWN0OwAQT29PbzBvTzBvMG8wb09v'
    'MAAQT29Pb08wTzBvMG9Pb08wTwAQT29Pb09vME8wT28wbzBvTwAQT29Pb09vME8wbzBvTzBvMAAGT3JpZ2luAApVc2VyLUFnZW50AAFWAAJWRAACVkYAAlZJAAJWSgAFVkpMTEwAAlZMAANWTEwABFZMTEwABVZMTExMAAFaAAJaTAADWkxMAAJbQgATW0xqYXZhL2xh'
    'bmcvT2JqZWN0OwATW0xqYXZhL2xhbmcvU3RyaW5nOwABYQACYWEAAmFiAAJhYwACYWQAA2FkZAALYWRkUHJvcGVydHkAAmFlAAJhZgACYWcAAmFoAAJhaQACYWoAAmFrAAJhbAAPYWxpeXVuZHJpdmUuY29tAAJhbQACYW4AAmFvAAJhcAAGYXBwZW5kAAJhcQACYXIA'
    'AmFzAAZhc0xpc3QAAmF0AAJhdQACYXYAAmF3AAJheAACYXkAAmF6AAFiAAJiYQACYmIAAmJjAAJiZAACYmUAAmJmAAJiZwACYmgAAmJpAAJiagACYmsAAmJsAAJibQAaYm1ZdGxzcmlBTDh1cU44VTBqRG5rTjF3Z2oAAmJuAAJibwAEYm9keQACYnAAAmJxAAJicgAC'
    'YnMAAmJ0AAJidQAFYnVpbGQAAmJ2AAJidwACYngAAmJ5AAJiegABYwACY2EAD2NhdGVnb3J5Q29udGVudAACY2IAAmNjAAJjZAACY2UAAmNmAAJjZwACY2gAAmNqAAJjawACY24AAmNvAAZjb25maWcACGNvbnRhaW5zAAJjcQACY3IAAmN0ABBjdXNzcWtwVkRkSnhR'
    'dUVGAAJjdwACY3gAAWQAAmRiAAJkYwAGZGVjb2RlAA1kZXRhaWxDb250ZW50AAJkZgACZGwAAmRvAAJkcgACZHgAAWUAAmVhAAJlZgACZWgAAmVsAAZlbmNvZGUACGVuZHNXaXRoAAJlcAACZXUAB2V4ZWN1dGUAAWYABmZvcm1hdAABZwADZ2V0AAxnZXRBc0Jvb2xl'
    'YW4ACGdldEFzSW50AA5nZXRBc0pzb25BcnJheQAPZ2V0QXNKc29uT2JqZWN0AAtnZXRBc1N0cmluZwAMZ2V0SlNPTkFycmF5AA1nZXRKU09OT2JqZWN0AAlnZXRTdHJpbmcAF2d1WHF2cGFxb3ZRZEp6c0p1bGhOR3ZLAAFoAANoYXMABmhlYWRlcgAHaGVhZGVycwAL'
    'aG9tZUNvbnRlbnQARmh0dHBzOi8vcGljLnJtYi5iZHN0YXRpYy5jb20vYmpoLzZhMjI3ODM2NWMxMDEzOWI1YjAzMjI5YzJlY2ZlZWE0LmpwZWcAGGh0dHBzOi8vdXBhcGkuanVhcHA5LmNvbQAYaHR0cHM6Ly93d3cudXB5dW5zbzEuY29tAAFpAARpbml0AAtpbnNl'
    'cnRfdGltZQAFaXRlbXMACGl0ZXJhdG9yAAFqAARqb2luAAFrAAZrZXlTZXQAAWwAFmxHek45NGNVWFdlQ3NvM1BwZ2V3U0QABmxlbmd0aAABbQABbgAHbmV3Q2FsbAABbwAQb09vMG9PMG8wTzBPME9vMAAQb09vMG9PbzBPbzBvTzBPbwAQb09vTzBPbzBPb09vT29P'
    'bwAQb09vTzBPb08wb09vMG9PbwAQb09vTzBvMG9PbzBvTzBPbwAQb09vT28wTzBPbzBvME9vTwAQb09vT29PMG9Pb08wT29PbwAQb09vT29PbzBPME8wb08wbwAQb09vT29PbzBvTzBvTzBvMAAQb09vT29PbzBvT28wbzBvTwAQb09vT29Pb09vTzBvT28wbwAQb09v'
    'T29Pb09vT29Pb08wbwACb2YADW9wdEpTT05PYmplY3QACW9wdFN0cmluZwADb3V0AAFwAAhwYWdlX3VybAALcGFyc2VEb3VibGUACnBhcnNlRmxvYXQACHBhcnNlSW50AA1wbGF5ZXJDb250ZW50AARwb3N0AAdwcmludGxuAANwdXQABnB1dEFsbAABcQABcgAdckZL'
    'c3ppV3VxRjdmMlRFTER3YVFCcTZJYjVEUDUABnJlbW92ZQAGcmVzdWx0AAFzAA1zZWFyY2hDb250ZW50AARzaXplAAVzcGxpdAAGc3RyaW5nAAF0AAV0aXRsZQAKdG9NdWx0aW1hcAAIdG9TdHJpbmcAAXUAFHVYczVsM0ZMdGRKU2Njd1dYVlYxAAV1b2RGWgADdXJs'
    'AAF2AAV2YWx1ZQAHdmFsdWVPZgAGdmFsdWVzAAF3AAF4AAF5AAF6AAh6MlJxN0FXeQAD25/bn9ulAAPbn9ug26EAA9uf26DbpgAD25/bodulAAPbn9um26IAAtug258AA9ug26DbogAD26Dbo9ufAAPboNuk26QAA9ug26jbpQAD26HbodulAAPboduj26UAAtuh26UA'
    'A9uh26fbpgAD26LboNuiAAPbotug26cABNui26LbptuhAAPbotul26cAA9ui26bbpQAD26LbptuoAALbotuoAAPbo9uf26MAA9uj25/bpAAD26Pbo9uhAAPbo9uk26cAA9uj26bbpAAD26TboNukAAPbpNug26YAA9uk26HbpAAD26Tbo9uoAAPbpNun258AAtuk26gA'
    'A9ul26LboAAD26Xbo9uoAAPbpdul26QAA9ul26fboQAD26bbn9uoAAPbptug258AA9um26PbowAD26bbptujAAPbptun26MAA9um26fbpAAD26bbqNumAAPbp9ug26MAAtun26UAAtun26cAAtun26gAA9uo25/bogAD26jbn9umAAPbqNug258AA9uo26XbpwAD26jb'
    'ptunAAAAAgAAAAQAVwACAAAAVwACAAEAAAA5AAAABAAAAAMAVgBWAAMABAAAAGMAVwA5AFcABAAAAAMAYQBXAAMAAwAAAAMAVgBWAAAAAgAAAFcAdgABAAAAVwAAAAIAAABXAF0AAgAAAAMAVgACAAAAVwBlAAMAAABXAHgAWAAAAAQAAAADAFYAVgBWAAQAAABWAFYA'
    'VgBWAAQAAABXAFcAVwBXAAIAAAADAFgAAQAAAGwAAAADAAAAVwBXAGUAAAADAAAAVgBWAAIAAAACAAAATwBUAAMAAABXAFcAVwAAAAEAAABWAAAAAgAAAFYAAgACAAAAAwBLAAQAAAADAFgAVwBdAAMAAAArAFcAVwAAAAEAAABlAAAABAAAAAMAWABXAAMAAQAAAG8A'
    'AAABAAAAZAAAAAEAAAApAAAAAwAAAAMAWABXAAAAAQAAAHgAAAACAAAAVgBWAAEAAAAAAAAAAQAAAAEAAAACAAAAVwB4AAMAAABXAFcAZAAAAAEAAAB3AAAAAQAAAAIAAAABAAAAAwAAAAEAAABwAAAABAAAAFcAVwB2AGEAAwAAAFcAdgBXAAAABAAAAAIAAgACAAIA'
    'AwAAAFYAVgBWAAAAAQAAAHYAAAACAAAAVwBXAAEAAABPAAAABwAAAFcAVwBXAFcAXQACAAIAAk0B6gMcBhcCNwcBF24X+RdyF/kCTQHqAxwIFwIX+Rf5NwcBF24X+RdyF/kCTQHqAxwGFwM3CQEXbhf5F/kXcQJNAeoDHAYXAzcDARduF/kX+RdxAk0B6gMcChcCF/kX'
    '+TcqATcDARduF/kX+RdyF/kAAAAAAAAAAAABAAAAYkwAAAEAAAB2TAAAAQAAAI5MAAABAAAAokwAAAEAAAC2TAAAAAAAAAAAAAAEAAAAAAAAABcAAAD0TAAAGgAAAPxMAAAcAAAA3EwAACoAAADkTAAAAAAAAAAAAAAEAAAAAAAAADsAAAD8TAAAPAAAANxMAAA/AAAA'
    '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'
    'gIoDAQGAjgMBAbiXAwADMwQJBAECAQJ6iIAE/KQDAYGABJClAwEJvKcDAQnUqAMBCfCpAwEJjKsDAQmkrAMBCbytAwEJ1K4DAQnwrwMBCYSxAwEJnLIDAQm4swMBCdS0AwEJ7LUDAQmItwMBCaS4AwEJuLkDAQnUugMBCey7AwEJhL0DAQmcvgMBCbS/AwEJ1MADAQnw'
    'wQMBCYjDAwEJqMQDAQnExQMBCeDGAwEJ+McDAQmQyQMBCajKAwEJwMsDAQnYzAMBCeDOAwEJ+M8DAQmM0QMBCaDSAwEJnNQDAQm01QMBCcjWAwEJ4NcDAQn42AMBCYzaAwEJqNsDAQnA3AMBCdzdAwEJ9N4DAQmM4AMBCaThAwECwOIDrQEB5OQDAQGY6wMBAaTuAwEB'
    '3PcDAA8AAAAAAAAAAQAAAAAAAAABAAAAJgIAAHAAAAACAAAAegAAAAgJAAADAAAAoAAAAPAKAAAEAAAAFQAAAHASAAAFAAAAsAEAABgTAAAGAAAABwAAAJggAAACIAAAJgIAAHghAAABEAAAMwAAAHBKAAAEIAAABQAAAGJMAAADEAAABwAAANRMAAAGIAAABgAAAARN'
    'AAABIAAAqAAAAAxOAAAAIAAABwAAAET+AAAAEAAAAQAAANQBAQA='
)


def _dex_order(names):
    """classes.dex, classes2.dex, classes3.dex … 按数字正确排序"""
    def key(n):
        m = re.match(r'classes(\d*)\.dex$', n)
        return int(m.group(1)) if m and m.group(1) else 1
    return sorted(names, key=key)


def baksmali_dex(data, outdir):
    """反编译单个 dex 的字节内容"""
    if os.path.isdir(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir, exist_ok=True)
    tmp = os.path.join(WORK, '_one.dex')
    open(tmp, 'wb').write(data)
    subprocess.run(['java', '-Xmx1800m', '-cp', classpath(),
                    'org.jf.baksmali.Main', 'd', tmp, '-o', outdir],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.remove(tmp)


def _smali_alias(fake, real):
    return (
        '.class public Lcom/github/catvod/spider/%s;\n'
        '.super Lcom/github/catvod/spider/%s;\n'
        '.source "%s.java"\n\n\n'
        '# direct methods\n'
        '.method public constructor <init>()V\n'
        '    .registers 1\n\n'
        '    invoke-direct {p0}, Lcom/github/catvod/spider/%s;-><init>()V\n\n'
        '    return-void\n'
        '.end method\n'
    ) % (fake, real, fake, real)


def build_full():
    """全量构建：多 dex 基座 + 补丁 dex"""
    log('=' * 58)
    log('qist_spider 全量构建  %s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    log('=' * 58)

    for d in (WORK, os.path.join(REPO, 'base')):
        os.makedirs(d, exist_ok=True)

    log('[0] 工具链')
    setup_tools()

    # ---------- 1. 基座 ----------
    log('[1] 下载全量基座')
    data = None
    for fb in (FULL_BASE,
               'https://github.com/nzsm/tvbox-server/raw/main/jar/all_qist_spider.jar'):
        data = fetch(fb, retries=2, timeout=600)
        if data and data[:2] == b'PK':
            break
        data = None
    if not data or data[:2] != b'PK':
        log('!! 基座下载失败，中止（旧包保留）')
        sys.exit(2)
    z = zipfile.ZipFile(io.BytesIO(data))
    # 落盘备查：selftest.py 的 D1（基座类零丢失）需要拿基座做差集
    try:
        open(os.path.join(WORK, 'base.jar'), 'wb').write(data)
    except Exception:
        pass
    names = _dex_order([n for n in z.namelist()
                        if re.match(r'classes\d*\.dex$', n)])
    dexs = {n: z.read(n) for n in names}
    base_cls = set()
    for n in names:
        base_cls |= dex_all_classes(dexs[n])
    log('    %d 个 dex / %d 个类 / %.1f MB'
        % (len(names), len(base_cls), len(data) / 1048576.0))

    # ---------- 2. 清单 ----------
    log('[2] 抓配置，收集 csp_ 类名')
    targets, cfgs = collect_targets()
    log('    配置 %d 个 / 目标类 %d 个' % (len(cfgs), len(targets)))

    missing = sorted(t for t in targets if t not in base_cls)
    log('    基座已覆盖 %d，缺 %d 个: %s'
        % (len(targets) - len(missing), len(missing),
           ' '.join(t.split('/')[-1] for t in missing) if missing else '无'))

    # ---------- 3. 桥接 ----------
    log('[3] 桥接'
        )
    bridges = {}
    for line in read_list('bridges.txt'):
        p = line.split()
        if len(p) >= 2:
            bridges[p[0]] = p[1]

    patch_smali = os.path.join(WORK, 'full_patch')
    if os.path.isdir(patch_smali):
        shutil.rmtree(patch_smali)
    os.makedirs(patch_smali)

    alias_done = []
    still = []
    for c in missing:
        short = c.rsplit('/', 1)[-1]
        real = bridges.get(short)
        if real and (SP + real) in base_cls:
            dst = os.path.join(patch_smali, 'com/github/catvod/spider', short + '.smali')
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, 'w', encoding='utf-8').write(_smali_alias(short, real))
            alias_done.append('%s->%s' % (short, real))
        else:
            still.append(c)
    if alias_done:
        log('    桥接 %d 个: %s' % (len(alias_done), ' '.join(alias_done)))

    # ---------- 4. 从补丁 jar 抽类 ----------
    log('[4] 补丁源池（缺 %d 个）' % len(still))
    patch_idx = {}
    if still:
        for u in read_list('patch.txt'):
            log('    下载', u.rsplit('/', 1)[-1])
            pdata = fetch(u, retries=2, timeout=600)
            if not pdata or pdata[:2] != b'PK':
                log('      跳过（下载失败）')
                continue
            pz = zipfile.ZipFile(io.BytesIO(pdata))
            pnames = _dex_order([n for n in pz.namelist()
                                if re.match(r'classes\d*\.dex$', n)])
            hit_dex = []
            for n in pnames:
                d = pz.read(n)
                cls = dex_classes(d)
                if any(t in cls for t in still):
                    hit_dex.append((n, d))
            if not hit_dex:
                log('      未命中目标类')
                continue
            for n, d in hit_dex:
                out = os.path.join(WORK, 'src', 'patch_%s_%s'
                                   % (u.rsplit('/', 1)[-1][:-4], n[:-4]))
                log('      baksmali', n)
                baksmali_dex(d, out)
                for k, v in scan_smali_root(out).items():
                    patch_idx.setdefault(k, v)

    # 闭包：只收基座没有的
    need = [t for t in still if t in patch_idx]
    notfound = [t for t in still if t not in need]
    if notfound:
        log('    !! 仍未找到: %s' % ' '.join(notfound))

    queue, seen = [], set()
    for t in need:
        rel = 'com/github/catvod/spider/' + t
        queue.append(rel)
    while queue:
        rel = queue.pop()
        if rel in seen or rel in base_cls or rel not in patch_idx:
            continue
        seen.add(rel)
        try:
            txt = open(patch_idx[rel], encoding='utf-8', errors='ignore').read()
        except Exception:
            continue
        for m in re.finditer(r'L(com/github/catvod/[A-Za-z0-9_$/]+);', txt):
            dep = m.group(1)
            if any(dep.startswith(x) for x in SKIP_PREFIX):
                continue
            if dep in seen or dep in base_cls:
                continue
            if dep in patch_idx:
                queue.append(dep)

    for rel in seen:
        dst = os.path.join(patch_smali, rel + '.smali')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(patch_idx[rel], dst)
    log('    抽取 %d 个类' % len(seen))

    # 内嵌补丁 dex：固定那批类（wex 系列 + Yinyuetai 桥接）
    fixed_dex = None
    if WEX_PATCH_B64:
        fixed_dex = os.path.join(WORK, 'classes_fixed.dex')
        open(fixed_dex, 'wb').write(base64.b64decode(WEX_PATCH_B64))
        fcls = dex_all_classes(open(fixed_dex, 'rb').read())
        dup = fcls & base_cls
        if dup:
            log('!! 内嵌补丁与基座重复 %d 个类，中止: %s'
                % (len(dup), ' '.join(sorted(dup)[:5])))
            sys.exit(2)
        log('    内嵌补丁 %d 类: %s'
            % (len(fcls), ' '.join(sorted(x.split('/')[-1] for x in fcls))))
        # 反编译后并入 patch_smali，与缺类一起汇编成"同一个"dex。
        # 不能单独打成一个 dex：基座 7 dex + 缺类 dex + 内嵌 dex = 9 dex，
        # 实测 9 dex 在 TVBox 上触发 jar load error，8 dex（与旧包同数）正常。
        r = subprocess.run(['java', '-Xmx2000m', '-cp', classpath(),
                            'org.jf.baksmali.Main', 'd', fixed_dex, '-o', patch_smali],
                           capture_output=True, text=True)
        if r.returncode != 0:
            log('!! 内嵌补丁反编译失败，中止（旧包保留）')
            log((r.stderr or '')[-800:])
            sys.exit(2)
        fixed_dex = None   # 已并入 patch_smali，后面不再单独打包

    # ---------- 5. 汇编补丁 dex ----------
    patch_dex = None
    if os.path.isdir(patch_smali) and any(
            f.endswith('.smali') for _, _, fs in os.walk(patch_smali) for f in fs):
        log('[5] 汇编补丁 dex')
        patch_dex = os.path.join(WORK, 'classes_patch.dex')
        if os.path.exists(patch_dex):
            os.remove(patch_dex)
        r = subprocess.run(['java', '-Xmx2000m', '-cp', classpath(),
                            'org.jf.smali.Main', 'a', patch_smali, '-o', patch_dex],
                           capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(patch_dex):
            log('!! 补丁汇编失败，中止（旧包保留）')
            log((r.stderr or '')[-1200:])
            sys.exit(2)
        pm, pc = dex_stat(open(patch_dex, 'rb').read())
        if pm > DEX_LIMIT:
            log('!! 补丁 %d 方法超单 dex 上限，中止' % pm)
            sys.exit(2)
        log('    %d 类 / %d 方法' % (pc, pm))
    else:
        log('[5] 无需补丁')

    # ---------- 6. 打包 ----------
    log('[6] 打包')
    outdir = os.path.join(WORK, 'fullpkg')
    if os.path.isdir(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir)
    for n in names:
        open(os.path.join(outdir, n), 'wb').write(dexs[n])
    if patch_dex:
        suffix = len(names) + 1
        newname = 'classes.dex' if suffix == 1 else 'classes%d.dex' % suffix
        shutil.copy2(patch_dex, os.path.join(outdir, newname))
        names = names + [newname]
    if fixed_dex:
        suffix = len(names) + 1
        nm = 'classes%d.dex' % suffix
        newname = 'classes.dex' if suffix == 1 else nm
        shutil.copy2(fixed_dex, os.path.join(outdir, newname))
        if newname not in names:
            names = names + [newname]

    os.makedirs(os.path.dirname(OUTJAR), exist_ok=True)
    if os.path.exists(OUTJAR):
        os.remove(OUTJAR)
    subprocess.run(['zip', '-q', '-X', OUTJAR] + names,
                   cwd=outdir, check=True)

    alias = os.path.join(REPO, 'jar', 'spider_all_final.jar')
    shutil.copy2(OUTJAR, alias)
    md5 = hashlib.md5(open(OUTJAR, 'rb').read()).hexdigest()
    open(OUTJAR + '.md5', 'w').write(md5 + '\n')

    # ---------- 7. 复检 ----------
    log('[7] 复检')
    chk = zipfile.ZipFile(OUTJAR)
    cnames = _dex_order([n for n in chk.namelist()
                         if re.match(r'classes\d*\.dex$', n)])
    # dex 命名必须从 classes.dex 开始且连续，否则加载会断
    nums = [1 if n == 'classes.dex' else int(re.match(r'classes(\d+)\.dex$', n).group(1))
            for n in cnames]
    ok_seq = nums == list(range(1, len(nums) + 1))
    total_cls, total_m = 0, 0
    for n in cnames:
        m_, c_ = dex_stat(chk.read(n))
        total_m += m_
        total_cls += c_
    final_cls = set()
    for n in cnames:
        final_cls |= dex_classes(chk.read(n))
    cov = [t for t in targets if t in final_cls]
    miss_final = sorted(set(targets) - set(cov))

    log('    dex 数量      %d  (命名连续: %s)' % (len(cnames), '是' if ok_seq else '否'))
    log('    类 / 方法     %d / %d' % (total_cls, total_m))
    log('    体积          %.2f MB' % (os.path.getsize(OUTJAR) / 1048576.0))
    log('    覆盖率        %d/%d = %.1f%%'
        % (len(cov), len(targets), 100.0 * len(cov) / max(len(targets), 1)))
    if miss_final:
        log('    仍缺          %s' % ' '.join(miss_final))
    log('    md5           %s' % md5)

    stats = {
        'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'mode': 'full', 'dex_count': len(cnames),
        'targets': len(targets), 'covered': len(cov),
        'rate': round(100.0 * len(cov) / max(len(targets), 1), 1),
        'classes': total_cls, 'methods': total_m,
        'size': os.path.getsize(OUTJAR), 'md5': md5,
        'missing': miss_final,
    }
    os.makedirs(os.path.join(REPO, 'jar'), exist_ok=True)
    json.dump(stats, open(os.path.join(REPO, 'jar', 'stats.json'), 'w'),
              ensure_ascii=False, indent=1)

    if not ok_seq:
        log('!! dex 命名不连续，拒绝发布')
        sys.exit(2)

    # 硬门槛：dex 数量不得超过 8。基座本身 7 个，补丁必须并成 1 个。
    # 超过 8 个时 TVBox 端会直接抛 jar load error（实测 9 dex 必炸）。
    if len(cnames) > 8:
        log('!! dex 数量 %d > 8，TVBox 会报 jar load error，拒绝发布' % len(cnames))
        sys.exit(2)

    log('=' * 58)
    log('完成')
    return stats


# ---------------------------------------------------------------- 主流程

def main():
    log('=' * 58)
    log('qist_spider 增量构建  %s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    log('=' * 58)

    os.makedirs(WORK, exist_ok=True)
    os.makedirs(os.path.join(ROOT, 'base'), exist_ok=True)

    log('[0] 工具链')
    setup_tools()

    log('[1] 抓配置，收集 csp_ 类名')
    targets, cfgs = collect_targets()
    log('    配置 %d 个，目标类 %d 个' % (len(cfgs), len(targets)))

    log('[2] 载入基座')

    # 全量包直通：仓库里的 spider_all_final.jar（多 dex、约 1.8 万类）比重新汇编出来的
    # 单 dex 产物全得多。配置点名的类如果它全都有，就直接原样复用，
    # 绝不重新汇编——单 dex 上限 65536 方法，重编只会把包缩成三千类的残包。
    full = os.path.join(REPO, 'jar', 'spider_all_final.jar')
    if os.path.exists(full):
        try:
            fz = zipfile.ZipFile(full)
            full_cls = set()
            full_dex = [n for n in fz.namelist()
                        if re.match(r'classes\d*\.dex$', n)]
            for n in full_dex:
                full_cls |= set(dex_classes(fz.read(n)))
            fz.close()
            full_short = {c.split('/')[-1] for c in full_cls}
            miss_full = [t for t in targets if t.split('/')[-1] not in full_short]
            if not miss_full:
                src_size = os.path.getsize(full)
                src_md5 = hashlib.md5(open(full, 'rb').read()).hexdigest()
                log('    全量包命中：%d 个 dex / %d 类 / %d B'
                    % (len(full_dex), len(full_cls), src_size))

                rebuilt = False
                if os.environ.get('MULTI_REBUILD', '0') != '0' and len(full_dex) > 1:
                    log('    按多 dex 正编译重建（%d 个 dex 全部重新汇编）' % len(full_dex))
                    if build_multi_dex(full):
                        rs = os.path.getsize(OUTJAR)
                        if rs < src_size * 0.7:
                            log('!! 产物 %.2f MB 不足基座 %.2f MB 的 70%%，判为残包，回退'
                                % (rs / 1048576.0, src_size / 1048576.0))
                            shutil.copy2(full, OUTJAR)
                        else:
                            rebuilt = True
                            log('    重建成功：%.2f MB' % (rs / 1048576.0))
                    else:
                        log('!! 多 dex 重建失败，回退为原样复用')
                        shutil.copy2(full, OUTJAR)
                else:
                    log('    原样复用（不重新汇编）')
                    shutil.copy2(full, OUTJAR)

                size = os.path.getsize(OUTJAR)
                md5 = hashlib.md5(open(OUTJAR, 'rb').read()).hexdigest()
                open(OUTJAR + '.md5', 'w').write(md5 + '\n')
                os.makedirs(os.path.join(REPO, 'jar'), exist_ok=True)
                cls_n = mth_n = 0
                with zipfile.ZipFile(OUTJAR) as zf:
                    for n in [x for x in zf.namelist()
                              if re.match(r'classes(\d*)\.dex$', x)]:
                        m_, c_ = dex_stat(zf.read(n))
                        mth_n += m_
                        cls_n += c_
                stats = {
                    'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                    'configs': len(cfgs), 'targets': len(targets),
                    'covered': len(targets), 'rate': 100.0,
                    'classes': cls_n, 'methods': mth_n,
                    'size': size, 'md5': md5,
                    'added_this_run': 0, 'missing': [],
                    'reused': not rebuilt, 'source': 'spider_all_final.jar',
                    'multi_dex_rebuild': rebuilt,
                }
                json.dump(stats, open(os.path.join(REPO, 'jar', 'stats.json'), 'w'),
                          ensure_ascii=False, indent=2)
                sync_config_md5(md5)
                log('完成（%s，md5 %s）'
                    % ('多 dex 正编译' if rebuilt else '复用全量包', md5[:12]))
                return
            else:
                log('    全量包缺 %d 个目标类，需要补：%s'
                    % (len(miss_full), ' '.join(sorted(miss_full)[:8])))
                log('    载内容合并进全量包（多 dex 追加）')
        except Exception as e:
            log('    全量包检查失败（忽略）: %s' % str(e)[:80])

    base_idx = load_base()
    base_short = {p.split('/')[-1] for p in base_idx}
    # targets 是完整路径，base_short 是裸类名，比较前先取末段
    miss_now = [t for t in targets if t.split('/')[-1] not in base_short]
    log('    基座 %d 类，清单还缺 %d 个' % (len(base_idx), len(miss_now)))

    # 类集指纹：基座已覆盖全部目标类且基座未变时，直接复用现有 jar。
    # dexlib2 汇编每次输出的 dex 并非逐字节相同，会导致 md5 每天漂移，
    # 这里用"类清单指纹"把重编挡在门外，md5 才能真正稳定。
    fp = hashlib.md5('\n'.join(sorted(base_idx.keys())).encode('utf-8')).hexdigest()
    fpfile = os.path.join(REPO, 'jar', '.build_fingerprint')
    if not miss_now and os.path.exists(OUTJAR) and os.path.exists(fpfile):
        try:
            if open(fpfile, encoding='utf-8').read().strip() == fp:
                old_md5 = hashlib.md5(open(OUTJAR, 'rb').read()).hexdigest()
                old_size = os.path.getsize(OUTJAR)
                log('[2b] 类集指纹未变（%s），复用现有 jar' % fp[:12])
                log('     %d B  md5 %s' % (old_size, old_md5))
                sync_config_md5(old_md5)
                try:
                    prev = json.load(open(os.path.join(REPO, 'jar', 'stats.json'),
                                          encoding='utf-8'))
                    cls_n = prev.get('classes', 0)
                    mth_n = prev.get('methods', 0)
                except Exception:
                    cls_n = mth_n = 0
                stats = {
                    'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                    'configs': len(cfgs), 'targets': len(targets),
                    'covered': len(targets), 'rate': 100.0,
                    'classes': cls_n, 'methods': mth_n,
                    'size': old_size, 'md5': old_md5,
                    'added_this_run': 0, 'missing': [],
                    'reused': True,
                }
                os.makedirs(os.path.join(REPO, 'jar'), exist_ok=True)
                json.dump(stats, open(os.path.join(REPO, 'jar', 'stats.json'), 'w'),
                          ensure_ascii=False, indent=2)
                log('完成（类集未变，未重编，md5 保持不变）')
                return
        except Exception as e:
            log('    指纹检查跳过：%s' % e)

    log('[3] 下载源池')
    if miss_now:
        jars = download_sources()
        log('    有效 jar %d 个' % len(jars))
    else:
        jars = []
        log('    目标类已全部在基座里，无需下载源池（跳过）')

    log('[4] 反编译源池')
    srcidx = {}
    for p in jars:
        name = os.path.basename(p)[:-4]
        d = os.path.join(SRC, name + '_smali')
        if not os.path.isdir(d) or not os.listdir(d):
            log('    baksmali', name, '...')
            baksmali_jar(p, d)
        idx = scan_smali_root(d)
        if idx:
            srcidx[name] = idx

    log('[5] 求差 + 闭包')
    aliases = {}
    for line in read_list('aliases.txt'):
        parts = line.split()
        if len(parts) >= 2:
            aliases[parts[0]] = parts[1]

    added, still, good_alias = plan(base_idx, srcidx, targets, aliases)
    log('    待补类 %d，别名 %d，仍缺 %d'
        % (len(added), len(good_alias), len(still)))
    if still:
        log('    仍缺: %s' % ' '.join(sorted(still)[:50]))

    log('[6] 写入基座')
    for rel, path in added:
        dst = os.path.join(BASE_SMALI, rel + '.smali')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(path, dst)
    for fake, real in good_alias:
        write_alias(fake, real)
    log('    写入完成')

    log('[7] 汇编单 dex')
    if not assemble():
        log('!! 汇编失败，不发布，旧包保留')
        sys.exit(2)

    dex = open(OUTDEX, 'rb').read()
    methods, classes = dex_stat(dex)
    log('    %d 类 / %d 方法 / 上限 %d' % (classes, methods, DEX_LIMIT))

    if methods > DEX_LIMIT:
        log('!! 方法数超限，拒绝发布')
        sys.exit(2)
    if methods > METHOD_CAP:
        log('!! 方法数 %d 已超安全阈值 %d' % (methods, METHOD_CAP))
        log('   下次请从 configs.txt 删掉一些配置')

    log('[8] 打包')
    size = package()
    log('[8b] 门禁：必须单 dex，且 XBPQ 在主 dex')
    if not verify_loadable(OUTJAR):
        log('!! 产物不合格，已停止发布')
        sys.exit(2)
    md5 = hashlib.md5(open(OUTJAR, 'rb').read()).hexdigest()
    log('    %d B  md5 %s' % (size, md5))

    log('[8c] 同步 md5 到 69.json')
    sync_config_md5(md5)

    # 记录本次产物的类集指纹，下次跑到这里若指纹相同就直接复用，不再重编
    try:
        os.makedirs(os.path.join(REPO, 'jar'), exist_ok=True)
        open(os.path.join(REPO, 'jar', '.build_fingerprint'), 'w',
             encoding='utf-8').write(fp)
        log('    类集指纹已记录 %s' % fp[:12])
    except Exception as e:
        log('    指纹记录失败（不影响发布）：%s' % e)

    log('[9] 回写基座')
    save_base(OUTDEX)

    final_short = {p.split('/')[-1] for p in scan_smali_root(BASE_SMALI)}
    covered = sum(1 for t in targets if t.split('/')[-1] in final_short)
    rate = covered * 100.0 / max(1, len(targets))
    log('[10] 覆盖率 %d/%d = %.1f%%' % (covered, len(targets), rate))

    stats = {
        'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'configs': len(cfgs),
        'targets': len(targets),
        'covered': covered,
        'rate': round(rate, 1),
        'classes': classes,
        'methods': methods,
        'size': size,
        'md5': md5,
        'added_this_run': len(added) + len(good_alias),
        'missing': sorted(still),
    }
    os.makedirs(os.path.join(REPO, 'jar'), exist_ok=True)
    json.dump(stats, open(os.path.join(REPO, 'jar', 'stats.json'), 'w'),
              ensure_ascii=False, indent=2)

    log('=' * 58)
    log('完成')


if __name__ == '__main__':
    if FULL_MODE:
        build_full()
    else:
        main()