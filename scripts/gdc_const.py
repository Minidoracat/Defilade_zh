"""Godot 4.x GDScriptTokenizerBuffer (.gdc) 讀寫工具，與 mod/defilade_zh/patcher.gd 保持相同二進位規格。

顯示端翻譯：遊戲字串常數一條都不換。只在 token 流插入
- 繪製／量測呼叫的文字引數外包 `TranslationServer.translate(<引數>, "<ctx>")`；
- 切字函式開頭插入 `<參數> = TranslationServer.translate(<參數>, "<ctx>")`；
- 自繪換行函式內的 `split(" ")` 與串接 `" "` 改指追加的 `"\u200b"` 與 `""` 常數。
原有常數區 bytes 不變，只在尾端追加常數與識別字。
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import zstandard

VARIANT_NIL = 0
VARIANT_BOOL = 1
VARIANT_INT = 2
VARIANT_FLOAT = 3
VARIANT_STRING = 4
VARIANT_STRING_NAME = 21
VARIANT_NODE_PATH = 22
HEADER_FLAG_64 = 1

TK_IDENTIFIER = 2
TK_CONSTANT = 3
TK_EQUAL = 28
TK_FUNC = 60
TK_BRACKET_OPEN = 73
TK_BRACKET_CLOSE = 74
TK_BRACE_OPEN = 75
TK_BRACE_CLOSE = 76
TK_PAREN_OPEN = 77
TK_PAREN_CLOSE = 78
TK_COMMA = 79
TK_SEMICOLON = 80
TK_PERIOD = 81
TK_COLON = 84
_OPENERS = (TK_BRACKET_OPEN, TK_BRACE_OPEN, TK_PAREN_OPEN)
_CLOSERS = (TK_BRACKET_CLOSE, TK_BRACE_CLOSE, TK_PAREN_CLOSE)

# 文字引數位置：Font/CanvasItem 的 draw_string(…, pos, text, …) 與 Font.get_string_size(text, …)
SINK_CALLS: dict[str, int] = {
    "draw_string": 2, "draw_string_outline": 2, "get_string_size": 0,
    "draw_multiline_string": 2, "draw_multiline_string_outline": 2, "get_multiline_string_size": 0,
}


def _encode_string_variant(text: str) -> bytes:
    utf8 = text.encode("utf-8")
    pad = (4 - (len(utf8) % 4)) % 4
    return struct.pack("<II", VARIANT_STRING, len(utf8)) + utf8 + (b"\x00" * pad)


def _encode_identifier(name: str) -> bytes:
    return struct.pack("<I", len(name)) + b"".join(struct.pack("<I", ord(c) ^ 0xB6B6B6B6) for c in name)


def _mk(ttype: int, data: int = 0) -> int:
    return (ttype & 0x7F) | 0x80 | (data << 8)


def _skip_node_path(body: bytes, pos: int) -> int:
    if pos + 4 > len(body):
        raise ValueError("NODE_PATH 截斷")
    nc = struct.unpack_from("<I", body, pos)[0]
    pos += 4
    if nc & 0x80000000:
        nc &= 0x7FFFFFFF
        if pos + 8 > len(body):
            raise ValueError("NODE_PATH 新格式標頭截斷")
        sc, _flags = struct.unpack_from("<II", body, pos)
        pos += 8
        for _ in range(nc + sc):
            if pos + 4 > len(body):
                raise ValueError("NODE_PATH 字串長度截斷")
            slen = struct.unpack_from("<I", body, pos)[0]
            pos += 4
            pad = (4 - (slen % 4)) % 4
            pos += slen + pad
    else:
        pad = (4 - (nc % 4)) % 4
        pos += nc + pad
    if pos > len(body):
        raise ValueError("NODE_PATH 內容截斷")
    return pos


def _decompress_gdc(raw: bytes) -> tuple[int, bytes]:
    if len(raw) < 12 or raw[:4] != b"GDSC":
        raise ValueError("不是有效的 Godot 4 .gdc（缺少 GDSC 檔頭）")
    ver, dsize = struct.unpack_from("<II", raw, 4)
    payload = raw[12:]
    body = (
        zstandard.ZstdDecompressor().decompress(payload, max_output_size=dsize)
        if dsize > 0
        else payload
    )
    if len(body) < 16:
        raise ValueError(".gdc 主體長度異常")
    return ver, body


def _parse_identifiers(body: bytes) -> tuple[list[str], int, int, int, int]:
    id_cnt, const_cnt, line_cnt, tok_cnt = struct.unpack_from("<IIII", body, 0)
    pos = 16
    ids: list[str] = []
    for _ in range(id_cnt):
        if pos + 4 > len(body):
            raise ValueError("識別字區段截斷")
        id_len = struct.unpack_from("<I", body, pos)[0]
        pos += 4
        end = pos + id_len * 4
        if end > len(body):
            raise ValueError("識別字內容截斷")
        chars = [chr(struct.unpack_from("<I", body, pos + i * 4)[0] ^ 0xB6B6B6B6) for i in range(id_len)]
        ids.append("".join(chars))
        pos = end
    return ids, const_cnt, line_cnt, tok_cnt, pos


def _walk_constants(body: bytes, pos: int, const_cnt: int) -> tuple[list[str | None], int]:
    """回傳 (每個常數的字串值或 None, 常數區結束位置)。"""
    vals: list[str | None] = []
    for _ in range(const_cnt):
        header = struct.unpack_from("<I", body, pos)[0]
        pos += 4
        vtype = header & 0xFFFF
        flags = header >> 16
        val: str | None = None
        if vtype == VARIANT_NIL:
            pass
        elif vtype == VARIANT_BOOL:
            pos += 4
        elif vtype in (VARIANT_INT, VARIANT_FLOAT):
            pos += 8 if (flags & HEADER_FLAG_64) else 4
        elif vtype in (VARIANT_STRING, VARIANT_STRING_NAME):
            slen = struct.unpack_from("<I", body, pos)[0]
            pos += 4
            if vtype == VARIANT_STRING:
                val = body[pos : pos + slen].decode("utf-8", errors="replace")
            pos += slen + (4 - (slen % 4)) % 4
        elif vtype == VARIANT_NODE_PATH:
            pos = _skip_node_path(body, pos)
        else:
            raise ValueError(f"未支援的常數型別: {vtype}")
        vals.append(val)
    if pos > len(body):
        raise ValueError("常數區截斷")
    return vals, pos


def extract_string_constants(raw: bytes) -> list[str]:
    """抽出 .gdc 常數表內所有的 TYPE_STRING 字串。"""
    _, body = _decompress_gdc(raw)
    _, const_cnt, _, _, pos = _parse_identifiers(body)
    vals, _ = _walk_constants(body, pos, const_cnt)
    return [v for v in vals if v is not None]


@dataclass
class Gdc:
    ver: int
    ids: list[str]
    id_bytes: bytes
    consts: list[str | None]
    const_bytes: bytes
    lines: list[list[int]]  # [token 索引, 行號]
    cols: list[list[int]]  # [token 索引, 欄位（1 起算）]
    toks: list[list[int]]  # [type|0x80|data<<8, 行號]


def parse_gdc(raw: bytes) -> Gdc:
    ver, body = _decompress_gdc(raw)
    if ver != 101:
        raise ValueError(f"只支援 GDSC v101，這個檔是 v{ver}")
    ids, const_cnt, line_cnt, tok_cnt, cpos = _parse_identifiers(body)
    consts, tpos = _walk_constants(body, cpos, const_cnt)
    tail = body[tpos:]
    if len(tail) != line_cnt * 16 + tok_cnt * 8:
        raise ValueError("token 區段長度與標頭不符（不是每個 token 8 bytes）")
    lines = [list(struct.unpack_from("<II", tail, i * 8)) for i in range(line_cnt)]
    cols = [list(struct.unpack_from("<II", tail, (line_cnt + i) * 8)) for i in range(line_cnt)]
    base = line_cnt * 16
    toks = [list(struct.unpack_from("<II", tail, base + i * 8)) for i in range(tok_cnt)]
    return Gdc(ver, ids, body[16:cpos], consts, body[cpos:tpos], lines, cols, toks)


def serialize_gdc(g: Gdc) -> bytes:
    head = struct.pack("<IIII", len(g.ids), len(g.consts), len(g.lines), len(g.toks))
    tail = b"".join(struct.pack("<II", *e) for e in g.lines)
    tail += b"".join(struct.pack("<II", *e) for e in g.cols)
    tail += b"".join(struct.pack("<II", *t) for t in g.toks)
    body = head + g.id_bytes + g.const_bytes + tail
    return b"GDSC" + struct.pack("<II", g.ver, len(body)) + zstandard.ZstdCompressor().compress(body)


def _ident(g: Gdc, name: str) -> int:
    if name in g.ids:
        return g.ids.index(name)
    g.ids.append(name)
    g.id_bytes += _encode_identifier(name)
    return len(g.ids) - 1


def _const(g: Gdc, text: str) -> int:
    g.consts.append(text)
    g.const_bytes += _encode_string_variant(text)
    return len(g.consts) - 1


def _ttype(t: list[int]) -> int:
    return t[0] & 0x7F


def _tdata(t: list[int]) -> int:
    return t[0] >> 8


def _func_ranges(g: Gdc, fn_ids: set[int]) -> list[tuple[int, int]]:
    """具名函式（func 後接識別字）的 token 範圍 [func, 結束)：到下一個欄位不大於 func 那行的行首 token 為止。"""
    toks = g.toks
    out: list[tuple[int, int]] = []
    for i in range(len(toks) - 1):
        if _ttype(toks[i]) != TK_FUNC or _ttype(toks[i + 1]) != TK_IDENTIFIER or _tdata(toks[i + 1]) not in fn_ids:
            continue
        k = -1
        for j, (ti, _) in enumerate(g.cols):
            if ti > i:
                break
            k = j
        c0 = g.cols[k][1] if k >= 0 else 1
        end = next((ti for ti, c in g.cols[k + 1 :] if ti > i and c <= c0), len(toks))
        out.append((i, end))
    return out


def _redirect_wrap_splits(g: Gdc, wrap_funcs: list[str]) -> int:
    """把指定函式本體內 split(" ") 的引數改指 "\u200b"、其餘 " " 改指 ""。回傳改了幾個 token。"""
    if "split" not in g.ids:
        return 0
    split_id = g.ids.index("split")
    target_ids = {g.ids.index(fn) for fn in wrap_funcs if fn in g.ids}
    space_idxs = {i for i, v in enumerate(g.consts) if v == " "}
    if not target_ids or not space_idxs:
        return 0
    split_toks: list[int] = []
    join_toks: list[int] = []
    toks = g.toks
    for start, end in _func_ranges(g, target_ids):
        for i in range(start, end):
            t = toks[i]
            if _ttype(t) != TK_CONSTANT or _tdata(t) not in space_idxs:
                continue
            is_split_arg = (
                i >= 2
                and _ttype(toks[i - 1]) == TK_PAREN_OPEN
                and _ttype(toks[i - 2]) == TK_IDENTIFIER
                and _tdata(toks[i - 2]) == split_id
            )
            (split_toks if is_split_arg else join_toks).append(i)
    if not split_toks:
        return 0
    zws = _const(g, "\u200b")
    empty = next((i for i, v in enumerate(g.consts) if v == ""), None)
    if empty is None:
        empty = _const(g, "")
    for i in split_toks:
        toks[i][0] = (toks[i][0] & 0xFF) | (zws << 8)
    for i in join_toks:
        toks[i][0] = (toks[i][0] & 0xFF) | (empty << 8)
    return len(split_toks) + len(join_toks)


def split_space_funcs(g: Gdc) -> list[str]:
    """列出本體含 split(" ") 的具名函式：自繪換行的候選，遊戲更新多出來的要考慮掛 #w（只供分析，patcher.gd 不需要）。"""
    if "split" not in g.ids or " " not in g.consts:
        return []
    split_id = g.ids.index("split")
    space_idxs = {i for i, v in enumerate(g.consts) if v == " "}
    toks = g.toks
    fn_ids = {
        _tdata(toks[i + 1])
        for i in range(len(toks) - 1)
        if _ttype(toks[i]) == TK_FUNC and _ttype(toks[i + 1]) == TK_IDENTIFIER
    }
    out: set[str] = set()
    for start, end in _func_ranges(g, fn_ids):
        for i in range(max(start, 2), end):
            if (
                _ttype(toks[i]) == TK_CONSTANT
                and _tdata(toks[i]) in space_idxs
                and _ttype(toks[i - 1]) == TK_PAREN_OPEN
                and _ttype(toks[i - 2]) == TK_IDENTIFIER
                and _tdata(toks[i - 2]) == split_id
            ):
                out.add(g.ids[_tdata(toks[start + 1])])
                break
    return sorted(out)


