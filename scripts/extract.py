"""反編譯本機傾印的 .gdc、分類抽取顯示文字，並更新 data/defilade.pot 與繁簡 .po。

核心安全原則（由反編譯實證確立）：
1. 任何在該腳本中用於比較、字典鍵、.contains/.begins_with/.has、節點/屬性/meta 查詢
   的字串一律歸類為 logic（絕不替換 .gdc 常數）。
2. 會進入標準 Godot Control（Button/Label/OptionButton/tooltip）的字串歸類為 ui，
   走 TranslationServer 保留 node.text 原文（不破壞 DEMO_FRONT.first_locked 等檢查）。
3. 僅不經 TranslationServer 的自繪文字（_row / Dossier.words / draw_string 等）
   才歸類為 script（走本機 .gdc 常數疊加包）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import polib

ROOT = Path(__file__).resolve().parent.parent

# 邏輯／鍵值／技術用途偵測（在抹去字串字面值後的程式碼行上比對，禁止改 .gdc 常數）
LOGIC_LINE_RE = re.compile(
    r"(?:==|!=|\bin\b|\bmatch\b|\bpreload\s*\(|\bload\s*\("
    r"|\.(?:contains|begins_with|ends_with|find|rfind|has|get|has_meta|get_meta|set_meta"
    r"|has_method|call|call_deferred|connect|emit_signal|get_node|get_node_or_null"
    r"|add_theme_|get_theme_|is_action|get_setting|set_setting)\s*\("
    r"|\b[A-Za-z0-9_)\]]+\s*\[\s*\"\"|\.[a-zA-Z0-9_]*name\s*="
    r"|UserArgs\.|Input\.|ProjectSettings\.|OS\.get_environment)"
)

# 標準 Godot Control UI（應走 TranslationServer 保留 node.text 原文）
UI_CONTROL_RE = re.compile(
    r"(?:_make_button|_mode_row|MenuStyle\.(?:heading|note|label|button)|\.text\s*="
    r"|\.tooltip_text\s*=|\.placeholder_text\s*=|\.add_item\s*\(|\.title\s*=|\.dialog_text\s*=)"
)

# 自繪文字（不經過 Godot TranslationServer，必須走 .gdc 常數疊加）
DRAWN_TEXT_RE = re.compile(
    r"(?:\b_row\s*\(|Dossier\.words\s*\(|WorldWords\.(?:plate|held_words)\s*\("
    r"|\bdraw_string\s*\(|\bdraw_multiline_string\s*\("
    r"|(?:gear|bits|lines|rows)\.append\s*\(|\b(?<!\.)(?:tag|title|name|sub|why|doing|seat)\s*[\+:]?=)"
)

# 明顯非翻譯對象的技術字串過濾
SKIP_VALUE_RE = re.compile(
    r"^(?:"
    r"\s*"
    r"|--[a-zA-Z0-9_-]+"
    r"|res://.*|user://.*|https?://.*"
    r"|[a-z0-9_]+(?:/[a-z0-9_.-]+)+"
    r"|[a-z][a-z0-9_]*_[a-z0-9_]+"
    r"|[0-9\s.,:/%+\-xX×·—–•()\[\]{}<>#*]+"
    r"|%(?:\d+\$)?[-+0 #]*(?:\d+)?(?:\.\d+)?[sdifuxX%]"
    r"|(?:%[sdif%0-9.]+\s*[/·:\-\"]*\s*)+"
    r"|ABCDEFGHIJKLMNOPQRSTUVWXYZ.*"
    r")$"
)


@dataclass
class ExtractedItem:
    msgid: str
    msgctxt: str  # "ui" | "script"
    occurrences: list[tuple[str, str]] = field(default_factory=list)
    comment: str = ""


def unescape_gd_string(raw: str) -> str:
    return (
        raw.replace(r"\\", "\u0000")
        .replace(r"\" ", '" ')
        .replace(r"\"", '"')
        .replace(r"\n", "\n")
        .replace(r"\t", "\t")
        .replace("\u0000", "\\")
    )


def should_skip_literal(text: str) -> bool:
    s = text.strip()
    if len(s) < 2:
        return True
    if not any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in s):
        return True
    if SKIP_VALUE_RE.match(s):
        return True
    # 單一小寫識別字多半是屬性名、鍵名或節點名（例如 "supply", "left", "right", "note"）
    if re.fullmatch(r"[a-z][a-z0-9_]{1,24}", s):
        return True
    return False


def scan_gd_line(line: str) -> tuple[list[str], str]:
    """以字元狀態機掃描單行 GDScript：
    - 略過註解 # ... 與 StringName &"..." / NodePath ^"..."
    - 回傳 (所有一般字串字面值列表, 字串內容已抹空成 "" 的程式碼行)
    """
    literals: list[str] = []
    masked: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "#":
            break
        if ch in ("&", "^") and i + 1 < n and line[i + 1] == '"':
            masked.append(ch)
            masked.append('""')
            i += 2
            while i < n:
                if line[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if line[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if ch == '"':
            i += 1
            buf: list[str] = []
            while i < n:
                if line[i] == "\\" and i + 1 < n:
                    buf.append(line[i : i + 2])
                    i += 2
                    continue
                if line[i] == '"':
                    i += 1
                    break
                buf.append(line[i])
                i += 1
            literals.append(unescape_gd_string("".join(buf)))
            masked.append('""')
            continue
        masked.append(ch)
        i += 1
    return literals, "".join(masked)


def save_po_lf(po: polib.POFile, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = str(po).replace("\r\n", "\n").replace("\r", "\n")
    path.write_text(text, encoding="utf-8", newline="\n")


def classify_gd_file(rel_path: str, content: str) -> tuple[list[ExtractedItem], list[tuple[str, str, int, str]]]:
    """對單一反編譯 .gd 檔做字串分類。

    回傳:
      - 可翻譯項目（ui 或 script）
      - 審查紀錄清單: (rel_path, kind[logic|unknown], line_no, text)
    """
    uses: dict[str, set[str]] = defaultdict(set)
    locs: dict[str, list[tuple[str, str]]] = defaultdict(list)

    lines = content.splitlines()
    masked_lines = [scan_gd_line(ln) for ln in lines]
    for idx, (lits, masked) in enumerate(masked_lines):
        lineno = idx + 1
        if not lits:
            continue
        prev_masked = masked_lines[idx - 1][1] if idx >= 1 else ""
        prev_open = (
            prev_masked.count("(") > prev_masked.count(")")
            or prev_masked.rstrip().endswith((",", "(", "\\"))
        )
        ctx_window = (prev_masked + "\n" + masked) if prev_open else masked

        for text in lits:
            if should_skip_literal(text):
                continue
            locs[text].append((rel_path, str(lineno)))
            if LOGIC_LINE_RE.search(masked):
                uses[text].add("logic")
            elif UI_CONTROL_RE.search(masked):
                uses[text].add("ui")
            elif DRAWN_TEXT_RE.search(masked):
                uses[text].add("script")
            elif UI_CONTROL_RE.search(ctx_window):
                uses[text].add("ui")
            elif DRAWN_TEXT_RE.search(ctx_window):
                uses[text].add("script")
            else:
                uses[text].add("unknown")

    items: list[ExtractedItem] = []
    audit: list[tuple[str, str, int, str]] = []

    for text, kinds in uses.items():
        first_line = int(locs[text][0][1])
        # 安全優先序：只要同時出現在邏輯/鍵值裡，就絕不放進 script 層
        if "logic" in kinds:
            if "ui" in kinds:
                # Control 走 TranslationServer 不會改變 node.text，所以就算同檔有比對也安全
                items.append(ExtractedItem(text, "ui", locs[text]))
            else:
                audit.append((rel_path, "logic", first_line, text))
        elif "ui" in kinds:
            items.append(ExtractedItem(text, "ui", locs[text]))
        elif "script" in kinds:
            items.append(ExtractedItem(text, "script", locs[text]))
        else:
            audit.append((rel_path, "unknown", first_line, text))

    return items, audit


def extract_json_file(rel_path: str, data: object) -> list[ExtractedItem]:
    """從遊戲資料 JSON（如戰役簡報、教學字幕）抽取顯示用字串，一律走 ui 層。"""
    text_keys = {"text", "title", "subtitle", "line", "caption", "description", "summary", "body", "label", "name"}
    found: dict[str, list[tuple[str, str]]] = defaultdict(list)

    def walk(obj: object, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(v, str) and k.lower() in text_keys and not should_skip_literal(v):
                    found[v].append((rel_path, path + "." + k if path else k))
                else:
                    walk(v, f"{path}.{k}" if path else k)
        elif isinstance(obj, list):
            for idx, v in enumerate(obj):
                walk(v, f"{path}[{idx}]")

    walk(data, "")
    return [ExtractedItem(msg, "ui", occs) for msg, occs in found.items()]


def decompile_dump(dump_dir: Path, decomp_dir: Path, gdre_exe: Path, bytecode: str) -> int:
    gdc_files = sorted(dump_dir.rglob("*.gdc"))
    if not gdc_files:
        return 0
    decomp_dir.mkdir(parents=True, exist_ok=True)
    iso = ROOT / "temp" / "_gdre_appdata"
    iso.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["APPDATA"] = str(iso)
    env["LOCALAPPDATA"] = str(iso)
    for gdc in gdc_files:
        rel_parent = gdc.relative_to(dump_dir).parent
        out_dir = decomp_dir / rel_parent
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(gdre_exe),
            "--headless",
            f"--bytecode={bytecode}",
            f"--output={out_dir}",
            f"--decompile={gdc}",
        ]
        res = subprocess.run(cmd, env=env, check=False)
        if res.returncode != 0:
            raise RuntimeError(f"gdre_tools 反編譯 {gdc.name} 失敗（exit {res.returncode}）")
    return len(gdc_files)


def build_pot(items: list[ExtractedItem], pot_path: Path) -> polib.POFile:
    merged: dict[tuple[str, str], ExtractedItem] = {}
    for it in items:
        key = (it.msgctxt, it.msgid)
        if key not in merged:
            merged[key] = ExtractedItem(it.msgid, it.msgctxt, list(it.occurrences), it.comment)
        else:
            existing = set(merged[key].occurrences)
            for occ in it.occurrences:
                if occ not in existing:
                    merged[key].occurrences.append(occ)
                    existing.add(occ)

    pot = polib.POFile()
    pot.metadata = {
        "Project-Id-Version": "Defilade_zh",
        "Content-Type": "text/plain; charset=UTF-8",
        "Content-Transfer-Encoding": "8bit",
    }
    for (_, _), it in sorted(merged.items(), key=lambda kv: (kv[0][0], kv[1].occurrences[0] if kv[1].occurrences else ("", ""), kv[0][1])):
        entry = polib.POEntry(
            msgctxt=it.msgctxt,
            msgid=it.msgid,
            msgstr="",
            occurrences=sorted(set(it.occurrences)),
            comment=it.comment,
        )
        pot.append(entry)

    save_po_lf(pot, pot_path)
    return pot


def merge_into_po(pot: polib.POFile, po_path: Path, lang: str) -> tuple[int, int, int]:
    """將新 pot 合併進既有的 zh_TW.po 或 zh_CN.po，保留已譯條目與歷史翻譯記憶。"""
    if po_path.exists():
        po = polib.pofile(str(po_path))
    else:
        po = polib.POFile()
        po.metadata = {
            "Project-Id-Version": "Defilade_zh",
            "Language": lang,
            "Content-Type": "text/plain; charset=UTF-8",
            "Content-Transfer-Encoding": "8bit",
            "Plural-Forms": "nplurals=1; plural=0;",
        }

    before_keys = {(e.msgctxt or "", e.msgid) for e in po if not e.obsolete}
    po.merge(pot)
    after_keys = {(e.msgctxt or "", e.msgid) for e in po if not e.obsolete}

    added = len(after_keys - before_keys)
    removed = len(before_keys - after_keys)
    fuzzy = sum(1 for e in po if not e.obsolete and "fuzzy" in e.flags)
    save_po_lf(po, po_path)
    return added, fuzzy, removed


def main() -> int:
    ap = argparse.ArgumentParser(description="反編譯並分類抽取 Defilade 原文，更新 .pot 與繁簡 .po")
    ap.add_argument("--dump-dir", type=Path, default=ROOT / "temp" / "dump")
    ap.add_argument("--decompiled-dir", type=Path, default=ROOT / "temp" / "decompiled")
    ap.add_argument("--gdre", type=Path, default=Path(os.environ.get("GDRE_TOOLS", str(ROOT / "tools" / "gdre" / "gdre_tools.exe"))))
    ap.add_argument("--bytecode", default="4.7.0")
    ap.add_argument("--skip-decompile", action="store_true", help="直接使用已存在的 --decompiled-dir")
    ap.add_argument("--pot", type=Path, default=ROOT / "data" / "defilade.pot")
    ap.add_argument("--no-merge", action="store_true", help="只產出 .pot，不合併進 zh_TW.po / zh_CN.po")
    args = ap.parse_args()

    if not args.skip_decompile and args.dump_dir.exists():
        if not args.gdre.exists():
            print(f"[ERROR] 找不到 gdre_tools：{args.gdre}（可用 --gdre 或 GDRE_TOOLS 指定）", file=sys.stderr)
            return 1
        cnt = decompile_dump(args.dump_dir, args.decompiled_dir, args.gdre, args.bytecode)
        print(f"[✓] 已反編譯 {cnt} 個 .gdc 到 {args.decompiled_dir}")

    all_items: list[ExtractedItem] = []
    all_audit: list[tuple[str, str, int, str]] = []

    if args.decompiled_dir.exists():
        for gd in sorted(args.decompiled_dir.rglob("*.gd")):
            rel = gd.relative_to(args.decompiled_dir).as_posix()
            items, audit = classify_gd_file(rel, gd.read_text(encoding="utf-8", errors="replace"))
            all_items.extend(items)
            all_audit.extend(audit)

    if args.dump_dir.exists():
        for jf in sorted(args.dump_dir.rglob("*.json")):
            if jf.name == "_meta.json":
                continue
            rel = jf.relative_to(args.dump_dir).as_posix()
            try:
                data = json.loads(jf.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            all_items.extend(extract_json_file(rel, data))

    pot = build_pot(all_items, args.pot)
    ui_cnt = sum(1 for e in pot if e.msgctxt == "ui")
    sc_cnt = sum(1 for e in pot if e.msgctxt == "script")
    logic_cnt = sum(1 for _, k, _, _ in all_audit if k == "logic")
    unk_cnt = sum(1 for _, k, _, _ in all_audit if k == "unknown")

    audit_path = ROOT / "temp" / "extract_audit.tsv"
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("file\tkind\tline\ttext\n")
        for rel, kind, line_no, text in sorted(all_audit):
            clean = text.replace("\t", "\\t").replace("\n", "\\n")
            fh.write(f"{rel}\t{kind}\t{line_no}\t{clean}\n")

    print(f"[✓] 已產生 {args.pot}：{len(pot)} 條（ui={ui_cnt}，script={sc_cnt}）")
    print(f"    排除 logic={logic_cnt}，待人工審核 unknown={unk_cnt}（見 {audit_path}）")

    if not args.no_merge:
        for lang, fname in (("zh_TW", "zh_TW.po"), ("zh_CN", "zh_CN.po")):
            added, fuzzy, removed = merge_into_po(pot, ROOT / "data" / fname, lang)
            print(f"    同步 data/{fname}：+{added} / fuzzy={fuzzy} / -{removed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
