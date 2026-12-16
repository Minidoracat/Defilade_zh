// Defilade_zh 鏡像：給連不上 GitHub 的地區（中國大陸）。只轉發 Minidoracat/Defilade_zh 的兩個安裝腳本與 Releases 的安裝檔，
// 網址形狀和 github.com 相同（/releases/latest 轉址到 /releases/tag/<tag>、/releases/download/<tag>/<檔名>），
// install.ps1、install.sh、update.gd 讀 GitHub 的寫法可以直接用。白名單以外一律 404、不連上游：不能被當成通用代理。
// 安裝腳本送出前把裡面空的鏡像那一行換成這個網域：用鏡像指令裝的人才走鏡像，GitHub 的一行指令照舊只連 GitHub。
const GH = "https://github.com/Minidoracat/Defilade_zh";
const RAW = "https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main";
const CONTENTS = "https://api.github.com/repos/Minidoracat/Defilade_zh/contents";
const UA = { "User-Agent": "Defilade_zh-Mirror" };
const TAG = "v\\d{1,4}\\.\\d{1,4}\\.\\d{1,4}"; // 和 update.gd 的 nums() 同一個格式
const SCRIPT = /^\/(install\.(?:ps1|sh))$/;
const PAGE = new RegExp(`^/releases/tag/(${TAG})$`);
const ASSET = new RegExp(`^/releases/download/(${TAG})/(Defilade_zh-(?:win64|macos)-\\1\\.zip|SHA256SUMS\\.txt)$`);
const LATEST = new RegExp(`/releases/tag/(${TAG})$`);

const text = (status, body) => new Response(body, { status, headers: { "Content-Type": "text/plain; charset=utf-8" } });

// 上游的內容原樣串流出去（安裝檔約 22 MB，不進記憶體）；上游的錯誤頁與 cookie 不帶出來
async function relay(url, method) {
  const up = await fetch(url, { method, headers: UA });
  if (!up.ok) return text(up.status === 404 ? 404 : 502, "upstream " + up.status);
  const res = new Response(up.body, up);
  res.headers.delete("Set-Cookie");
  res.headers.set("X-Content-Type-Options", "nosniff");
  return res;
}

// 安裝腳本裡空的鏡像那一行（CRLF 也認）；換成送出這份腳本的網域，玩家連得到哪個網域就用哪個
const MIRROR_LINE = { "install.ps1": [/^\$Mirror = ""(?=\r?$)/m, (o) => `$Mirror = "${o}"`], "install.sh": [/^MIRROR=""(?=\r?$)/m, (o) => `MIRROR="${o}"`] };
async function script(name, origin) {
  // Raw 可能忽略查詢字串；只在 Contents API 拒絕或限流時用它。
  let up = await fetch(`${CONTENTS}/scripts/${name}?ref=main&t=${Date.now()}`, {
    headers: { ...UA, Accept: "application/vnd.github.raw+json" }, cache: "no-store",
  });
  if (up.status === 403 || up.status === 429) {
    up = await fetch(`${RAW}/scripts/${name}`, { headers: UA, cache: "no-store" });
  }
  if (up.status !== 200) return text(up.status === 404 ? 404 : 502, "upstream " + up.status);
  const body = await up.text();
  if (!body.trimEnd().endsWith(`\n# Defilade_zh ${name} EOF`)) return text(502, "incomplete installer");
  const [re, line] = MIRROR_LINE[name];
  // 找不到那一行時不送：那份腳本只會連 GitHub，在連不上的地方一定失敗
  if (!re.test(body)) return text(502, "mirror line missing");
  return new Response(body.replace(re, () => line(origin)), { headers: { "Content-Type": "text/plain; charset=utf-8", "X-Content-Type-Options": "nosniff" } });
}
// GitHub 的 /releases/latest 轉址到 …/releases/tag/<tag>：照樣轉到自己的 /releases/tag/<tag>（相對網址，換網域不必改）
async function latest(request, ctx) {
  // 換鍵避免沿用舊的 5 分鐘快取；同網域的 HEAD、GET 與不同查詢字串共用一份。
  const key = new Request(new URL("/releases/latest?ttl=30", request.url));
  const hit = await caches.default.match(key);
  if (hit) return hit;

  const up = await fetch(GH + "/releases/latest", { method: "HEAD", redirect: "manual", headers: UA, cache: "no-store" });
  const m = LATEST.exec(up.headers.get("Location") ?? "");
  if (up.status !== 302 || !m) return text(502, "upstream " + up.status);
  const res = new Response(null, { status: 302, headers: {
    Location: "/releases/tag/" + m[1], "Cache-Control": "public, max-age=30",
  } });
  ctx.waitUntil(caches.default.put(key, res.clone()));
  return res;
}

// 下載頁：install.sh 跟著 /releases/latest 的轉址到這裡讀 tag（要回 200），也給人手動下載
function page(tag) {
  const file = (name, version = tag) => `<a href="/releases/download/${version}/${name}">${name}</a>`;
  const mac = tag === "v0.3.0" ? "v0.2.5" : tag;
  const html = `<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Defilade_zh ${tag}</title>`
    + `<body style="font:16px/1.8 system-ui,sans-serif;margin:2em"><h1>Defilade_zh ${tag}</h1>`
    + `<p>Windows：${file(`Defilade_zh-win64-${tag}.zip`)}`
    + (mac === tag ? "" : ` · ${file("SHA256SUMS.txt")}`)
    + `<br>macOS${mac === tag ? "" : "（僅試玩版）"}：${file(`Defilade_zh-macos-${mac}.zip`, mac)}<br>${file("SHA256SUMS.txt", mac)}`;
  return new Response(html, { headers: { "Content-Type": "text/html; charset=utf-8", "X-Content-Type-Options": "nosniff" } });
}

export default {
  async fetch(request, env, ctx) {
    if (request.method !== "GET" && request.method !== "HEAD") return new Response("Method Not Allowed", { status: 405, headers: { Allow: "GET, HEAD" } });
    const path = new URL(request.url).pathname;
    let m;
    if (path === "/") return new Response(null, { status: 302, headers: { Location: "/releases/latest" } });
    // 網域會寫進被執行的腳本：只收一般主機名，固定 https、不帶埠號
    if ((m = SCRIPT.exec(path))) {
      const { hostname } = new URL(request.url);
      const res = /^[a-z0-9.-]+$/.test(hostname) ? await script(m[1], "https://" + hostname) : text(400, "Bad Host");
      res.headers.set("Cache-Control", "no-store");
      return res;
    }
    if (path === "/releases/latest") return latest(request, ctx);
    if ((m = PAGE.exec(path))) return page(m[1]);
    if ((m = ASSET.exec(path))) return relay(`${GH}/releases/download/${m[1]}/${m[2]}`, request.method);
    return text(404, "Not Found");
  },
};
