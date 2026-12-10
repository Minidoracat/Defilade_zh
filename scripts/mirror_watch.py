"""中國鏡像健康檢查（game-watch.yml 每 30 分鐘跑）：兩個鏡像的安裝腳本與 releases/latest 都要正常。

壞掉時開一個 mirror-down issue（已有開著的就不再開），恢復後留言並關閉。
只從 GitHub Actions（美國）連，量得到 Worker 與網域掛掉，量不到中國境內連不連得上。
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request

from steam_watch import gh

MIRRORS = ["https://defilade.minidoracat.com", "https://defilade-zh.pages.dev"]
LABEL = "mirror-down"
TITLE = "中國鏡像故障"
UA = "defilade-zh-mirror-watch/1"  # Cloudflare 會擋 Python-urllib 預設的 User-Agent（403）


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def fetch(url: str) -> tuple[int, str, str]:
    """回 (狀態碼, Location, 內文)；不跟轉址，連不上時狀態碼 0、內文是錯誤訊息。"""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with _OPENER.open(req, timeout=30) as r:
            return r.status, r.headers.get("Location", ""), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", ""), ""
    except OSError as e:
        return 0, "", str(e)


def problems(get=fetch) -> list[str]:
    out = []
    for m in MIRRORS:
        for name, line in (("install.ps1", f'$Mirror = "{m}"'), ("install.sh", f'MIRROR="{m}"')):
            status, _, body = get(f"{m}/{name}")
            if status != 200 or line not in body.splitlines():
                out.append(f"{m}/{name}：HTTP {status}" + ("" if status != 200 else f"，沒有 `{line}` 這一行"))
        status, loc, body = get(f"{m}/releases/latest")
        if status != 302 or not re.search(r"/releases/tag/v\d+\.\d+\.\d+$", loc):
            out.append(f"{m}/releases/latest：HTTP {status}，Location `{loc or body[:120]}`")
    return out


def main() -> int:
    bad = problems()
    if bad:  # 偶發連線失敗不開 issue：一分鐘後再查一次，兩次都壞才算
        time.sleep(60)
        bad = problems()
    issues = json.loads(gh("api", f"repos/{{owner}}/{{repo}}/issues?labels={LABEL}&state=open&per_page=100"))
    if bad and not issues:
        gh("label", "create", LABEL, "--color", "B60205", "--description", "中國鏡像（Cloudflare Pages Worker）故障", "--force")
        body = "game-watch 的鏡像檢查連續兩次失敗：\n\n" + "\n".join(f"- {b}" for b in bad) + \
            "\n\n修法與部署指令見 `docs/architecture.md` 第 4 節。恢復後這個 issue 會自動關閉。"
        print(gh("issue", "create", "--title", TITLE, "--label", LABEL, "--body-file", "-", stdin=body).strip())
    elif not bad:
        for i in issues:
            gh("issue", "close", str(i["number"]), "--comment", "鏡像檢查恢復正常，自動關閉。")
    print("\n".join(bad) or "鏡像正常")
    return 0


if __name__ == "__main__":
    sys.exit(main())
