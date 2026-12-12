"""scripts/release_hid.py：沿用上一版 hid.dll 前的完整性檢查。"""
from __future__ import annotations

import hashlib
import io
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from release_hid import hid_from_release  # noqa: E402

NAME = "Defilade_zh-win64-v9.9.9.zip"


def _zip(dll: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hid.dll", dll)
        z.writestr("defilade_zh/VERSION", "v9.9.9\n")
    return buf.getvalue()


def _sums(zip_bytes: bytes) -> str:
    # 實際的 SHA256SUMS.txt 兩個平台各一行
    return f"{'0' * 64}  Defilade_zh-macos-v9.9.9.zip\n{hashlib.sha256(zip_bytes).hexdigest()}  {NAME}\n"


def test_reused_hid_must_match_release_checksum_and_carry_marker():
    dll = b"MZ...defilade_zh_loader_version..."
    good = _zip(dll)
    assert hid_from_release(good, _sums(good), NAME) == dll

    with pytest.raises(ValueError, match="SHA-256"):
        hid_from_release(_zip(dll + b"!"), _sums(good), NAME)

    unmarked = _zip(b"MZ plain")
    with pytest.raises(ValueError, match="標記"):
        hid_from_release(unmarked, _sums(unmarked), NAME)
