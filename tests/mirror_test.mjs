// mirror/_worker.js 的白名單與轉址：node tests/mirror_test.mjs（Node 18 以上，不需要安裝任何套件）
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

// 用 data: 匯入：_worker.js 是 ES module，但 repo 沒有 package.json 標 "type": "module"
const src = await readFile(new URL("../mirror/_worker.js", import.meta.url), "utf8");
const worker = (await import("data:text/javascript," + encodeURIComponent(src))).default;

const GH = "https://github.com/Minidoracat/Defilade_zh", RAW = "https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main";
const CONTENTS = "https://api.github.com/repos/Minidoracat/Defilade_zh/contents";
let calls = [];
let upstream = () => new Response("body");
let now = 1797446700000;
Date.now = () => now;
const store = new Map();
const pending = [];
globalThis.fetch = async (url, init) => { calls.push([String(url), init]); return upstream(String(url)); };
globalThis.caches = { default: {
  async match(k) {
    const hit = store.get(k.url);
    if (hit && now < hit.expires) return hit.response.clone();
  },
  async put(k, response) {
    const seconds = Number(response.headers.get("Cache-Control")?.match(/max-age=(\d+)/)?.[1]);
    store.set(k.url, { response, expires: now + seconds * 1000 });
  },
} };
const ask = async (path, method = "GET", host = "m.example") => {
  calls = [];
  const r = await worker.fetch(new Request(`https://${host}${path}`, { method }), {}, { waitUntil: (p) => pending.push(p) });
  await Promise.all(pending.splice(0));
  return r;
};

// 白名單以外一律 404，而且不連上游（不能被當成通用代理）
for (const p of ["/x", "/install.ps1/", "/scripts/install.sh", "/install.bat", "/README.md", "/Minidoracat/Defilade_zh/main/install.ps1",
  "/releases", "/releases/download/v0.2.4/evil.exe", "/releases/download/v0.2.4/Defilade_zh-win64-v0.2.3.zip",
  "/releases/download/latest/SHA256SUMS.txt", "/releases/download/v0.2.4/..%2F..%2Fx", "/releases/download/v0.2.4/SHA256SUMS.txt/x",
  "/releases/tag/v0.2.4-beta", "/releases/tag/<script>", "//evil.example/install.ps1", "/https://evil.example/"]) {
  const r = await ask(p);
  assert.equal(r.status, 404, p);
  assert.equal(calls.length, 0, p);
}
assert.equal((await ask("/install.ps1", "POST")).status, 405);
assert.equal(calls.length, 0);

// 白名單內的網址對到固定的上游；查詢字串與請求標頭不轉發。安裝腳本的鏡像那一行換成請求的網域
for (const [p, url, body] of [
  ["/releases/download/v0.2.4/Defilade_zh-win64-v0.2.4.zip", `${GH}/releases/download/v0.2.4/Defilade_zh-win64-v0.2.4.zip`, "body"],
  ["/releases/download/v0.2.4/Defilade_zh-macos-v0.2.4.zip", `${GH}/releases/download/v0.2.4/Defilade_zh-macos-v0.2.4.zip`, "body"],
  ["/releases/download/v0.2.4/SHA256SUMS.txt", `${GH}/releases/download/v0.2.4/SHA256SUMS.txt`, "body"]]) {
  const r = await ask(p);
  assert.equal(r.status, 200, p);
  assert.equal(await r.text(), body);
  assert.deepEqual(calls.map((c) => c[0]), [url]);
  assert.deepEqual(Object.keys(calls[0][1].headers), ["User-Agent"]);
}
// 即使舊 Worker 留下快取，每次都直接取完整腳本，只替換鏡像那一行。
for (const [name, marker] of [["install.ps1", '$Mirror = ""'], ["install.sh", 'MIRROR=""']]) {
  const real = await readFile(new URL(`../scripts/${name}`, import.meta.url), "utf8");
  const stale = new Request(`https://m.example/${name}`);
  await caches.default.put(stale, new Response("old", { headers: { "Cache-Control": "max-age=300" } }));
  for (const [method, host] of [["GET", "m.example"], ["GET", "m.example"], ["HEAD", "b.example"]]) {
    now++;
    const body = `# ${now}\n${real}`;
    upstream = () => new Response(body);
    const r = await ask(`/${name}?t=old&x=1`, method, host);
    assert.equal(r.status, 200);
    assert.equal(r.headers.get("Cache-Control"), "no-store");
    assert.equal(r.headers.get("Content-Type"), "text/plain; charset=utf-8");
    assert.equal(await r.text(), body.replace(marker, marker.replace('""', `"https://${host}"`)));
    assert.deepEqual(calls.map(([url]) => url), [`${CONTENTS}/scripts/${name}?ref=main&t=${now}`]);
    assert.equal(calls[0][1].cache, "no-store");
    assert.equal(calls[0][1].headers.Accept, "application/vnd.github.raw+json");
  }
  for (const status of [403, 429]) {
    upstream = url => url.startsWith(CONTENTS) ? new Response(null, { status }) : new Response(real);
    const r = await ask("/" + name);
    assert.equal(r.status, 200);
    assert.equal(r.headers.get("Cache-Control"), "no-store");
    assert.equal(await r.text(), real.replace(marker, marker.replace('""', '"https://m.example"')));
    assert.equal(calls.length, 2);
    assert.equal(calls[1][0], `${RAW}/scripts/${name}`);
    assert.equal(calls[1][1].cache, "no-store");
  }
  assert.equal(store.size, 1);
  assert.equal(await (await caches.default.match(stale)).text(), "old");
  store.clear();
}
// 網域不是一般主機名就不送（它會寫進被執行的腳本）
for (const host of ["$(x).example", "a`id`b.example"]) {
  assert.equal((await ask("/install.ps1", "GET", host)).status, 400, host);
  assert.equal(calls.length, 0, host);
}
// 安裝檔不快取，HEAD 照樣用 HEAD 問上游
await ask("/releases/download/v0.2.4/SHA256SUMS.txt", "HEAD");
assert.equal(calls[0][1].method, "HEAD");
// 缺鏡像設定、拿到啟動器或腳本被截斷時，都不送給玩家執行。
for (const body of ['$Mirror = "x"\n# Defilade_zh install.ps1 EOF', '$Mirror = ""\r\nb',
  await readFile(new URL("../install.ps1", import.meta.url), "utf8")]) {
  upstream = () => new Response(body);
  const r = await ask("/install.ps1");
  assert.equal(r.status, 502);
  assert.equal(r.headers.get("Cache-Control"), "no-store");
  assert.equal(store.size, 0);
}

