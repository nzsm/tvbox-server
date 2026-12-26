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
 * 动态域名：会去读本仓的 worker/hosts.json（老域名 → 已确认迁移的新域名），
 *          请求进来先把老域名换成新域名再抓；换的新域名还不行，就退回老域名再试。
 *          这张表由云仓每 6 小时自动更新，播放器里的配置一个字都不用改。
 *
 * 可选：在 Worker 的 Settings → Variables 里加一个 TOKEN，访问时带 ?t=xxx 或 Header x-token，
 *       不加也能用（不设 TOKEN 就是公开的）。
 *
 * 只做转发，不改内容、不判断站点好坏、不拦域名。
 */

const HOSTS_URL = "https://raw.githubusercontent.com/nzsm/tvbox-server/main/worker/hosts.json";

const UA_POOL = [
  "Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
  "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
];

// 认为「这次没抓到东西、值得再试一个地址」的状态
const RETRY_STATUS = new Set([403, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524]);

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    let target = null;
    if (/^\/https?:\/\//i.test(url.pathname)) {
      target = url.pathname.slice(1) + url.search;
    } else if (url.searchParams.get("url")) {
      target = url.searchParams.get("url");
    }
    if (!target) {
      return text(200, "TVBox 中转已就绪。用法：/" + "https://目标站/路径   或   /?url=<编码后的地址>");
    }

    if (env.TOKEN) {
      const t = url.searchParams.get("t") || request.headers.get("x-token") || "";
      if (t !== env.TOKEN) return text(403, "token 不对");
    }

    let tgt;
    try { tgt = new URL(target); } catch (e) { return text(400, "目标地址不合法"); }
    if (!/^https?:$/.test(tgt.protocol)) return text(400, "只支持 http/https");

    // 取域名映射表（边缘缓存 1 小时，不每次回源）
    const map = await getHosts(ctx);

    const bodyBuf = request.method !== "GET" && request.method !== "HEAD"
      ? await request.arrayBuffer() : null;

    // 候选顺序：映射后的新域名 → 原域名 → 换协议 → 换 www
    const cands = [];
    const push = (u) => { if (u && !cands.includes(u)) cands.push(u); };
    const mapped = map[tgt.hostname.toLowerCase()];
    if (mapped) {
      const m = new URL(tgt.toString());
      m.hostname = mapped;
      push(m.toString());
    }
    push(tgt.toString());
    const alt = new URL(tgt.toString());
    alt.protocol = tgt.protocol === "https:" ? "http:" : "https:";
    push(alt.toString());
    if (tgt.hostname.startsWith("www.")) {
      const n = new URL(tgt.toString()); n.hostname = tgt.hostname.slice(4); push(n.toString());
    } else {
      const n = new URL(tgt.toString()); n.hostname = "www." + tgt.hostname; push(n.toString());
    }

    let lastResp = null, lastErr = null;
    for (const cand of cands.slice(0, 3)) {
      let u;
      try { u = new URL(cand); } catch (e) { continue; }
      let resp;
      try {
        resp = await fetch(u.toString(), buildInit(request, u, bodyBuf));
      } catch (e) {
        lastErr = e;
        continue;
      }
      if (!RETRY_STATUS.has(resp.status)) return wrap(resp);
      lastResp = resp;
    }
    if (lastResp) return wrap(lastResp);
    return text(502, "转发失败：" + (lastErr ? lastErr.message : "无可用地址"));
  },
};

function buildInit(request, tgt, bodyBuf) {
  const headers = new Headers();
  const ua = request.headers.get("user-agent");
  headers.set("user-agent",
    ua && !/okhttp|tvbox|dart/i.test(ua) ? ua : UA_POOL[Math.floor(Math.random() * UA_POOL.length)]);
  headers.set("accept", request.headers.get("accept") ||
    "text/html,application/json,application/xhtml+xml,*/*;q=0.8");
  headers.set("accept-language", "zh-CN,zh;q=0.9,en;q=0.8");
  headers.set("referer", tgt.origin + "/");
  headers.set("origin", tgt.origin);
  const ct = request.headers.get("content-type");
  if (ct) headers.set("content-type", ct);
  const init = { method: request.method, headers, redirect: "follow" };
  if (bodyBuf) init.body = bodyBuf;
  return init;
}

function wrap(resp) {
  const out = new Headers(resp.headers);
  out.set("access-control-allow-origin", "*");
  out.set("access-control-expose-headers", "*");
  out.delete("content-security-policy");
  out.delete("x-frame-options");
  // 目标站若返回 gzip/br，Workers 已自动解压，去掉编码头避免播放器二次解压
  out.delete("content-encoding");
  out.delete("content-length");
  return new Response(resp.body, { status: resp.status, statusText: resp.statusText, headers: out });
}

async function getHosts(ctx) {
  const cache = caches.default;
  try {
    let r = await cache.match(HOSTS_URL);
    if (r) return ((await r.json()).map) || {};
    r = await fetch(HOSTS_URL, { cf: { cacheTtl: 3600 } });
    if (!r.ok) return {};
    const j = await r.json();
    if (ctx && ctx.waitUntil) ctx.waitUntil(cache.put(HOSTS_URL, new Response(JSON.stringify(j), {
      headers: { "content-type": "application/json", "cache-control": "max-age=3600" },
    })));
    return j.map || {};
  } catch (e) {
    return {};
  }
}

function text(code, msg) {
  return new Response(msg, {
    status: code,
    headers: { "content-type": "text/plain;charset=utf-8", "access-control-allow-origin": "*" },
  });
}
