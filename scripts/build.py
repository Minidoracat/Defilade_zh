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

from verify import run_verify

ROOT = Path(__file__).resolve().parent.parent

# 自繪換行函式與其文字資料來源腳本對應表
WRAP_GROUPS: tuple[tuple[str, list[str], set[str]], ...] = (
    (
        "scripts/ui/ui_guide.gdc",
        ["_wrap"],
        {
            "scripts/ui/ui_guide.gdc",
            "scripts/ui/ui_guide_words.gdc",
            "scripts/ui/ui_guide_sandbox.gdc",
            "scripts/ui/ui_guide_stats.gdc",
        },
    ),
    (
        "scripts/ui/coach.gdc",
        ["lines_of"],
        {
            "scripts/ui/coach.gdc",
            "scripts/modes/first_battle_lines.gdc",
            "scripts/modes/first_battle_steps.gdc",
        },
    ),
    (
        "scripts/ui/report_guide.gdc",
        ["_wrap"],
        {"scripts/ui/report_guide.gdc"},
    ),
    (
        "scripts/ui/command_wheel.gdc",
        ["_two_lines"],
        {"scripts/ui/command_wheel.gdc"},
    ),
)

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_NO_START = set("，。、？！；：」』）》】.,?!:;…—–·%％")
_NO_END = set("「『（《【(")
_ATOM_RE = re.compile(
    r"(?:%(?:\d+\$)?[-+0 #]*(?:\d+)?(?:\.\d+)?[sdifuxX%]|\{[A-Za-z0-9_]+\}|[A-Za-z0-9_./+\-']+|\s+|.)"
)


def inject_cjk_wrap_breaks(text: str) -> str:
    """在合法的 CJK 斷行點插入 U+200B（零寬空白），遵循中文避頭尾禁則並保持英文／佔位符完整。"""
    if len(text) < 6 or not _CJK_RE.search(text):
        return text
    atoms = _ATOM_RE.findall(text)
    if len(atoms) < 2:
        return text
    out: list[str] = [atoms[0]]
    for tok in atoms[1:]:
        prev = out[-1]
        # 行首禁則字、純空白或前一個字為行尾禁則字時，緊黏在同一個斷行單位內不插入 U+200B
        if tok[0] in _NO_START or tok.isspace() or prev[-1] in _NO_END:
            out[-1] = prev + tok
        else:
            out.append(tok)
    return "\u200b".join(out)

