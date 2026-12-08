"""多模型逐行翻譯批次工具（支援 Opus 5.5、Neon、GPT-6.2 Astra 分批翻譯、歧異比對與回寫 .po）。

用法：
  # 1. 匯出未翻譯或 fuzzy 條目成批次 TSV（自動附上命中的雙欄術語）
  uv run scripts/translate_batch.py export --batch-size 120 --out temp/batches

  # 2. 比對三個模型各自的逐行翻譯 TSV，產出一致項目與歧異清單
  uv run scripts/translate_batch.py diff --opus b1_opus.tsv --neon b1_neon.tsv --astra b1_astra.tsv --out temp/batches/b1_diff.tsv

  # 3. 將人工或共識定案後的 TSV 回寫到 data/zh_TW.po 與 data/zh_CN.po
  uv run scripts/translate_batch.py merge temp/batches/b1_final.tsv
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

import polib

ROOT = Path(__file__).resolve().parent.parent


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
        tw_need = (not e_tw.msgstr.strip()) or ("fuzzy" in e_tw.flags)
        cn_need = (e_cn is None) or (not e_cn.msgstr.strip()) or ("fuzzy" in e_cn.flags)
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
    return 0


def _read_tsv_map(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    out: dict[tuple[str, str], dict[str, str]] = {}
    with path.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            out[(row["ctx"], row["en"])] = row
    return out


def cmd_diff(args: argparse.Namespace) -> int:
    m_opus = _read_tsv_map(args.opus)
    m_neon = _read_tsv_map(args.neon)
    m_astra = _read_tsv_map(args.astra)
    all_keys = list(dict.fromkeys([*m_opus.keys(), *m_neon.keys(), *m_astra.keys()]))

    rows: list[dict[str, str]] = []
    agree = 0
    differ = 0
    for key in all_keys:
        ctx, en = key
        o = m_opus.get(key, {})
        n = m_neon.get(key, {})
        a = m_astra.get(key, {})
        tws = {o.get("zh_TW", "").strip(), n.get("zh_TW", "").strip(), a.get("zh_TW", "").strip()} - {""}
        cns = {o.get("zh_CN", "").strip(), n.get("zh_CN", "").strip(), a.get("zh_CN", "").strip()} - {""}
        is_same = len(tws) == 1 and len(cns) == 1
        if is_same:
            agree += 1
        else:
            differ += 1
        rows.append(
            {
                "status": "AGREE" if is_same else "DIFF",
                "ctx": ctx,
                "en": en,
                "opus_TW": o.get("zh_TW", ""),
                "neon_TW": n.get("zh_TW", ""),
                "astra_TW": a.get("zh_TW", ""),
                "opus_CN": o.get("zh_CN", ""),
                "neon_CN": n.get("zh_CN", ""),
                "astra_CN": a.get("zh_CN", ""),
                "zh_TW": next(iter(tws)) if len(tws) == 1 else "",
                "zh_CN": next(iter(cns)) if len(cns) == 1 else "",
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    cols = ["status", "ctx", "en", "opus_TW", "neon_TW", "astra_TW", "opus_CN", "neon_CN", "astra_CN", "zh_TW", "zh_CN"]
    with args.out.open("w", encoding="utf-8", newline="\n") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    print(f"[✓] 三模型比對完成：完全一致 {agree} 條、存在歧異 {differ} 條 → {args.out}")
    return 0


def cmd_merge(args: argparse.Namespace) -> int:
    tw_path = ROOT / "data" / "zh_TW.po"
    cn_path = ROOT / "data" / "zh_CN.po"
    tw_po = polib.pofile(str(tw_path))
    cn_po = polib.pofile(str(cn_path))
    tw_map = {(e.msgctxt or "", e.msgid): e for e in tw_po if not e.obsolete}
    cn_map = {(e.msgctxt or "", e.msgid): e for e in cn_po if not e.obsolete}

    updated_tw = 0
    updated_cn = 0
    for tsv in args.files:
        with tsv.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ctx = (row.get("ctx") or "").strip()
                en = unescape_tsv(row.get("en") or "")
                # 不 strip：拼接片段的前後空白是原文的一部分
                tw = unescape_tsv(row.get("zh_TW") or "")
                cn = unescape_tsv(row.get("zh_CN") or "")
                key = (ctx, en)
                if tw.strip() and key in tw_map:
                    e = tw_map[key]
                    if e.msgstr != tw or "fuzzy" in e.flags:
                        e.msgstr = tw
                        if "fuzzy" in e.flags:
                            e.flags.remove("fuzzy")
                        updated_tw += 1
                if cn.strip() and key in cn_map:
                    e = cn_map[key]
                    if e.msgstr != cn or "fuzzy" in e.flags:
                        e.msgstr = cn
                        if "fuzzy" in e.flags:
                            e.flags.remove("fuzzy")
                        updated_cn += 1

    for po, path in ((tw_po, tw_path), (cn_po, cn_path)):
        path.write_text(str(po).replace("\r\n", "\n").replace("\r", "\n"), encoding="utf-8", newline="\n")
    print(f"[✓] 已回寫譯文：zh_TW 更新 {updated_tw} 條，zh_CN 更新 {updated_cn} 條")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="多模型逐行翻譯批次匯出、歧異比對與合併工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_exp = sub.add_parser("export", help="匯出待翻譯條目批次 TSV")
    p_exp.add_argument("--batch-size", type=int, default=120)
    p_exp.add_argument("--out", type=Path, default=ROOT / "temp" / "batches")
    p_exp.add_argument("--all", action="store_true", help="包含已翻譯條目一起匯出（供全量校對）")
    p_exp.set_defaults(func=cmd_export)

    p_diff = sub.add_parser("diff", help="比對 Opus 5.5 / Neon / GPT-6.2 Astra 三份翻譯結果")
    p_diff.add_argument("--opus", type=Path, required=True)
    p_diff.add_argument("--neon", type=Path, required=True)
    p_diff.add_argument("--astra", type=Path, required=True)
    p_diff.add_argument("--out", type=Path, required=True)
    p_diff.set_defaults(func=cmd_diff)

    p_mrg = sub.add_parser("merge", help="將定案 TSV 回寫 data/zh_TW.po 與 data/zh_CN.po")
    p_mrg.add_argument("files", nargs="+", type=Path)
    p_mrg.set_defaults(func=cmd_merge)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
