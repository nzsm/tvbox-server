/**
 * TVBox 抓取中转（Cloudflare Worker，单文件）
 *
 * 干什么：播放器里的蜘蛛去抓上游站的 HTML/JSON 时，被 Cloudflare 盾挡（503）或被按 IP 拒，
 *         把请求从这里转一手，带上正常的浏览器头，成功率明显高。
 *
 * 两种用法（都可以，随便挑）：
 *   1) 路径式： /https://目标站/路径?参数       ← 推荐，规则里把域名换掉就行，相对路径自动跟着走
 *   2) 参数式： /?url=https%3A%2F%2F目标站%2F路径
 *
 * 可选：在 Worker 的 Settings → Variables 里加一个 TOKEN，访问时带 ?t=xxx 或 Header x-token，
 *       不加也能用（不设 TOKEN 就是公开的）。
 *
 * 只做转发，不改内容、不判断站点好坏、不拦域名。
 */

const UA_POOL = [
  "Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
  "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
];

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    // 取目标地址
    let target = null;
    if (/^\/https?:\/\//i.test(url.pathname)) {
      target = url.pathname.slice(1) + url.search;
    } else if (url.searchParams.get("url")) {
      target = url.searchParams.get("url");
    }
    if (!target) {
      return text(200, "TVBox 中转已就绪。用法：/" + "https://目标站/路径   或   /?url=<编码后的地址>");
    }

    // 可选鉴权
    if (env.TOKEN) {
      const t = url.searchParams.get("t") || request.headers.get("x-token") || "";
      if (t !== env.TOKEN) return text(403, "token 不对");
    }

    let tgt;
    try { tgt = new URL(target); } catch (e) { return text(400, "目标地址不合法"); }
    if (!/^https?:$/.test(tgt.protocol)) return text(400, "只支持 http/https");

    // 组装转发头：按目标站的 Origin/Referer 伪装成本站请求
    const headers = new Headers();
    const ua = request.headers.get("user-agent");
    headers.set("user-agent", ua && !/okhttp|tvbox|dart/i.test(ua) ? ua : UA_POOL[Math.floor(Math.random() * UA_POOL.length)]);
    headers.set("accept", request.headers.get("accept") || "text/html,application/json,application/xhtml+xml,*/*;q=0.8");
    headers.set("accept-language", "zh-CN,zh;q=0.9,en;q=0.8");
    headers.set("referer", tgt.origin + "/");
    headers.set("origin", tgt.origin);
    const ct = request.headers.get("content-type");
    if (ct) headers.set("content-type", ct);

    const init = { method: request.method, headers, redirect: "follow" };
    if (request.method !== "GET" && request.method !== "HEAD") init.body = await request.arrayBuffer();

    let resp;
    try {
      resp = await fetch(tgt.toString(), init);
    } catch (e) {
      return text(502, "转发失败：" + e.message);
    }

    // 原样返回内容，只补 CORS 和允许播放器读取
    const out = new Headers(resp.headers);
    out.set("access-control-allow-origin", "*");
    out.set("access-control-expose-headers", "*");
    out.delete("content-security-policy");
    out.delete("x-frame-options");
    // 目标站若返回 gzip/br，Workers 已自动解压，去掉编码头避免播放器二次解压
    out.delete("content-encoding");
    out.delete("content-length");
    return new Response(resp.body, { status: resp.status, statusText: resp.statusText, headers: out });
  },
};

function text(code, msg) {
  return new Response(msg, { status: code, headers: { "content-type": "text/plain;charset=utf-8", "access-control-allow-origin": "*" } });
}
