var rule = {
    title: 'DNCFY',
    host: 'https://b3d.dncfytv.cc',
    homeUrl: '/',
    url: '/category/fyclass/',
    detailUrl: '/view/fyid',
    headers: {
        'User-Agent': 'Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36',
        'Accept': '*/*',
        'Accept-Language': 'zh-CN,zh;q=0.9'
    },
    timeout: 20000,
    limit: 20,
    play_parse: false,
    searchable: 0,
    quickSearch: 0,
    filterable: 0,

    class_parse: 'js:' +
        'var H="https://b3d.dncfytv.cc";' +
        'var HD={"User-Agent":"Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"};' +
        'function b64(s){s=String(s||"").replace(/\\s+/g,"").replace(/=+$/,"");var c="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=",o="",bc=0,bs,b,i=0;while((b=s.charAt(i++))){b=c.indexOf(b);if(~b){bs=bc%4?bs*64+b:b;if(bc++%4)o+=String.fromCharCode(255&(bs>>((-2*bc)&6)));}}try{return decodeURIComponent(escape(o));}catch(e){return o;}}' +
        'function dec(t){t=String(t||"");var m,r=/atob\\(\\s*["\']([^"\']+)["\']\\s*\\)/gi,a=[];while((m=r.exec(t))!==null){var d=b64(m[1]);if(d&&(/<|\\/category\\/|\\/view\\//.test(d)))a.push(d);}return a.length?a.join("\\n"):t;}' +
        'var raw="";try{raw=request(H+"/",{headers:HD});}catch(e){}' +
        'var html=dec(raw);' +
        'var out=[],seen={},re=/<a[^>]*href=["\']([^"\']*\\/category\\/(\\d+)\\/?)["\'][^>]*>([\\s\\S]*?)<\\/a>/gi,m;' +
        'while((m=re.exec(html))!==null){var id=m[2],nm=m[3].replace(/<[^>]+>/g,"").trim();if(!id||seen[id])continue;seen[id]=1;out.push({name:nm||("分类"+id),id:id});}' +
        'if(!out.length){var re2=/\\/category\\/(\\d+)\\//g,m2,seen2={};while((m2=re2.exec(html))!==null){if(!seen2[m2[1]]){seen2[m2[1]]=1;out.push({name:"分类"+m2[1],id:m2[1]});}}}' +
        'JSON.stringify(out);',

    '推荐': 'js:' +
        'var H="https://b3d.dncfytv.cc";' +
        'var HD={"User-Agent":"Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"};' +
        'function b64(s){s=String(s||"").replace(/\\s+/g,"").replace(/=+$/,"");var c="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=",o="",bc=0,bs,b,i=0;while((b=s.charAt(i++))){b=c.indexOf(b);if(~b){bs=bc%4?bs*64+b:b;if(bc++%4)o+=String.fromCharCode(255&(bs>>((-2*bc)&6)));}}try{return decodeURIComponent(escape(o));}catch(e){return o;}}' +
        'function dec(t){t=String(t||"");var m,r=/atob\\(\\s*["\']([^"\']+)["\']\\s*\\)/gi,a=[];while((m=r.exec(t))!==null){var d=b64(m[1]);if(d&&(/<|\\/view\\//.test(d)))a.push(d);}return a.length?a.join("\\n"):t;}' +
        'function list(html){var out=[],seen={},re=/<a[^>]*class=["\'][^"\']*\\bone\\b[^"\']*["\'][^>]*href=["\']([^"\']*\\/view\\/[^"\']+)["\'][^>]*>/gi,m;while((m=re.exec(html))!==null){var href=m[1];if(seen[href])continue;seen[href]=1;var s=Math.max(0,m.index-350),e=Math.min(html.length,m.index+900),ctx=html.substring(s,e);var nm="";var tm=ctx.match(/<span[^>]*class=["\'][^"\']*title[^"\']*["\'][^>]*>([\\s\\S]*?)<\\/span>/i)||ctx.match(/title=["\']([^"\']+)["\']/i)||ctx.match(/alt=["\']([^"\']+)["\']/i);if(tm)nm=tm[1].replace(/<[^>]+>/g,"").trim();var pic="";var pm=ctx.match(/(?:data-original|data-src|src)=["\']([^"\']+)["\']/i);if(pm)pic=pm[1];if(pic&&pic.charAt(0)=="/")pic=H+pic;out.push({vod_id:href,vod_name:nm||href,vod_pic:pic,vod_remarks:""});}return out;}' +
        'var raw="";try{raw=request(H+"/",{headers:HD});}catch(e){}' +
        'var arr=list(dec(raw));' +
        'VODS=arr.slice(0,20);',

    '一级': 'js:' +
        'var H="https://b3d.dncfytv.cc";' +
        'var HD={"User-Agent":"Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"};' +
        'function b64(s){s=String(s||"").replace(/\\s+/g,"").replace(/=+$/,"");var c="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=",o="",bc=0,bs,b,i=0;while((b=s.charAt(i++))){b=c.indexOf(b);if(~b){bs=bc%4?bs*64+b:b;if(bc++%4)o+=String.fromCharCode(255&(bs>>((-2*bc)&6)));}}try{return decodeURIComponent(escape(o));}catch(e){return o;}}' +
        'function dec(t){t=String(t||"");var m,r=/atob\\(\\s*["\']([^"\']+)["\']\\s*\\)/gi,a=[];while((m=r.exec(t))!==null){var d=b64(m[1]);if(d&&(/<|\\/view\\//.test(d)))a.push(d);}return a.length?a.join("\\n"):t;}' +
        'function list(html){var out=[],seen={},re=/<a[^>]*class=["\'][^"\']*\\bone\\b[^"\']*["\'][^>]*href=["\']([^"\']*\\/view\\/[^"\']+)["\'][^>]*>/gi,m;while((m=re.exec(html))!==null){var href=m[1];if(seen[href])continue;seen[href]=1;var s=Math.max(0,m.index-350),e=Math.min(html.length,m.index+900),ctx=html.substring(s,e);var nm="";var tm=ctx.match(/<span[^>]*class=["\'][^"\']*title[^"\']*["\'][^>]*>([\\s\\S]*?)<\\/span>/i)||ctx.match(/title=["\']([^"\']+)["\']/i)||ctx.match(/alt=["\']([^"\']+)["\']/i);if(tm)nm=tm[1].replace(/<[^>]+>/g,"").trim();var pic="";var pm=ctx.match(/(?:data-original|data-src|src)=["\']([^"\']+)["\']/i);if(pm)pic=pm[1];if(pic&&pic.charAt(0)=="/")pic=H+pic;out.push({vod_id:href,vod_name:nm||href,vod_pic:pic,vod_remarks:""});}return out;}' +
        'var pg=parseInt(MY_PAGE)||1;var tid=String(MY_CATE||"");' +
        'var u=pg<=1?(H+"/category/"+tid+"/"):(H+"/category/"+tid+"/"+pg+"/");' +
        'var raw="";try{raw=request(u,{headers:HD});}catch(e){}' +
        'var arr=list(dec(raw));' +
        'if(!arr.length&&pg>1){try{raw=request(H+"/category/"+tid+"/?page="+pg,{headers:HD});arr=list(dec(raw));}catch(e){}}' +
        'if(typeof setResult2==="function"){setResult2({page:pg,pagecount:arr.length?pg+1:pg,limit:arr.length,total:arr.length?9999:0,list:arr});}else{VODS=arr;}',

    '二级': 'js:' +
        'var H="https://b3d.dncfytv.cc";' +
        'var HD={"User-Agent":"Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"};' +
        'function b64(s){s=String(s||"").replace(/\\s+/g,"").replace(/=+$/,"");var c="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=",o="",bc=0,bs,b,i=0;while((b=s.charAt(i++))){b=c.indexOf(b);if(~b){bs=bc%4?bs*64+b:b;if(bc++%4)o+=String.fromCharCode(255&(bs>>((-2*bc)&6)));}}try{return decodeURIComponent(escape(o));}catch(e){return o;}}' +
        'function dec(t){t=String(t||"");var m,r=/atob\\(\\s*["\']([^"\']+)["\']\\s*\\)/gi,a=[];while((m=r.exec(t))!==null){var d=b64(m[1]);if(d&&(/<|initPlayer|m3u8/.test(d)))a.push(d);}return a.length?a.join("\\n"):t;}' +
        'var id=String(input||"");var u=id.indexOf("http")===0?id:(id.charAt(0)==="/"?H+id:(H+"/view/"+id));' +
        'var raw="";try{raw=request(u,{headers:HD});}catch(e){}' +
        'var html=dec(raw);' +
        'var nm="";var tm=html.match(/<h1[^>]*>([\\s\\S]*?)<\\/h1>/i)||html.match(/<span[^>]*class=["\'][^"\']*title[^"\']*["\'][^>]*>([\\s\\S]*?)<\\/span>/i)||html.match(/<title>([^<]*)<\\/title>/i);if(tm)nm=tm[1].replace(/<[^>]+>/g,"").trim();' +
        'var pic="";var pm=html.match(/<img[^>]+(?:data-original|data-src|src)=["\']([^"\']+)["\']/i);if(pm){pic=pm[1];if(pic.charAt(0)==="/")pic=H+pic;}' +
        'var desc="";var dm=html.match(/<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)["\']/i);if(dm)desc=dm[1];' +
        'var urls=[],seen={},m,re=/initPlayer\\(\\s*["\']([^"\']+)["\']\\s*\\)/gi;' +
        'while((m=re.exec(html))!==null){var x=m[1].replace(/\\\\\\//g,"/");if(x&&!seen[x]){seen[x]=1;urls.push(x);}}' +
        'if(!urls.length){var re2=/https?:\\/\\/[^"\'\\s<>]+\\.m3u8[^"\'\\s<>]*/gi;while((m=re2.exec(html))!==null){var y=m[0].replace(/\\\\\\//g,"/");if(!seen[y]){seen[y]=1;urls.push(y);}}}' +
        'VOD={vod_id:id,vod_name:nm||id,vod_pic:pic,vod_content:desc,vod_play_from:urls.length?"m3u8直链":"",vod_play_url:urls.length?("正片$"+urls[0]):""};'
};
