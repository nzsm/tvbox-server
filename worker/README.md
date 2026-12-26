# TVBox 抓取中转（Cloudflare Worker）

上游站大量是 Cloudflare 盾，直连会吃 503，表现就是**首页空白、点播打不开、搜索没结果**。
这个 Worker 把抓取请求转一手，成功率明显高。不缓存、不改内容、不拦域名。

## 部署（照着点，5 步）

1. 手机或电脑浏览器打开 https://dash.cloudflare.com ，登录你的 Cloudflare 账号（没有就免费注册一个）。
2. 左边菜单点 **Workers & Pages** → 右上 **Create** → **Start with Hello World!** → **Deploy**。
3. 部署完点 **Edit code**，把编辑器里原有内容**全删**，粘贴本目录 `worker.js` 的全部内容 → 右上 **Deploy**。
4. 回到这个 Worker 的页面，地址形如 `https://xxx-yyy.你的子域.workers.dev`，复制它。
5. 想加个密码就用：**Settings → Variables and Secrets → Add**，名字填 `TOKEN`，值随便设一个；访问时带 `?t=你设的值`。不加也能用。

## 接入配置

把 Worker 地址填进 `worker/addr.txt`（一行，就是那个 https 地址），然后跑：

```
python3 proxy_build.py
```

会生成三套中转版：

```
cf_proxy.json     253 站
t6_proxy.json      46 站
hl6_proxy.json    252 站
```

## 用法与边界

- 规则型站（XBPQ / XYQHiker）都已改走中转；地址是在规则里批量换域名的，**相对路径、分页、搜索都不用另改**。
- py / js 脚本站（58 + 20 + 25 个）没转，因为地址写死在脚本里，擅自改脚本会把站弄坏。
- 死域名救不了：域名真没了（不是盾）还是打不开，那种只能等上游换域名。
- `*.workers.dev` 在国内偶尔抽风，不通就把 Worker 绑个自己的域名再换 `addr.txt`。
