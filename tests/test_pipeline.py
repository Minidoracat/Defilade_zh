"""Defilade_zh 全管線自動化測試。

涵蓋：
1. Godot 4.7.1 真實 .gdc 常數表精準讀寫（含與 gdre_tools 反編譯往返驗證）
2. extract.py 字串分類（ui / script / logic / StringName 防誤切）
3. verify.py 品質閘門：每一項違規植入後皆必須 FAIL
4. translate_batch.py 匯出、三模型歧異比對、回寫 .po
5. dist/hid.dll PE 依賴（僅 KERNEL32.dll）與版本標記匯出
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import polib
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build as build_mod  # noqa: E402
import extract as extract_mod  # noqa: E402
import gdc_const  # noqa: E402
import translate_batch  # noqa: E402
import verify as verify_mod  # noqa: E402

SAMPLE_GDC = Path(os.environ.get("DEFILADE_SAMPLE_GDC", str(ROOT / "temp" / "dump" / "scripts" / "ui" / "hover_plate.gdc")))
GDRE_EXE = Path(os.environ.get("GDRE_TOOLS", str(ROOT / "tools" / "gdre" / "gdre_tools.exe")))


def _make_mini_repo(tmp_path: Path, tw_entries: list[polib.POEntry], cn_entries: list[polib.POEntry], patterns: list[dict] | None = None) -> Path:
    (tmp_path / "data").mkdir(parents=True)
    (tmp_path / "glossary").mkdir(parents=True)
    shutil.copy2(ROOT / "glossary" / "terms.tsv", tmp_path / "glossary" / "terms.tsv")
    shutil.copy2(ROOT / "glossary" / "locale.tsv", tmp_path / "glossary" / "locale.tsv")

    for lang, entries in (("zh_TW", tw_entries), ("zh_CN", cn_entries)):
        po = polib.POFile()
        po.metadata = {"Language": lang, "Content-Type": "text/plain; charset=UTF-8"}
        for e in entries:
            po.append(e)
        extract_mod.save_po_lf(po, tmp_path / "data" / f"{lang}.po")

    pats = patterns if patterns is not None else json.loads((ROOT / "data" / "patterns.json").read_text(encoding="utf-8"))
    (tmp_path / "data" / "patterns.json").write_text(json.dumps(pats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return tmp_path


def test_extract_classifies_logic_ui_script_and_skips_string_names() -> None:
    gd = """
