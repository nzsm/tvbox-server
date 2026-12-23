// 一起看 - 纯 JS 复刻签名（不依赖宿主 CryptoJS），分类=首页专题，详情/播放走 vodInfo 接口
var R = [
    'function _md5(str){function add(x,y){var l=(x&65535)+(y&65535);var m=(x>>16)+(y>>16)+(l>>16);return (m<<16)|(l&65535)}function rl(n,c){return (n<<c)|(n>>>(32-c))}function hex(n){var s="",i,v;for(i=0;i<4;i++){v=(n>>>(i*8))&255;s+=(v<16?"0":"")+v.toString(16)}return s}var bytes=[],i,c;for(i=0;i<str.length;i++){c=str.charCodeAt(i);if(c<128){bytes.push(c)}else if(c<2048){bytes.push(192|(c>>6),128|(c&63))}else if(c<55296||c>=57344){bytes.push(224|(c>>12),128|((c>>6)&63),128|(c&63))}else{i++;var c2=str.charCodeAt(i);var cp=65536+((c&1023)<<10)+(c2&1023);bytes.push(240|(cp>>18),128|((cp>>12)&63),128|((cp>>6)&63),128|(cp&63))}}var bl=bytes.length*8;bytes.push(128);while(bytes.length%64!==56){bytes.push(0)}var l1=bl>>>0,l2=Math.floor(bl/4294967296);for(i=0;i<4;i++){bytes.push((l1>>>(i*8))&255)}for(i=0;i<4;i++){bytes.push((l2>>>(i*8))&255)}var a0=1732584193,b0=4023233417,c0=2562383102,d0=271733878;var K=[],S=[7,12,17,22,5,9,14,20,4,11,16,23,6,10,15,21];for(i=0;i<64;i++){K[i]=Math.floor(Math.abs(Math.sin(i+1))*4294967296)|0}for(var off=0;off<bytes.length;off+=64){var M=[];for(var j=0;j<16;j++){M[j]=bytes[off+j*4]|(bytes[off+j*4+1]<<8)|(bytes[off+j*4+2]<<16)|(bytes[off+j*4+3]<<24)}var A=a0,B=b0,C=c0,D=d0;for(i=0;i<64;i++){var F,g;if(i<16){F=(B&C)|((~B)&D);g=i}else if(i<32){F=(D&B)|((~D)&C);g=(5*i+1)%16}else if(i<48){F=B^C^D;g=(3*i+5)%16}else{F=C^(B|(~D));g=(7*i)%16}var tmp=D;D=C;C=B;var sum=add(add(add(A,F),K[i]),M[g]);B=add(B,rl(sum,S[(i>>4)*4+(i%4)]));A=tmp}a0=add(a0,A);b0=add(b0,B);c0=add(c0,C);d0=add(d0,D)}return hex(a0)+hex(b0)+hex(c0)+hex(d0)}',
    'function _ys(d){var ks=[];for(var k in d){if(d.hasOwnProperty(k)){ks.push(k)}}ks.sort();var p="";for(var i=0;i<ks.length;i++){var k=ks[i],v=d[k];if(v===""||v===null||v===undefined){continue}p+=k+"="+v+"&"}p+="appKey=3359de478f8d45638125e446a10ec541";return _md5(p)}',
    'function _yr(n){var s="0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",o="";for(var i=0;i<n;i++){o+=s.charAt(Math.floor(Math.random()*s.length))}return o}',
    'function _yp(path,extra){var b={appId:"e6ddefe09e0349739874563459f56c54",cus1tom:"aabbcc",deviceInfo:"Android",reqDomain:"yqk69.app",requestId:_yr(32),udid:"072619d6-607a-44d9-bbe9-5661a8f492e3-19d63038855",version:"1.2.7.164"};if(extra){for(var k in extra){if(extra.hasOwnProperty(k)){b[k]=extra[k]}}}b.sign=_ys(b);var body=JSON.stringify(b);var hd={"User-Agent":"okhttp/3.15.0","Accept":"application/json","Content-Type":"application/json;charset=UTF-8"};var hs=["https://yz1018.goi6lhmry.com","https://yz1018.o5r52at9v.com","https://yz1018.tgs2hl4ut.com","https://yz260324.00zgz0th.com"];var msg="";for(var i=0;i<hs.length;i++){var r="";try{r=post(hs[i]+path,{body:body,headers:hd})}catch(e){r=""}if(r&&typeof r==="string"&&r.indexOf(String.fromCharCode(34)+"result"+String.fromCharCode(34))>=0){try{var j=JSON.parse(r);if(j&&j.result){return j}}catch(e){}}msg+="h"+i+":"+String(r||"").length+" "}globalThis.__YQK_ERR=msg;return null}',
    'function _yvod(t){return {vod_id:String(t.vodId),vod_name:t.vodName||"",vod_pic:t.coverImg||"",vod_remarks:t.remark||t.updateRemark||"",vod_content:t.intro||""}}',
    'function _yerr(t){var e="";try{e=String(globalThis.__YQK_ERR||"")}catch(x){}return [{vod_id:"err",vod_name:"自检："+String(t||""),vod_pic:"",vod_remarks:"看简介",vod_content:String(t||"")+" | "+e}]}'
].join(';');