def _match_close(toks: list[list[int]], open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(toks)):
        tt = _ttype(toks[i])
        if tt in _OPENERS:
            depth += 1
        elif tt in _CLOSERS:
            depth -= 1
            if depth == 0:
                return i
    return -1


def find_call_spans(g: Gdc, calls: dict[str, int]) -> list[tuple[int, int]]:
    """找出 calls 指定的呼叫與文字引數範圍 [起, 迄)。引數內含 lambda（FUNC）就跳過。"""
    want = {g.ids.index(n): k for n, k in calls.items() if n in g.ids}
    spans: list[tuple[int, int]] = []
    toks = g.toks
    for i in range(1, len(toks) - 1):
        t = toks[i]
        if _ttype(t) != TK_IDENTIFIER or _tdata(t) not in want:
            continue
        if _ttype(toks[i + 1]) != TK_PAREN_OPEN or _ttype(toks[i - 1]) == TK_FUNC:
            continue
        close = _match_close(toks, i + 1)
        if close < 0:
            continue
        args: list[tuple[int, int]] = []
        start = i + 2
        depth = 0
        for j in range(i + 2, close + 1):
            tt = _ttype(toks[j])
            if j == close or (depth == 0 and tt == TK_COMMA):
                args.append((start, j))
                start = j + 1
            elif tt in _OPENERS:
                depth += 1
            elif tt in _CLOSERS:
                depth -= 1
        k = want[_tdata(t)]
        if k >= len(args):
            continue
        s, e = args[k]
        if s >= e or any(_ttype(toks[j]) == TK_FUNC for j in range(s, e)):
            continue
        if g.ids[_tdata(t)] == "add_text":
            # 系統列與玩家原話同為 add_text(text)，只翻前一句是 push_color(HINT_COLOUR) 的系統列及固定標籤。
            system = (i >= 6 and _ttype(toks[s]) == TK_IDENTIFIER and g.ids[_tdata(toks[s])] == "text"
                      and _ttype(toks[i - 6]) == TK_IDENTIFIER and g.ids[_tdata(toks[i - 6])] == "push_color"
                      and _ttype(toks[i - 4]) == TK_IDENTIFIER and g.ids[_tdata(toks[i - 4])] == "HINT_COLOUR")
            if e != s + 1 or (_ttype(toks[s]) != TK_CONSTANT and not system):
                continue
        if g.ids[_tdata(t)] == "append" and not (
            i >= 3 and _ttype(toks[i - 1]) == TK_PERIOD and _ttype(toks[i - 2]) == TK_IDENTIFIER
            and g.ids[_tdata(toks[i - 2])] == "_news"
        ):
            continue  # 只有前線的字幕佇列是字串；其他陣列是卡片或座標。
        spans.append((s, e))
    return spans