// 上游 404 照回 404，其他錯誤回 502，都不快取，也不把上游的內容與 cookie 帶出來
store.clear();
upstream = () => new Response("<html>github</html>", { status: 404, headers: { "Set-Cookie": "a=b" } });
let r = await ask("/releases/download/v9.9.9/SHA256SUMS.txt");
assert.equal(r.status, 404);
assert.equal(r.headers.get("Set-Cookie"), null);
assert.ok(!(await r.text()).includes("github"));
upstream = () => new Response("rate limited", { status: 429 });
assert.equal((await ask("/install.ps1")).status, 502);
assert.equal(store.size, 0);

// /releases/latest：照 GitHub 的轉址回自己的 /releases/tag/<tag>（有快取）；上游沒給合格的 tag 就 502，不快取
for (const loc of [`${GH}/releases`, `${GH}/releases/tag/v0.2.4"><script>`, "https://evil.example/", null]) {
  upstream = () => new Response(null, { status: 302, headers: loc ? { Location: loc } : {} });
  assert.equal((await ask("/releases/latest")).status, 502, String(loc));
}
assert.equal(store.size, 0);
await caches.default.put(new Request("https://m.example/releases/latest"), new Response(null, {
  status: 302, headers: { Location: "/releases/tag/v0.2.3", "Cache-Control": "public, max-age=300" },
}));
let tag = "v0.2.4";
upstream = () => new Response(null, { status: 302, headers: { Location: `${GH}/releases/tag/${tag}` } });
r = await ask("/releases/latest", "HEAD");
assert.equal(r.status, 302);
assert.equal(r.headers.get("Location"), "/releases/tag/v0.2.4");
assert.equal(r.headers.get("Cache-Control"), "public, max-age=30");
assert.equal(calls[0][1].cache, "no-store");
tag = "v0.2.5";
now += 29999;
assert.equal((await ask("/releases/latest?x=1")).headers.get("Location"), "/releases/tag/v0.2.4");
assert.equal(calls.length, 0);
now++;
assert.equal((await ask("/releases/latest")).headers.get("Location"), "/releases/tag/v0.2.5");
assert.equal(calls.length, 1);

// 下載頁連到同一版的兩個安裝檔，不連上游
r = await ask("/releases/tag/v0.2.4");
assert.equal(r.status, 200);
assert.equal(calls.length, 0);
const html = await r.text();
for (const f of ["Defilade_zh-win64-v0.2.4.zip", "Defilade_zh-macos-v0.2.4.zip", "SHA256SUMS.txt"]) assert.ok(html.includes(`href="/releases/download/v0.2.4/${f}"`), f);

// v0.3.0 只有 Windows，兩個平台各連回實際發布的安裝檔與雜湊。
const split = await (await ask("/releases/tag/v0.3.0")).text();
assert.deepEqual([...split.matchAll(/href="([^"]+)"/g)].map(m => m[1]), [
  "/releases/download/v0.3.0/Defilade_zh-win64-v0.3.0.zip",
  "/releases/download/v0.3.0/SHA256SUMS.txt",
  "/releases/download/v0.2.5/Defilade_zh-macos-v0.2.5.zip",
  "/releases/download/v0.2.5/SHA256SUMS.txt",
]);

console.log("ok");
