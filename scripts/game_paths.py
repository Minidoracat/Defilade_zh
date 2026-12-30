"""Steam 遊戲路徑定位工具（Defilade 正式版 5246700；試玩版已下架，不再支援）。"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

APP_ID = 5246700

# 這台電腦能不能開遊戲：每台自己放的設定，不進 repo；沒有這個檔就不限制。
#   {"deny": "原因"}               一律不開（同一個 Steam 帳號在兩台同時開遊戲，另一台會被登出）
#   {"lease": "排隊狀態檔的路徑"}  排到名額才開：granted 裡要有一筆名稱帶 Defilade、已經開始（start）而且還沒到期（until）的登記
LAUNCH_RULE = Path.home() / ".config" / "defilade-zh" / "launch.json"


class LaunchBlocked(RuntimeError):
    """這台電腦現在不能開遊戲；不是分析失敗。"""


@dataclass(frozen=True)
class GameInstall:
    app_id: int
    name: str
    path: Path


def _steam_roots() -> list[Path]:
    roots: list[Path] = []
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                val, _ = winreg.QueryValueEx(key, "SteamPath")
                if val:
                    roots.append(Path(val))
        except OSError:
            pass
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Application Support" / "Steam"
        if p.exists():
            roots.append(p)
    else:
        for cand in (
            Path.home() / ".local" / "share" / "Steam",
            Path.home() / ".steam" / "steam",
        ):
            if cand.exists():
                roots.append(cand)

    libs: list[Path] = []
    seen: set[str] = set()
    for r in roots:
        for candidate in [r, *_parse_libraryfolders(r / "steamapps" / "libraryfolders.vdf")]:
            key = str(candidate).lower()
            if key not in seen and candidate.exists():
                seen.add(key)
                libs.append(candidate)
    return libs


def _parse_libraryfolders(vdf_path: Path) -> list[Path]:
    if not vdf_path.exists():
        return []
    text = vdf_path.read_text(encoding="utf-8", errors="replace")
    out: list[Path] = []
    for m in re.finditer(r'"path"\s+"([^"]+)"', text):
        raw = m.group(1).replace("\\\\", "\\")
        out.append(Path(raw))
    return out


def find_game_installs() -> list[GameInstall]:
    """尋找 Steam 已安裝的 Defilade 目錄，優先使用 DEFILADE_DIR 環境變數。"""
    env_dir = os.environ.get("DEFILADE_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
        return [GameInstall(0, p.name, p)]

    found: list[GameInstall] = []
    for lib in _steam_roots():
        acf = lib / "steamapps" / f"appmanifest_{APP_ID}.acf"
        if not acf.exists():
            continue
        raw = acf.read_text(encoding="utf-8", errors="replace")
        m = re.search(r'"installdir"\s+"([^"]+)"', raw)
        if not m:
            continue
        install_dir = lib / "steamapps" / "common" / m.group(1)
        if install_dir.exists():
            found.append(GameInstall(APP_ID, "Defilade", install_dir))
    return found


def launch_blocked() -> str | None:
    """現在不能在這台開遊戲的原因；可以開回 None。設定檔或排隊狀態檔讀不懂時當成不能開。"""
    if not LAUNCH_RULE.exists():
        return None
    try:
        rule = json.loads(LAUNCH_RULE.read_text(encoding="utf-8"))
        if "deny" in rule:
            return f"這台電腦不開遊戲（{rule['deny']}）"
        granted = json.loads(Path(rule["lease"]).read_text(encoding="utf-8"))["granted"]
        # 拿到名額但還在等別人跑完時，已經有 until、還沒有 start
        ok = any(g.get("occupy") and "defilade" in g["run"].lower() and "start" in g and g["start"] <= time.time() < g["until"]
                 for g in granted)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return f"讀不懂 {LAUNCH_RULE.name} 或它指的排隊狀態檔（{type(e).__name__}: {e}）"
    return None if ok else "還沒排到名額，先登記排隊，輪到再跑"


def require_launch() -> None:
    """會開遊戲的函式一開始就呼叫，擋下時還沒動任何檔案。"""
    if why := launch_blocked():
        raise LaunchBlocked(f"沒有開遊戲：{why}")


def is_our_hid_dll(dll_path: Path) -> bool:
    """確認指定 hid.dll 帶有本專案的版本匯出標記。"""
    if not dll_path.exists():
        return False
    return b"defilade_zh_loader_version" in dll_path.read_bytes()
