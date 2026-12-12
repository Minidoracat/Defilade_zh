"""發版用的 dist/hid.dll：loader 原始碼和最新一版 Release 相同時，沿用那一版的 hid.dll，不重新編譯。

重編一次，PE 時間戳記與檢查碼就會變，雜湊跟著變；防毒軟體認雜湊，新檔沒有信譽就可能被擋
（v0.2.5 有玩家的防毒擋了新的 hid.dll，換回程式相同的 v0.2.4 檔就能開）。
loader 原始碼改過才重新編譯；下載或驗證失敗就整個失敗，不退回重編。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "Minidoracat/Defilade_zh"
SOURCES = ("loader/win", "loader/include")  # hid.dll 由這兩個資料夾編出來（含 build_win.bat）
OUT = ROOT / "dist" / "hid.dll"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Defilade_zh-release"})
    token = os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def hid_from_release(zip_bytes: bytes, sums: str, zip_name: str) -> bytes:
    """核對 zip 與那一版 SHA256SUMS.txt 相符後，取出其中的 hid.dll。"""
    expected = next((line.split()[0] for line in sums.splitlines() if line.split()[1:] == [zip_name]), None)
    digest = hashlib.sha256(zip_bytes).hexdigest()
    if digest != expected:
        raise ValueError(f"{zip_name} 的 SHA-256 是 {digest}，SHA256SUMS.txt 寫的是 {expected}")
    dll = zipfile.ZipFile(io.BytesIO(zip_bytes)).read("hid.dll")
    if b"defilade_zh_loader_version" not in dll:
        raise ValueError(f"{zip_name} 裡的 hid.dll 缺少 defilade_zh_loader_version 標記")
    return dll


def main() -> int:
    tag = json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/latest"))["tag_name"]
    # 和工作目錄比，本機有沒 commit 的 loader 修改也算改過；寫明 refs/tags/，tag 不在時 git 回 128 直接失敗，不會改比同名分支
    rc = subprocess.run(["git", "diff", "--quiet", f"refs/tags/{tag}", "--", *SOURCES], cwd=ROOT).returncode
    if rc == 1:
        print(f"[i] loader 原始碼自 {tag} 後改過，重新編譯 hid.dll")
        return subprocess.run(["cmd", "/c", str(ROOT / "loader" / "win" / "build_win.bat")]).returncode
    if rc != 0:
        print(f"[ERROR] 無法比對 {tag} 的 loader 原始碼（git diff 回 {rc}）；checkout 要帶 fetch-depth: 0", file=sys.stderr)
        return 1
    base = f"https://github.com/{REPO}/releases/download/{tag}/"
    zip_name = f"Defilade_zh-win64-{tag}.zip"
    dll = hid_from_release(fetch(base + zip_name), fetch(base + "SHA256SUMS.txt").decode("utf-8"), zip_name)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes(dll)
    print(f"[✓] loader 原始碼和 {tag} 相同，沿用它的 hid.dll（SHA-256 {hashlib.sha256(dll).hexdigest()}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
