"""三模型逐行翻譯批次工具：匯出、比對與回寫 .po。初譯與裁定由外部執行器呼叫模型。

用法：
  # 1. 匯出未翻譯或 fuzzy 條目成批次 TSV（自動附上命中的雙欄術語）
  uv run scripts/translate_batch.py export --batch-size 120 --out temp/batches

  # 2. 比對三個模型各自的逐行翻譯 TSV，產出一致項目與歧異清單（任一模型缺譯時標 MISSING、結束碼 1）
  uv run scripts/translate_batch.py diff --opus b1_opus.tsv --neon b1_neon.tsv --astra b1_astra.tsv --out temp/batches/b1_diff.tsv

  # 3. 在 diff 檔的 zh_TW／zh_CN 空格填入裁定，連同修正 TSV 回寫到 data/zh_TW.po 與 data/zh_CN.po
  #    空白或 fuzzy 的條目只收帶三模型候選欄的列（diff 檔），修正 TSV 只能改已翻譯的條目
  uv run scripts/translate_batch.py merge temp/batches/b1_diff.tsv temp/batches/fixes.tsv
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

import polib

ROOT = Path(__file__).resolve().parent.parent
ASTRA_MODEL = "openai-codex/gpt-6.3-astra"
MODELS = ("opus", "neon", "astra")
LANGS = (("zh_TW", "TW"), ("zh_CN", "CN"))


def _pending(e: polib.POEntry | None) -> bool:
    """export 會匯出的格子：條目不存在、空白或 fuzzy。merge 只用三模型的 diff 檔填這些格子。"""
    return e is None or not e.msgstr.strip() or "fuzzy" in e.flags


def load_glossary_terms(path: Path) -> list[tuple[str, str, str]]:
    if not path.exists():
        return []
    terms: list[tuple[str, str, str]] = []
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        for row in reader:
            en = (row.get("en") or "").strip()
            tw = (row.get("zh_TW") or "").strip()
            cn = (row.get("zh_CN") or "").strip()
            if en and tw and cn:
                terms.append((en, tw, cn))
    return terms


def find_glossary_hits(text: str, terms: list[tuple[str, str, str]]) -> str:
    hits: list[str] = []
    for en, tw, cn in terms:
        if re.search(rf"\b{re.escape(en)}\b", text, re.IGNORECASE):
            hits.append(f"{en}=>{tw}/{cn}")
    return "; ".join(hits)


def escape_tsv(s: str) -> str:
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")


def unescape_tsv(s: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt == "n":
                out.append("\n")
            elif nxt == "t":
                out.append("\t")
            elif nxt == "\\":
                out.append("\\")
            else:
                out.append("\\" + nxt)
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def cmd_export(args: argparse.Namespace) -> int:
    tw_po = polib.pofile(str(ROOT / "data" / "zh_TW.po"))
    cn_po = polib.pofile(str(ROOT / "data" / "zh_CN.po"))
    cn_map = {(e.msgctxt or "", e.msgid): e for e in cn_po if not e.obsolete}
    terms = load_glossary_terms(ROOT / "glossary" / "terms.tsv")

    pending: list[dict[str, str]] = []
    for idx, e_tw in enumerate(tw_po, 1):
        if e_tw.obsolete:
            continue
        key = (e_tw.msgctxt or "", e_tw.msgid)
        e_cn = cn_map.get(key)
        tw_need = _pending(e_tw)
        cn_need = _pending(e_cn)
        if not args.all and not (tw_need or cn_need):
            continue
        locs = ", ".join(f"{f}:{l}" for f, l in e_tw.occurrences[:3])
        pending.append(
            {
                "id": str(idx),
                "ctx": e_tw.msgctxt or "",
                "locations": locs,
                "en": escape_tsv(e_tw.msgid),
                "zh_TW": escape_tsv(e_tw.msgstr),
                "zh_CN": escape_tsv(e_cn.msgstr if e_cn else ""),
                "glossary_hits": find_glossary_hits(e_tw.msgid, terms),
                "note": "fuzzy" if ("fuzzy" in e_tw.flags or (e_cn and "fuzzy" in e_cn.flags)) else "",
            }
        )

    args.out.mkdir(parents=True, exist_ok=True)
    if not pending:
        print("[✓] 沒有待翻譯或 fuzzy 條目。")
        return 0

    cols = ["id", "ctx", "locations", "en", "zh_TW", "zh_CN", "glossary_hits", "note"]
    batch_size = args.batch_size
    written = 0
    for start in range(0, len(pending), batch_size):
        chunk = pending[start : start + batch_size]
        batch_no = start // batch_size + 1
        out_file = args.out / f"batch_{batch_no:03d}.tsv"
        with out_file.open("w", encoding="utf-8", newline="\n") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(chunk)
        written += 1

    print(f"[✓] 已匯出 {len(pending)} 條待翻譯項目 → {written} 個批次檔（{args.out}）")
    print(f"Astra 初譯與匿名裁定（含重跑）只用 {ASTRA_MODEL}，請逐批核對實際模型。")
    return 0


def _read_tsv_map(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    out: dict[tuple[str, str], dict[str, str]] = {}
    with path.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            out[(row["ctx"], row["en"])] = row
    return out


def cmd_diff(args: argparse.Namespace) -> int:
    maps = {m: _read_tsv_map(getattr(args, m)) for m in MODELS}
    all_keys = list(dict.fromkeys(k for m in MODELS for k in maps[m]))

    rows: list[dict[str, str]] = []
    counts = dict.fromkeys(("AGREE", "DIFF", "MISSING"), 0)
    for key in all_keys:
        ctx, en = key
        row = {"status": "", "ctx": ctx, "en": en}
        final: dict[str, str] = {}
        missing = differ = False
        for lang, short in LANGS:
            # 比較與輸出都用原值：拼接片段的前後空白是原文的一部分，只有判斷空白時才 strip
            vals = [maps[m].get(key, {}).get(lang) or "" for m in MODELS]
            row.update({f"{m}_{short}": v for m, v in zip(MODELS, vals)})
            if any(not v.strip() for v in vals):
                missing = True
            elif len(set(vals)) > 1:
                differ = True
            final[lang] = vals[0] if all(v.strip() for v in vals) and len(set(vals)) == 1 else ""
        row["status"] = "MISSING" if missing else "DIFF" if differ else "AGREE"
        counts[row["status"]] += 1
        rows.append(row | final)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    cols = ["status", "ctx", "en", *(f"{m}_{s}" for _, s in LANGS for m in MODELS), "zh_TW", "zh_CN"]
    with args.out.open("w", encoding="utf-8", newline="\n") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    print(f"[✓] 三模型比對完成：完全一致 {counts['AGREE']} 條、存在歧異 {counts['DIFF']} 條 → {args.out}")
    if counts["MISSING"]:
        print(f"[✗] 缺模型譯文 {counts['MISSING']} 條（status=MISSING）：缺的模型補翻後重跑 diff，不要交裁定。")
        return 1
    return 0


def cmd_merge(args: argparse.Namespace) -> int:
    paths = {lang: ROOT / "data" / f"{lang}.po" for lang, _ in LANGS}
    pos = {lang: polib.pofile(str(p)) for lang, p in paths.items()}
    maps = {lang: {(e.msgctxt or "", e.msgid): e for e in po if not e.obsolete} for lang, po in pos.items()}

    updated = dict.fromkeys(pos, 0)
    unvetted: list[str] = []
    unknown: list[str] = []
    for tsv in args.files:
        with tsv.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            no_cands = "（這個檔沒有三模型候選欄，不是 diff 的輸出檔）" if "opus_TW" not in (reader.fieldnames or []) else ""
            for row in reader:
                key = ((row.get("ctx") or "").strip(), unescape_tsv(row.get("en") or ""))
                for lang, short in LANGS:
                    # 不 strip：拼接片段的前後空白是原文的一部分
                    text = unescape_tsv(row.get(lang) or "")
                    e = maps[lang].get(key)
                    if not text.strip():
                        continue
                    if e is None:
                        unknown.append(f"{tsv.name}:{reader.line_num} {lang} {key!r}")
                        continue
                    if _pending(e):
                        lacking = [f"{m}_{short}" for m in MODELS if not (row.get(f"{m}_{short}") or "").strip()]
                        if lacking:
                            unvetted.append(f"{tsv.name}:{reader.line_num} {lang} {key[1]!r} 缺 {'、'.join(lacking)}{no_cands}")
                            continue
                    if e.msgstr != text or "fuzzy" in e.flags:
                        e.msgstr = text
                        if "fuzzy" in e.flags:
                            e.flags.remove("fuzzy")
                        updated[lang] += 1

    if unvetted:
        print(f"[✗] merge 中止，沒有寫入任何檔案：{len(unvetted)} 格是新譯文（條目目前空白或 fuzzy），缺三個模型各自的譯文")
        for u in unvetted[:20]:
            print(f"    {u}")
        if len(unvetted) > 20:
            print(f"    …共 {len(unvetted)} 格")
        print("    新譯文只能從 diff 的輸出檔 merge：把裁定填進 zh_TW／zh_CN 的空格；缺的模型補翻後重跑 diff。見 docs/translation-guide.md 第 4 節")
        return 1
    for lang, po in pos.items():
        paths[lang].write_text(str(po).replace("\r\n", "\n").replace("\r", "\n"), encoding="utf-8", newline="\n")
    print(f"[✓] 已回寫譯文：zh_TW 更新 {updated['zh_TW']} 條，zh_CN 更新 {updated['zh_CN']} 條")
    if unknown:
        # 舊修正檔有過期列是正常的，只提示、不擋
        print(f"[!] {len(unknown)} 格在 .po 找不到條目（ctx 或原文不同），沒有寫入：" + "；".join(unknown[:5]))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="多模型逐行翻譯批次匯出、歧異比對與合併工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_exp = sub.add_parser("export", help="匯出待翻譯條目批次 TSV")
    p_exp.add_argument("--batch-size", type=int, default=120)
    p_exp.add_argument("--out", type=Path, default=ROOT / "temp" / "batches")
    p_exp.add_argument("--all", action="store_true", help="包含已翻譯條目一起匯出（供全量校對）")
    p_exp.set_defaults(func=cmd_export)

    p_diff = sub.add_parser("diff", help=f"比對 Opus 5.5、Neon、{ASTRA_MODEL} 三份翻譯結果")
    p_diff.add_argument("--opus", type=Path, required=True)
    p_diff.add_argument("--neon", type=Path, required=True)
    p_diff.add_argument("--astra", type=Path, required=True)
    p_diff.add_argument("--out", type=Path, required=True)
    p_diff.set_defaults(func=cmd_diff)

    p_mrg = sub.add_parser("merge", help="將 diff 檔的裁定與修正 TSV 回寫 data/zh_TW.po 與 data/zh_CN.po（新譯文須有三模型候選欄）")
    p_mrg.add_argument("files", nargs="+", type=Path)
    p_mrg.set_defaults(func=cmd_merge)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
