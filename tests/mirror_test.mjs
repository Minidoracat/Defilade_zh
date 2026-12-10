// mirror/_worker.js 的白名單與轉址：node tests/mirror_test.mjs（Node 18 以上，不需要安裝任何套件）
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

// 用 data: 匯入：_worker.js 是 ES module，但 repo 沒有 package.json 標 "type": "module"
const src = await readFile(new URL("../mirror/_worker.js", import.meta.url), "utf8");
const worker = (await import("data:text/javascript," + encodeURIComponent(src))).default;

const GH = "https://github.com/Minidoracat/Defilade_zh", RAW = "https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main";
let calls = [];
let upstream = () => new Response("body");
const store = new Map();
const pending = [];
globalThis.fetch = async (url, init) => { calls.push([String(url), init]); return upstream(String(url)); };
globalThis.caches = { default: { match: async (k) => store.get(k.url)?.clone(), put: async (k, r) => { store.set(k.url, r); } } };
const ask = async (path, method = "GET") => {
  calls = [];
  const r = await worker.fetch(new Request("https://m.example" + path, { method }), {}, { waitUntil: (p) => pending.push(p) });
  await Promise.all(pending.splice(0));
  return r;
};

// 白名單以外一律 404，而且不連上游（不能被當成通用代理）
for (const p of ["/x", "/install.ps1/", "/install.bat", "/README.md", "/Minidoracat/Defilade_zh/main/install.ps1",
  "/releases", "/releases/download/v0.2.4/evil.exe", "/releases/download/v0.2.4/Defilade_zh-win64-v0.2.3.zip",
  "/releases/download/latest/SHA256SUMS.txt", "/releases/download/v0.2.4/..%2F..%2Fx", "/releases/download/v0.2.4/SHA256SUMS.txt/x",
  "/releases/tag/v0.2.4-beta", "/releases/tag/<script>", "//evil.example/install.ps1", "/https://evil.example/"]) {
  const r = await ask(p);
  assert.equal(r.status, 404, p);
  assert.equal(calls.length, 0, p);
}
assert.equal((await ask("/install.ps1", "POST")).status, 405);
assert.equal(calls.length, 0);

// 白名單內的網址對到固定的上游；查詢字串與請求標頭不轉發
for (const [p, url] of [["/install.ps1?x=1", `${RAW}/install.ps1`], ["/install.sh", `${RAW}/install.sh`],
  ["/releases/download/v0.2.4/Defilade_zh-win64-v0.2.4.zip", `${GH}/releases/download/v0.2.4/Defilade_zh-win64-v0.2.4.zip`],
  ["/releases/download/v0.2.4/Defilade_zh-macos-v0.2.4.zip", `${GH}/releases/download/v0.2.4/Defilade_zh-macos-v0.2.4.zip`],
  ["/releases/download/v0.2.4/SHA256SUMS.txt", `${GH}/releases/download/v0.2.4/SHA256SUMS.txt`]]) {
  const r = await ask(p);
  assert.equal(r.status, 200, p);
  assert.equal(await r.text(), "body");
  assert.deepEqual(calls.map((c) => c[0]), [url]);
  assert.deepEqual(Object.keys(calls[0][1].headers), ["User-Agent"]);
}
// 安裝腳本有快取：第二次不連上游，帶查詢字串也是同一份；安裝檔不快取，HEAD 照樣用 HEAD 問上游
assert.equal(await (await ask("/install.ps1?y=2", "HEAD")).text(), "body");
assert.equal(calls.length, 0);
await ask("/releases/download/v0.2.4/SHA256SUMS.txt", "HEAD");
assert.equal(calls[0][1].method, "HEAD");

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
upstream = () => new Response(null, { status: 302, headers: { Location: `${GH}/releases/tag/v0.2.4` } });
for (const n of [1, 0]) {
  r = await ask("/releases/latest", "HEAD");
  assert.equal(r.status, 302);
  assert.equal(r.headers.get("Location"), "/releases/tag/v0.2.4");
  assert.equal(calls.length, n);
}

// 下載頁連到同一版的兩個安裝檔，不連上游
r = await ask("/releases/tag/v0.2.4");
assert.equal(r.status, 200);
assert.equal(calls.length, 0);
const html = await r.text();
for (const f of ["Defilade_zh-win64-v0.2.4.zip", "Defilade_zh-macos-v0.2.4.zip", "SHA256SUMS.txt"]) assert.ok(html.includes(`href="/releases/download/v0.2.4/${f}"`), f);
console.log("ok");
