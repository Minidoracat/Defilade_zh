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
HEADER_FLAG_64 = 1


def _encode_string_variant(text: str) -> bytes:
    utf8 = text.encode("utf-8")
    pad = (4 - (len(utf8) % 4)) % 4
    return struct.pack("<II", VARIANT_STRING, len(utf8)) + utf8 + (b"\x00" * pad)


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


def _skip_identifiers(body: bytes) -> tuple[int, int]:
    id_cnt, const_cnt = struct.unpack_from("<II", body, 0)
    pos = 16
    for _ in range(id_cnt):
        if pos + 4 > len(body):
            raise ValueError("識別字區段截斷")
        id_len = struct.unpack_from("<I", body, pos)[0]
        pos += 4 + id_len * 4
        if pos > len(body):
            raise ValueError("識別字內容截斷")
    return const_cnt, pos


def extract_string_constants(raw: bytes) -> list[str]:
    """抽出 .gdc 常數表內所有的 TYPE_STRING 字串。"""
    _, body = _decompress_gdc(raw)
    const_cnt, pos = _skip_identifiers(body)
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
        else:
            raise ValueError(f"未支援的常數型別: {vtype}")
    return strings


def patch_gdc_bytes(raw: bytes, replacements: dict[str, str]) -> tuple[bytes, int]:
    """替換 .gdc 常數表內的 TYPE_STRING 項目，回傳 (新位元組, 實際替換數)。"""
    if not replacements:
        return raw, 0
    ver, body = _decompress_gdc(raw)
    const_cnt, const_start = _skip_identifiers(body)
    pos = const_start
    chunks: list[bytes] = []
    replaced = 0

    for _ in range(const_cnt):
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
                dst = replacements.get(text)
                if dst and dst != text:
                    chunks.append(_encode_string_variant(dst))
                    replaced += 1
                else:
                    chunks.append(body[item_start:end])
            else:
                chunks.append(body[item_start:end])
            pos = end
        else:
            raise ValueError(f"未支援的常數型別: {vtype}")

    if replaced == 0:
        return raw, 0

    new_body = body[:const_start] + b"".join(chunks) + body[pos:]
    compressed = zstandard.ZstdCompressor().compress(new_body)
    out = b"GDSC" + struct.pack("<II", ver, len(new_body)) + compressed
    return out, replaced
