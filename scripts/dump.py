"""透過遊戲 --headless 模式安全傾印文字與腳本資源到本機 temp/dump/。

不破解加密包、不修改任何遊戲原檔。遊戲目錄已裝好中文化時原地使用、不寫任何檔；
沒裝時暫放 hid.dll 與 defilade_zh/，結束後只刪自己放的。遊戲的 user://（play_logs、Sentry 工作階段等）
改到暫存資料夾、結束後刪掉，不留在玩家的遊戲資料夾。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from game_paths import find_game_installs, is_our_hid_dll, require_launch

ROOT = Path(__file__).resolve().parent.parent
MOD_SRC = ROOT / "mod" / "defilade_zh"
DLL_SRC = ROOT / "dist" / "hid.dll"
PLACED = ".placed_by_dump"  # 只有暫放的 defilade_zh/ 才有；內容是 "dll" 表示 hid.dll 也是這次放的
DUMP_TIMEOUT = 600  # 平常 20～60 秒；Steam 剛更新完第一次讀 pck 會慢好幾倍，90 秒不夠（2026-12-18、12-26 各超過一次）


def clean_sentry_runs() -> None:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return
    sentry_dir = Path(appdata) / "Godot" / "app_userdata" / "Defilade" / "sentry"
    if not sentry_dir.exists():
        return
    for item in sentry_dir.glob("*.run*"):
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)


def _remove_placed(dll: Path, mod: Path) -> None:
    if (mod / PLACED).read_text(encoding="utf-8") == "dll" and dll.exists() and is_our_hid_dll(dll):
        dll.unlink()
    shutil.rmtree(mod)


@contextmanager
def mod_in_game(game_dir: Path, mod_src: Path = MOD_SRC, dll_src: Path = DLL_SRC) -> Iterator[bool]:
    """讓遊戲目錄有可用的 hid.dll＋defilade_zh/。

    已安裝（我們的 hid.dll 加 defilade_zh/bootstrap.gd）就原地使用、不動任何檔，yield True；
    否則暫放 repo 的版本，yield False，結束時只刪自己放的。玩家的安裝與語言設定一律不碰。
    """
    dll = game_dir / "hid.dll"
    mod = game_dir / "defilade_zh"
    if (mod / PLACED).exists():  # 上次中途當掉留下的暫放
        _remove_placed(dll, mod)
    ours = dll.exists() and is_our_hid_dll(dll)
    if dll.exists() and not ours:
        raise RuntimeError(f"遊戲目錄已存在其他來源的 hid.dll：{dll}")
    if ours and (mod / "bootstrap.gd").exists():
        yield True
        return
    if mod.exists():
        raise RuntimeError(f"遊戲目錄有不完整的 defilade_zh/，請先用安裝工具移除或重裝：{mod}")
    if not ours and not dll_src.exists():
        raise RuntimeError("找不到 dist/hid.dll，請先執行 loader\\win\\build_win.bat")
    mod.mkdir()
    # 先寫記號再放檔：中途當掉時下次認得出是暫放的
    (mod / PLACED).write_text("" if ours else "dll", encoding="utf-8")
    try:
        if not ours:
            shutil.copy2(dll_src, dll)
        shutil.copytree(mod_src, mod, dirs_exist_ok=True)
        yield False
    finally:
        _remove_placed(dll, mod)


def run_dump(game_dir: Path, out: Path, timeout: int = DUMP_TIMEOUT, log_dir: Path = ROOT / "temp") -> dict:
    """傾印到 out，回傳 _meta.json。log 寫在 log_dir 的 dump_run.log 與 dump_loader.log；失敗丟 RuntimeError。"""
    require_launch()
    exe = game_dir / "Defilade.exe"
    if not exe.exists():
        raise RuntimeError(f"找不到 {exe}")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "dump_run.log"
    loader_log = log_dir / "dump_loader.log"
    loader_log.unlink(missing_ok=True)

    # 遊戲開機會往 user:// 寫 play_logs 與 Sentry 工作階段：改到暫存資料夾（Godot 在 Windows 上依 APPDATA 決定 user://）
    appdata = log_dir / "dump_appdata"
    shutil.rmtree(appdata, ignore_errors=True)
    appdata.mkdir()
    env = os.environ.copy()
    env["APPDATA"] = env["LOCALAPPDATA"] = str(appdata.resolve())
    env["DEFILADE_ZH_MODE"] = "dump"
    env["DEFILADE_ZH_DUMP_DIR"] = str(out.resolve()).replace("\\", "/")
    env["DEFILADE_ZH_LOADER_LOG"] = str(loader_log.resolve())
    try:
        with mod_in_game(game_dir) as installed:
            if installed:
                print("[i] 遊戲目錄已裝中文化：原地使用已安裝的版本傾印，不改動任何檔")
            print(f"[…] 啟動傾印：{exe}")
            proc = subprocess.run(
                [str(exe), "--headless", "--quit-after", "300", "--log-file", str(log_file.resolve())],
                cwd=str(game_dir),
                env=env,
                timeout=timeout,
                check=False,
            )
            print(f"[i] 遊戲結束碼：{proc.returncode}")
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"傾印超過 {timeout} 秒沒有結束") from e
    finally:
        shutil.rmtree(appdata, ignore_errors=True)

    meta_path = out / "_meta.json"
    if not meta_path.exists():
        raise RuntimeError(f"傾印未產出 _meta.json，請檢查 {loader_log} 與 {log_file}")
    return json.loads(meta_path.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description="以 headless 模式傾印遊戲文字與腳本資源到本機 temp/dump")
    ap.add_argument("--game-dir", type=Path, help="手動指定 Defilade 安裝目錄")
    ap.add_argument("--out", type=Path, default=ROOT / "temp" / "dump")
    ap.add_argument("--timeout", type=int, default=DUMP_TIMEOUT)
    args = ap.parse_args()

    if args.game_dir:
        game_dir = args.game_dir
    else:
        installs = find_game_installs()
        if not installs:
            print("[ERROR] 找不到 Defilade 安裝目錄，請使用 --game-dir 指定。", file=sys.stderr)
            return 1
        game_dir = installs[0].path

    try:
        meta = run_dump(game_dir, args.out, args.timeout)
    except RuntimeError as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1
    print(f"[✓] 傾印完成：{meta.get('dumped_files')} 個檔案 → {args.out}")
    print(f"    TextServer={meta.get('text_server')} break_iterators={meta.get('has_break_iterators')}")
    print(f"    Sentry dsn={meta.get('sentry_dsn')!r} sample_rate={meta.get('sentry_sample_rate')!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
