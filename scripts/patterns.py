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
_WORD2 = re.compile(r"[A-Za-z]{2}|\d [A-Za-z]")  # translator.gd _word2_rx；「3 M」「2 H 05」這類單位也算要翻的字

TEXT, NUM, DROP = "text", "num", "drop"
_PLAYER_NAME_GROUP = {
    "Waiting for %s to be ready.": 1,
    "%s left the lobby. Press START again.": 1,
    "%s left the lobby.": 1,
    "%s %s starts the match when everybody is ready.": 2,
    "%s starts the match when everybody is ready.": 1,
    "Ask %s for it.": 1,
    "%s Try again, or ask %s.": 2,
    "%s paused the match": 1,
    "%s is starting it again": 1,
    "in this game: %s": 1,
    "%s left. Still hosting. %s": 1,
    "%s joined. Pick a map and they will come with you.": 1,
    "%s is loading the map ...": 1,
    "%s is in the match with you.": 1,
    "Joined %s. Waiting for them to pick a map ...": 1,
    "Connected to %s. Saying hello ...": 1,
    "Connecting to %s ...": 1,
    "Could not reach %s (%s)": 1,
    "no such command: %s   (/help)": 1,
    "%s left the match.": 1,
    "%s left the match": 1,
    "Could not reach %s.": 1,
    "Could not connect to %s": 1,
    "No answer from %s yet (%d s).": 1,
}
# HotkeysPage 的鍵名（HOTKEYS.text：CTRL+W、MOUSE 4、DOWN）照原樣，當詞條翻會變「倒地」或讓整句不套。
# 只認得出鍵名的形狀，避免「%s gets %s.」這類短模板套進一般英文句。
KEY_NAME_RX = (r"((?:CTRL\+)?(?:ALT\+)?(?:SHIFT\+)?(?:MOUSE \d+|KEYPAD (?:ENTER|\S)|PAGE (?:UP|DOWN)|F\d{1,2}|ESC|TAB|BACKSPACE"
               r"|ENTER|INSERT|DELETE|HOME|END|LEFT|UP|RIGHT|DOWN|SHIFT|CTRL|ALT|CMD|SPACE|CAPS|\S))")
_KEY_NAME_GROUP = {
    "%s is on %s.": 2,
    "  %s is on %s.": 2,
    "%s is on %s already.": 2,
    "%s is back on %s.": 2,
    "%s gets %s.": 2,
    "%s get %s.": 2,
    "No swap: %s cannot have %s.": 2,
    "%s: now click the command to put on it.": 1,
    "%s is %s. Click another command to put it there.": 1,
    "%s IS TAKEN": 1,
    "%s is the key of %s. Put %s on it?": 1,
    "DEFAULT: %s": 1,
}


# 只把會由 HotkeyWords 改寫的鍵做成槽位；不能把一般文章裡的 A、B 或方向詞當鍵名。
_HOTKEYS = {
    "Z steps your squad": "Z V", "X throws smoke": "X C G", "Press Q and E": "Q E",
    "Hold R and right": "R", "In the SANDBOX you pick": "SPACE", "REPLAYS on the main menu keeps": "SPACE",
    "If something breaks": "L", "FOUND A BUG? PRESS L": "L", "Press R in a match": "R",
    "R uses Steam": "R", "Steam starts recording": "R", "MAKE RALLY POINT  (R)": "R",
    "Building for %s before": "B", "%d held. Drag": "DELETE", "Select some men and press CREATE": "Shift+S",
    "PAUSE  SPACE      SPEED": "SPACE V",
    "R+RIGHT-CLICK": "R", "behind your vehicles: they reverse": "R",
}
_DIRECTION = r"(?:YOUR LEFT|YOUR RIGHT|THE MIDDLE|NORTH|SOUTH|EAST|WEST|(?:NORTH|SOUTH)-(?:EAST|WEST))"
_HOTKEY_PREFIXES = tuple(_HOTKEYS)
_SHORT_FORMATS = {"%s  %d M", "%s   %d M", "SQ %d   %s   %s", "SQ %d  %s", "%d OF %d%s", "%s  (%d v %d)", "%s · %d S"}
# 只在指定句型吃掉英文助動詞，不能把獨立的 IS、WAS 等鍵翻成空白。
_GRAMMAR = {
    "%s: %d of ours %s held at %s -- sending %s to cut them loose.": (3, "is|are"),
    "%s: %d of ours %s being walked back at %s -- sending %s after them.": (3, "is|are"),
    "The Neutral's lists are in -- %d more of ours %s named held by them.": (2, "is|are"),
    "%d of our men %s taken at %s.": (2, "was|were"),
    "%s: %d of our men %s taken.": (3, "was|were"),
    "%s on %s way up by lorry.": (2, "their|its"),
}


