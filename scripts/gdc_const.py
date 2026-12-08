"""Godot 4.x GDScriptTokenizerBuffer (.gdc) 常數表精準讀寫工具。

僅讀取與替換常數區內的 TYPE_STRING (4) 項目，絕不碰識別字、STRING_NAME (21)
或位元組碼 Token 區段。與 mod/defilade_zh/patcher.gd 保持相同二進位規格。
"""
from __future__ import annotations

import struct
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
TK_FUNC = 60
TK_PAREN_OPEN = 77


def _encode_string_variant(text: str) -> bytes:
    utf8 = text.encode("utf-8")
    pad = (4 - (len(utf8) % 4)) % 4
    return struct.pack("<II", VARIANT_STRING, len(utf8)) + utf8 + (b"\x00" * pad)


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


def extract_string_constants(raw: bytes) -> list[str]:
    """抽出 .gdc 常數表內所有的 TYPE_STRING 字串。"""
    _, body = _decompress_gdc(raw)
    _, const_cnt, _, _, pos = _parse_identifiers(body)
    strings: list[str] = []

    for _ in range(const_cnt):
        header = struct.unpack_from("<I", body, pos)[0]
        pos += 4
        vtype = header & 0xFFFF
        flags = header >> 16
        if vtype == VARIANT_NIL:
            continue
        if vtype == VARIANT_BOOL:
            pos += 4
        elif vtype in (VARIANT_INT, VARIANT_FLOAT):
            pos += 8 if (flags & HEADER_FLAG_64) else 4
        elif vtype in (VARIANT_STRING, VARIANT_STRING_NAME):
            slen = struct.unpack_from("<I", body, pos)[0]
            pos += 4
            pad = (4 - (slen % 4)) % 4
            if vtype == VARIANT_STRING:
                strings.append(body[pos : pos + slen].decode("utf-8", errors="replace"))
            pos += slen + pad
        elif vtype == VARIANT_NODE_PATH:
            pos = _skip_node_path(body, pos)
        else:
            raise ValueError(f"未支援的常數型別: {vtype}")
    return strings


def patch_gdc_bytes(
    raw: bytes,
    replacements: dict[str, str],
    wrap_funcs: list[str] | None = None,
) -> tuple[bytes, int]:
    """替換 .gdc 常數表內的 TYPE_STRING 項目，並選擇性修補自繪換行函式之空白切分常數。

    回傳 (新位元組, 實際替換數)。
    """
    if not replacements and not wrap_funcs:
        return raw, 0
    ver, body = _decompress_gdc(raw)
    ids, const_cnt, line_cnt, tok_cnt, const_start = _parse_identifiers(body)
    pos = const_start
    chunks: list[bytes] = []
    replaced = 0
    space_const_idxs: set[int] = set()
    empty_const_idx: int | None = None

    for cidx in range(const_cnt):
        item_start = pos
        header = struct.unpack_from("<I", body, pos)[0]
        pos += 4
        vtype = header & 0xFFFF
        flags = header >> 16
        if vtype == VARIANT_NIL:
            chunks.append(body[item_start:pos])
        elif vtype == VARIANT_BOOL:
            pos += 4
            chunks.append(body[item_start:pos])
        elif vtype in (VARIANT_INT, VARIANT_FLOAT):
            pos += 8 if (flags & HEADER_FLAG_64) else 4
            chunks.append(body[item_start:pos])
        elif vtype in (VARIANT_STRING, VARIANT_STRING_NAME):
            slen = struct.unpack_from("<I", body, pos)[0]
            pos += 4
            pad = (4 - (slen % 4)) % 4
            end = pos + slen + pad
            if vtype == VARIANT_STRING:
                text = body[pos : pos + slen].decode("utf-8", errors="replace")
                if text == " ":
                    space_const_idxs.add(cidx)
                elif text == "" and empty_const_idx is None:
                    empty_const_idx = cidx
                dst = replacements.get(text) if replacements else None
                if dst and dst != text:
                    chunks.append(_encode_string_variant(dst))
                    replaced += 1
                else:
                    chunks.append(body[item_start:end])
            else:
                chunks.append(body[item_start:end])
            pos = end
        elif vtype == VARIANT_NODE_PATH:
            end = _skip_node_path(body, pos)
            chunks.append(body[item_start:end])
            pos = end
        else:
            raise ValueError(f"未支援的常數型別: {vtype}")

    tail = bytearray(body[pos:])
    new_const_cnt = const_cnt

    # 僅在明確指定 wrap_funcs、版本為 v101 且 token 區段精準為 8 bytes/token 時執行
    if wrap_funcs and ver == 101 and space_const_idxs:
        expected_tail = line_cnt * 16 + tok_cnt * 8
        if len(tail) == expected_tail and "split" in ids:
            split_id = ids.index("split")
            target_fn_ids = {ids.index(fn) for fn in wrap_funcs if fn in ids}
            if target_fn_ids:
                tok_base = line_cnt * 16
                # 先掃描目標函式內符合條件的 token 偏移（不修改原檔若找不到）
                split_toks: list[int] = []
                join_toks: list[int] = []
                in_target = False
                for i in range(tok_cnt):
                    a = struct.unpack_from("<I", tail, tok_base + i * 8)[0]
                    ttype = a & 0x7F
                    tdata = a >> 8
                    if ttype == TK_FUNC:
                        in_target = False
                        if i + 1 < tok_cnt:
                            na = struct.unpack_from("<I", tail, tok_base + (i + 1) * 8)[0]
                            if (na & 0x7F) == TK_IDENTIFIER and (na >> 8) in target_fn_ids:
                                in_target = True
                        continue
                    if not in_target:
                        continue
                    if ttype == TK_CONSTANT and tdata in space_const_idxs:
                        is_split_arg = False
                        if i >= 2:
                            a1 = struct.unpack_from("<I", tail, tok_base + (i - 1) * 8)[0]
                            a2 = struct.unpack_from("<I", tail, tok_base + (i - 2) * 8)[0]
                            if (a1 & 0x7F) == TK_PAREN_OPEN and (a2 & 0x7F) == TK_IDENTIFIER and (a2 >> 8) == split_id:
                                is_split_arg = True
                        if is_split_arg:
                            split_toks.append(i)
                        else:
                            join_toks.append(i)

                if split_toks:
                    zws_idx = new_const_cnt
                    chunks.append(_encode_string_variant("\u200b"))
                    new_const_cnt += 1
                    if empty_const_idx is None:
                        empty_const_idx = new_const_cnt
                        chunks.append(_encode_string_variant(""))
                        new_const_cnt += 1
                    for ti in split_toks:
                        off = tok_base + ti * 8
                        orig_a = struct.unpack_from("<I", tail, off)[0]
                        new_a = (orig_a & 0xFF) | (zws_idx << 8)
                        struct.pack_into("<I", tail, off, new_a)
                        replaced += 1
                    for ti in join_toks:
                        off = tok_base + ti * 8
                        orig_a = struct.unpack_from("<I", tail, off)[0]
                        new_a = (orig_a & 0xFF) | (empty_const_idx << 8)
                        struct.pack_into("<I", tail, off, new_a)
                        replaced += 1

    if replaced == 0:
        return raw, 0

    header_prefix = bytearray(body[:const_start])
    struct.pack_into("<I", header_prefix, 4, new_const_cnt)
    new_body = bytes(header_prefix) + b"".join(chunks) + bytes(tail)
    compressed = zstandard.ZstdCompressor().compress(new_body)
    out = b"GDSC" + struct.pack("<II", ver, len(new_body)) + compressed
    return out, replaced