var B_CLS = [
    'var j=_yp("/v2/api/home/body",null);',
    'var out=[{name:"推荐",id:"0"}];',
    'if(j&&j.data&&j.data.vodTopicList){var ts=j.data.vodTopicList;for(var i=0;i<ts.length;i++){out.push({name:ts[i].topicName,id:String(ts[i].vodTopicId)})}}',
    'if(out.length<2){out.push({name:"⚠接口异常",id:"-1"})}',
    'input=out;'
].join('\n');

var B_L1 = [
    'var cate=String(typeof MY_CATE==="undefined"?"":MY_CATE);',
    'var key=String(typeof KEY==="undefined"?"":KEY);',
    'var items=[];',
    'if(cate==="-1"){VODS=_yerr("分类来自接口，接口没通");}else{',
    'if(key!==""){var jq=_yp("/v1/api/search/search",{keyword:key,nextCount:20,nextVal:""});if(jq&&jq.data&&jq.data.items){items=jq.data.items}}',
    'else{var jb=_yp("/v2/api/home/body",null);var ts=(jb&&jb.data&&jb.data.vodTopicList)||[];',
    'if(cate==="0"||cate===""){var seen={};for(var i=0;i<ts.length;i++){var vl=ts[i].vodList||[];for(var k=0;k<vl.length;k++){var it=vl[k];if(seen[it.vodId]){continue}seen[it.vodId]=1;items.push(it)}}}',
    'else{for(var i2=0;i2<ts.length;i2++){if(String(ts[i2].vodTopicId)===cate){items=ts[i2].vodList||[];break}}}}',
    'VODS=items.length?items.map(_yvod):_yerr("列表为空 c="+cate+" k="+key);}'
].join('\n');

var B_L2 = [
    'var raw=String(typeof input==="undefined"?"":input);var mm=raw.match(/vodId=(\\d+)/);var id=mm?mm[1]:raw.replace(/[^0-9]/g,"");',
    'var j=_yp("/v2/api/vodInfo/index",{vodId:Number(id)||id});',
    'var d=(j&&j.data)||{};',
    'var pl=d.playerList||[],fs=[],us=[];',
    'for(var i=0;i<pl.length;i++){var ps=pl[i],eps=ps.epList||[];if(!eps.length){continue}var a=[];for(var k=0;k<eps.length;k++){a.push(String(eps[k].epName)+"$"+String(eps[k].epId))}fs.push(ps.playerName||("线路"+(i+1)));us.push(a.join("#"))}',
    'var ac=(d.actorList||[]).map(function(x){return x.vodWorkerName||""}).join(",");',
    'VOD={vod_id:id,vod_name:d.vodName||("详情失败:"+id),vod_pic:d.coverImg||"",vod_year:String(d.year||""),vod_area:d.areaName||"",vod_remarks:d.updateRemark||"",vod_content:(d.intro||"")+"　演员:"+ac,vod_play_from:fs.join("$$$")||"无",vod_play_url:us.join("$$$")||("第1集$"+id)};'
].join('\n');

var B_LAZY = [
    'var s=String(typeof input==="undefined"?"":input).trim();',
    'if(/^https?:/.test(s)){input={parse:0,url:s,jx:0}}',
    'else{var j=_yp("/v2/api/vodInfo/playUrl",{epId:Number(s)||s,vodResolution:2});var u=(j&&j.data&&j.data.playUrl)||"";input=u?{parse:0,url:u,jx:0}:{parse:1,url:s,jx:0}}'
].join('\n');

var B_SEARCH = [
    'var key=String(typeof KEY==="undefined"?"":KEY);',
    'var j=_yp("/v1/api/search/search",{keyword:key,nextCount:20,nextVal:""});',
    'var items=(j&&j.data&&j.data.items)||[];',
    'VODS=items.length?items.map(_yvod):_yerr("搜索无结果 "+key);'
].join('\n');

var rule = {
    title: '一起看',
    host: 'https://yz1018.goi6lhmry.com',
    homeUrl: '/v2/api/home/body',
    url: '/v2/api/home/body',
    detailUrl: '/v2/api/vodInfo/index?vodId=fyid',
    searchUrl: 'https://yz1018.goi6lhmry.com/v1/api/search/search',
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
    '搜索': 'js:' + R + '\n' + B_SEARCH,
    lazy: 'js:' + R + '\n' + B_LAZY
};