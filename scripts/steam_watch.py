"""遊戲更新監測的 GitHub 端：查 Steam 公開分支的 buildid、開偵測 issue、張貼本機分析報告。

只用標準函式庫（GitHub Actions 直接用 python3 跑）。issue 一律由 workflow 透過 gh 寫（github-actions[bot]），
維護者本人才收得到通知；每個 issue 的 body 第一行放 marker，靠它去重。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILDS = ROOT / "data" / "game_builds.json"
LABELS = {
    "game-update": ("0e8a16", "Steam 上的遊戲有新版本"),
    "game-update:text": ("fbca04", "遊戲更新：需要補譯"),
    "game-update:code": ("d93f0b", "遊戲更新：需要改程式"),
}
KIND_TITLE = {"hub": "遊戲更新", "text": "補譯", "code": "程式"}
MAX_BODY = 25000  # workflow_dispatch 的輸入合計上限 65,535 字，報告的兩份內文各自限長


def load_builds(path: Path = BUILDS) -> dict[str, dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def marker(kind: str, appid: str, buildid: str) -> str:
    return f"<!-- game-watch:{kind}:{appid}:{buildid} -->"


def title(kind: str, builds: dict, appid: str, buildid: str) -> str:
    return f"[{KIND_TITLE[kind]}] {builds[appid]['name']} build {buildid}"


def is_newer(buildid: str, known: str | None) -> bool:
    """Steam 的 buildid 只會變大；比已支援的舊（json 已先改成新版）不算更新。"""
    return known is None or int(buildid) > int(known)


def parse_api(payload: dict, appid: str) -> tuple[str, int] | None:
    """api.steamcmd.net 的回應 → (buildid, timeupdated)；沒有公開分支（還沒上市時連 depots 都沒有）回 None。"""
    if payload.get("status") != "success":
        raise ValueError(f"api.steamcmd.net 回應狀態 {payload.get('status')!r}")
    public = payload["data"][appid].get("depots", {}).get("branches", {}).get("public")
    if not public or "buildid" not in public:
        return None
    return str(public["buildid"]), int(public.get("timeupdated", 0))


def parse_app_info(text: str, appid: str) -> tuple[str, int] | None:
    """steamcmd +app_info_print 的輸出 → 同 parse_api。depots 的 manifests 也有 "public"，所以只看 "branches" 之後。"""
    m = re.search(rf"AppID : {appid},(.*?)(?=AppID : \d+,|\Z)", text, re.S)
    if not m:
        raise ValueError(f"steamcmd 輸出裡沒有 AppID {appid}")
    section = m.group(1)
    at = section.find('"branches"')
    pub = re.search(r'"public"\s*\{([^{}]*)\}', section[at:]) if at >= 0 else None
    bid = re.search(r'"buildid"\s+"(\d+)"', pub.group(1)) if pub else None
    if not bid:
        return None
    t = re.search(r'"timeupdated"\s+"(\d+)"', pub.group(1))
    return bid.group(1), int(t.group(1)) if t else 0


def gh(*args: str, stdin: str | None = None) -> str:
    r = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise RuntimeError(f"gh {' '.join(args[:2])} 失敗：{r.stderr.strip()}")
    return r.stdout


def match_issue(issues: list[dict], mark: str) -> dict | None:
    return next((i for i in issues if mark in (i.get("body") or "")), None)


def list_issues() -> list[dict]:
    out = gh("issue", "list", "--label", "game-update", "--state", "all", "--limit", "1000", "--json", "number,state,body")
    return json.loads(out)


def ensure_issue(issues: list[dict], kind: str, builds: dict, appid: str, buildid: str, body: str, dry: bool) -> int:
    """找 marker 相同的 issue（含已關閉），沒有才開新的。回傳 issue 編號（dry-run 回 0）。"""
    mark = marker(kind, appid, buildid)
    found = match_issue(issues, mark)
    if found:
        return found["number"]
    full = f"{mark}\n{body}"
    name = title(kind, builds, appid, buildid)
    if dry:
        print(f"[dry-run] 開 issue：{name}\n{full}\n")
        return 0
    labels = ["game-update"] + ([f"game-update:{kind}"] if kind != "hub" else [])
    url = gh("issue", "create", "--title", name, "--body-file", "-", *[a for la in labels for a in ("--label", la)], stdin=full)
    num = int(url.strip().rstrip("/").rsplit("/", 1)[1])
    issues.append({"number": num, "state": "OPEN", "body": full})
    print(f"[✓] 開了 #{num}：{name}")
    return num


def ensure_labels() -> None:
    for name, (color, desc) in LABELS.items():
        gh("label", "create", name, "--color", color, "--description", desc, "--force")


def hub_body(builds: dict, appid: str, buildid: str, updated: int, source: str) -> str:
    known = builds[appid]["buildid"]
    when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(updated)) if updated else "不明"
    return "\n".join([
        "Steam 公開分支有新版本。" if known else "第一次在 Steam 公開分支出現（上市或預載）。",
        "",
        "| 項目 | 值 |",
        "|---|---|",
        f"| 遊戲 | {builds[appid]['name']}（appid {appid}） |",
        f"| 已支援的 build | {known or '無'}（`data/game_builds.json`） |",
        f"| 新 build | {buildid} |",
        f"| Steam 更新時間 | {when} |",
        f"| 偵測來源 | {source} |",
        "",
        "維護者電腦上的 Steam 更新完後會自動分析，結果留言在這裡；需要補譯或改程式時另開 issue 連回這裡，都不需要就留言後關閉。",
        "",
        "手動分析：`uv run scripts/game_watch.py run --target demo`（正式版用 `--target full`）",
    ])


def fetch_api(appid: str) -> tuple[str, int] | None:
    with urllib.request.urlopen(f"https://api.steamcmd.net/v1/info/{appid}", timeout=30) as r:
        return parse_api(json.load(r), appid)


def fetch_steamcmd(exe: str, appids: list[str]) -> dict[str, tuple[str, int] | None]:
    cmd = [exe, "+login", "anonymous", "+app_info_update", "1"]
    for a in appids:
        cmd += ["+app_info_print", a]
    out = subprocess.run(cmd + ["+quit"], capture_output=True, text=True, errors="replace", timeout=600).stdout
    return {a: parse_app_info(out, a) for a in appids}


def detect(source: str, steamcmd: str, dry: bool) -> int:
    builds = load_builds()
    found = fetch_steamcmd(steamcmd, list(builds)) if source == "steamcmd" else {a: fetch_api(a) for a in builds}
    issues: list[dict] | None = None
    for appid, info in found.items():
        if info is None:
            print(f"{appid}：Steam 沒有公開分支")
            continue
        buildid, updated = info
        print(f"{appid}：公開 build {buildid}（已支援 {builds[appid]['buildid']}）")
        if not is_newer(buildid, builds[appid]["buildid"]):
            continue
        if issues is None:
            issues = list_issues()
            if not dry:
                ensure_labels()
        src = "GitHub Actions（api.steamcmd.net）" if source == "api" else "GitHub Actions（steamcmd）"
        ensure_issue(issues, "hub", builds, appid, buildid, hub_body(builds, appid, buildid, updated, src), dry)
    return 0


def validate_report(r: dict, builds: dict) -> None:
    if r.get("appid") not in builds:
        raise ValueError(f"不認得的 appid：{r.get('appid')!r}")
    if not re.fullmatch(r"\d{1,12}", str(r.get("buildid", ""))):
        raise ValueError(f"buildid 格式不符：{r.get('buildid')!r}")
    if not isinstance(r.get("summary"), str) or len(r["summary"]) > 2000:
        raise ValueError("summary 要是 2000 字以內的字串")
    for k in ("text", "code"):
        v = r.get(k)
        if v is not None and (not isinstance(v, str) or len(v) > MAX_BODY):
            raise ValueError(f"{k} 要是 null 或 {MAX_BODY} 字以內的字串")


def post_report(report: dict, dry: bool) -> int:
    """開（或找到）偵測 issue，需要時開補譯／程式 issue 連回它，在偵測 issue 留摘要；兩類都不需要就關閉偵測 issue。"""
    builds = load_builds()
    validate_report(report, builds)
    appid, buildid = report["appid"], str(report["buildid"])
    issues = list_issues()
    if not dry:
        ensure_labels()
    hub = ensure_issue(issues, "hub", builds, appid, buildid, hub_body(builds, appid, buildid, 0, "維護者電腦的 Steam"), dry)
    links: dict[str, int] = {}
    for kind in ("text", "code"):
        if report.get(kind):
            links[kind] = ensure_issue(issues, kind, builds, appid, buildid, f"來源：#{hub}\n\n{report[kind]}", dry)
    mark = marker("report", appid, buildid)
    text_line = f"需要補譯 → #{links['text']}" if "text" in links else "不需要"
    code_line = f"需要修改 → #{links['code']}" if "code" in links else "不需要"
    comment = f"{mark}\n{report['summary']}\n\n- 文本：{text_line}\n- 程式：{code_line}"
    if dry:
        print(f"[dry-run] 在 #{hub} 留言：\n{comment}")
        return 0
    comments = json.loads(gh("issue", "view", str(hub), "--json", "comments"))["comments"]
    if not any(mark in c["body"] for c in comments):
        gh("issue", "comment", str(hub), "--body-file", "-", stdin=comment)
        print(f"[✓] 在 #{hub} 留了分析摘要")
    hub_open = next(i["state"] for i in issues if i["number"] == hub) == "OPEN"
    if not links and hub_open:
        gh("issue", "close", str(hub), "--reason", "completed")
        print(f"[✓] 不需要補譯或改程式，關閉 #{hub}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="遊戲更新監測（GitHub 端）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("detect", help="查 Steam 公開分支，有新 build 就開偵測 issue")
    d.add_argument("--source", choices=["api", "steamcmd"], default="api")
    d.add_argument("--steamcmd", default="steamcmd", help="steamcmd 執行檔路徑")
    d.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("post-report", help="張貼本機分析報告（JSON 從環境變數 REPORT 讀）")
    p.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.cmd == "detect":
        return detect(args.source, args.steamcmd, args.dry_run)
    return post_report(json.loads(os.environ["REPORT"]), args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