FONT_SOURCES: dict[str, str] = {
    "NotoSansTC[wght].ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanstc/NotoSansTC%5Bwght%5D.ttf",
    "NotoSansSC[wght].ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf",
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


def compile_lang_bundle(root: Path, lang: str) -> tuple[dict, list[dict]]:
    po = polib.pofile(str(root / "data" / f"{lang}.po"))
    ui: dict[str, str] = {}
    scripts: dict[str, dict[str, str]] = {}
    json_names: dict[str, dict[str, str]] = {}
    tutorial_clips: dict[str, str] = {}

    # 統計各個自繪換行群組的總條目數與已翻譯數，僅在覆蓋率達標時啟用 U+200B 斷行修補
    group_totals: dict[str, int] = {g[0]: 0 for g in WRAP_GROUPS}
    group_done: dict[str, int] = {g[0]: 0 for g in WRAP_GROUPS}

    def _norm_gdc_rel(file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        if rel.endswith(".gd"):
            rel = rel[:-3] + ".gdc"
        return rel

    for e in po:
        if e.obsolete:
            continue
        ctx = e.msgctxt or "ui"
        translated = ("fuzzy" not in e.flags) and bool(e.msgstr.strip())
        if ctx == "script":
            rels = {_norm_gdc_rel(fp) for fp, _ in e.occurrences}
            for host_gdc, _, src_set in WRAP_GROUPS:
                if rels & src_set:
                    group_totals[host_gdc] += 1
                    if translated:
                        group_done[host_gdc] += 1

    active_wrap_funcs: dict[str, list[str]] = {}
    active_wrap_sources: set[str] = set()
    for host_gdc, funcs, src_set in WRAP_GROUPS:
        tot = group_totals[host_gdc]
        done = group_done[host_gdc]
        if tot > 0 and done / tot >= 0.8:
            active_wrap_funcs[host_gdc] = funcs
            active_wrap_sources.update(src_set)

    for e in po:
        if e.obsolete or "fuzzy" in e.flags or not e.msgstr.strip():
            continue
        ctx = e.msgctxt or "ui"
        if ctx == "ui":
            ui[e.msgid] = e.msgstr
        elif ctx == "script":
            for file_path, line_or_key in e.occurrences:
                rel = file_path.replace("\\", "/")
                if rel == "Assets/Audio/tutorial/tutorial.json":
                    m_clip = re.search(r"tutorial_clip:([^\s]+)", e.comment or "")
                    if m_clip:
                        tutorial_clips[m_clip.group(1)] = e.msgstr
                    elif line_or_key:
                        tutorial_clips[line_or_key] = e.msgstr
                    continue
                if rel.startswith("Assets/Campaign/book/") and rel.endswith(".json"):
                    json_names.setdefault(rel, {})[e.msgid] = e.msgstr
                    continue
                gdc_rel = _norm_gdc_rel(rel)
                val = inject_cjk_wrap_breaks(e.msgstr) if gdc_rel in active_wrap_sources else e.msgstr
                scripts.setdefault(gdc_rel, {})[e.msgid] = val

    raw_pats = json.loads((root / "data" / "patterns.json").read_text(encoding="utf-8"))
    pats: list[dict] = []
    for item in raw_pats:
        repl = item.get(f"replace_{lang}", "")
        if repl:
            pats.append(
                {
                    "regex": item["regex"],
                    "replace": repl,
                    "prefix": item.get("prefix", ""),
                    "contains": item.get("contains", ""),
                }
            )
    bundle: dict = {"lang": lang, "ui": ui, "scripts": scripts}
    if active_wrap_funcs:
        bundle["wrap_funcs"] = active_wrap_funcs
    if json_names:
        bundle["json_names"] = json_names
    if tutorial_clips:
        bundle["tutorial_clips"] = tutorial_clips
    return bundle, pats


def ensure_fonts(root: Path, download: bool) -> list[Path]:
    cache_dir = root / "fonts_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    for fname, url in FONT_SOURCES.items():
        dst = cache_dir / fname
        if not dst.exists():
            if not download:
                continue
            print(f"[…] 下載字型 {fname}...")
            req = urllib.request.Request(url, headers={"User-Agent": "Defilade_zh-Builder"})
            with urllib.request.urlopen(req, timeout=120) as resp, dst.open("wb") as fh:
                shutil.copyfileobj(resp, fh)
            print(f"[✓] 已快取 {dst.name}（{dst.stat().st_size / 1048576:.1f} MB）")
        out.append(dst)
    return out


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="建置並打包 Defilade_zh（Nexus Mods / Release 共用 ZIP）")
    ap.add_argument("--version", default="v0.1.0-dev")
    ap.add_argument("--download-fonts", action="store_true", help="缺少字型快取時從 Google Fonts 下載")
    ap.add_argument("--allow-missing-fonts", action="store_true", help="離線測試允許略過字型檔")
    ap.add_argument("--allow-fuzzy", action="store_true")
    ap.add_argument("--skip-verify", action="store_true")
    args = ap.parse_args()

    if not args.skip_verify:
        fails, warns = run_verify(ROOT, allow_fuzzy=args.allow_fuzzy)
        if fails:
            for f in fails:
                print(f"FAIL {f}", file=sys.stderr)
            return 1
        print(f"[✓] 品質閘門通過（{len(warns)} 項警告）")

    dll_path = ROOT / "dist" / "hid.dll"
    if not dll_path.exists():
        print("[ERROR] 找不到 dist/hid.dll，請先執行 loader\\win\\build_win.bat", file=sys.stderr)
        return 1

    deps, has_marker = inspect_pe_imports_and_marker(dll_path)
    if not has_marker:
        print("[ERROR] dist/hid.dll 缺少 defilade_zh_loader_version 標記。", file=sys.stderr)
        return 1
    if [d.upper() for d in deps] != ["KERNEL32.DLL"]:
        print(f"[ERROR] dist/hid.dll 依賴不符預期（僅允許 KERNEL32.dll）：{deps}", file=sys.stderr)
        return 1
    print("[✓] dist/hid.dll 驗證通過（僅相依 KERNEL32.dll，具版本標記）")

    fonts = ensure_fonts(ROOT, download=args.download_fonts)
    if len(fonts) < len(FONT_SOURCES) and not args.allow_missing_fonts:
        print(
            "[ERROR] 缺少完整 Noto Sans TC + SC 字型。請加 --download-fonts 下載（或離線測試改加 --allow-missing-fonts）。",
            file=sys.stderr,
        )
        return 1

    stage = ROOT / "dist" / "win64_stage"
    if stage.exists():
        shutil.rmtree(stage)
    mod_dst = stage / "defilade_zh"
    shutil.copytree(ROOT / "mod" / "defilade_zh", mod_dst)
    shutil.copy2(dll_path, stage / "hid.dll")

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
        print(
            f"[✓] 編譯 {lang}：ui={len(bundle['ui'])} 條，script={sum(len(v) for v in bundle['scripts'].values())} 條，patterns={len(pats)} 條"
        )

    if fonts:
        fdir = mod_dst / "fonts"
        fdir.mkdir(parents=True, exist_ok=True)
        for fp in fonts:
            shutil.copy2(fp, fdir / fp.name)

    zip_name = f"Defilade_zh-win64-{args.version}.zip"
    zip_path = ROOT / "dist" / zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(stage).as_posix())

    digest = sha256_file(zip_path)
    sha_path = ROOT / "dist" / "SHA256SUMS.txt"
    sha_path.write_text(f"{digest}  {zip_name}\n", encoding="utf-8", newline="\n")
    print(f"[✓] 已產出 {zip_path}（{zip_path.stat().st_size / 1024:.1f} KB）")
    print(f"    SHA-256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
