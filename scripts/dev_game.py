"""本機或測試機的開發測試切換工具（零改動遊戲原檔）。

用法：
  uv run scripts/dev_game.py up --lang zh_TW
  uv run scripts/dev_game.py up --lang zh_CN
  uv run scripts/dev_game.py status
  uv run scripts/dev_game.py probe --lang zh_TW --probe tests/probe/safety_probe.gd --out temp/probe_zh_TW.json
  uv run scripts/dev_game.py down
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from dump import clean_sentry_runs
from game_paths import find_game_installs, is_our_hid_dll, launch_blocked

ROOT = Path(__file__).resolve().parent.parent


def resolve_game_dir(arg: Path | None) -> Path:
    if arg:
        return arg
    installs = find_game_installs()
    if not installs:
        raise SystemExit("找不到 Defilade 安裝目錄，請以 --game-dir 指定。")
    return installs[0].path


def main() -> int:
    ap = argparse.ArgumentParser(description="Defilade_zh 開發部署與還原工具")
    ap.add_argument("action", choices=["up", "down", "status", "probe"])
    ap.add_argument("--lang", choices=["auto", "zh_TW", "zh_CN", "en"], default="auto")
    ap.add_argument("--game-dir", type=Path)
    ap.add_argument("--log-missing", action="store_true")
    ap.add_argument("--probe", type=Path, help="probe：在已部署的遊戲裡以 headless 執行的探針腳本（.gd，需有 run(host)）")
    ap.add_argument("--out", type=Path, help="probe：探針寫出的結果 JSON")
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args()

    game_dir = resolve_game_dir(args.game_dir)
    dst_dll = game_dir / "hid.dll"
    dst_mod = game_dir / "defilade_zh"

    if args.action == "status":
        print(f"遊戲目錄：{game_dir}")
        print(f"hid.dll ：{'已安裝（Defilade_zh）' if is_our_hid_dll(dst_dll) else ('其他來源！' if dst_dll.exists() else '未安裝')}")
        print(f"mod 目錄：{'存在' if dst_mod.exists() else '不存在'}")
        return 0

    if args.action == "probe":
        if why := launch_blocked():
            print(f"[ERROR] 沒有開遊戲：{why}", file=sys.stderr)
            return 1
        if not (is_our_hid_dll(dst_dll) and dst_mod.exists()):
            print("[ERROR] 遊戲目錄尚未部署 Defilade_zh，請先執行 up", file=sys.stderr)
            return 1
        if not args.probe or not args.out:
            print("[ERROR] probe 需要 --probe 與 --out", file=sys.stderr)
            return 1
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.unlink(missing_ok=True)
        env = os.environ.copy()
        env["DEFILADE_ZH_MODE"] = "probe"
        env["DEFILADE_ZH_PROBE"] = str(args.probe.resolve()).replace("\\", "/")
        env["DEFILADE_ZH_PROBE_OUT"] = str(args.out.resolve()).replace("\\", "/")
        if args.lang != "auto":
            env["DEFILADE_ZH_LANG"] = args.lang
        log_file = args.out.with_suffix(".log")
        try:
            proc = subprocess.run(
                [str(game_dir / "Defilade.exe"), "--headless", "--log-file", str(log_file.resolve())],
                cwd=str(game_dir),
                env=env,
                timeout=args.timeout,
                check=False,
            )
        finally:
            clean_sentry_runs()
        if not args.out.exists():
            print(f"[ERROR] 探針沒有寫出結果（結束碼 {proc.returncode}），請看 {log_file}", file=sys.stderr)
            return 1
        print(f"[✓] 探針完成（結束碼 {proc.returncode}）→ {args.out}")
        return 0

    if args.action == "down":
        if dst_dll.exists():
            if is_our_hid_dll(dst_dll):
                dst_dll.unlink()
            else:
                print(f"[WARN] 略過非本模組的 {dst_dll}", file=sys.stderr)
        if dst_mod.exists():
            shutil.rmtree(dst_mod)
        print(f"[✓] 已自 {game_dir} 乾淨移除 Defilade_zh。")
        return 0

    stage = ROOT / "dist" / "win64_stage"
    if not (stage / "hid.dll").exists() or not (stage / "defilade_zh").exists():
        print("[ERROR] 找不到 dist/win64_stage，請先執行 uv run scripts/build.py", file=sys.stderr)
        return 1
    if dst_dll.exists() and not is_our_hid_dll(dst_dll):
        print(f"[ERROR] 遊戲目錄已存在其他來源的 hid.dll：{dst_dll}", file=sys.stderr)
        return 1

    shutil.copy2(stage / "hid.dll", dst_dll)
    if dst_mod.exists():
        shutil.rmtree(dst_mod)
    shutil.copytree(stage / "defilade_zh", dst_mod)

    cfg_path = dst_mod / "config.cfg"
    cfg = cfg_path.read_text(encoding="utf-8")
    cfg = re.sub(r'(?m)^lang\s*=.*$', f'lang = "{args.lang}"', cfg)
    if args.log_missing:
        cfg = re.sub(r'(?m)^log_missing\s*=.*$', "log_missing = true", cfg)
    cfg_path.write_text(cfg, encoding="utf-8", newline="\n")
    print(f"[✓] 已部署開發版至 {game_dir}（lang={args.lang}，log_missing={args.log_missing}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