def _variants(po: polib.POFile):
    for e in po:
        if e.obsolete or "fuzzy" in e.flags or not e.msgstr or e.msgstr == e.msgid or "$" in e.msgstr:
            continue
        if e.msgctxt not in ("ui", "script") or e.msgid in ("%s left", "%s joined", "to %s"):
            continue
        yield e
        if e.msgid.startswith(_HOTKEY_PREFIXES):
            src, dst = e.msgid, e.msgstr
            keys = next(v for k, v in _HOTKEYS.items() if src.startswith(k))
            for i, key in enumerate(keys.split()):
                rx = re.compile(r"(?<![A-Za-z])" + re.escape(key) + r"(?![A-Za-z])")
                if rx.search(src) and len(rx.findall(src)) == len(rx.findall(dst)):
                    src, dst = (rx.sub("{KEY%d}" % i, s) for s in (src, dst))
            if src != e.msgid:
                yield polib.POEntry(msgctxt=e.msgctxt, msgid=src, msgstr=dst)
                if "comma and full stop" in src:
                    yield polib.POEntry(msgctxt=e.msgctxt, msgid=src.replace("comma and full stop", "{KEY1} and {KEY2}"),
                                        msgstr=re.sub("句點鍵|句号键", "{KEY2}", re.sub("逗號鍵|逗号键", "{KEY1}", dst)))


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


