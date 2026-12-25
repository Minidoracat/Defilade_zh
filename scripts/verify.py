"""Defilade_zh 雙語品質檢查閘門。

檢查項目（任一 FAIL 回傳 1）：
1. 檔案編碼（UTF-8 無 BOM、LF）與 PO 結構／繁簡鍵集同步
2. printf（%s/%d/%.1f 等）與具名（{name}）佔位符數量、型別與順序一致
3. BBCode 標籤完整成對且標籤名未被翻譯
4. script 條目均具來源腳本路徑；msgctxt 只允許 ui、script、script:<來源檔>（一詞多義逐檔譯文）；data/sinks.json 結構正確
5. 雙欄軍事術語表（glossary/terms.tsv）approved 術語各自一致
6. 兩岸用語隔離（glossary/locale.tsv）：zh_TW 禁中國用語／簡體字，zh_CN 禁台灣用語／繁體字；banned 以 re: 開頭的是正規表示式
7. data/patterns.json 正則可編譯、具 ^...$ 嚴格錨點、且繁簡正反測資全部通過（$tN 以 po 譯文代入）
8. 由 po 模板自動產生的樣板：合成樣本必須命中，且第一個命中的就是自己
9. data/sinks.json 結構（繪製呼叫表、逐檔呼叫表、掛鉤表、修補清單）
10. 未審 fuzzy 檢查（預設 FAIL，開發期可用 --allow-fuzzy 改為 WARN）
11. 短字串寬度警戒（WARN，寫入 temp/wide.tsv）
12. 簡繁轉換工具：程式、安裝腳本、CI 與依賴裡不能出現簡繁轉換套件或系統 API（繁簡要各自從英文翻譯）
13. 前後空白字元與換行數和原文相同（拼接片段與多行說明靠它們排版）
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

import polib

from patterns import PatternSet, add_aar_aliases, add_case_aliases, expand, runtime_patterns

ROOT = Path(__file__).resolve().parent.parent

# Godot 格式字串：%% 為字面百分號；修飾只有 + - 0 寬度 .精度 *，型別 s c d o x X f v（「0% is」不是佔位符）
PRINTF_RE = re.compile(r"%%|%[-+0]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[scdoxXfv]")
BRACE_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")
BBCODE_RE = re.compile(r"\[/?([a-zA-Z_]+)(?:=[^\]]*)?\]")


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


# 繁簡要由三個模型各自從英文翻譯（docs/translation-guide.md 第 2、4 節），程式與依賴裡不能有簡繁轉換工具
CONVERTER_RE = re.compile(
    rb"opencc|zhconv|hanziconv|chinese[-_]?conv|langconv|zhtools|lcmap_(?:simplified|traditional)_chinese|vbstrconv|han[st]-han[st]"
    rb"|(?:simplified|traditional)chinese|simplified-traditional|traditional-simplified",
    re.IGNORECASE,
)
CONVERTER_SCAN = ("pyproject.toml", "uv.lock", "install.ps1", "install.sh", "scripts", "loader", "mod", ".github")


def edge_ws(s: str) -> tuple[str, str]:
    return s[: len(s) - len(s.lstrip())], s[len(s.rstrip()) :]


def scan_converters(root: Path) -> list[str]:
    fails: list[str] = []
    for name in CONVERTER_SCAN:
        p = root / name
        files = [p] if p.is_file() else sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else []
        for f in files:
            rel = f.relative_to(root).as_posix()
            # 這份清單本身，以及含有它的位元組碼
            if rel == "scripts/verify.py" or "__pycache__" in f.parts:
                continue
            for n, line in enumerate(f.read_bytes().splitlines(), 1):
                if m := CONVERTER_RE.search(line):
                    fails.append(
                        f"[簡繁轉換工具] {rel}:{n} 出現 {m.group().decode()!r}：繁簡要由三個模型各自從英文逐行翻譯，"
                        "不能用工具互轉（docs/translation-guide.md 第 2、4 節）"
                    )
    return fails


LocaleRule = tuple[str, str, re.Pattern[str] | None, str, tuple[str, ...]]  # lang, banned, 正規表示式, suggest, allow_if_contains


def compile_locale(rows: list[dict[str, str]]) -> tuple[list[LocaleRule], list[str]]:
    """glossary/locale.tsv 的列 → 規則；banned 以 re: 開頭的是正規表示式，其餘比子字串。回傳（規則, 編不過的錯誤）。"""
    rules: list[LocaleRule] = []
    errs: list[str] = []
    for r in rows:
        lang = (r.get("lang") or "").strip()
        banned = (r.get("banned") or "").strip()
        if not lang or not banned:
            continue
        rx = None
        if banned.startswith("re:"):
            try:
                rx = re.compile(banned[3:])
            except re.error as ex:
                errs.append(f"[locale] glossary/locale.tsv 的規則 {banned!r} 編不過：{ex}")
                continue
        allow = tuple(t for t in (r.get("allow_if_contains") or "").strip().split("|") if t)
        rules.append((lang, banned, rx, (r.get("suggest") or "").strip(), allow))
    return rules, errs


def locale_hits(rules: list[LocaleRule], lang: str, text: str) -> list[tuple[str, str]]:
    """text 命中的禁用詞 [(banned, suggest)]；allow_if_contains 任一片段出現時那一列不算。"""
    return [
        (banned, suggest)
        for rule_lang, banned, rx, suggest, allow in rules
        if rule_lang == lang and (rx.search(text) if rx else banned in text) and not any(t in text for t in allow)
    ]


def run_verify(root: Path = ROOT, allow_fuzzy: bool = False) -> tuple[list[str], list[str]]:
    fails: list[str] = []
    warns: list[str] = []

    tw_path = root / "data" / "zh_TW.po"
    cn_path = root / "data" / "zh_CN.po"
    pat_path = root / "data" / "patterns.json"
    sinks_path = root / "data" / "sinks.json"
    terms_path = root / "glossary" / "terms.tsv"
    locale_path = root / "glossary" / "locale.tsv"

    for req in (tw_path, cn_path, pat_path, sinks_path, terms_path, locale_path):
        if not req.exists():
            fails.append(f"[缺檔] 找不到必要檔案：{req.relative_to(root)}")
    if fails:
        return fails, warns

    for p in (tw_path, cn_path, pat_path, sinks_path, terms_path, locale_path):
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
    # $tN 測資用：與執行期相同，ui 優先、再查 script（ui 排在後面覆蓋）
    exact_by_lang = {
        lang: {k[1]: e.msgstr for k, e in sorted(m.items(), key=lambda kv: kv[0][0] == "ui") if e.msgstr and k[0] in ("ui", "script")}
        for lang, m in (("zh_TW", tw_map), ("zh_CN", cn_map))
    }
    for exact in exact_by_lang.values():
        add_case_aliases(exact)
        add_aar_aliases(exact)

    only_tw = set(tw_map) - set(cn_map)
    only_cn = set(cn_map) - set(tw_map)
    for k in sorted(only_tw):
        fails.append(f"[雙語不同步] 僅存在於 zh_TW.po：ctx={k[0]!r} msgid={k[1]!r}")
    for k in sorted(only_cn):
        fails.append(f"[雙語不同步] 僅存在於 zh_CN.po：ctx={k[0]!r} msgid={k[1]!r}")

    # 載入術語表與兩岸用語隔離規則
    terms_rows = load_tsv(terms_path)
    locale_rules, locale_errs = compile_locale(load_tsv(locale_path))
    fails.extend(locale_errs)
    wide_rows: list[tuple[str, str, float, str, str]] = []

    def check_locale_rules(lang: str, msgid: str, msgstr: str, ctx: str) -> None:
        for banned, suggest in locale_hits(locale_rules, lang, msgstr):
            fails.append(
                f"[兩岸用語/{lang}] ctx={ctx!r} msgid={msgid!r} 含禁用詞 {banned!r}（建議改用 {suggest!r}；"
                f"若是正當用法，在 glossary/locale.tsv 這一列的 allow_if_contains 加上該詞）：{msgstr!r}"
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
            base_ctx, _, ctx_file = ctx.partition(":")
            if base_ctx not in ("ui", "script") or (base_ctx == "ui" and ctx_file):
                fails.append(f"[msgctxt/{lang}] 不支援的 msgctxt={ctx!r}（僅允許 ui、script 或 script:<來源檔>）：{msgid!r}")
            elif ctx_file and not any(fp.replace("\\", "/") == ctx_file for fp, _ in entry.occurrences):
                fails.append(f"[msgctxt/{lang}] 逐檔條目 {ctx!r} 的來源檔不在 #: 來源裡：{msgid!r}")

            if base_ctx == "script" and not entry.occurrences:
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

            # 13. 前後空白與換行數
            if edge_ws(msgid) != edge_ws(msgstr) or msgid.count("\n") != msgstr.count("\n"):
                fails.append(f"[空白換行/{lang}] {msgid!r} 前後空白或換行數和原文不同（{msgstr!r}）")

            # 5 & 6. 術語與兩岸用語（照抄原文的條目不是譯文，不套用語規則）
            check_terms(lang, msgid, msgstr, ctx)
            if msgstr != msgid:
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
        # 執行期樣板清單（runtime_patterns 的順序）；手寫樣板測資要在這份清單裡第一個套得上的是自己
        ps_by_lang: dict[str, PatternSet] = {}
        man_index: dict[str, dict[int, int]] = {}
        try:
            for lang, po in (("zh_TW", tw_po), ("zh_CN", cn_po)):
                ps_by_lang[lang] = PatternSet(runtime_patterns(patterns, lang, po))
                man_index[lang] = {p.mid: j for j, p in enumerate(ps_by_lang[lang].pats) if p.mid >= 0}
        except re.error:
            ps_by_lang = {}  # 個別樣板的編譯錯誤在下面逐條回報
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
                exact = exact_by_lang[lang]
                ps = ps_by_lang.get(lang)
                for case in pos_cases:
                    inp = case["in"]
                    exp = case.get(lang)
                    m = rx.search(inp)
                    if not m:
                        fails.append(f"[patterns#{i}/{lang}] 正向測資未命中：{inp!r}")
                        continue
                    if ps is None:
                        actual = expand(repl, m, exact)
                    else:
                        hit = ps.first_hit(inp, exact)
                        if hit != man_index[lang][i]:
                            other = "沒有樣板套得上" if hit is None else f"先命中 {ps.pats[hit].src or ps.pats[hit].regex!r}"
                            fails.append(f"[patterns#{i}/{lang}] 測資 {inp!r} 執行期{other}")
                            continue
                        # $tN／$TN 和執行期一樣再查表、再套樣板
                        actual = expand(repl, m, lambda s: ps.resolve(s, exact, 1))
                    if exp is not None and actual != exp:
                        fails.append(f"[patterns#{i}/{lang}] 測資 {inp!r} 預期 {exp!r}，實際 {actual!r}")

            for neg in neg_cases:
                if rx.search(neg):
                    fails.append(f"[patterns#{i}] 反向測資不應命中卻命中了：{neg!r}")

    # 8. 自動樣板：每條用模板合成的樣本必須命中，而且第一個命中的就是自己（執行期依同樣順序比對）
    if isinstance(patterns, list):
        for lang, ps in ps_by_lang.items():
            for i, p in enumerate(ps.pats):
                if not p.src:
                    continue
                exact = exact_by_lang[lang]
                hit = ps.first_hit(p.sample, exact)
                if hit != i:
                    other = "沒有命中" if hit is None else f"先命中 {ps.pats[hit].src or ps.pats[hit].regex!r}"
                    fails.append(f"[自動樣板/{lang}] {p.src!r} 的樣本 {p.sample!r} {other}")
                elif p.sample not in exact:
                    expected = expand(p.replace, p.compiled.search(p.sample), lambda s: ps.resolve(s, exact, 1))
                    # 兩句各自有譯文時會切句拼回，句間空白照原文留著，不算誤譯
                    actual = re.sub(r"(?<=[。！？]) +", "", ps.resolve(p.sample, exact))
                    if actual != re.sub(r"(?<=[。！？]) +", "", expected):
                        fails.append(f"[自動樣板/{lang}] {p.src!r} 的樣本 {p.sample!r} 遭拆句或切欄誤譯")

    # 9. data/sinks.json：繪製呼叫表、切字函式掛鉤表、要修補的 .gdc 清單
    try:
        sinks = json.loads(sinks_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fails.append(f"[sinks] JSON 解析失敗：{exc}")
        sinks = {}
    calls, hooks, files = sinks.get("calls"), sinks.get("hooks"), sinks.get("files")
    if not (isinstance(calls, dict) and all(isinstance(v, int) and v >= 0 for v in calls.values())):
        fails.append("[sinks] calls 必須是 {函式名: 文字引數位置}")
    if not (isinstance(files, list) and files == sorted(set(files)) and all(f.endswith(".gdc") for f in files)):
        fails.append("[sinks] files 必須是排序過、不重複的 .gdc 相對路徑")
    if not isinstance(hooks, dict):
        fails.append("[sinks] hooks 必須是 {gdc: [[函式, 參數, 後綴]]}")
    else:
        for rel, lst in hooks.items():
            if isinstance(files, list) and rel not in files:
                fails.append(f"[sinks] hooks 的 {rel} 不在 files")
            for h in lst:
                if not (isinstance(h, list) and len(h) == 3 and all(isinstance(x, str) and x for x in h[:2]) and h[2] in ("", "#w", "#kind")):
                    fails.append(f"[sinks] {rel} 的掛鉤格式錯誤：{h!r}")
    # 逐檔呼叫表：遊戲自己的繪製包裝函式，讓不直接呼叫 draw_string 的檔用自己的 ctx 先翻；檔不在 files 就不會修補
    file_calls = sinks.get("file_calls", {})
    if not (isinstance(file_calls, dict) and all(
        isinstance(m, dict) and all(isinstance(n, str) and n and isinstance(k, int) and k >= 0 for n, k in m.items())
        for m in file_calls.values()
    )):
        fails.append("[sinks] file_calls 必須是 {gdc: {函式名: 文字引數位置}}")
    elif isinstance(files, list):
        fails += [f"[sinks] file_calls 的 {rel} 不在 files" for rel in file_calls if rel not in files]
    # 逐檔譯文只在那個檔自己畫字時查得到（執行期 ctx 是畫字的 .gdc）；樣板只由 ui／script 條目產生，逐檔條目不能含佔位符
    if isinstance(files, list):
        for lang, mapping in (("zh_TW", tw_map), ("zh_CN", cn_map)):
            for ctx, msgid in mapping:
                if not ctx.startswith("script:"):
                    continue
                if ctx[len("script:") :].removesuffix(".gd") + ".gdc" not in files:
                    fails.append(f"[sinks/{lang}] 逐檔條目 {ctx!r} 的檔案不在 files，執行期查不到：{msgid!r}")
                if PRINTF_RE.search(msgid) or BRACE_RE.search(msgid):
                    fails.append(f"[sinks/{lang}] 逐檔條目 {ctx!r} 含佔位符，執行期不會變成樣板：{msgid!r}")

    fails.extend(scan_converters(root))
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
