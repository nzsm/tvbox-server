// py -> drpy2 js 转换示范（对照 51chigua.py 的结构写的）
// 对应关系：
//   class_name / class_url  <- homeContent 的分类表
//   一级 / 推荐 / 搜索       <- _parse_card_list
//   二级                     <- detailContent（含三级兜底）
//   lazy                     <- playerContent（parse:0 直链）
// 载体用的是公开练习站 books.toscrape.com，换站只需改 HOST / class_url / URL 拼装行

var HOST = 'https://books.toscrape.com';

// ===== 一级 / 推荐 / 搜索：列表解析 =====
var L1 = ''
    + 'var h = input;'
    + 'if (h.indexOf("http") === 0) { h = request(h); }'
    + 'var d = []; var pos = 0;'
    + 'while (true) {'
    + '  var a1 = h.indexOf("class=\\"product_pod\\"", pos); if (a1 < 0) { break; }'
    + '  var a2 = h.indexOf("</article>", a1); if (a2 < 0) { break; }'
    + '  var blk = h.substring(a1, a2);'
    + '  var t = ""; var ti = blk.indexOf("title=\\""); if (ti >= 0) { var ts = ti + 7; var te = blk.indexOf("\\"", ts); if (te > ts) { t = blk.substring(ts, te); } }'
    + '  var u = ""; var hi = blk.indexOf("href=\\""); if (hi >= 0) { var hs = hi + 6; var he = blk.indexOf("\\"", hs); if (he > hs) { u = blk.substring(hs, he); } }'
    + '  var pc = ""; var pi = blk.indexOf("src=\\""); if (pi >= 0) { var ps = pi + 5; var pe = blk.indexOf("\\"", ps); if (pe > ps) { pc = blk.substring(ps, pe); } }'
    + '  if (u.indexOf("http") !== 0) { u = rule.host + "/catalogue/" + u.split("../").join(""); }'
    + '  if (pc && pc.indexOf("http") !== 0) { pc = rule.host + "/catalogue/" + pc.split("../").join(""); }'
    + '  if (t || u) { d.push({vod_id: u, vod_name: t, vod_pic: pc, vod_remarks: ""}); }'
    + '  pos = a2 + 10;'
    + '}'
    + 'setResult2({list: d});';

