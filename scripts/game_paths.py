"""Steam 遊戲路徑定位工具（支援 Defilade Demo 5592220 與正式版 5246700）。"""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

APP_IDS: tuple[tuple[int, str], ...] = (
    (5246700, "Defilade"),
    (5592220, "Defilade Demo"),
)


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


def find_game_installs(target: str = "all") -> list[GameInstall]:
    """尋找 Steam 已安裝的 Defilade 目錄，優先使用 DEFILADE_DIR 環境變數。"""
    env_dir = os.environ.get("DEFILADE_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
        return [GameInstall(0, p.name, p)]

    wanted = APP_IDS
    if target.lower() == "demo":
        wanted = ((5592220, "Defilade Demo"),)
    elif target.lower() == "full":
        wanted = ((5246700, "Defilade"),)

    found: list[GameInstall] = []
    for lib in _steam_roots():
        for app_id, label in wanted:
            acf = lib / "steamapps" / f"appmanifest_{app_id}.acf"
            if not acf.exists():
                continue
            raw = acf.read_text(encoding="utf-8", errors="replace")
            m = re.search(r'"installdir"\s+"([^"]+)"', raw)
            if not m:
                continue
            install_dir = lib / "steamapps" / "common" / m.group(1)
            if install_dir.exists():
                found.append(GameInstall(app_id, label, install_dir))
    return found


def is_our_hid_dll(dll_path: Path) -> bool:
    """確認指定 hid.dll 帶有本專案的版本匯出標記。"""
    if not dll_path.exists():
        return False
    return b"defilade_zh_loader_version" in dll_path.read_bytes()