def _hook_param_ok(g: Gdc, open_idx: int, close: int, p_id: int) -> bool | None:
    """參數直接在 open_idx 的括號內（前一個 token 是 ( 或 ,）。找不到回 None；
    標了 String／StringName 以外的型別（含 := 推斷）回 False：掛上翻譯會編譯失敗。與 patcher.gd 的 _hook_param_ok 一致。"""
    toks = g.toks
    depth = 0
    for j in range(open_idx + 1, close):
        tt = _ttype(toks[j])
        if tt in _OPENERS:
            depth += 1
        elif tt in _CLOSERS:
            depth -= 1
        elif (
            depth == 0
            and tt == TK_IDENTIFIER
            and _tdata(toks[j]) == p_id
            and _ttype(toks[j - 1]) in (TK_PAREN_OPEN, TK_COMMA)
        ):
            if _ttype(toks[j + 1]) != TK_COLON:
                return True
            ty = toks[j + 2]
            return (
                _ttype(ty) == TK_IDENTIFIER
                and g.ids[_tdata(ty)] in ("String", "StringName")
                and _ttype(toks[j + 3]) in (TK_COMMA, TK_PAREN_CLOSE, TK_EQUAL)
            )
    return None


def find_hook_points(g: Gdc, hooks: list[tuple[str, str, str]]) -> tuple[list[tuple[int, int, str]], list[str]]:
    """找函式本體第一個 token。回傳 ([(K, 參數識別字索引, ctx 後綴)], 略過原因)。"""
    points: list[tuple[int, int, str]] = []
    skipped: list[str] = []
    toks = g.toks
    for fn, param, suffix in hooks:
        if fn not in g.ids or param not in g.ids:
            skipped.append(f"{fn}: 找不到函式或參數 {param}")
            continue
        fn_id, p_id = g.ids.index(fn), g.ids.index(param)
        found = 0
        for i in range(len(toks) - 2):
            if not (
                _ttype(toks[i]) == TK_FUNC
                and _ttype(toks[i + 1]) == TK_IDENTIFIER
                and _tdata(toks[i + 1]) == fn_id
                and _ttype(toks[i + 2]) == TK_PAREN_OPEN
            ):
                continue
            close = _match_close(toks, i + 2)
            param_ok = _hook_param_ok(g, i + 2, close, p_id) if close >= 0 else None
            colon = -1
            depth = 0
            for j in range(close + 1, len(toks)):
                tt = _ttype(toks[j])
                if tt in _OPENERS:
                    depth += 1
                elif tt in _CLOSERS:
                    depth -= 1
                elif depth == 0 and tt == TK_COLON:
                    colon = j
                    break
            if close < 0 or param_ok is None or colon < 0:
                skipped.append(f"{fn}: 參數或本體起點不符（token {i}）")
                continue
            if not param_ok:
                skipped.append(f"{fn}: 參數 {param} 的型別不是 String，掛上翻譯會編譯失敗")
                continue
            if suffix == "#kind" and ("kind" not in g.ids or not _hook_param_ok(g, i + 2, close, g.ids.index("kind"))):
                skipped.append(f"{fn}: 沒有可用的 kind 語境參數")
                continue
            points.append((colon + 1, p_id, suffix))
            found += 1
        if not found and not any(s.startswith(f"{fn}:") for s in skipped):
            skipped.append(f"{fn}: 沒有這個函式定義")
    return points, skipped