def expand(replace: str, m: re.Match, lookup, *, segment: bool = False, strict: bool = False) -> str | None:
    """套用 replace：$tN 查 lookup（dict 或函式；查不到用原文），$TN 查不到就整條不套（回傳 None），$N 原樣代入。
    segment（試切段落）或 strict（整串轉大寫那一趟）時，$tN 查不到又含英文單字（不是 W、F1 這種按鍵名）也整條不套。
    組號由大到小避免 $1 吃掉 $12。"""
    get = lookup if callable(lookup) else (lambda s: lookup.get(s, ""))
    out = replace
    for gi in range(m.re.groups, 0, -1):
        grp = m.group(gi) or ""
        if f"$t{gi}" in out:
            translated = get(grp)
            if grp and not translated and (segment or strict) and _WORD2.search(grp):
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
            key = bool(re.fullmatch(r"KEY\d+", name))
            if name in slots:
                toks.append(_Tok(kind=NUM if key else TEXT, rx=f"\\{slots[name]}", group=slots[name], sample="F8" if key else f"Q{name}", slot=name))
                continue
            groups += 1
            slots[name] = groups
            if key:
                toks.append(_Tok(kind=NUM, rx=r"([A-Za-z0-9+().,;/\[\]'\- ]{1,32})", group=groups, sample="F8", slot=name))
                continue
            toks.append(_Tok(kind=TEXT, rx="(.+?)", group=groups, sample=f"Q{name}", slot=name))
            continue
        width, prec, conv = m.group(2), m.group(3), m.group(4)
        if width == "*" or prec == "*":
            return None
        groups += 1
        pad = r"\s*" if width else ""
        prev = toks[-1].lit[-1:] if toks and not toks[-1].kind else ""
        if conv == "s":
            grammar = _GRAMMAR.get(msgid)
            if grammar and groups == grammar[0]:
                toks.append(_Tok(kind=DROP, rx="(" + grammar[1] + ")", group=groups, sample=grammar[1].split("|")[0]))
                continue
            if msgid == "%s OF %s" or (msgid == "+%s%s/H" and groups == 1):
                toks.append(_Tok(kind=NUM, rx=r"([\d,]+)", group=groups, sample="1,200"))
                continue
            # 多隊結算以七個空白分隔，各隊名稱本身也可能是 SQUAD 1。
            if msgid == "%s  %d of %d left":
                toks.append(_Tok(kind=TEXT, rx=r"(\S+(?: \S+)*)", group=groups, sample="BLUE"))
                continue
            if msgid == "GO %s":
                toks.append(_Tok(kind=NUM, rx="([ABC])", group=groups, sample="A"))
                continue
            if _KEY_NAME_GROUP.get(msgid) == groups:
                toks.append(_Tok(kind=NUM, rx=KEY_NAME_RX, group=groups, sample="CTRL+W"))
                continue
            if msgid in ("DOWN %s", "%s AND %s"):
                rest = f"(?: AND {_DIRECTION})?" if msgid == "DOWN %s" or groups == 2 else ""
                toks.append(_Tok(kind=TEXT, rx=f"({_DIRECTION}{rest})", group=groups, sample="YOUR LEFT" if groups == 1 else "YOUR RIGHT"))
                continue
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
                or msgid.startswith(("%s joined to watch: ", "Could not reach %s in ", "Could not connect to %s.", "Letting in %s", "Copied %s."))
                or msgid.startswith(("'S GAME", "'s game", "'s computer", "'s map"), pos)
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
            out.append(("$" if re.fullmatch(r"KEY\d+", name) else "$t") + str(slots[name]))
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


def godot_capitalize(s: str) -> str:
    """Godot 4.7 String.capitalize()：大小寫與數字交界、連字號、底線都拆成空白（AH-64 → Ah 64、MaxxPro → Maxx Pro）。"""
    def digit(c: str) -> bool:
        return "0" <= c <= "9"  # Godot is_digit 只認 ASCII

    out, start, n = [], 0, len(s)
    for i in range(1, n):
        p, c = s[i - 1], s[i]
        nl = i + 1 < n and s[i + 1].islower()
        if (p.islower() and c.isupper()) or ((p.isupper() or digit(p)) and c.isupper() and nl) \
                or (digit(p) and c.islower() and nl) or ((p.isupper() or p.islower()) and digit(c)):
            out.append(s[start:i])
            start = i
    out.append(s[start:])
    words = " ".join(out).lower().replace("_", " ").replace("-", " ").replace("\u2010", " ").replace("\u2011", " ").split()
    return " ".join(w[0].upper() + w[1:] for w in words)


def add_case_aliases(words: dict[str, str]) -> None:
    """遊戲常把字串 to_upper() 或 capitalize() 再畫：每條譯文登記全大寫原文的別名，再把 capitalize() 拆開的寫法
    （TOS-1A → Tos 1a）存成大寫鍵，執行期查不到時轉大寫就查得到（translator.gd _translate_text）。
    鍵可為 "ctx\\u0004msgid" 或平面 msgid；已有同名條目時不蓋過，Control 先查 ui 再查 script，所以 ui 別名不蓋過 script 的大寫條目。"""
    def cap_key(mid: str) -> str:
        # 前導空白、連續空白的片段（" IS IN"）capitalize 後會變成別的字串
        if "%" in mid or len(mid) > 40 or " ".join(mid.split()) != mid:
            return ""
        cap = godot_capitalize(mid).upper()
        return "" if cap == mid.upper() else cap  # 只差大小寫的，執行期轉大寫就查得到

    for alias in (str.upper, cap_key):
        for k, v in list(words.items()):
            ctx, sep, mid = k.rpartition("\u0004")
            new = alias(mid)
            if new and new != mid and not (not sep and "script\u0004" + new in words):
                words.setdefault(ctx + sep + new, v)


