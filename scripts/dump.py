"""透過遊戲 --headless 模式安全傾印文字與腳本資源到本機 temp/dump/。

不破解加密包、不修改任何遊戲原檔，執行完畢一律清除暫放的 hid.dll 與 defilade_zh/，
並清理執行期間可能產生的本機 Sentry 工作階段檔。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from game_paths import find_game_installs, is_our_hid_dll

ROOT = Path(__file__).resolve().parent.parent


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


def main() -> int:
    ap = argparse.ArgumentParser(description="以 headless 模式傾印遊戲文字與腳本資源到本機 temp/dump")
    ap.add_argument("--game-dir", type=Path, help="手動指定 Defilade 安裝目錄")
    ap.add_argument("--target", choices=["all", "demo", "full"], default="demo")
    ap.add_argument("--out", type=Path, default=ROOT / "temp" / "dump")
    ap.add_argument("--timeout", type=int, default=90)
    args = ap.parse_args()

    dll_src = ROOT / "dist" / "hid.dll"
    if not dll_src.exists():
        print("[ERROR] 找不到 dist/hid.dll，請先執行 loader\\win\\build_win.bat", file=sys.stderr)
        return 1

    if args.game_dir:
        game_dir = args.game_dir
    else:
        installs = find_game_installs(args.target)
        if not installs:
            print("[ERROR] 找不到 Defilade 安裝目錄，請使用 --game-dir 指定。", file=sys.stderr)
            return 1
        game_dir = installs[0].path

    exe = game_dir / "Defilade.exe"
    if not exe.exists():
        print(f"[ERROR] 找不到 {exe}", file=sys.stderr)
        return 1

    dst_dll = game_dir / "hid.dll"
    dst_mod = game_dir / "defilade_zh"
    if dst_dll.exists() and not is_our_hid_dll(dst_dll):
        print(f"[ERROR] 遊戲目錄已存在其他來源的 hid.dll：{dst_dll}", file=sys.stderr)
        return 1

    if args.out.exists():
        shutil.rmtree(args.out)
    args.out.mkdir(parents=True, exist_ok=True)

    log_file = ROOT / "temp" / "dump_run.log"
    loader_log = ROOT / "temp" / "dump_loader.log"
    loader_log.unlink(missing_ok=True)

    try:
        shutil.copy2(dll_src, dst_dll)
        if dst_mod.exists():
            shutil.rmtree(dst_mod)
        shutil.copytree(ROOT / "mod" / "defilade_zh", dst_mod)

        env = os.environ.copy()
        env["DEFILADE_ZH_MODE"] = "dump"
        env["DEFILADE_ZH_DUMP_DIR"] = str(args.out.resolve()).replace("\\", "/")
        env["DEFILADE_ZH_LOADER_LOG"] = str(loader_log.resolve())

        print(f"[…] 啟動傾印：{exe}")
        proc = subprocess.run(
            [str(exe), "--headless", "--quit-after", "300", "--log-file", str(log_file.resolve())],
            cwd=str(game_dir),
            env=env,
            timeout=args.timeout,
            check=False,
        )
        print(f"[i] 遊戲結束碼：{proc.returncode}")
    finally:
        if dst_dll.exists() and is_our_hid_dll(dst_dll):
            dst_dll.unlink(missing_ok=True)
        if dst_mod.exists():
            shutil.rmtree(dst_mod, ignore_errors=True)
        clean_sentry_runs()

    meta_path = args.out / "_meta.json"
    if not meta_path.exists():
        print(f"[ERROR] 傾印未產出 _meta.json，請檢查 {loader_log} 與 {log_file}", file=sys.stderr)
        return 1

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    print(f"[✓] 傾印完成：{meta.get('dumped_files')} 個檔案 → {args.out}")
    print(f"    TextServer={meta.get('text_server')} break_iterators={meta.get('has_break_iterators')}")
    print(f"    Sentry dsn={meta.get('sentry_dsn')!r} sample_rate={meta.get('sentry_sample_rate')!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