def patch_gdc_bytes(
    raw: bytes,
    ctx: str = "",
    calls: dict[str, int] | None = None,
    hooks: list[tuple[str, str, str]] | None = None,
    wrap_funcs: list[str] | None = None,
) -> tuple[bytes, int]:
    """修補單一 .gdc。回傳 (新位元組, 改動處數)；沒有改動時回傳原 bytes 與 0。

    換行函式的切字重導向只做在 #w 掛鉤找得到的函式：掛鉤對不上（遊戲更新改了參數）時整個函式留原樣。
    """
    g = parse_gdc(raw)
    wrap_ok = [h[0] for h in hooks or [] if h[2] == "#w" and h[0] in (wrap_funcs or []) and find_hook_points(g, [h])[0]]
    changed = _redirect_wrap_splits(g, wrap_ok) if wrap_ok else 0
    spans = find_call_spans(g, calls) if calls else []
    points, _ = find_hook_points(g, hooks) if hooks else ([], [])
    if not spans and not points:
        return (serialize_gdc(g), changed) if changed else (raw, 0)

    ts = _ident(g, "TranslationServer")
    tr = _ident(g, "translate")
    ctx_const = _const(g, ctx)
    hook_at: dict[int, tuple[int, int]] = {}
    for k, p_id, suffix in points:
        if suffix == "#kind":
            hook_at[k] = (p_id, _mk(TK_IDENTIFIER, g.ids.index("kind")))
        else:
            hook_at[k] = (p_id, _mk(TK_CONSTANT, _const(g, ctx + suffix) if suffix else ctx_const))
    opens: dict[int, int] = {}
    closes: dict[int, int] = {}
    for s, e in spans:
        opens[s] = opens.get(s, 0) + 1
        closes[e] = closes.get(e, 0) + 1

    toks = g.toks
    n = len(toks)
    out: list[list[int]] = []
    newidx = [0] * (n + 1)
    for i in range(n + 1):
        if i in closes:
            ln = toks[i - 1][1]
            for _ in range(closes[i]):
                out += [[_mk(TK_COMMA), ln], [_mk(TK_CONSTANT, ctx_const), ln], [_mk(TK_PAREN_CLOSE), ln]]
        newidx[i] = len(out)  # 行首登記落在插入的第一個 token
        if i == n:
            break
        ln = toks[i][1]
        if i in hook_at:
            # 與原本第一個敘述同一行、以分號隔開，不新增行表登記
            p_id, context_token = hook_at[i]
            out += [
                [_mk(TK_IDENTIFIER, p_id), ln], [_mk(TK_EQUAL), ln],
                [_mk(TK_IDENTIFIER, ts), ln], [_mk(TK_PERIOD), ln], [_mk(TK_IDENTIFIER, tr), ln],
                [_mk(TK_PAREN_OPEN), ln], [_mk(TK_IDENTIFIER, p_id), ln], [_mk(TK_COMMA), ln],
                [context_token, ln], [_mk(TK_PAREN_CLOSE), ln], [_mk(TK_SEMICOLON), ln],
            ]
        for _ in range(opens.get(i, 0)):
            out += [[_mk(TK_IDENTIFIER, ts), ln], [_mk(TK_PERIOD), ln], [_mk(TK_IDENTIFIER, tr), ln], [_mk(TK_PAREN_OPEN), ln]]
        out.append(toks[i])

    for tbl in (g.lines, g.cols):
        for e in tbl:
            e[0] = newidx[e[0]]
    g.toks = out
    return serialize_gdc(g), changed + len(spans) + len(points)


def scan_sink_files(dump_dir: Path, calls: dict[str, int] = SINK_CALLS) -> list[str]:
    """列出傾印目錄裡含 calls 繪製／量測呼叫（有可包的文字引數）的 .gdc 相對路徑。"""
    out: list[str] = []
    for p in sorted(dump_dir.rglob("*.gdc")):
        raw = p.read_bytes()
        try:
            g = parse_gdc(raw)
        except ValueError:
            continue
        if any(n in g.ids for n in calls) and find_call_spans(g, calls):
            out.append(p.relative_to(dump_dir).as_posix())
    return out
