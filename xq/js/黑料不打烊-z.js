var rule = {
    title: '黑料不打烊',
    host: 'https://hl49.co',
    url: '/category/fyclass/fypage.html',
    searchUrl: '/index/search_article?word=**&page=fypage',
    searchable: 1,
    quickSearch: 0,
    filterable: 0,
    headers: {
        'User-Agent': 'Mozilla/5.0',
    },
    hostJs: $js.toString(() => {
        try {
            HOST = jsp.pdfh(request(rule.host), ".box-wrap&&a&&href") || "https://mgj.uzrpy.com";
        } catch (e) {
            HOST = "https://mgj.uzrpy.com";
        }
    }),
    hikerListCol:"card_pic_1",
    hikerClassListCol:"card_pic_1",
    lazy: typeof MY_NAME !== "undefined" ? $js.toString(() => {
        var list = jsp.pdfa(request(input), '.dplayer');
        input = {
            parse: ""
        };
        if (list.length == '1') {
            let url = JSON.parse(pdfh(list[0], '.dplayer&&config'))
                .video.url;
            input.url = url.startsWith("http") ? url : "https://hls.vdtuzv.com" + url;
        } else {
            var a = []
            list.forEach((data, id) => a.push('第' + (id + 1) + '部'))
            input.url = $(a, 1)
                .select(list => {
                input = input.match(/\d+/)[0] - 1
                return $(JSON.parse(pdfh(list[input], '.dplayer&&config'))
                    .video.url)
                    .lazyRule(() => input.startsWith("http") ? input : "https://hls.vdtuzv.com" + input)
            }, list)
        }
    }) : void 0,
    图片来源: typeof MY_NAME !== "undefined" ? $()
        .image(() => {
        try {
            if (input == null) throw new Error("");
            const CryptoUtil = $.require("hiker://assets/crypto-java.js");
            let key = CryptoUtil.Data.parseUTF8("f5d965df75336270");
            let iv = CryptoUtil.Data.parseUTF8("97b60394abc2fbe1");
            let textData = CryptoUtil.Data.parseInputStream(input);
            let encrypted0 = CryptoUtil.AES.decrypt(textData, key, {
                mode: "AES/CBC/PKCS7Padding",
                iv: iv
            });
            return encrypted0.toInputStream();
        } catch (e) {
            log(e.toString())
            return fetch("http://img.soogif.com/ED6s2k6jg8P6R7iWfHboLlXtHg3f4hxQ.gif_s300x0", {
                inputStream: true
            });
        }
    }) : "",
    class_parse: $js.toString(() => {
        let navs = [];
        let names = ['首页', '热点', '明星', '奇葩', '真实'];
        let ids = ['0', '1', '2', '3', '4'];
        names.forEach((it, i) => {
            navs.push({
                type_id: ids[i],
                type_name: it,
            })
        });
        input = navs;
    }),
    play_parse: true,
    limit: 6,
    //double: true,
    一级: $js.toString(() => {
        var html = request(input)
        var list = jsp.pdfa(html, '.video-item')

        list.forEach(item => {
            var pic = jsp.pdfh(item, 'img&&onload')
                .split("'")[1]
            var url = jsp.pd(item, 'a&&href')
            var title = jsp.pdfh(item, '.title&&Text')
            if (title) {
                d.push({
                    title: title,
                    img: pic,
                    desc: "0",
                    url: url
                });
            }
        });
        setResult(d)
    }),
    二级: "*",

    搜索: $js.toString(() => {
        var d = [];
        let u = input.split("?");

        let h = post(u[0], {
            data: u[1]
        });
        var list = JSON.parse(h)
            .data.list;

        list.forEach(item => {
            var pic = item.thumb;
            var url = `${rule.host}/archives/${item.id}.html`
            d.push({
                title: item.title,
                desc: item.created_date,
                img: pic,
                url: url
            });
        })
        setResult(d)
    })
}