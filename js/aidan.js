// 艾旦 · drpy2 规则（原 type:1 采集源改写）
// 为什么改：lovedan.net 的 https 在 TLS 握手阶段被随机掐断（实测 4 次 2 次超时），
// type:1 的站分类必须靠首次请求 ?ac=list 拿，一超时就只剩"主页"一个 tab。
// 这里把 70 个分类写死在规则里，界面分类不再依赖网络；请求时 http/https 自动重试。
// 站名、图标、key 一律未动。

var _AIDAN_HELPERS = ["function _aidanGet(path){", "  var HOSTS=['http://lovedan.net','https://lovedan.net'];", "  for(var i=0;i<HOSTS.length;i++){", "    try{", "      var t=request(HOSTS[i]+path);", "      if(!t) continue;", "      var k=t.indexOf('{');", "      if(k>=0 && t.indexOf('\"list\"',k)>=0) return t.substring(k);", "    }catch(e){}", "  }", "  return '{\"list\":[],\"page\":1,\"pagecount\":1,\"total\":0}';", "}", "function _aidanParse(txt){", "  try{ var d=JSON.parse(txt); return d; }catch(e){ return {list:[],page:1,pagecount:1,total:0}; }", "}", "function _aidanMap(arr){", "  var out=[];", "  if(!arr) return out;", "  for(var i=0;i<arr.length;i++){", "    var it=arr[i]||{};", "    out.push({", "      vod_id: it.vod_id,", "      vod_name: it.vod_name,", "      vod_pic: it.vod_pic,", "      vod_remarks: it.vod_remarks||'',", "      vod_content: it.vod_content||it.vod_blurb||'',", "      vod_year: it.vod_year||'',", "      vod_area: it.vod_area||'',", "      vod_actor: it.vod_actor||'',", "      vod_director: it.vod_director||'',", "      vod_play_from: it.vod_play_from||'',", "      vod_play_url: it.vod_play_url||''", "    });", "  }", "  return out;", "}"].join('\n');

var rule = {
    title: '艾旦',
    host: 'http://lovedan.net',
    homeUrl: '/api.php/provide/vod/?ac=detail&pg=1',
    url: '/api.php/provide/vod/?ac=detail&t=fyclass&pg=fypage',
    searchUrl: '/api.php/provide/vod/?ac=detail&wd=**&pg=fypage',
    headers: {
        'User-Agent': 'okhttp/3.15.0',
        'Accept': 'application/json, text/plain, */*'
    },
    timeout: 12000,
    limit: 20,
    play_parse: false,
    searchable: 1,
    quickSearch: 1,
    filterable: 0,
    class_name: "电影&电视剧&综艺&动漫&福利视频&动作片&喜剧片&爱情片&科幻片&恐怖片&犯罪片&战争片&国产剧&港台剧&日韩剧&欧美剧&三级伦理&网红主播&动画电影&剧情片&纪录片&日韩综艺&港台综艺&欧美综艺&国产动漫&日韩动漫&欧美动漫&海外动漫&海外剧&大陆综艺&明星&福利图片&爱蜜社&头条女神&美媛馆&海外抖音&嗲囡囡&波萝社&魅妍社&爱尤物&秀人网&尤果网&推女神&DGC套图&尤蜜荟&模范学院&尤物馆&优星馆&蜜桃社&影私荟&顽味生活&星乐园&花の颜&御女郎&糖果画报&花漾&星颜社&画语界&直播&央视&卫视&短剧&影视解说&港台三级&韩国伦理&西方伦理&日本伦理&预告片&网络电影&其他综艺",
    class_url: "1&2&3&4&5&6&7&8&9&10&11&12&13&14&15&16&17&18&20&21&22&23&24&25&26&27&28&29&30&31&32&33&34&35&36&37&38&39&40&41&42&43&44&45&46&47&48&49&50&51&52&53&54&55&56&57&58&59&60&61&62&63&64&65&66&67&68&69&70&71",
    推荐: 'js:' + _AIDAN_HELPERS + '\n' + "var d=_aidanParse(_aidanGet('/api.php/provide/vod/?ac=detail&pg=1'));\nvar list=_aidanMap(d.list);\nVODS=list.slice(0,20);",
    一级: 'js:' + _AIDAN_HELPERS + '\n' + "var page=parseInt(MY_PAGE)||1;\nvar d=_aidanParse(_aidanGet('/api.php/provide/vod/?ac=detail&t='+MY_CATE+'&pg='+page));\nvar list=_aidanMap(d.list);\nsetResult2({page:page, pagecount:parseInt(d.pagecount)||page, limit:list.length, total:parseInt(d.total)||0, list:list});",
    二级: 'js:' + _AIDAN_HELPERS + '\n' + "var id=String(input);\nvar d=_aidanParse(_aidanGet('/api.php/provide/vod/?ac=detail&ids='+id));\nvar list=_aidanMap(d.list);\nVOD = list.length ? list[0] : {vod_id:id, vod_name:'', vod_play_url:'', vod_play_from:''};",
    搜索: 'js:' + _AIDAN_HELPERS + '\n' + "var page=parseInt(MY_PAGE)||1;\nvar d=_aidanParse(_aidanGet('/api.php/provide/vod/?ac=detail&wd='+encodeURIComponent(String(input))+'&pg='+page));\nvar list=_aidanMap(d.list);\nsetResult2({page:page, pagecount:parseInt(d.pagecount)||page, limit:list.length, total:parseInt(d.total)||0, list:list});",
    lazy: 'js:input = {parse: 0, url: input, jx: 0}'
};
