var rule = {
author: '黑可乐',
title: '爱爱影院',
host: 'https://22wa.github.io/22vda',
hostJs: 'let html=request(HOST,{headers:{"User-Agent":MOBILE_UA}});let src= jsp.pdfh(html,"body&&ul&&a:eq(1)&&href");HOST=src',
headers: {'User-Agent': 'MOBILE_UA'},
编码: 'utf-8',
timeout: 5000,

homeUrl: '/',
url: '/index.php/vod/type/id/fyfilter/page/fypage.html',
filter_url: '{{fl.cateId}}',
detailUrl: '',
searchUrl: '/index.php/vod/search/page/fypage/wd/**.html',
searchable: 1, 
quickSearch: 1, 
filterable: 1, 

class_name: '视频一区&视频二区&视频三区',
class_url: '1&2&3',
filter_def: {
1: {cateId: '1'},
2: {cateId: '2'},
3: {cateId: '3'}
},

tab_rename: {'道长在线': '🐺在线播放'},
play_parse: true,
parse_url: '',
lazy: `js:
var kcode = JSON.parse(request(input).match(/var player_.*?=(.*?)</)[1]);
var kurl = kcode.url;
if (/m3u8|mp4/.test(kurl)) {
input = { jx: 0, parse: 0, url: kurl }
} else{
input = { jx: 0, parse: 1, url: kurl }
}`,

limit: 9,
double: false,
推荐: '*',
一级: '.row.col5 dt;a&&title;img&&data-src;i&&Text;a&&href',
二级: '*',
搜索: '*',

filter: 'H4sIAAAAAAAAA62Sy07CQBSG932MWbOQIt52LnkBN4QFUVZeVmpiCIkNAiJyVQEDAkFpiUqQiwIFeZrOmfIWDqGHqazZTHLOl9M58/UPSsRJ9rxSkBwHrsgeOfSfBzxHxEHO/KcBXrPOmFYSvL70n1zwhjdIznibRpqzcHPe5gUJOaxu6dfQNQhHzHjXYltLCIUGlD+hUGM1xYLbq7AcF3BnCY1hC/Ix2irQ0ZMFd8Xkp8amKago9AEnnRtio7smTD5Yd2qjTkEnOm0MjVHHmKhIZUFbKnusst6Y3hYs6uKzvpDkc0hEXp+1dBGuFZpW+RRu4Vpxykp9yLWQbgo6aBqjHhfAT6RuQW9/oJw02x0IZ5GKH8KiVdroGbpOVbxX3rBJjzNd42JYJopUmDNj75BIUmXAT6TC3L4HknXzZojEtbTmWps1+B7QtzwUU1Cs4j02L19Z/jYz82Km4kjdK06NSY2+55DavPxmmV6fjbOQf0Yqkso/SzP3cK2BkkBqi+rcZv5fZmSR1f0DU3s1231Mk7C9yO98azWGVF5Yk0J/HE4476QDAAA='
}