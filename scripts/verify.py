"""Defilade_zh 雙語品質檢查閘門。

檢查項目（任一 FAIL 回傳 1）：
1. 檔案編碼（UTF-8 無 BOM、LF）與 PO 結構／繁簡鍵集同步
2. printf（%s/%d/%.1f 等）與具名（{name}）佔位符數量、型別與順序一致
3. BBCode 標籤完整成對且標籤名未被翻譯
4. script 層條目均具來源腳本路徑，且不命中已知禁止改寫的邏輯鍵值
5. 雙欄軍事術語表（glossary/terms.tsv）approved 術語各自一致
6. 兩岸用語隔離（glossary/locale.tsv）：zh_TW 禁中國用語／簡體字，zh_CN 禁台灣用語／繁體字
7. data/patterns.json 正則可編譯、具 ^...$ 嚴格錨點、且繁簡正反測資全部通過
8. 未審 fuzzy 檢查（預設 FAIL，開發期可用 --allow-fuzzy 改為 WARN）
9. 短字串寬度警戒（WARN，寫入 temp/wide.tsv）
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

import polib

ROOT = Path(__file__).resolve().parent.parent

# Godot 格式字串：%% 為字面百分號；修飾只有 + - 0 寬度 .精度 *，型別 s c d o x X f v（「0% is」不是佔位符）
PRINTF_RE = re.compile(r"%%|%[-+0]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[scdoxXfv]")
BRACE_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")
BBCODE_RE = re.compile(r"\[/?([a-zA-Z_]+)(?:=[^\]]*)?\]")

# 已知絕對不可走 script 常數層替換的試玩版／介面比對鍵（改了會影響鎖定或邏輯）
FORBIDDEN_SCRIPT_KEYS = {
    "SINGLE PLAYER",
    "MULTIPLAYER",
    "DEFILADE CLIPS",
    "REPLAYS",
    "OPTIONS",
    "CREDITS",
    "QUIT",
    "TUTORIAL",
    "SKIRMISH RTS",
    "FRONTLINES",
    "SANDBOX",
    "PERFORMANCE",
    "BACK",
    "HOST",
    "JOIN",
}


def extract_placeholders(s: str) -> tuple[list[str], list[str]]:
    # 排除字面百分號 %%
    pcts = [m.group(0) for m in PRINTF_RE.finditer(s) if m.group(0) != "%%"]
    braces = [m.group(1) for m in BRACE_RE.finditer(s)]
    return pcts, braces


def extract_bbcode_tags(s: str) -> list[str]:
    tags: list[str] = []
    for m in BBCODE_RE.finditer(s):
        raw = m.group(0)
        name = m.group(1).lower()
        tags.append(("/" + name) if raw.startswith("[/") else name)
    return tags


def visual_width(s: str) -> float:
    w = 0.0
    for ch in s:
        if ord(ch) > 0x2E80:
            w += 1.9
        else:
            w += 1.0
    return w


def check_encoding_and_lf(path: Path, fails: list[str]) -> None:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        fails.append(f"[編碼] {path.relative_to(ROOT)} 含有 UTF-8 BOM")
    if b"\r\n" in raw:
        fails.append(f"[換行] {path.relative_to(ROOT)} 含有 CRLF，須為 LF")


def load_tsv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def run_verify(root: Path = ROOT, allow_fuzzy: bool = False) -> tuple[list[str], list[str]]:
    fails: list[str] = []
    warns: list[str] = []

    tw_path = root / "data" / "zh_TW.po"
    cn_path = root / "data" / "zh_CN.po"
    pat_path = root / "data" / "patterns.json"
    terms_path = root / "glossary" / "terms.tsv"
    locale_path = root / "glossary" / "locale.tsv"

    for req in (tw_path, cn_path, pat_path, terms_path, locale_path):
        if not req.exists():
            fails.append(f"[缺檔] 找不到必要檔案：{req.relative_to(root)}")
    if fails:
        return fails, warns

    for p in (tw_path, cn_path, pat_path, terms_path, locale_path):
        check_encoding_and_lf(p, fails)

    tw_po = polib.pofile(str(tw_path))
    cn_po = polib.pofile(str(cn_path))

    # 1. 重複鍵與雙語鍵集同步
    def index_po(po: polib.POFile, label: str) -> dict[tuple[str, str], polib.POEntry]:
        seen: dict[tuple[str, str], polib.POEntry] = {}
        for e in po:
            if e.obsolete:
                continue
            k = (e.msgctxt or "", e.msgid)
            if k in seen:
                fails.append(f"[重複鍵] {label} 重複條目 ctx={k[0]!r} msgid={k[1]!r}")
            seen[k] = e
        return seen

    tw_map = index_po(tw_po, "zh_TW.po")
    cn_map = index_po(cn_po, "zh_CN.po")

    only_tw = set(tw_map) - set(cn_map)
    only_cn = set(cn_map) - set(tw_map)
    for k in sorted(only_tw):
        fails.append(f"[雙語不同步] 僅存在於 zh_TW.po：ctx={k[0]!r} msgid={k[1]!r}")
    for k in sorted(only_cn):
        fails.append(f"[雙語不同步] 僅存在於 zh_CN.po：ctx={k[0]!r} msgid={k[1]!r}")

    # 載入術語表與兩岸用語隔離規則
    terms_rows = load_tsv(terms_path)
    locale_rows = load_tsv(locale_path)
    wide_rows: list[tuple[str, str, float, str, str]] = []

    def check_locale_rules(lang: str, msgid: str, msgstr: str, ctx: str) -> None:
        for r in locale_rows:
            target_lang = (r.get("lang") or "").strip()
            banned = (r.get("banned") or "").strip()
            suggest = (r.get("suggest") or "").strip()
            allow_if = (r.get("allow_if_contains") or "").strip()
            if target_lang != lang or not banned:
                continue
            if banned in msgstr:
                if allow_if and any(tok in msgstr for tok in allow_if.split("|") if tok):
                    continue
                fails.append(
                    f"[兩岸用語/{lang}] ctx={ctx!r} msgid={msgid!r} 含禁用詞 {banned!r}（建議改用 {suggest!r}）：{msgstr!r}"
                )

    # 長詞先比對並遮掉，短詞不再重複命中（例：Skirmish line 不要求含「遭遇戰」）
    terms_by_len = sorted(terms_rows, key=lambda r: -len((r.get("en") or "").strip()))

    def check_terms(lang: str, msgid: str, msgstr: str, ctx: str) -> None:
        if msgstr == msgid:
            return  # 照抄原文的鍵值、檔名等不是譯文
        # {ambush} 這類具名佔位符不是術語
        text = BRACE_RE.sub("", msgid)
        for r in terms_by_len:
            en = (r.get("en") or "").strip()
            expected = (r.get(lang) or "").strip()
            if not en or not expected:
                continue
            pat = re.compile(rf"\b{re.escape(en)}\b", re.IGNORECASE)
            if not pat.search(text):
                continue
            text = pat.sub(" ", text)
            if (r.get("status") or "").strip().lower() != "approved":
                continue
            alts = [a.strip() for a in expected.split("/") if a.strip()]
            if not any(a in msgstr for a in alts):
                fails.append(
                    f"[術語一致/{lang}] ctx={ctx!r} msgid={msgid!r} 命中術語 {en!r}，譯文須含 {alts!r}：{msgstr!r}"
                )

    for lang, mapping in (("zh_TW", tw_map), ("zh_CN", cn_map)):
        for (ctx, msgid), entry in mapping.items():
            msgstr = entry.msgstr
            if ctx not in ("ui", "script"):
                fails.append(f"[msgctxt/{lang}] 不支援的 msgctxt={ctx!r}（僅允許 ui 或 script）：{msgid!r}")

            if ctx == "script":
                if msgid in FORBIDDEN_SCRIPT_KEYS:
                    fails.append(f"[鍵值保護/{lang}] {msgid!r} 屬禁止改寫 .gdc 常數之按鈕/邏輯鍵，須改為 msgctxt \"ui\"")
                if not entry.occurrences:
                    fails.append(f"[script 來源/{lang}] script 條目缺少 #: 腳本來源：{msgid!r}")

            if "fuzzy" in entry.flags:
                msg = f"[fuzzy/{lang}] 尚未審核的 fuzzy 條目：{msgid!r}"
                if allow_fuzzy:
                    warns.append(msg)
                else:
                    fails.append(msg)

            if not msgstr.strip():
                # 允許翻譯進度中尚未翻完的空條目，以 WARN 提示（不誤翻譯成空字串）
                warns.append(f"[未翻譯/{lang}] ctx={ctx!r} msgid={msgid!r}")
                continue

            # 2. 佔位符一致
            src_pct, src_br = extract_placeholders(msgid)
            dst_pct, dst_br = extract_placeholders(msgstr)
            if src_pct != dst_pct:
                fails.append(
                    f"[佔位符/{lang}] {msgid!r} 原文 {src_pct} != 譯文 {dst_pct}（{msgstr!r}）"
                )
            if sorted(src_br) != sorted(dst_br):
                fails.append(
                    f"[具名佔位/{lang}] {msgid!r} 原文 {src_br} != 譯文 {dst_br}（{msgstr!r}）"
                )

            # 3. BBCode 標籤完整
            src_bb = extract_bbcode_tags(msgid)
            dst_bb = extract_bbcode_tags(msgstr)
            if src_bb != dst_bb:
                fails.append(
                    f"[BBCode/{lang}] {msgid!r} 原文標籤 {src_bb} != 譯文標籤 {dst_bb}（{msgstr!r}）"
                )

            # 5 & 6. 術語與兩岸用語
            check_terms(lang, msgid, msgstr, ctx)
            check_locale_rules(lang, msgid, msgstr, ctx)

            # 9. 寬度警戒（針對短介面詞 <= 24 字元）
            if len(msgid) <= 24:
                sw = visual_width(msgid)
                dw = visual_width(msgstr)
                if sw > 0 and dw / sw > 1.65:
                    wide_rows.append((lang, ctx, round(dw / sw, 2), msgid, msgstr))

    if wide_rows:
        warns.append(f"[寬度警戒] 共 {len(wide_rows)} 條短詞超過原文寬度 65%（詳見 temp/wide.tsv）")
        wide_path = root / "temp" / "wide.tsv"
        wide_path.parent.mkdir(parents=True, exist_ok=True)
        with wide_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write("lang\tctx\tratio\ten\ttranslation\n")
            for row in wide_rows:
                fh.write(f"{row[0]}\t{row[1]}\t{row[2]}\t{row[3]}\t{row[4]}\n")

    # 7. patterns.json 驗證與雙語正反測資
    try:
        patterns = json.loads(pat_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fails.append(f"[patterns] JSON 解析失敗：{exc}")
        patterns = []

    if not isinstance(patterns, list):
        fails.append("[patterns] 頂層必須為陣列")
    else:
        for i, item in enumerate(patterns):
            rx_src = item.get("regex", "")
            if not (rx_src.startswith("^") and rx_src.endswith("$")):
                fails.append(f"[patterns#{i}] 正則必須包含 ^ 與 $ 嚴格錨點以防誤傷玩家名稱：{rx_src!r}")
            try:
                rx = re.compile(rx_src)
            except re.error as exc:
                fails.append(f"[patterns#{i}] 正則編譯失敗 {rx_src!r}：{exc}")
                continue

            tests = item.get("tests") or {}
            pos_cases = tests.get("match") or []
            neg_cases = tests.get("no_match") or []
            if not pos_cases or not neg_cases:
                fails.append(f"[patterns#{i}] 必須同時提供 match 與 no_match 測資：{rx_src!r}")
                continue

            for lang in ("zh_TW", "zh_CN"):
                repl = item.get(f"replace_{lang}", "")
                if not repl:
                    fails.append(f"[patterns#{i}] 缺少 replace_{lang}：{rx_src!r}")
                    continue
                check_locale_rules(lang, rx_src, repl, "pattern")
                for case in pos_cases:
                    inp = case["in"]
                    exp = case.get(lang)
                    m = rx.search(inp)
                    if not m:
                        fails.append(f"[patterns#{i}/{lang}] 正向測資未命中：{inp!r}")
                        continue
                    actual = repl
                    for gi in range(m.lastindex or 0, 0, -1):
                        actual = actual.replace(f"${gi}", m.group(gi) or "")
                    if exp is not None and actual != exp:
                        fails.append(f"[patterns#{i}/{lang}] 測資 {inp!r} 預期 {exp!r}，實際 {actual!r}")

            for neg in neg_cases:
                if rx.search(neg):
                    fails.append(f"[patterns#{i}] 反向測資不應命中卻命中了：{neg!r}")

    return fails, warns


def main() -> int:
    ap = argparse.ArgumentParser(description="執行 Defilade_zh 雙語品質檢查閘門")
    ap.add_argument("--allow-fuzzy", action="store_true", help="將未審 fuzzy 降為 WARN（僅限開發期）")
    args = ap.parse_args()

    fails, warns = run_verify(ROOT, allow_fuzzy=args.allow_fuzzy)
    untr_tw = sum(1 for w in warns if w.startswith("[未翻譯/zh_TW]"))
    untr_cn = sum(1 for w in warns if w.startswith("[未翻譯/zh_CN]"))
    other_warns = [w for w in warns if not w.startswith("[未翻譯/")]
    for w in other_warns:
        print(f"WARN {w}")
    if untr_tw or untr_cn:
        print(f"WARN [未翻譯] zh_TW 尚有 {untr_tw} 條、zh_CN 尚有 {untr_cn} 條待翻譯")
    for f in fails:
        print(f"FAIL {f}")

    if fails:
        print(f"\n[FAIL] 品質閘門未通過：{len(fails)} 項錯誤，{len(warns)} 項警告。")
        return 1
    print(f"[PASS] 品質閘門全部通過（0 項錯誤，{len(warns)} 項警告）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