extends Node
func f(v, why: String) -> void:
\tvar a = v.has_meta(&"fitter") and v.get_meta(&"fitter") != null
\tif why.contains("ENEMY"):
\t\treturn
\t_make_button(_main_page, "SINGLE PLAYER", _cb)
\trows.append(_row("", "NEEDS A MEDIC", Dossier.Tone.BAD))
\tnode.name = "PatchNotes"
"""
    items, audit = extract_mod.classify_gd_file("scripts/ui/sample.gd", gd)
    by_msg = {i.msgid: i.msgctxt for i in items}
    audit_by_msg = {msg: kind for _, kind, _, msg in audit}

    assert by_msg["SINGLE PLAYER"] == "ui"
    assert by_msg["NEEDS A MEDIC"] == "script"
    assert audit_by_msg["ENEMY"] == "logic"
    assert audit_by_msg["PatchNotes"] == "logic"
    assert not any("get_meta" in msg for _, _, _, msg in audit)
    assert "fitter" not in by_msg


def test_extract_folds_multiline_ui_concats_and_uppercases_menu_heading() -> None:
    gd = '''
extends Control
const DATA := {
\t"internal_key": "Visible Label",
}
func build(cmd: String) -> String:
\tadd_child(MenuStyle.section("Display"))
\tmatch cmd:
\t\t"/help", "/?":
\t\t\treturn "OK"
\treturn "First half of the sentence "\\
\t\t+ "and the second half."
'''
    items, audit = extract_mod.classify_gd_file("scripts/ui/menu.gd", gd)
    by_msg = {i.msgid: i.msgctxt for i in items}
    audit_by_msg = {msg: kind for _, kind, _, msg in audit}

    assert by_msg["DISPLAY"] == "ui"
    assert by_msg["Visible Label"] == "ui"
    assert by_msg["First half of the sentence and the second half."] == "ui"
    assert "internal_key" not in by_msg
    assert audit_by_msg.get("/help") == "logic"


def test_inject_cjk_wrap_breaks_respects_kinsoku_and_placeholders() -> None:
    src = "按 ESC 開啟「戰術選單」，並輸入 %d 或 {panel}。"
    out = build_mod.inject_cjk_wrap_breaks(src)
    parts = out.split("\u200b")
    assert "".join(parts) == src
    # 英文與佔位符不可被拆開
    assert any("ESC" in p for p in parts)
    assert any("%d" in p for p in parts)
    assert any("{panel}" in p for p in parts)
    # 行首禁則標點不可單獨落在某段開頭；行尾左引號不可單獨落在段尾
    for p in parts:
        assert not p[0] in "，。、？！；：」』）》】"
        assert not p.endswith("「")


@pytest.mark.skipif(
    not (ROOT / "temp" / "dump" / "scripts" / "ui" / "ui_guide.gdc").exists()
    or not (ROOT / "temp" / "dump" / "scripts" / "ui" / "report_guide.gdc").exists(),
    reason="需要本機傾印的 ui_guide.gdc 與 report_guide.gdc",
)
def test_gdc_const_node_path_and_wrap_funcs_roundtrip(tmp_path: Path) -> None:
    # 1. report_guide.gdc 含 VARIANT_NODE_PATH (22)，驗證能完整解析並只改 _wrap
    rg_raw = (ROOT / "temp" / "dump" / "scripts" / "ui" / "report_guide.gdc").read_bytes()
    rg_patched, rg_cnt = gdc_const.patch_gdc_bytes(rg_raw, {}, wrap_funcs=["_wrap"])
    assert rg_cnt == 2

    # 2. ui_guide.gdc 驗證只改 _wrap，不改 _key_parts / _is_keys
    ug_raw = (ROOT / "temp" / "dump" / "scripts" / "ui" / "ui_guide.gdc").read_bytes()
    ug_patched, ug_cnt = gdc_const.patch_gdc_bytes(ug_raw, {}, wrap_funcs=["_wrap"])
    assert ug_cnt == 2

    if GDRE_EXE.exists():
        p_rg = tmp_path / "report_guide.gdc"
        p_ug = tmp_path / "ui_guide.gdc"
        p_rg.write_bytes(rg_patched)
        p_ug.write_bytes(ug_patched)
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        iso = tmp_path / "appdata"
        iso.mkdir()
        env = os.environ.copy()
        env["APPDATA"] = str(iso)
        env["LOCALAPPDATA"] = str(iso)
        env["USERPROFILE"] = str(tmp_path)
        res = subprocess.run(
            [
                str(GDRE_EXE),
                "--headless",
                "--bytecode=4.7.0",
                f"--output={out_dir}",
                f"--decompile={p_rg}",
                f"--decompile={p_ug}",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr
        ug_text = (out_dir / "ui_guide.gd").read_text(encoding="utf-8")
        assert 'for word in s.split("\u200b", false):' in ug_text
        assert 'line + "" + word' in ug_text
        # _key_parts 仍維持原空格分割
        assert 'for word in v.split(" ", false):' in ug_text
        rg_text = (out_dir / "report_guide.gd").read_text(encoding="utf-8")
        assert 'for word in s.split("\u200b", false):' in rg_text


def test_verify_passes_clean_bilingual_entries(tmp_path: Path) -> None:
    tw = [
        polib.POEntry(msgctxt="ui", msgid="SINGLE PLAYER", msgstr="單人遊戲", occurrences=[("scripts/ui/tester_menu.gd", "872")]),
        polib.POEntry(msgctxt="script", msgid="NEEDS A MEDIC", msgstr="需要醫護兵", occurrences=[("scripts/ui/hover_plate.gd", "487")]),
        polib.POEntry(msgctxt="script", msgid="ATGM READY (%d)", msgstr="反戰車飛彈就緒（%d）", occurrences=[("scripts/ui/hover_plate.gd", "490")]),
    ]
    cn = [
        polib.POEntry(msgctxt="ui", msgid="SINGLE PLAYER", msgstr="单人游戏", occurrences=[("scripts/ui/tester_menu.gd", "872")]),
        polib.POEntry(msgctxt="script", msgid="NEEDS A MEDIC", msgstr="需要医疗兵", occurrences=[("scripts/ui/hover_plate.gd", "487")]),
        polib.POEntry(msgctxt="script", msgid="ATGM READY (%d)", msgstr="反坦克导弹就绪（%d）", occurrences=[("scripts/ui/hover_plate.gd", "490")]),
    ]
    repo = _make_mini_repo(tmp_path, tw, cn)
    fails, _ = verify_mod.run_verify(repo)
    assert fails == []


@pytest.mark.parametrize(
    "tw_str,cn_str,ctx,msgid,expect_tag",
    [
        ("反坦克导弹就緒", "反坦克导弹就绪", "script", "ATGM READY", "兩岸用語/zh_TW"),
        ("反戰車飛彈就緒", "反戰車飛彈就绪", "script", "ATGM READY", "兩岸用語/zh_CN"),
        ("需要醫護兵", "需要医疗兵 %d", "script", "NEEDS A MEDIC", "佔位符/zh_CN"),
        ("[粗體]測試[/b]", "[b]测试[/b]", "ui", "[b]Test[/b]", "BBCode/zh_TW"),
        ("單人遊戲", "单人游戏", "script", "SINGLE PLAYER", "鍵值保護"),
        ("需要醫生", "需要医疗兵", "script", "NEEDS A MEDIC", "術語一致/zh_TW"),
    ],
)
def test_verify_catches_injected_violations(tmp_path: Path, tw_str: str, cn_str: str, ctx: str, msgid: str, expect_tag: str) -> None:
    tw = [polib.POEntry(msgctxt=ctx, msgid=msgid, msgstr=tw_str, occurrences=[("scripts/ui/hover_plate.gd", "10")])]
    cn = [polib.POEntry(msgctxt=ctx, msgid=msgid, msgstr=cn_str, occurrences=[("scripts/ui/hover_plate.gd", "10")])]
    repo = _make_mini_repo(tmp_path, tw, cn)
    fails, _ = verify_mod.run_verify(repo)
    assert any(expect_tag in f for f in fails), f"預期攔截 {expect_tag}，實際 fails={fails}"


def test_verify_catches_unanchored_pattern_and_bad_test(tmp_path: Path) -> None:
    bad_patterns = [
        {
            "id": "loose",
            "regex": "DEMO (.*)",
            "replace_zh_TW": "試玩 $1",
            "replace_zh_CN": "试玩 $1",
            "tests": {"match": [{"in": "DEMO 1", "zh_TW": "試玩 1", "zh_CN": "试玩 1"}], "no_match": ["DEMO 2"]},
        }
    ]
    repo = _make_mini_repo(tmp_path, [], [], patterns=bad_patterns)
    fails, _ = verify_mod.run_verify(repo)
    assert any("嚴格錨點" in f for f in fails)
    assert any("反向測資" in f for f in fails)


def test_translate_batch_diff_detects_consensus_and_divergence(tmp_path: Path) -> None:
    header = "id\tctx\tlocations\ten\tzh_TW\tzh_CN\tglossary_hits\tnote\n"
    f_opus = tmp_path / "opus.tsv"
    f_neon = tmp_path / "neon.tsv"
    f_astra = tmp_path / "astra.tsv"
    f_opus.write_text(header + "1\tui\ta:1\tOPTIONS\t選項\t选项\t\t\n2\tscript\ta:2\tUNDER FIRE\t遭受火力壓制\t遭到火力压制\t\t\n", encoding="utf-8")
    f_neon.write_text(header + "1\tui\ta:1\tOPTIONS\t選項\t选项\t\t\n2\tscript\ta:2\tUNDER FIRE\t交火中\t交火中\t\t\n", encoding="utf-8")
    f_astra.write_text(header + "1\tui\ta:1\tOPTIONS\t選項\t选项\t\t\n2\tscript\ta:2\tUNDER FIRE\t遭受火力壓制\t遭到火力压制\t\t\n", encoding="utf-8")

    out = tmp_path / "diff.tsv"
    rc = translate_batch.cmd_diff(type("A", (), {"opus": f_opus, "neon": f_neon, "astra": f_astra, "out": out})())
    assert rc == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[1].startswith("AGREE\tui\tOPTIONS")
    assert lines[2].startswith("DIFF\tscript\tUNDER FIRE")


@pytest.mark.skipif(not SAMPLE_GDC.exists(), reason="需要本機實測樣本 hover_plate.gdc")
def test_gdc_const_patch_and_decompile_roundtrip(tmp_path: Path) -> None:
    raw = SAMPLE_GDC.read_bytes()
    consts = gdc_const.extract_string_constants(raw)
    assert "NEEDS A MEDIC" in consts
    assert "OUT OF AMMUNITION" in consts

    patched, count = gdc_const.patch_gdc_bytes(
        raw,
        {"NEEDS A MEDIC": "需要醫護兵", "OUT OF AMMUNITION": "彈藥耗盡"},
    )
    assert count == 2
    new_consts = gdc_const.extract_string_constants(patched)
    assert "需要醫護兵" in new_consts
    assert "彈藥耗盡" in new_consts
    assert "NEEDS A MEDIC" not in new_consts

    if GDRE_EXE.exists():
        p_gdc = tmp_path / "hover_plate.gdc"
        p_gdc.write_bytes(patched)
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        iso = tmp_path / "appdata"
        iso.mkdir()
        env = os.environ.copy()
        env["APPDATA"] = str(iso)
        env["LOCALAPPDATA"] = str(iso)
        env["USERPROFILE"] = str(tmp_path)
        res = subprocess.run(
            [str(GDRE_EXE), "--headless", "--bytecode=4.7.0", f"--output={out_dir}", f"--decompile={p_gdc}"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr
        decompiled = (out_dir / "hover_plate.gd").read_text(encoding="utf-8")
        assert '"需要醫護兵"' in decompiled
        assert '"彈藥耗盡"' in decompiled
        assert '&"fitter"' in decompiled  # STRING_NAME 未受破壞


@pytest.mark.skipif(not (ROOT / "dist" / "hid.dll").exists(), reason="需先編譯 dist/hid.dll")
def test_hid_dll_deps_and_marker_export() -> None:
    dll_path = ROOT / "dist" / "hid.dll"
    deps, has_marker = build_mod.inspect_pe_imports_and_marker(dll_path)
    assert has_marker is True
    assert [d.upper() for d in deps] == ["KERNEL32.DLL"]
    loaded = ctypes.CDLL(str(dll_path))
    assert loaded.defilade_zh_loader_version() == 100
