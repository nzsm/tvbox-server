// 一起看 - 自有签名复刻（appKey 拼接 md5），分类=首页专题，详情/播放走 vodInfo 接口
var R = [
    'function _ys(d){var ks=[];for(var k in d){if(d.hasOwnProperty(k)){ks.push(k)}}ks.sort();var p="";for(var i=0;i<ks.length;i++){var k=ks[i],v=d[k];if(v===""||v===null||v===undefined){continue}p+=k+"="+v+"&"}p+="appKey=3359de478f8d45638125e446a10ec541";return md5(p)}',
    'function _yr(n){var s="0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",o="";for(var i=0;i<n;i++){o+=s.charAt(Math.floor(Math.random()*s.length))}return o}',
    'function _yp(path,extra){var b={appId:"e6ddefe09e0349739874563459f56c54",cus1tom:"aabbcc",deviceInfo:"Android",reqDomain:"yqk69.app",requestId:_yr(32),udid:"072619d6-607a-44d9-bbe9-5661a8f492e3-19d63038855",version:"1.2.7.164"};if(extra){for(var k in extra){if(extra.hasOwnProperty(k)){b[k]=extra[k]}}}b.sign=_ys(b);var body=JSON.stringify(b);var hd={"User-Agent":"okhttp/3.15.0","Accept":"application/json","Content-Type":"application/json;charset=UTF-8"};var hs=["https://yz1018.goi6lhmry.com","https://yz1018.o5r52at9v.com","https://yz1018.tgs2hl4ut.com","https://yz260324.00zgz0th.com"];for(var i=0;i<hs.length;i++){var r="";try{r=post(hs[i]+path,{body:body,headers:hd})}catch(e){r=""}if(r&&typeof r==="string"&&r.indexOf(String.fromCharCode(34)+"result"+String.fromCharCode(34))>=0){try{var j=JSON.parse(r);if(j&&j.result){return j}}catch(e){}}}return null}',
    'function _yvod(t){return {vod_id:String(t.vodId),vod_name:t.vodName||"",vod_pic:t.coverImg||"",vod_remarks:t.remark||t.updateRemark||"",vod_content:t.intro||""}}'
].join(';');

var B_CLS = [
    'var j=_yp("/v2/api/home/body",null);',
    'var out=[{name:"推荐",id:"0"}];',
    'if(j&&j.data&&j.data.vodTopicList){var ts=j.data.vodTopicList;for(var i=0;i<ts.length;i++){out.push({name:ts[i].topicName,id:String(ts[i].vodTopicId)})}}',
    'JSON.stringify(out);'
].join('\n');

var B_L1 = [
    'var cate=String(typeof MY_CATE==="undefined"?"":MY_CATE);',
    'var key=String(typeof KEY==="undefined"?"":KEY);',
    'var items=[];',
    'if(key!==""){var jq=_yp("/v1/api/search/search",{keyword:key,nextCount:20,nextVal:""});if(jq&&jq.data&&jq.data.items){items=jq.data.items}}',
    'else{var jb=_yp("/v2/api/home/body",null);var ts=(jb&&jb.data&&jb.data.vodTopicList)||[];',
    'if(cate==="0"||cate===""){var seen={};for(var i=0;i<ts.length;i++){var vl=ts[i].vodList||[];for(var k=0;k<vl.length;k++){var it=vl[k];if(seen[it.vodId]){continue}seen[it.vodId]=1;items.push(it)}}}',
    'else{for(var i2=0;i2<ts.length;i2++){if(String(ts[i2].vodTopicId)===cate){items=ts[i2].vodList||[];break}}}}',
    'VODS=items.map(_yvod);'
].join('\n');

var B_L2 = [
    'var id=String(typeof input==="undefined"?"":input);',
    'var j=_yp("/v2/api/vodInfo/index",{vodId:Number(id)||id});',
    'var d=(j&&j.data)||{};',
    'var pl=d.playerList||[],fs=[],us=[];',
    'for(var i=0;i<pl.length;i++){var ps=pl[i],eps=ps.epList||[];if(!eps.length){continue}var a=[];for(var k=0;k<eps.length;k++){a.push(String(eps[k].epName)+"$"+String(eps[k].epId))}fs.push(ps.playerName||("线路"+(i+1)));us.push(a.join("#"))}',
    'var ac=(d.actorList||[]).map(function(x){return x.vodWorkerName||""}).join(",");',
    'VOD={vod_id:id,vod_name:d.vodName||id,vod_pic:d.coverImg||"",vod_year:String(d.year||""),vod_area:d.areaName||"",vod_remarks:d.updateRemark||"",vod_content:(d.intro||"")+"　演员:"+ac,vod_play_from:fs.join("$$$"),vod_play_url:us.join("$$$")};'
].join('\n');

var B_LAZY = [
    'var s=String(typeof input==="undefined"?"":input).trim();',
    'if(/^https?:/.test(s)){input={parse:0,url:s,jx:0}}',
    'else{var j=_yp("/v2/api/vodInfo/playUrl",{epId:Number(s)||s,vodResolution:2});var u=(j&&j.data&&j.data.playUrl)||"";input=u?{parse:0,url:u,jx:0}:{parse:1,url:s,jx:0}}'
].join('\n');

var rule = {
    title: '一起看',
    host: 'https://yz1018.goi6lhmry.com',
    homeUrl: '/v2/api/home/body',
    url: '/v2/api/home/body',
    detailUrl: '/v2/api/vodInfo/index',
    headers: {'User-Agent': 'okhttp/3.15.0'},
    timeout: 20000,
    play_parse: true,
    searchable: 1,
    quickSearch: 1,
    filterable: 0,
    class_parse: 'js:' + R + '\n' + B_CLS,
    '推荐': 'js:' + R + '\n' + B_L1,
    '一级': 'js:' + R + '\n' + B_L1,
    '二级': 'js:' + R + '\n' + B_L2,
    lazy: 'js:' + R + '\n' + B_LAZY
};