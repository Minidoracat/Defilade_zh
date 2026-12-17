"""執行期樣板：手寫的 data/patterns.json 加上由 po 模板自動產生的樣板。

只在顯示端翻譯，遊戲先用英文模板組好字串才畫出來，執行期拿到的是「3 TYRES BLOWN」這種成品，
所以每條含佔位符的譯文都要轉成樣板。比對順序與 mod/defilade_zh/translator.gd 相同：
從字串裡的英文單字找候選（key 索引）再加上沒有 key 的樣板，依清單順序取第一個命中的。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from dataclasses import replace as dc_replace

import polib

# 與 verify.PRINTF_RE／BRACE_RE 相同的 Godot 格式語法
PH_RE = re.compile(r"%%|%([-+0]*)(\d+|\*)?(?:\.(\d+|\*))?([scdoxXfv])|\{([a-zA-Z0-9_]+)\}")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z']*")  # translator.gd _word_rx
CJK_RE = re.compile("[\u2e80-\u9fff\uff00-\uffef\u200b]")  # translator.gd _cjk_rx
SEG_RE = re.compile(r"[.!?;:][ \t\n\r\f\v]+")  # translator.gd _seg_rx
_LETTER = re.compile(r"[A-Za-z]")

TEXT, NUM, DROP = "text", "num", "drop"
_PLAYER_NAME_GROUP = {
    "Waiting for %s to be ready.": 1,
    "%s left the lobby. Press START again.": 1,
    "%s starts the match when everybody is ready.": 1,
    "Ask %s for it.": 1,
    "%s Try again, or ask %s.": 2,
}


@dataclass
class _Tok:
    lit: str = ""
    kind: str = ""  # "" 表示字面文字
    rx: str = ""
    group: int = 0  # 擷取組；重複的 {SLOT} 指向第一次出現的組
    sample: str = ""
    slot: str = ""  # {SLOT} 的名稱；% 佔位符為空


@dataclass
class Pattern:
    regex: str
    replace: str
    key: str = ""
    prefix: str = ""
    contains: str = ""
    src: str = ""  # 產生樣板的 msgid（只供 verify 合成測資）
    mid: int = -1  # 手寫樣板在 data/patterns.json 的索引
    sample: str = ""
    compiled: re.Pattern = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.compiled = re.compile(self.regex)

    def bundle(self) -> dict:
        return {"regex": self.regex, "replace": self.replace, "key": self.key, "prefix": self.prefix, "contains": self.contains}


def skip_patterns(src: str) -> bool:
    """translator.gd 同步：含 U+200B（換行處理過的字串），或含中文而沒有英文單字時不試樣板（中文玩家名＋英文模板照試）。"""
    return "\u200b" in src or (CJK_RE.search(src) is not None and WORD_RE.search(src) is None)


def expand(replace: str, m: re.Match, lookup, *, segment: bool = False) -> str | None:
    """套用 replace：$tN 查 lookup（dict 或函式；查不到用原文），$TN 查不到就整條不套（回傳 None），$N 原樣代入。
    組號由大到小避免 $1 吃掉 $12。"""
    get = lookup if callable(lookup) else (lambda s: lookup.get(s, ""))
    out = replace
    for gi in range(m.re.groups, 0, -1):
        grp = m.group(gi) or ""
        if f"$t{gi}" in out:
            translated = get(grp)
            if segment and grp and not translated:
                return None
            out = out.replace(f"$t{gi}", translated or grp)
        if f"$T{gi}" in out:
            v = get(grp)
            if not v:
                return None
            out = out.replace(f"$T{gi}", v)
        out = out.replace(f"${gi}", grp)
    return out


def _tokenize(msgid: str, frag: bool = False) -> tuple[list[_Tok], int] | None:
    """frag=True：字母緊接的 %s 當成以非字母開頭的內容片段（「TRENCH 45 M%s」接「  UNDER A ROAD」），而不是複數字尾。"""
    toks: list[_Tok] = []
    slots: dict[str, int] = {}
    groups = 0
    pos = 0
    for m in PH_RE.finditer(msgid):
        if m.start() > pos:
            toks.append(_Tok(lit=msgid[pos : m.start()]))
        pos = m.end()
        whole = m.group(0)
        if whole == "%%":
            toks.append(_Tok(lit="%"))
            continue
        name = m.group(5)
        if name is not None:
            if name in slots:
                toks.append(_Tok(kind=TEXT, rx=f"\\{slots[name]}", group=slots[name], sample=f"Q{name}", slot=name))
                continue
            groups += 1
            slots[name] = groups
            toks.append(_Tok(kind=TEXT, rx="(.+?)", group=groups, sample=f"Q{name}", slot=name))
            continue
        width, prec, conv = m.group(2), m.group(3), m.group(4)
        if width == "*" or prec == "*":
            return None
        groups += 1
        pad = r"\s*" if width else ""
        prev = toks[-1].lit[-1:] if toks and not toks[-1].kind else ""
        if conv == "s":
            # 相鄰的 %s%s 是連續片段；把第一段當英文複數會吞掉第二段開頭的字母。
            if _LETTER.fullmatch(prev or "_") and not msgid.startswith("%s", pos):
                if frag:
                    toks.append(_Tok(kind=TEXT, rx=r"(\W.*?)", group=groups, sample=" QX"))
                else:
                    # 「TYRE%s」「LORR%s」：%s 是英文複數字尾（S、IES、Y），譯文不需要
                    toks.append(_Tok(kind=DROP, rx="([A-Za-z]{0,3})", group=groups, sample="s"))
            elif (
                prev == "="
                or _PLAYER_NAME_GROUP.get(msgid) == groups
                or msgid.startswith(("'S GAME", "'s game", "'s computer"), pos)
            ):
                # BBCode 屬性值和玩家名稱原樣保留，不當成遊戲詞彙再翻。
                toks.append(_Tok(kind=NUM, rx="(.+?)", group=groups, sample="#abc" if prev == "=" else "Player"))
            else:
                # 片段可能是空字串（「%s」接在句尾、狀態沒有附註時）
                toks.append(_Tok(kind=TEXT, rx=f"{pad}(.*?){pad}", group=groups, sample="QX"))
        elif conv in "do":
            toks.append(_Tok(kind=NUM, rx=f"{pad}([-+]?\\d+)", group=groups, sample="7"))
        elif conv in "xX":
            toks.append(_Tok(kind=NUM, rx=f"{pad}([0-9a-fA-F]+)", group=groups, sample="7"))
        elif conv == "f":
            p = int(prec) if prec is not None else 6
            num = f"\\d+\\.\\d{{{p}}}" if p else "\\d+"
            toks.append(_Tok(kind=NUM, rx=f"{pad}([-+]?{num})", group=groups, sample="1." + "5" * p if p else "2"))
        elif conv == "c":
            toks.append(_Tok(kind=NUM, rx="(.)", group=groups, sample="q"))
        else:  # v：向量，原樣保留
            toks.append(_Tok(kind=NUM, rx="(.+?)", group=groups, sample="(1, 2)"))
    if pos < len(msgid):
        toks.append(_Tok(lit=msgid[pos:]))
    return toks, groups


def _key_words(toks: list[_Tok]) -> list[str]:
    """字面文字裡、在執行期字串中必定成為完整單字的英文字（左右不是文字型佔位符）。"""
    out: list[str] = []
    for i, t in enumerate(toks):
        if t.kind:
            continue
        prev_kind = toks[i - 1].kind if i > 0 else ""
        next_kind = toks[i + 1].kind if i + 1 < len(toks) else ""
        for m in WORD_RE.finditer(t.lit):
            left_ok = (m.start() > 0 and t.lit[m.start() - 1] != "'") or (m.start() == 0 and prev_kind in ("", NUM))
            right_ok = m.end() < len(t.lit) or next_kind in ("", NUM)
            if left_ok and right_ok:
                out.append(m.group(0))
    return out


def _replacement(msgstr: str, toks: list[_Tok]) -> str | None:
    """msgstr 裡第 k 個 % 佔位符對應 msgid 第 k 個；{SLOT} 依名稱對應。文字組用 $tN 再翻一次，數字組用 $N。"""
    pct = [t for t in toks if t.kind and not t.slot]
    slots = {t.slot: t.group for t in toks if t.slot}
    out: list[str] = []
    pos = 0
    k = 0
    for m in PH_RE.finditer(msgstr):
        out.append(msgstr[pos : m.start()])
        pos = m.end()
        if m.group(0) == "%%":
            out.append("%")
            continue
        name = m.group(5)
        if name is not None:
            if name not in slots:
                return None
            out.append(f"$t{slots[name]}")
            continue
        if k >= len(pct):
            return None
        t = pct[k]
        k += 1
        if t.kind == DROP:
            # 「條輪胎%s 爆胎」：拿掉字尾後夾在兩個中文字之間的空白也一起拿掉
            before, after = "".join(out)[-1:], msgstr[pos + 1 : pos + 2]
            if before and after and msgstr[pos : pos + 1] == " " and CJK_RE.match(before) and CJK_RE.match(after):
                pos += 1
            continue
        out.append(f"$t{t.group}" if t.kind == TEXT else f"${t.group}")
    out.append(msgstr[pos:])
    if k != len(pct):
        return None
    return "".join(out)


def add_aar_aliases(words: dict[str, str], source: str = "", target: str = "") -> None:
    """戰報把標題改成句首大寫、敘述改成小寫；只對完整片語建別名，避免翻到同名玩家。"""
    for plan in ("PROBE", "RAID", "ASSAULT", "ARMOUR", "AIRBORNE", "COMBINED"):
        name = words.get(source + plan)
        if not name:
            continue
        for state in ("GOES", "OVER", "CALLED OFF"):
            template = words.get(source + "%s " + state)
            if not template:
                continue
            text = template.replace("%s", name)
            words.setdefault(target + f"{plan} {state}".capitalize(), text)
            if state != "GOES":
                words.setdefault(target + f"The {plan.lower()} is {state.lower()}", text)


def auto_patterns(po: polib.POFile) -> list[Pattern]:
    """由 po 裡含佔位符、已翻譯的 ui／script 條目產生樣板，依字面長度由長到短排序（越具體越先試）。"""
    raw: list[tuple[int, str, list[_Tok], str, str]] = []
    seen: set[str] = set()
    for e in po:
        if e.obsolete or "fuzzy" in e.flags or not e.msgstr or e.msgstr == e.msgid or "$" in e.msgstr:
            continue
        if (e.msgctxt or "") not in ("ui", "script") or not PH_RE.search(e.msgid):
            continue
        for frag in (False, True):
            parsed = _tokenize(e.msgid, frag)
            if parsed is None:
                break
            toks, groups = parsed
            if frag and not any(t.rx == r"(\W.*?)" for t in toks):
                break
            if groups == 0:
                break
            lit = "".join(t.lit for t in toks if not t.kind)
            letters = len(_LETTER.findall(lit))
            has_text = any(t.kind == TEXT for t in toks)
            # 只有文字型佔位符而字面太短（「%s.」「{NAME}!」）會吃掉任何字串：跳過
            if letters == 0 or (has_text and (letters < 2 or len(lit.replace(" ", "")) < 3)):
                break
            repl = _replacement(e.msgstr, toks)
            if repl is None:
                continue
            rx = "^" + "".join(t.rx if t.kind else re.escape(t.lit) for t in toks) + "$"
            if rx in seen:
                continue
            seen.add(rx)
            raw.append((len(lit), rx, toks, repl, e.msgid))

    df = Counter(w for r in raw for w in set(_key_words(r[2])))
    out: list[Pattern] = []
    upper: list[tuple[str, list[_Tok], str]] = []
    # 字面長度相同時，先匹配文字插槽較少的樣板；額外的 %s 可以吃空字串。
    for _, rx, toks, repl, msgid in sorted(raw, key=lambda r: (-r[0], sum(t.kind == TEXT for t in r[2]), r[4])):
        words = _key_words(toks)
        key = min(words, key=lambda w: (df[w], -len(w))) if words else ""
        sample = "".join(t.sample if t.kind else t.lit for t in toks)
        out.append(Pattern(regex=rx, replace=repl, key=key, src=msgid, sample=sample))
        up = [t if t.kind else dc_replace(t, lit=t.lit.upper()) for t in toks]
        urx = "^" + "".join(t.rx if t.kind else re.escape(t.lit) for t in up) + "$"
        if urx not in seen:
            seen.add(urx)
            upper.append((urx, up, repl))
    # 遊戲常把整句 to_upper() 再畫（勝負橫幅的理由、戰報）：字面轉大寫的樣板排在全部原樣板之後，原樣板都沒中才試
    udf = Counter(w for r in upper for w in set(_key_words(r[1])))
    for urx, up, repl in upper:
        words = _key_words(up)
        out.append(Pattern(regex=urx, replace=repl, key=min(words, key=lambda w: (udf[w], -len(w))) if words else ""))
    return out


def manual_patterns(raw: list[dict], lang: str) -> list[Pattern]:
    return [
        Pattern(
            regex=item["regex"],
            replace=item[f"replace_{lang}"],
            key=item.get("key", ""),
            prefix=item.get("prefix", ""),
            contains=item.get("contains", ""),
            mid=i,
        )
        for i, item in enumerate(raw)
        if item.get(f"replace_{lang}")
    ]


def runtime_patterns(raw: list[dict], lang: str, po: polib.POFile) -> list[Pattern]:
    """執行期的樣板順序：手寫、自動，最後是標了 "last" 的手寫通用樣板（只在具體模板都沒中時才試）。"""
    man = manual_patterns(raw, lang)
    return [p for p in man if not raw[p.mid].get("last")] + auto_patterns(po) + [p for p in man if raw[p.mid].get("last")]


class PatternSet:
    """translator.gd 樣板比對的 Python 版（verify 用來確認每條樣板第一個命中的就是自己）。"""

    def __init__(self, pats: list[Pattern]) -> None:
        self.pats = pats
        self.by_key: dict[str, list[int]] = {}
        self.rest: list[int] = []
        for i, p in enumerate(pats):
            (self.by_key.setdefault(p.key, []) if p.key else self.rest).append(i)

    def _matches(self, src: str):
        """依執行期順序產生 (樣板索引, 比對結果)。"""
        if skip_patterns(src):
            return
        idx = set(self.rest)
        for w in WORD_RE.findall(src):
            idx.update(self.by_key.get(w, ()))
        for i in sorted(idx):
            p = self.pats[i]
            if p.prefix and not src.startswith(p.prefix):
                continue
            if p.contains and p.contains not in src:
                continue
            m = p.compiled.search(src)
            if m:
                yield i, m

    def first_hit(self, src: str, exact: dict[str, str] | None = None) -> int | None:
        """第一個命中的樣板；給 exact 時和執行期一樣跳過 $TN 查不到譯文的樣板。"""
        for i, m in self._matches(src):
            if exact is None or expand(self.pats[i].replace, m, lambda s: self.resolve(s, exact, 1)):
                return i
        return None

    def resolve(self, src: str, exact: dict[str, str], depth: int = 0, *, segment: bool = False) -> str:
        """與 translator.gd 同步：精確查表、單行段落切句、樣板（$tN／$TN 遞迴）、多行逐行查。"""
        hit = exact.get(src, "")
        if hit or depth > 2 or not src or skip_patterns(src):
            return hit
        if depth <= 1 and "\n" not in src and " " in src and (parts := self._sentences(src, exact)):
            return parts
        for i, m in self._matches(src):
            out = expand(self.pats[i].replace, m, lambda s: self.resolve(s, exact, depth + 1), segment=segment)
            if out:
                return out
        if depth == 0 and "\n" in src:
            lines = src.split("\n")
            done = [self.resolve(ln + "\n", exact, 1).removesuffix("\n") or self.resolve(ln, exact, 1) if ln else "" for ln in lines]
            return "\n".join(d or ln for d, ln in zip(done, lines)) if any(done) else ""
        return ""

    def _sentences(self, src: str, exact: dict[str, str]) -> str:
        cuts = [0] + [m.end() for m in SEG_RE.finditer(src)]
        if cuts[-1] != len(src):
            cuts.append(len(src))
        if len(cuts) < 3:
            return ""
        best = {0: ""}
        for j in range(1, len(cuts)):
            for i in range(j - 1, -1, -1):
                if i not in best or (i == 0 and j == len(cuts) - 1):
                    continue
                seg = src[cuts[i] : cuts[j]]
                t = self.resolve(seg, exact, 2, segment=True)
                core = seg.rstrip(" \t\n\r\f\v")
                if not t and core != seg and (t := self.resolve(core, exact, 2, segment=True)):
                    t += seg[len(core) :]
                if t:
                    best[j] = best[i] + t
                    break
        return best.get(len(cuts) - 1, "")
