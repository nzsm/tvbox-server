var rule = {
    title: '2345短剧(喜福网)',
    host: 'https://sp-api.contentchina.com',
    homeUrl: '/website/v1/index',
    url: '/website/v1/index',
    detailUrl: '/website/v1/detail?serial_id=fyid',
    headers: {
        'User-Agent': 'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36',
        'Accept': 'application/json'
    },
    timeout: 20000,
    limit: 60,
    play_parse: true,
    searchable: 0,
    quickSearch: 0,
    filterable: 0,

    // 喜福网的 mp4 有防盗链：不带 Referer 直接 403，这里统一补上
    lazy: 'js:' +
        'var s=String(typeof input==="undefined"?"":input).trim();' +
        'if(/^https?:/.test(s)){input={parse:0,url:s,header:{"Referer":"https://v.contentchina.com/","User-Agent":"Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"}};}',

    // 分类来自 index 的 categories_list；id 用序号，0 是推荐
    class_parse: 'js:' +
        'var H="https://sp-api.contentchina.com";' +
        'var HD={"User-Agent":"Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36","Accept":"application/json"};' +
        'var out=[{name:"推荐",id:"0"}],err="";' +
        'try{var d=JSON.parse(request(H+"/website/v1/index",{headers:HD})).data||{};' +
        'var a=d.categories_list||[];' +
        'for(var i=0;i<a.length;i++){out.push({name:String(a[i].title||("分类"+(i+1))),id:String(i+1)});}}catch(e){err=String(e&&e.message||e)}' +
        'if(out.length<2){out.push({name:"⚠接口异常",id:"-1"})}' +
        'input=out;',

    '推荐': 'js:' +
        'var H="https://sp-api.contentchina.com";' +
        'var HD={"User-Agent":"Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36","Accept":"application/json"};' +
        'var d=JSON.parse(request(H+"/website/v1/index",{headers:HD})).data||{};' +
        'var list=(d.banner||[]).concat(d.recommend||[]);' +
        'var out=[],seen={};' +
        'for(var i=0;i<list.length;i++){var t=list[i]||{};var id=String(t.serial_id||"");if(!id||seen[id])continue;seen[id]=1;' +
        'out.push({vod_id:id,vod_name:t.title||"",vod_pic:t.cover_url||"",vod_remarks:t.total?("全"+t.total+"集"):""});}' +
        'if(typeof setResult2==="function"){setResult2({page:1,pagecount:1,limit:out.length,total:out.length,list:out});}else{VODS=out;}',

    '一级': 'js:' +
        'var H="https://sp-api.contentchina.com";' +
        'var HD={"User-Agent":"Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36","Accept":"application/json"};' +
        'var tid=parseInt(MY_CATE||"0")||0;' +
        'var out=[],seen={},err="";' +
        'if(tid===-1){VODS=[{vod_id:"err",vod_name:"自检：分类列表没取到",vod_pic:"",vod_remarks:"看简介",vod_content:"class_parse 请求 sp-api.contentchina.com 失败，先确认规则文件是否真的被加载"}];}' +
        'else{try{var d=JSON.parse(request(H+"/website/v1/index",{headers:HD})).data||{};' +
        'var list=[];' +
        'if(tid===0){list=(d.banner||[]).concat(d.recommend||[]);}else{var c=(d.categories_list||[])[tid-1]||{};list=c.list||[];}' +
        'for(var i=0;i<list.length;i++){var t=list[i]||{};var id=String(t.serial_id||"");if(!id||seen[id])continue;seen[id]=1;' +
        'out.push({vod_id:id,vod_name:t.title||"",vod_pic:t.cover_url||"",vod_remarks:t.total?("全"+t.total+"集"):""});}}catch(e){err=String(e&&e.message||e)}' +
        'if(!out.length){out=[{vod_id:"err",vod_name:"自检：本类没有内容",vod_pic:"",vod_remarks:"t="+tid,vod_content:String(err)}]}' +
        'if(typeof setResult2==="function"){setResult2({page:1,pagecount:1,limit:out.length,total:out.length,list:out});}else{VODS=out;}}',

    '二级': 'js:' +
        'var H="https://sp-api.contentchina.com";' +
        'var HD={"User-Agent":"Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36","Accept":"application/json"};' +
        'var raw=String(input||"");var mm=raw.match(/serial_id=(\\d+)/);var id=mm?mm[1]:raw.replace(/\\D/g,"");' +
        'var d=JSON.parse(request(H+"/website/v1/detail?serial_id="+id,{headers:HD})).data||{};' +
        'var sd=d.serial_data||{};' +
        'var eps=d.episode_list||[];' +
        'var urls=[];' +
        'for(var i=0;i<eps.length;i++){var e=eps[i]||{};var p=e.play_url||"";if(!p)continue;' +
        'urls.push((e.title||("第"+(e.sequence||i+1)+"集"))+"$"+p);}' +
        'VOD={vod_id:id,vod_name:sd.title||id,vod_pic:sd.cover_url||"",vod_content:sd.introduction||"",' +
        'vod_remarks:sd.total?("全"+sd.total+"集"):"",vod_play_from:"短剧",vod_play_url:urls.join("#")};'
};