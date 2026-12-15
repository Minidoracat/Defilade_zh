// mirror/_worker.js 的白名單與轉址：node tests/mirror_test.mjs（Node 18 以上，不需要安裝任何套件）
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

// 用 data: 匯入：_worker.js 是 ES module，但 repo 沒有 package.json 標 "type": "module"
const src = await readFile(new URL("../mirror/_worker.js", import.meta.url), "utf8");
const worker = (await import("data:text/javascript," + encodeURIComponent(src))).default;

const GH = "https://github.com/Minidoracat/Defilade_zh", RAW = "https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main";
let calls = [];
// 上游的安裝腳本有空的鏡像那一行（install.ps1 是 CRLF）
const SCRIPTS = { [`${RAW}/install.ps1`]: 'a\r\n$Mirror = ""\r\nb', [`${RAW}/install.sh`]: 'a\nMIRROR=""\nb' };
let upstream = (u) => new Response(SCRIPTS[u] ?? "body");
const store = new Map();
const pending = [];
globalThis.fetch = async (url, init) => { calls.push([String(url), init]); return upstream(String(url)); };
globalThis.caches = { default: { match: async (k) => store.get(k.url)?.clone(), put: async (k, r) => { store.set(k.url, r); } } };
const ask = async (path, method = "GET", host = "m.example") => {
  calls = [];
  const r = await worker.fetch(new Request(`https://${host}${path}`, { method }), {}, { waitUntil: (p) => pending.push(p) });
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

// 白名單內的網址對到固定的上游；查詢字串與請求標頭不轉發。安裝腳本的鏡像那一行換成請求的網域
for (const [p, url, body] of [["/install.ps1?x=1", `${RAW}/install.ps1`, 'a\r\n$Mirror = "https://m.example"\r\nb'],
  ["/install.sh", `${RAW}/install.sh`, 'a\nMIRROR="https://m.example"\nb'],
  ["/releases/download/v0.2.4/Defilade_zh-win64-v0.2.4.zip", `${GH}/releases/download/v0.2.4/Defilade_zh-win64-v0.2.4.zip`, "body"],
  ["/releases/download/v0.2.4/Defilade_zh-macos-v0.2.4.zip", `${GH}/releases/download/v0.2.4/Defilade_zh-macos-v0.2.4.zip`, "body"],
  ["/releases/download/v0.2.4/SHA256SUMS.txt", `${GH}/releases/download/v0.2.4/SHA256SUMS.txt`, "body"]]) {
  const r = await ask(p);
  assert.equal(r.status, 200, p);
  assert.equal(await r.text(), body);
  assert.deepEqual(calls.map((c) => c[0]), [url]);
  assert.deepEqual(Object.keys(calls[0][1].headers), ["User-Agent"]);
}
// 安裝腳本有快取：第二次不連上游，帶查詢字串也是同一份；另一個網域各有一份、填自己的網域
assert.equal(await (await ask("/install.ps1?y=2", "HEAD")).text(), 'a\r\n$Mirror = "https://m.example"\r\nb');
assert.equal(calls.length, 0);
assert.equal(await (await ask("/install.sh", "GET", "b.example")).text(), 'a\nMIRROR="https://b.example"\nb');
assert.equal(calls.length, 1);
// 腳本要標 charset（Windows PowerShell 5.1 的 irm 靠它解碼中文）；網域不是一般主機名就不送（它會寫進被執行的腳本）
assert.equal((await ask("/install.ps1")).headers.get("Content-Type"), "text/plain; charset=utf-8");
for (const host of ["$(x).example", "a`id`b.example"]) {
  assert.equal((await ask("/install.ps1", "GET", host)).status, 400, host);
  assert.equal(calls.length, 0, host);
}
// 安裝檔不快取，HEAD 照樣用 HEAD 問上游
await ask("/releases/download/v0.2.4/SHA256SUMS.txt", "HEAD");
assert.equal(calls[0][1].method, "HEAD");
// 上游腳本沒有鏡像那一行（例：main 改壞了）就不送，也不快取
store.clear();
upstream = () => new Response('a\n$Mirror = "x"\nb');
assert.equal((await ask("/install.ps1")).status, 502);
assert.equal(store.size, 0);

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

// v0.3.0 只有 Windows，兩個平台各連回實際發布的安裝檔與雜湊。
const split = await (await ask("/releases/tag/v0.3.0")).text();
assert.deepEqual([...split.matchAll(/href="([^"]+)"/g)].map(m => m[1]), [
  "/releases/download/v0.3.0/Defilade_zh-win64-v0.3.0.zip",
  "/releases/download/v0.3.0/SHA256SUMS.txt",
  "/releases/download/v0.2.5/Defilade_zh-macos-v0.2.5.zip",
  "/releases/download/v0.2.5/SHA256SUMS.txt",
]);

// repo 裡真正的安裝腳本：鏡像那一行換得到，而且只換那一行
store.clear();
for (const [name, line] of [["install.ps1", '$Mirror = "https://m.example"'], ["install.sh", 'MIRROR="https://m.example"']]) {
  const real = await readFile(new URL(`../${name}`, import.meta.url), "utf8");
  upstream = () => new Response(real);
  const body = await (await ask("/" + name)).text();
  assert.ok(body.split(/\r?\n/).includes(line), name);
  assert.equal(body.length, real.length + "https://m.example".length, name);
}
console.log("ok");
