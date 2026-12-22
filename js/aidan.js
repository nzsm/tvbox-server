// 艾旦 · drpy2 规则（原 type:1 采集源改写）
// 为什么改：lovedan.net 只认数字 type_id，categories 里写中文名会被原样当成 t= 参数，
// 站方返回 total=0，界面就只剩"主页"或空列表。
// 这里把实测有效的 35 个分类写死在规则里，界面分类不再依赖网络；请求 https 优先、http 兜底。
// 站名、图标、key 一律未动。
//
// 分类表按 lovedan.net 实测 type_id 重建（2026-12-22 扫描 1-72）：
//   1 喜剧片 6 动作片 8 爱情片 9 科幻片 10 恐怖片 11 犯罪片 12 战争片 21 剧情片 20 动画电影 22 纪录片
//   13 国产剧 14 港台剧 15 日韩剧 16 欧美剧 30 海外剧 63 短剧 70 网络电影 69 预告片 64 影视解说
//   17 三级伦理 65 港台三级 66 韩国伦理 67 西方伦理 68 日本伦理 18 网红主播 37 海外抖音
//   31 大陆综艺 23 日韩综艺 24 港台综艺 25 欧美综艺 26 国产动漫 27 日韩动漫 28 欧美动漫 29 海外动漫 61 央视
// 注意：19、32-36、38-59、71、72 实测为空已剔除；1/7、2/16、3/31、4/26、5/17 站方有重复，只留一条。

var _AIDAN_HELPERS = [
"var _AIDAN_LAST='';",
"function _aidanGet(path){",
"  var HOSTS=['https://lovedan.net','https://www.lovedan.net','http://lovedan.net'];",
"  for(var i=0;i<HOSTS.length;i++){",
"    try{",
"      var hh={'User-Agent':'okhttp/3.15.0','Accept':'application/json, text/plain, */*','Referer':HOSTS[i]+'/'};",
"      var t=request(HOSTS[i]+path,{headers:hh,timeout:12000});",
"      if(!t){ _AIDAN_LAST=HOSTS[i]+' empty'; continue; }",
"      t=String(t);",
"      var k=t.indexOf('{');",
"      if(k<0){ _AIDAN_LAST=HOSTS[i]+' no-brace len='+t.length; continue; }",
"      var body=t.substring(k);",
"      if(body.indexOf('\"list\"')<0){ _AIDAN_LAST=HOSTS[i]+' no-list len='+body.length+' head='+body.substring(0,50); continue; }",
"      if(body.indexOf('\"code\":1')<0 && body.indexOf('\"code\": 1')<0){ _AIDAN_LAST=HOSTS[i]+' code!=1 head='+body.substring(0,50); continue; }",
"      return body;",
"    }catch(e){ _AIDAN_LAST=HOSTS[i]+' err:'+e; }",
"  }",
"  if(!_AIDAN_LAST) _AIDAN_LAST='all-failed';",
"  return '{\"list\":[],\"page\":1,\"pagecount\":1,\"total\":0}';",
"}",
"function _aidanParse(txt){",
"  if(txt && typeof txt==='object') return txt;",
"  try{ return JSON.parse(txt); }catch(e){ return {list:[],page:1,pagecount:1,total:0}; }",
"}",
"function _aidanMap(arr){",
"  var out=[];",
"  if(!arr) return out;",
"  for(var i=0;i<arr.length;i++){",
"    var it=arr[i]||{};",
"    out.push({vod_id:it.vod_id,vod_name:it.vod_name,vod_pic:it.vod_pic||'',vod_remarks:it.vod_remarks||'',vod_content:it.vod_content||it.vod_blurb||'',vod_year:it.vod_year||'',vod_area:it.vod_area||'',vod_actor:it.vod_actor||'',vod_director:it.vod_director||'',vod_play_from:it.vod_play_from||'',vod_play_url:it.vod_play_url||''});",
"  }",
"  return out;",
"}"
].join('\n');

var rule = {
    title: '艾旦',
    host: 'https://lovedan.net',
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
    class_name: "喜剧片&动作片&爱情片&科幻片&恐怖片&犯罪片&战争片&剧情片&动画电影&纪录片&国产剧&港台剧&日韩剧&欧美剧&海外剧&短剧&网络电影&预告片&影视解说&三级伦理&港台三级&韩国伦理&西方伦理&日本伦理&网红主播&海外抖音&大陆综艺&日韩综艺&港台综艺&欧美综艺&国产动漫&日韩动漫&欧美动漫&海外动漫&央视",
    class_url: "1&6&8&9&10&11&12&21&20&22&13&14&15&16&30&63&70&69&64&17&65&66&67&68&18&37&31&23&24&25&26&27&28&29&61",
    推荐: 'js:' + _AIDAN_HELPERS + '\n' + "var d=_aidanParse(_aidanGet('/api.php/provide/vod/?ac=detail&pg=1'));\nvar list=_aidanMap(d.list);\nif(!list.length){ list=[{vod_id:'diag',vod_name:'自检:'+_AIDAN_LAST,vod_pic:'',vod_remarks:'推荐位未取到数据'}]; }\nVODS=list.slice(0,20);",
    一级: 'js:' + _AIDAN_HELPERS + '\n' + "var page=parseInt(MY_PAGE)||1;\nvar d=_aidanParse(_aidanGet('/api.php/provide/vod/?ac=detail&t='+MY_CATE+'&pg='+page));\nvar list=_aidanMap(d.list);\nif(!list.length){ list=[{vod_id:'diag',vod_name:'自检:'+_AIDAN_LAST,vod_pic:'',vod_remarks:'分类 '+MY_CATE+' 未取到数据'}]; setResult2({page:1,pagecount:1,limit:1,total:1,list:list}); } else { setResult2({page:page,pagecount:parseInt(d.pagecount)||page,limit:list.length,total:parseInt(d.total)||0,list:list}); }",
    二级: 'js:' + _AIDAN_HELPERS + '\n' + "var id=String(input);\nvar d=_aidanParse(_aidanGet('/api.php/provide/vod/?ac=detail&ids='+id));\nvar list=_aidanMap(d.list);\nVOD = list.length ? list[0] : {vod_id:id, vod_name:'', vod_play_url:'', vod_play_from:''};",
    搜索: 'js:' + _AIDAN_HELPERS + '\n' + "var page=parseInt(MY_PAGE)||1;\nvar d=_aidanParse(_aidanGet('/api.php/provide/vod/?ac=detail&wd='+encodeURIComponent(String(input))+'&pg='+page));\nvar list=_aidanMap(d.list);\nif(!list.length){ list=[{vod_id:'diag',vod_name:'自检:'+_AIDAN_LAST,vod_pic:'',vod_remarks:'搜索未取到数据'}]; setResult2({page:1,pagecount:1,limit:1,total:1,list:list}); } else { setResult2({page:page,pagecount:parseInt(d.pagecount)||page,limit:list.length,total:parseInt(d.total)||0,list:list}); }",
    lazy: 'js:input = {parse: 0, url: input, jx: 0}'
};