def auto_patterns(po: polib.POFile) -> list[Pattern]:
    """由 po 裡含佔位符、已翻譯的 ui／script 條目產生樣板，依字面長度由長到短排序（越具體越先試）。"""
    raw: list[tuple[int, str, list[_Tok], str, str]] = []
    seen: set[str] = set()
    for e in _variants(po):
        if not PH_RE.search(e.msgid):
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
            if letters == 0 or (has_text and (letters < 2 or len(lit.replace(" ", "")) < 3) and e.msgid not in _SHORT_FORMATS and e.msgid != "+%s%s/H"):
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
        self.upper = False  # translator.gd _upper：正在試整串轉大寫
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

    def resolve(self, src: str, exact: dict[str, str], depth: int = 0) -> str:
        """translator.gd _translate_any_case：原大小寫翻不到時整串轉大寫再試一次（聊天 ctx 的例外只在執行期）。"""
        out = self._resolve(src, exact, depth)
        up = src.upper()
        if out or self.upper or up == src:
            return out
        self.upper = True
        try:
            return self._resolve(up, exact, depth)
        finally:
            self.upper = False

    def _resolve(self, src: str, exact: dict[str, str], depth: int = 0, *, segment: bool = False) -> str:
        """與 translator.gd _translate_text 同步：精確查表（再查大寫）、單行段落切句、樣板（$tN／$TN 遞迴）、多行逐行查。"""
        hit = exact.get(src) or exact.get(src.upper(), "")
        if hit or depth > 2 or not src or skip_patterns(src):
            return hit
        # 先讓外層 battle time 樣板取出戰果列；分欄不算樣板巢狀，保留 SQUAD n 的查表深度。
        if depth <= 1 and src.endswith(" left") and " left       " in src:
            return "       ".join(self._resolve(team, exact, depth) or team for team in src.split("       "))
        if depth <= 1 and "\n" not in src and " " in src and (parts := self._sentences(src, exact)):
            return parts
        for i, m in self._matches(src):
            out = expand(self.pats[i].replace, m, lambda s: self.resolve(s, exact, depth + 1), segment=segment, strict=self.upper)
            if out:
                return out
        if depth <= 1 and " · " in src:
            sep = " · "
            fields = src.split(sep)
            changed = False
            for i, field in enumerate(fields):
                part = field.strip()
                if part and (v := self._resolve(part, exact, depth + 1)):
                    fields[i] = field.replace(part, v)
                    changed = True
                elif len(part) > 1 and WORD_RE.search(part):
                    break
            else:
                if changed:
                    return sep.join(fields)
        if depth == 0 and not self.upper and "\n" in src:
            lines = src.split("\n")
            done = [self._resolve(ln + "\n", exact, 1).removesuffix("\n") or self.resolve(ln, exact, 1) if ln else "" for ln in lines]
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
                t = self._resolve(seg, exact, 2, segment=True)
                core = seg.rstrip(" \t\n\r\f\v")
                if not t and core != seg and (t := self._resolve(core, exact, 2, segment=True)):
                    t += seg[len(core) :]
                lead = cuts[i] - len(src[: cuts[i]].rstrip(" \t\n\r\f\v"))
                borrowed = False
                if not t and lead >= 2 and (t := self._resolve(src[cuts[i] - lead : cuts[i]] + core, exact, 2, segment=True)):
                    t += seg[len(core) :]
                    borrowed = True
                if t:
                    best[j] = (best[i].rstrip(" \t\n\r\f\v") if borrowed else best[i]) + t
                    break
        return best.get(len(cuts) - 1, "")
