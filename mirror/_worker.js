// Defilade_zh 鏡像：給連不上 GitHub 的地區（中國大陸）。只轉發 Minidoracat/Defilade_zh 的兩個安裝腳本與 Releases 的安裝檔，
// 網址形狀和 github.com 相同（/releases/latest 轉址到 /releases/tag/<tag>、/releases/download/<tag>/<檔名>），
// install.ps1、install.sh、update.gd 讀 GitHub 的寫法可以直接用。白名單以外一律 404、不連上游：不能被當成通用代理。
const GH = "https://github.com/Minidoracat/Defilade_zh";
const RAW = "https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main";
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

// GitHub 的 /releases/latest 轉址到 …/releases/tag/<tag>：照樣轉到自己的 /releases/tag/<tag>（相對網址，換網域不必改）
async function latest() {
  const up = await fetch(GH + "/releases/latest", { method: "HEAD", redirect: "manual", headers: UA });
  const m = LATEST.exec(up.headers.get("Location") ?? "");
  if (!m) return text(502, "upstream " + up.status);
  return new Response(null, { status: 302, headers: { Location: "/releases/tag/" + m[1] } });
}

// 安裝腳本與最新版本號快取 5 分鐘（Cache API，每個資料中心各一份）：每次安裝、每次開遊戲都會問，不必每次都連 GitHub
async function cached(request, ctx, make) {
  const key = new Request(new URL(new URL(request.url).pathname, request.url)); // 不含查詢字串，一律 GET
  let res = await caches.default.match(key);
  if (!res) {
    res = await make();
    if (res.status < 400) {
      res.headers.set("Cache-Control", "public, max-age=300");
      ctx.waitUntil(caches.default.put(key, res.clone()));
    }
  }
  return res;
}

// 下載頁：install.sh 跟著 /releases/latest 的轉址到這裡讀 tag（要回 200），也給人手動下載
function page(tag) {
  const file = (name) => `<a href="/releases/download/${tag}/${name}">${name}</a>`;
  const html = `<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Defilade_zh ${tag}</title>`
    + `<body style="font:16px/1.8 system-ui,sans-serif;margin:2em"><h1>Defilade_zh ${tag}</h1>`
    + `<p>Windows：${file(`Defilade_zh-win64-${tag}.zip`)}<br>macOS：${file(`Defilade_zh-macos-${tag}.zip`)}<br>${file("SHA256SUMS.txt")}`;
  return new Response(html, { headers: { "Content-Type": "text/html; charset=utf-8", "X-Content-Type-Options": "nosniff" } });
}

export default {
  async fetch(request, env, ctx) {
    if (request.method !== "GET" && request.method !== "HEAD") return new Response("Method Not Allowed", { status: 405, headers: { Allow: "GET, HEAD" } });
    const path = new URL(request.url).pathname;
    let m;
    if (path === "/") return new Response(null, { status: 302, headers: { Location: "/releases/latest" } });
    if ((m = SCRIPT.exec(path))) return cached(request, ctx, () => relay(`${RAW}/${m[1]}`, "GET"));
    if (path === "/releases/latest") return cached(request, ctx, latest);
    if ((m = PAGE.exec(path))) return page(m[1]);
    if ((m = ASSET.exec(path))) return relay(`${GH}/releases/download/${m[1]}/${m[2]}`, request.method);
    return text(404, "Not Found");
  },
};
