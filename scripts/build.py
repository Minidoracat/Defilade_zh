"""編譯繁簡譯文為執行期 JSON、檢查 hid.dll、準備字型並打包 Nexus/Release ZIP。"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import struct
import sys
import urllib.request
import zipfile
from pathlib import Path

import polib

from patterns import add_aar_aliases, add_case_aliases, runtime_patterns
from verify import run_verify

ROOT = Path(__file__).resolve().parent.parent

TUTORIAL_JSON = "Assets/Audio/tutorial/tutorial.json"

# 打包時放進 defilade_zh/ 的第三方檔案：相對路徑 → (網址, SHA-256)。SHA-256 為 None 表示跟著上游最新版。
GODOT_TAG = "4.7.1-stable"  # ICU 斷行資料要跟遊戲引擎同一版
DOWNLOADS: dict[str, tuple[str, str | None]] = {
    "fonts/NotoSansTC[wght].ttf": ("https://raw.githubusercontent.com/google/fonts/main/ofl/notosanstc/NotoSansTC%5Bwght%5D.ttf", None),
    "fonts/NotoSansSC[wght].ttf": ("https://raw.githubusercontent.com/google/fonts/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf", None),
    "licenses/OFL-NotoSansTC.txt": ("https://raw.githubusercontent.com/google/fonts/main/ofl/notosanstc/OFL.txt", None),
    "licenses/OFL-NotoSansSC.txt": ("https://raw.githubusercontent.com/google/fonts/main/ofl/notosanssc/OFL.txt", None),
    "icudt_godot.dat": (
        f"https://raw.githubusercontent.com/godotengine/godot/{GODOT_TAG}/thirdparty/icu4c/icudt_godot.dat",
        "64e407b570a21a4b740531a14cd95f0cefc46cef3d8224fd09a0dd386fb7016a",
    ),
    "licenses/ICU-LICENSE.txt": (
        f"https://raw.githubusercontent.com/godotengine/godot/{GODOT_TAG}/thirdparty/icu4c/LICENSE",
        "e55522d81edc687a341a4411e0776e54ca654e90147f354a90458aaced4116af",
    ),
}

# 各平台的載入器（dist/ 裡的檔名）與編譯指令
LOADERS = {
    "win64": ("hid.dll", "loader\\win\\build_win.bat"),
    "macos": ("libgodotsteam.macos.template_release.universal.dylib", "sh loader/mac/build_mac.sh"),
}


def inspect_pe_imports_and_marker(dll_path: Path) -> tuple[list[str], bool]:
    data = dll_path.read_bytes()
    has_marker = b"defilade_zh_loader_version" in data
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    num_sec = struct.unpack_from("<H", data, pe + 6)[0]
    opt_sz = struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    dd_off = opt + (112 if magic == 0x20B else 96)
    imp_rva, _ = struct.unpack_from("<II", data, dd_off + 8)

    secs = []
    sec_off = opt + opt_sz
    for i in range(num_sec):
        s = sec_off + i * 40
        vsz, vrva, rsz, rptr = struct.unpack_from("<IIII", data, s + 8)
        secs.append((vrva, max(vsz, rsz), rptr))

    def rva2off(rva: int) -> int | None:
        for vrva, sz, rptr in secs:
            if vrva <= rva < vrva + sz:
                return rptr + (rva - vrva)
        return None

    off = rva2off(imp_rva)
    dlls: list[str] = []
    if off is not None:
        while True:
            fields = struct.unpack_from("<IIIII", data, off)
            if not any(fields):
                break
            noff = rva2off(fields[3])
            if noff is not None:
                end = data.index(b"\x00", noff)
                dlls.append(data[noff:end].decode("ascii", "replace"))
            off += 20
    return dlls, has_marker


def _gdc_rel(path: str) -> str:
    rel = path.replace("\\", "/")
    return rel[:-3] + ".gdc" if rel.endswith(".gd") else rel


def compile_lang_bundle(root: Path, lang: str) -> tuple[dict, list[dict]]:
    """執行期查表：ui 鍵為 msgid；script 鍵為 "script\\u0004msgid"；一詞多義的 msgctxt "script:<檔>.gd" 鍵為 "<檔>.gdc\\u0004msgid"。

    遊戲常數一條都不換（顯示端翻譯）；sinks 是 .gdc 掛鉤規則，由 patcher.gd 在玩家本機套用。
    """
    po = polib.pofile(str(root / "data" / f"{lang}.po"))
    sinks = json.loads((root / "data" / "sinks.json").read_text(encoding="utf-8"))
    ui: dict[str, str] = {}
    tutorial_clips: dict[str, str] = {}
    for e in po:
        if e.obsolete or "fuzzy" in e.flags or not e.msgstr.strip():
            continue
        ctx = e.msgctxt or "ui"
        if ctx == "ui":
            ui[e.msgid] = e.msgstr
            continue
        if ctx.startswith("script:"):
            file = _gdc_rel(ctx[len("script:") :])
            if file == "scripts/ui/language.gdc":
                file = {"LEFT": "time", "LOST": "staff", "SQUAD": "net", "SQUADS": "net"}[e.msgid]
            elif file == "scripts/ui/campaign_base_panel.gdc" and e.msgid == "TRAIN":
                for key in ("cmp_base_train", "cmp_drawer"):
                    ui[key + "\u0004TRAIN"] = e.msgstr
            elif file == "scripts/ui/command_wheel.gdc":
                ui["order\u0004" + e.msgid] = e.msgstr
            # 逐檔照抄原文的字進 Dossier 後會再查一次全域譯文（UP 變「上來」）；零寬空格讓第二次查不到
            keep = "\u200b" if e.msgstr == e.msgid and file in sinks["file_calls"] else ""
            ui[file + "\u0004" + e.msgid] = e.msgstr + keep
            continue
        files = set()
        for file_path, line_or_key in e.occurrences:
            rel = file_path.replace("\\", "/")
            files.add(rel)
            if rel == TUTORIAL_JSON:
                m_clip = re.search(r"tutorial_clip:([^\s]+)", e.comment or "")
                if m_clip:
                    tutorial_clips[m_clip.group(1)] = e.msgstr
                elif line_or_key:
                    tutorial_clips[line_or_key] = e.msgstr
        if files == {TUTORIAL_JSON}:
            continue
        ui["script\u0004" + e.msgid] = e.msgstr
        if e.msgid == "TRAIN":
            ui["rail\u0004TRAIN"] = e.msgstr
            ui["cmp_train\u0004TRAIN"] = e.msgstr
        # 戰役單位名在卡片、無線電等處以 to_upper() 顯示；士氣理由（FrontWorth.word_of）另削掉複數 S 再接 LOST
        if any(f.startswith("Assets/Campaign/book/") for f in files):
            up = e.msgid.upper()
            if up != e.msgid:
                ui.setdefault("script\u0004" + up, e.msgstr.upper())
            if up.endswith("S") and not up.endswith("SS"):
                ui.setdefault("script\u0004" + up[:-1], e.msgstr.upper())

    add_case_aliases(ui)
    add_aar_aliases(ui, "script\u0004", "scripts/ui/after_action.gdc\u0004")
    # 戰報的 WEST／EAST 是陣營名（ui 層「西方」），script 層同字是方位「西」；狩獵 HUD 經 Dossier 畫字，改由 hunt_roster_* 樣板處理
    for side in ("WEST", "EAST"):
        if side in ui:
            ui.setdefault("scripts/ui/after_action.gdc\u0004" + side, ui[side])
    # 瞄準鏡把 RELOADING 逐字打出（word.substr(0, letters)）：英文前綴按比例對到譯文前綴
    scope = "scripts/weapons/scope_view.gdc\u0004"
    reload_zh = ui.get(scope + "RELOADING") or ui.get("script\u0004RELOADING")
    if reload_zh:
        for k in range(1, len("RELOADING")):
            ui.setdefault(scope + "RELOADING"[:k], reload_zh[: -(-k * len(reload_zh) // len("RELOADING"))])
    paused = ui.get("script\u0004%s paused the match")
    if paused and "a player" in ui:
        ui["scripts/ui/chat_box.gdc\u0004a player paused the match"] = paused.replace("%s", ui["a player"])
    raw_pats = json.loads((root / "data" / "patterns.json").read_text(encoding="utf-8"))
    pats = [p.bundle() for p in runtime_patterns(raw_pats, lang, po)]
    bundle: dict = {"lang": lang, "ui": ui, "sinks": sinks}
    if tutorial_clips:
        bundle["tutorial_clips"] = tutorial_clips
    return bundle, pats


def ensure_downloads(root: Path, download: bool) -> dict[str, Path]:
    """回傳已在快取裡（必要時先下載）且雜湊相符的檔案：相對路徑 → 快取路徑。"""
    cache_dir = root / "fonts_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for rel, (url, sha) in DOWNLOADS.items():
        dst = cache_dir / rel.replace("/", "_")
        if not dst.exists():
            if not download:
                continue
            print(f"[…] 下載 {rel}...")
            req = urllib.request.Request(url, headers={"User-Agent": "Defilade_zh-Builder"})
            part = dst.with_name(dst.name + ".part")  # 下載中斷不留半個檔
            with urllib.request.urlopen(req, timeout=120) as resp, part.open("wb") as fh:
                shutil.copyfileobj(resp, fh)
            part.replace(dst)
            print(f"[✓] 已快取 {dst.name}（{dst.stat().st_size / 1048576:.1f} MB）")
        if sha and sha256_file(dst) != sha:
            raise SystemExit(f"[ERROR] {dst} 的 SHA-256 與預期不符，刪掉後重新下載")
        out[rel] = dst
    return out


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="建置並打包 Defilade_zh（GitHub Release 的 ZIP；加 --nexus 出上傳 Nexus Mods 的版本）")
    ap.add_argument("--platform", choices=sorted(LOADERS), default="win64")
    ap.add_argument("--version", default="v0.1.0-dev")
    ap.add_argument("--download", action="store_true", help="快取缺少字型、ICU 斷行資料或授權檔時先下載")
    ap.add_argument("--allow-missing", action="store_true", help="離線測試允許略過缺少的下載檔")
    ap.add_argument("--allow-fuzzy", action="store_true")
    ap.add_argument("--skip-verify", action="store_true")
    ap.add_argument("--nexus", action="store_true", help="上傳 Nexus Mods 用：不含版本檢查 update.gd（Nexus 規定不得自動檢查更新），輸出到 dist/nexus/")
    args = ap.parse_args()

    if not args.skip_verify:
        fails, warns = run_verify(ROOT, allow_fuzzy=args.allow_fuzzy)
        if fails:
            for f in fails:
                print(f"FAIL {f}", file=sys.stderr)
            return 1
        print(f"[✓] 品質閘門通過（{len(warns)} 項警告）")

    loader_name, build_cmd = LOADERS[args.platform]
    loader_path = ROOT / "dist" / loader_name
    if not loader_path.exists():
        print(f"[ERROR] 找不到 dist/{loader_name}，請先執行 {build_cmd}", file=sys.stderr)
        return 1
    if b"defilade_zh_loader_version" not in loader_path.read_bytes():
        print(f"[ERROR] dist/{loader_name} 缺少 defilade_zh_loader_version 標記。", file=sys.stderr)
        return 1
    if args.platform == "win64":
        deps, _ = inspect_pe_imports_and_marker(loader_path)
        if [d.upper() for d in deps] != ["KERNEL32.DLL"]:
            print(f"[ERROR] dist/hid.dll 依賴不符預期（僅允許 KERNEL32.dll）：{deps}", file=sys.stderr)
            return 1
        print("[✓] dist/hid.dll 驗證通過（僅相依 KERNEL32.dll，具版本標記）")
    # macOS 載入器的架構、相依、匯出與簽章由 build_mac.sh 編譯完當場檢查

    downloads = ensure_downloads(ROOT, download=args.download)
    missing = sorted(set(DOWNLOADS) - set(downloads))
    if missing and not args.allow_missing:
        print(
            f"[ERROR] 缺少 {', '.join(missing)}。請加 --download 下載（或離線測試改加 --allow-missing）。",
            file=sys.stderr,
        )
        return 1

    stage = ROOT / "dist" / f"{args.platform}_{'nexus_' if args.nexus else ''}stage"
    if stage.exists():
        shutil.rmtree(stage)
    mod_dst = stage / "defilade_zh"
    shutil.copytree(ROOT / "mod" / "defilade_zh", mod_dst)
    if args.nexus:
        (mod_dst / "update.gd").unlink()
        net = [p.name for p in mod_dst.glob("*.gd") if any(k in p.read_text(encoding="utf-8") for k in ("HTTPRequest", "HTTPClient", "StreamPeer", "WebSocket", "PacketPeer"))]
        if net:  # Nexus 規定不得有非必要的連網
            print(f"[ERROR] Nexus 版不能連網，這些檔用到網路類別：{', '.join(net)}", file=sys.stderr)
            return 1
    shutil.copy2(loader_path, stage / loader_name)
    if args.platform == "macos":
        shutil.copy2(ROOT / "loader" / "mac" / "INSTALL.txt", stage / "INSTALL.txt")

    for lang in ("zh_TW", "zh_CN"):
        bundle, pats = compile_lang_bundle(ROOT, lang)
        (mod_dst / f"messages_{lang}.json").write_text(
            json.dumps(bundle, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
            newline="\n",
        )
        (mod_dst / f"patterns_{lang}.json").write_text(
            json.dumps(pats, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
            newline="\n",
        )
        n_script = sum(1 for k in bundle["ui"] if "\u0004" in k)
        print(f"[✓] 編譯 {lang}：ui={len(bundle['ui']) - n_script} 條，script={n_script} 條，patterns={len(pats)} 條")

    licenses = mod_dst / "licenses"
    licenses.mkdir(exist_ok=True)
    for name in ("LICENSE", "LICENSE-CC-BY-NC-4.0.txt", "NOTICE-TRANSLATIONS.txt"):
        shutil.copy2(ROOT / name, licenses / name)

    for rel, src in downloads.items():
        (mod_dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, mod_dst / rel)
    (mod_dst / "VERSION").write_text(args.version + "\n", encoding="utf-8", newline="\n")  # 安裝工具讀它判斷要不要更新

    out_dir = ROOT / "dist" / "nexus" if args.nexus else ROOT / "dist"
    out_dir.mkdir(exist_ok=True)
    zip_name = f"Defilade_zh-{args.platform}-{args.version}{'-nexus' if args.nexus else ''}.zip"
    zip_path = out_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(stage).as_posix())

    digest = sha256_file(zip_path)
    sha_path = out_dir / "SHA256SUMS.txt"
    sha_path.write_text(f"{digest}  {zip_name}\n", encoding="utf-8", newline="\n")
    print(f"[✓] 已產出 {zip_path}（{zip_path.stat().st_size / 1024:.1f} KB）")
    print(f"    SHA-256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