// ===== 二级：详情，三级兜底取播放地址 =====
var D2 = ''
    + 'var h = input;'
    + 'if (h.indexOf("http") !== 0) {'
    + '  if (h.indexOf("..") >= 0) { h = rule.host + "/catalogue/" + h.split("../").join(""); }'
    + '  else { h = rule.host + (h.charAt(0) === "/" ? "" : "/") + h; }'
    + '}'
    + 'var p = request(h);'
    + 'var name = "";'
    + 'var i1 = p.indexOf("<h1");'
    + 'if (i1 >= 0) { var s1 = p.indexOf(">", i1) + 1; var e1 = p.indexOf("<", s1); if (e1 > s1) { name = p.substring(s1, e1).trim(); } }'
    + 'if (!name) { var t1 = p.indexOf("<title>"); if (t1 >= 0) { var ts = t1 + 7; var te = p.indexOf("<", ts); if (te > ts) { name = p.substring(ts, te).trim(); } } }'
    + 'var pic = "";'
    + 'var pi = p.indexOf("property=\\"og:image\\"");'
    + 'if (pi < 0) { pi = p.indexOf("<img"); }'
    + 'if (pi >= 0) { var ps = p.indexOf("src=\\"", pi); if (ps >= 0) { ps += 5; var pe = p.indexOf("\\"", ps); if (pe > ps) { pic = p.substring(ps, pe); } } }'
    + 'if (pic && pic.indexOf("http") !== 0) { pic = rule.host + "/catalogue/" + pic.split("../").join(""); }'
    + 'var desc = "";'
    + 'var di = p.indexOf("name=\\"description\\"");'
    + 'if (di < 0) { di = p.indexOf("id=\\"product_description\\""); }'
    + 'if (di >= 0) { var dp = p.indexOf("<p", di); if (dp >= 0) { var ds = p.indexOf(">", dp) + 1; var de = p.indexOf("<", ds); if (de > ds) { desc = p.substring(ds, de).trim(); } } }'
    + 'var eps = []; var seen = {}; var pos = 0;'
    + 'while (true) {'
    + '  var vi = p.indexOf("<video", pos); if (vi < 0) { break; }'
    + '  var ve = p.indexOf(">", vi); if (ve < 0) { break; }'
    + '  var attr = p.substring(vi, ve); var u = "";'
    + '  var k1 = attr.indexOf("data-hls-src=\\"");'
    + '  if (k1 >= 0) { var ks = k1 + 14; var ke = attr.indexOf("\\"", ks); if (ke > ks) { u = attr.substring(ks, ke); } }'
    + '  if (!u) { var k2 = attr.indexOf("src=\\""); if (k2 >= 0) { var s2 = k2 + 5; var e2 = attr.indexOf("\\"", s2); if (e2 > s2) { u = attr.substring(s2, e2); } } }'
    + '  if (u) { eps.push("片段 " + (eps.length + 1) + "$" + u); }'
    + '  pos = ve + 1;'
    + '}'
    + 'if (eps.length === 0) {'
    + '  var lp = 0;'
    + '  while (true) {'
    + '    var li = p.indexOf("application/ld+json", lp); if (li < 0) { break; }'
    + '    var lb = p.indexOf(">", li) + 1; var le = p.indexOf("</script>", lb); if (le <= lb) { break; }'
    + '    try {'
    + '      var o = JSON.parse(p.substring(lb, le));'
    + '      var arr = []; if (o.video) { arr = (o.video.length !== undefined) ? o.video : [o.video]; }'
    + '      for (var q = 0; q < arr.length; q++) { if (arr[q].contentUrl) { eps.push("第 " + (eps.length + 1) + " 集$" + arr[q].contentUrl); } }'
    + '    } catch (err) {}'
    + '    lp = le + 9;'
    + '  }'
    + '}'
    + 'if (eps.length === 0) {'
    + '  var keys = [".m3u8", ".mp4"]; var ptr = 0;'
    + '  while (true) {'
    + '    var best = -1; var hit = "";'
    + '    for (var a = 0; a < keys.length; a++) { var f = p.indexOf(keys[a], ptr); if (f >= 0 && (best < 0 || f < best)) { best = f; hit = keys[a]; } }'
    + '    if (best < 0) { break; }'
    + '    var st = best;'
    + '    while (st > 0) { var ch = p.charAt(st - 1); if (ch === "\\"" || ch === "\x27" || ch === " " || ch === "\\n") { break; } st--; }'
    + '    var uu = p.substring(st, best + hit.length);'
    + '    if (uu.indexOf("//") === 0) { uu = "https:" + uu; }'
    + '    if (uu.indexOf("http") === 0 && !seen[uu]) { seen[uu] = 1; eps.push("播放 " + (eps.length + 1) + "$" + uu); }'
    + '    ptr = best + hit.length;'
    + '  }'
    + '}'
    + 'VOD = {'
    + '  vod_id: input,'
    + '  vod_name: name,'
    + '  vod_pic: pic,'
    + '  vod_content: desc,'
    + '  vod_play_from: "线路",'
    + '  vod_play_url: eps.length ? eps.join("#") : ""'
    + '};';

var rule = {
    title: 'PY转JS示范',
    host: HOST,
    homeUrl: '/index.html',
    url: '/catalogue/category/books/fyclass/index.html',
    searchUrl: '/catalogue/search.html?q=**',

    class_name: '悬疑&科幻&诗歌&历史',
    class_url: 'mystery_3&science_10&poetry_5&history_5',

    headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36',
        'Referer': 'https://books.toscrape.com/'
    },

    推荐: 'js:' + L1,
    一级: 'js:' + L1,
    二级: 'js:' + D2,
    搜索: 'js:' + L1,
    lazy: 'js:input = {parse: 0, url: input, jx: 0}'
};