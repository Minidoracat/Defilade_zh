"""Defilade_zh 全管線自動化測試。

涵蓋：
1. .gdc token 流修補：合成 token 流、所有修補檔 gdre 反編譯往返、patcher.gd 與 Python 版逐位元一致
2. translator.gd 查表鏈、樣板、#w 斷行與漏翻記錄（在 gdre_tools 內建的 Godot 執行）
3. extract.py 字串分類（ui / script / logic / StringName 防誤切）
4. build.py 執行期查表編譯；verify.py 品質閘門：每一項違規植入後皆必須 FAIL
5. translate_batch.py 三模型歧異比對
6. dist/hid.dll PE 依賴（僅 KERNEL32.dll）與版本標記匯出
7. install.ps1 照 irm | iex 的方式載入後：安裝、更新保留語言、改語言、拒絕覆蓋他人 hid.dll、移除
8. 遊戲更新監測：傾印不動玩家安裝、buildid 判斷、文本／程式檢查、issue 去重與開關、失敗重試與重送、不准開遊戲的電腦全部擋下
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import polib
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build as build_mod  # noqa: E402
import dev_game  # noqa: E402
import dump as dump_mod  # noqa: E402
import extract as extract_mod  # noqa: E402
import game_paths  # noqa: E402
import game_watch  # noqa: E402
import gdc_const  # noqa: E402
import mirror_watch  # noqa: E402
import patterns as patterns_mod  # noqa: E402
import steam_watch  # noqa: E402
import translate_batch  # noqa: E402
import verify as verify_mod  # noqa: E402

def _sink_dumps() -> list[Path]:
    dumps = []
    for inst in game_watch.find_game_installs():
        manifest = game_watch.manifest_of(inst)
        if not manifest.exists():
            continue
        build, ready = game_watch.read_manifest(manifest.read_text(encoding="utf-8"))
        dump = game_watch.work_dir(str(inst.app_id), build) / "dump"
        if ready and (dump / "_meta.json").exists():
            dumps.append(dump)
    return dumps or [ROOT / "temp" / "dump"]


DUMPS = _sink_dumps()
GDRE_EXE = Path(os.environ.get("GDRE_TOOLS", str(ROOT / "tools" / "gdre" / "gdre_tools.exe")))
SINKS = json.loads((ROOT / "data" / "sinks.json").read_text(encoding="utf-8"))


def _gdre_env(tmp_path: Path) -> dict[str, str]:
    iso = tmp_path / "appdata"
    iso.mkdir(exist_ok=True)
    env = os.environ.copy()
    env["APPDATA"] = str(iso)
    env["LOCALAPPDATA"] = str(iso)
    env["USERPROFILE"] = str(tmp_path)
    return env


def _run_gd_script(tmp_path: Path, source: str, extra_env: dict[str, str]) -> None:
    script = tmp_path / "run.gd"
    script.write_text(source, encoding="utf-8", newline="\n")
    env = _gdre_env(tmp_path) | extra_env
    res = subprocess.run(
        [str(GDRE_EXE), "--headless", "--script", str(script)], env=env, capture_output=True, text=True, check=False, timeout=600
    )
    assert res.returncode == 0, res.stdout + res.stderr


def _patch_args(rel: str) -> tuple[dict[str, int], list[tuple[str, str, str]], list[str]]:
    hooks = [tuple(h) for h in SINKS["hooks"].get(rel, [])]
    return SINKS["calls"] | SINKS["file_calls"].get(rel, {}), hooks, [h[0] for h in hooks if h[2] == "#w"]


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

    # 預設用正式樣板，但 $t 樣板的測資要查完整 po，迷你 repo 裡沒有那些條目
    pats = patterns if patterns is not None else [
        p for p in json.loads((ROOT / "data" / "patterns.json").read_text(encoding="utf-8"))
        if "$t" not in (p["replace_zh_TW"] + p["replace_zh_CN"]).lower()
    ]
    (tmp_path / "data" / "patterns.json").write_text(json.dumps(pats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    shutil.copy2(ROOT / "data" / "sinks.json", tmp_path / "data" / "sinks.json")
    return tmp_path


def test_extract_language_keys_only_after_all_dumps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lang = tmp_path / "full/Assets/lang/zh_CN.json"
    lang.parent.mkdir(parents=True)
    lang.write_text(json.dumps({"messages": dict.fromkeys(
        ["OPTIONS", "Map %s", "{DIR}=FRONT LEFT", "{SIDE}=FRONT LEFT", "   "], "不可匯入"
    )}), encoding="utf-8")
    menu = tmp_path / "other/scripts/ui/tester_menu.gd"
    menu.parent.mkdir(parents=True)
    menu.write_text('func open():\n\tbutton.text = "OPTIONS"\n', encoding="utf-8")
    pot = tmp_path / "combined.pot"
    monkeypatch.setattr(sys, "argv", [
        "extract.py", "--skip-decompile", "--no-merge", "--pot", str(pot),
        "--audit", str(tmp_path / "audit.tsv"), "--sinks-out", str(tmp_path / "sinks.json"),
        "--dump-dir", str(tmp_path / "full"), "--decompiled-dir", str(tmp_path / "full"),
        "--dump-dir", str(tmp_path / "other"), "--decompiled-dir", str(tmp_path / "other"),
    ])
    assert extract_mod.main() == 0
    assert {(e.msgctxt, e.msgid) for e in polib.pofile(str(pot))} == {
        ("ui", "OPTIONS"), ("script", "Map %s"), ("script", "FRONT LEFT"),
    }
    assert "不可匯入" not in pot.read_text(encoding="utf-8")
    lang.write_text('{"messages":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="messages"):
        extract_mod.main()


def test_extract_credit_descriptions_without_names_or_licences() -> None:
    src = r'''
const VOICES := [
    ["Studio", "narrator"],
]
const EAST_VOICES: = [
    ["Studio", ""],
    ["A\nB", "voice direction"],
]
const WORKS := [
    ["Designer", "Sample Font, the menu type"],
    ["Studio", "Sample Animation Pack"],
    ["Author", "the map"],
]
const COMPONENTS := [
    ["Sample (in Toolkit)", "2026 Studio", "MIT"],
    ["Toolkit", "2026 Studio", "BSD"],
]
'''
    items = extract_mod.extract_credit_heads("credits_roll.gd", src)
    assert {(item.msgctxt, item.msgid) for item in items} == {
        ("ui", "narrator"), ("ui", "voice direction"), ("ui", "Sample Font, the menu type"),
        ("ui", "the map"), ("ui", "Sample (in Toolkit)"),
    }


def test_extract_update_card_matches_visible_headings_and_teaser() -> None:
    text = "v0.2\n2026-12-04\n@internal\nnew\n- :ok:  Labels now wrap.\nknown issues\n* A gap.\nfixes\n• A typo."
    raw = json.dumps([{"version": "0.2", "date": "2026-12-04", "text": text}], ensure_ascii=False)
    items = extract_mod.extract_patch_notes("notes.gd", "const BAKED: = " + json.dumps(raw, ensure_ascii=False))
    assert {(i.msgctxt, i.msgid) for i in items} == {
        ("ui", "4 DEC"), ("ui", "NEW"), ("ui", "Labels now wrap."), ("ui", "KNOWN ISSUES"),
        ("ui", "A gap."), ("ui", "FIXES"), ("ui", "A typo."), ("script", "new, fixes"),
    }


def test_wiki_uses_visible_headings_items_and_card_names_not_page_or_lookup_keys() -> None:
    src = r'''
const CHAPTERS := [
    {"title": "FIELD GUIDE", "text": "at  a base\n- keep  this\n\nnext\n* nobody here\n• use this"},
]
const CARDS := {
    "1|FIELD GUIDE|at a base": {"keys": ["INTERNAL"], "sides": [["WEST", "FIELD HOSPITAL", 100, "res://card.png"]]},
}
'''
    items, _ = extract_mod.classify_gd_file("scripts/ui/wiki/wiki_words.gd", src)
    assert {(i.msgctxt, i.msgid) for i in items} == {
        ("ui", text) for text in (
            "FIELD GUIDE", "AT A BASE", "keep this", "NEXT", "nobody here", "use this", "WEST", "FIELD HOSPITAL",
        )
    }
    before = 'const BEFORE := {\n\t"GAME MODES": "overview\\n- one city\\n\\nmodes\\n- no aircraft",\n}\n'
    items, _ = extract_mod.classify_gd_file("scripts/ui/wiki/wiki_before.gd", before)
    assert {(i.msgctxt, i.msgid) for i in items} == {("ui", t) for t in ("OVERVIEW", "one city", "MODES", "no aircraft")}


def test_extract_lobby_display_fragments_and_status_only() -> None:
    gd = """
func enter_words():
    return "That game is full."
func query():
    return "list-other"
"""
    items, _ = extract_mod.classify_gd_file("scripts/core/net_lobby.gd", gd, player_facing=False)
    assert [i.msgid for i in items] == ["That game is full."]
    assert extract_mod.looks_displayed("%d of %d in")
    assert extract_mod.looks_displayed("%s's computer")
    assert not extract_mod.looks_displayed("%d of %d internal")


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
    # 顯示端翻譯：比較用的字也收（顯示端才翻，比較仍拿英文），玩家檔裡像顯示字的就收
    assert by_msg["ENEMY"] == "ui"
    assert "PatchNotes" not in by_msg and "PatchNotes" not in audit_by_msg
    assert not any("get_meta" in msg for _, _, _, msg in audit)
    assert "fitter" not in by_msg


def test_extract_skips_name_tables_and_warns_when_a_word_matches_a_name(tmp_path: Path) -> None:
    for rel, const, table in (
        ("scripts/units/veterancy.gd", "LAST", '[\n\t["PRICE", "KERR"],\n\t["PETROV"]]'),
        ("scripts/ai/interrogation.gd", "NAMES", '["PRICE", "KOVAL",\n\t"KIM"]'),
        ("scripts/ui/campaign_staff.gd", "GIVEN", '[\n\t["James"]]'),
    ):
        src = f'const {const}: = {table}\n\nfunc f() -> void:\n\t_row("", "NEEDS A MEDIC")\n'
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(src, encoding="utf-8")
        got = {i.msgid for i in extract_mod.classify_gd_file(rel, src)[0]}
        assert not got & {"PRICE", "KERR", "PETROV", "KOVAL", "KIM", "James"}, rel
    # 真的當單字用的 PRICE 只收成那一頁的逐檔條目
    page = "scripts/ui/workshop_page.gd"
    items = extract_mod.classify_gd_file(page, 'func _draw() -> void:\n\tDossier.words(self, f, at, "PRICE", 12)\n')[0]
    assert [i.msgctxt for i in items if i.msgid == "PRICE"] == ["script:" + page]
    pot = polib.POFile()
    for ctx, msgid in (("script", "PRICE"), ("ui", "Price list"), ("script", "JAMES"), ("script:scripts/ui/workshop_page.gd", "KIM")):
        pot.append(polib.POEntry(msgctxt=ctx, msgid=msgid, occurrences=[("scripts/ui/a.gd", "1")]))
    # 不分大小寫；逐檔條目只在那個檔查得到，不算撞名
    assert extract_mod.name_clashes([tmp_path], pot) == ["PRICE（scripts/ui/a.gd）", "JAMES（scripts/ui/a.gd）"]


def test_extract_moved_because_codes_but_not_play_log_reasons() -> None:
    # 沙盒「小隊」面板把 _why 轉大寫畫出，查的是大寫鍵
    items, _ = extract_mod.classify_gd_file("scripts/ai/post_home.gd", 'func f(b) -> void:\n\tb._why = "post-home"\n')
    assert [(i.msgctxt, i.msgid) for i in items] == [("script", "POST-HOME")]
    # WHOLE_SQUAD.all_in 的理由只進對局紀錄
    items, _ = extract_mod.classify_gd_file("scripts/ai/assault_play.gd",
        'func step() -> void:\n\tif WHOLE_SQUAD.all_in(self, live, "caught in the open"):\n\t\treturn\n')
    assert items == []


def test_extract_front_line_bar_keeps_the_hq_wording() -> None:
    # 畫面上的 RAILHEAD 一律先換成 HQ 才查表，兩種寫法都要有詞條
    gd = '''
extends Control
static func _still_word(why: int) -> String:
\tmatch why:
\t\t1:
\t\t\treturn "THEIR RAILHEAD FALLS WITH %d SOLDIERS IN IT" % 3
\treturn "THEIR RAILHEAD FALLS"
'''
    items, _ = extract_mod.classify_gd_file("scripts/ui/front_line_bar.gd", gd)
    msgs = {i.msgid for i in items}
    assert {"THEIR RAILHEAD FALLS WITH %d SOLDIERS IN IT", "THEIR HQ FALLS WITH %d SOLDIERS IN IT", "THEIR HQ FALLS"} <= msgs
    assert extract_mod.should_skip_literal(".at") and not extract_mod.should_skip_literal("... IT IS STILL SAVING")


def test_extract_folds_multiline_ui_concats_and_uppercases_menu_heading() -> None:
    gd = '''
extends Control
const DATA := {
\t"internal_key": "Visible Label",
}
func build(cmd: String) -> String:
\tadd_child(MenuStyle.section("Display"))
\tadd_child(MenuStyle.field("password", 200))
\tvar tag = "internal"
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
    assert by_msg["password"] == "ui"
    assert "internal" not in by_msg
    assert by_msg["Visible Label"] == "ui"
    assert by_msg["First half of the sentence and the second half."] == "ui"
    assert "internal_key" not in by_msg
    assert audit_by_msg.get("/help") == "logic"


_SYM = {
    gdc_const.TK_FUNC: "func", gdc_const.TK_PAREN_OPEN: "(", gdc_const.TK_PAREN_CLOSE: ")", gdc_const.TK_COMMA: ",",
    gdc_const.TK_PERIOD: ".", gdc_const.TK_COLON: ":", gdc_const.TK_EQUAL: "=", gdc_const.TK_SEMICOLON: ";",
}


def _mk_gdc(ids: list[str], consts: list[str], toks: list[tuple[int, int, int]], line_starts: dict[int, tuple[int, int]]) -> bytes:
    """組一個未壓縮的 GDSC v101：toks 為 (token 型別, 資料, 行號)，line_starts 為 {token 索引: (行號, 欄位)}。"""
    body = struct.pack("<IIII", len(ids), len(consts), len(line_starts), len(toks))
    body += b"".join(gdc_const._encode_identifier(n) for n in ids)
    body += b"".join(gdc_const._encode_string_variant(c) for c in consts)
    body += b"".join(struct.pack("<II", k, v[0]) for k, v in sorted(line_starts.items()))
    body += b"".join(struct.pack("<II", k, v[1]) for k, v in sorted(line_starts.items()))
    body += b"".join(struct.pack("<II", gdc_const._mk(t, d), ln) for t, d, ln in toks)
    return b"GDSC" + struct.pack("<II", 101, 0) + body


def _render(g: gdc_const.Gdc) -> list[str]:
    """依行表把 token 流還原成每行一串，方便比對插入結果。"""
    starts = {e[0] for e in g.lines}
    lines: list[list[str]] = []
    for i, t in enumerate(g.toks):
        if i in starts or not lines:
            lines.append([])
        tt, data = gdc_const._ttype(t), gdc_const._tdata(t)
        if tt == gdc_const.TK_IDENTIFIER:
            lines[-1].append(g.ids[data])
        elif tt == gdc_const.TK_CONSTANT:
            lines[-1].append(repr(g.consts[data]))
        else:
            lines[-1].append(_SYM[tt])
    return [" ".join(x) for x in lines]


def test_gdc_patch_wraps_text_args_and_hooks_function_entry() -> None:
    T = gdc_const
    ids = ["f", "s", "c", "draw_string", "a", "b", "x", "get_string_size"]
    I, C, P = T.TK_IDENTIFIER, T.TK_CONSTANT, T
    toks = [
        (P.TK_FUNC, 0, 1), (I, 0, 1), (P.TK_PAREN_OPEN, 0, 1), (I, 1, 1), (P.TK_PAREN_CLOSE, 0, 1), (P.TK_COLON, 0, 1),
        (I, 2, 2), (P.TK_PERIOD, 0, 2), (I, 3, 2), (P.TK_PAREN_OPEN, 0, 2), (I, 4, 2), (P.TK_COMMA, 0, 2), (I, 5, 2),
        (P.TK_COMMA, 0, 2), (I, 1, 2), (P.TK_PAREN_CLOSE, 0, 2),
        # 文字引數是 lambda：不包
        (I, 2, 3), (P.TK_PERIOD, 0, 3), (I, 3, 3), (P.TK_PAREN_OPEN, 0, 3), (I, 4, 3), (P.TK_COMMA, 0, 3), (I, 5, 3),
        (P.TK_COMMA, 0, 3), (P.TK_FUNC, 0, 3), (P.TK_PAREN_OPEN, 0, 3), (P.TK_PAREN_CLOSE, 0, 3), (P.TK_COLON, 0, 3),
        (I, 1, 3), (P.TK_PAREN_CLOSE, 0, 3),
        (I, 6, 4), (P.TK_PERIOD, 0, 4), (I, 7, 4), (P.TK_PAREN_OPEN, 0, 4), (C, 0, 4), (P.TK_PAREN_CLOSE, 0, 4),
    ]
    raw = _mk_gdc(ids, ["hello"], toks, {0: (1, 1), 6: (2, 2), 16: (3, 2), 30: (4, 2)})
    before = T.parse_gdc(raw)

    out, count = T.patch_gdc_bytes(raw, "scripts/ui/t.gdc", T.SINK_CALLS, [("f", "s", "#w")])
    g = T.parse_gdc(out)
    assert count == 3
    assert _render(g) == [
        "func f ( s ) :",
        "s = TranslationServer . translate ( s , 'scripts/ui/t.gdc#w' ) ; "
        "c . draw_string ( a , b , TranslationServer . translate ( s , 'scripts/ui/t.gdc' ) )",
        "c . draw_string ( a , b , func ( ) : s )",
        "x . get_string_size ( TranslationServer . translate ( 'hello' , 'scripts/ui/t.gdc' ) )",
    ]
    # 原有常數與識別字原封不動，只在尾端追加；行號與欄位不變
    assert g.const_bytes.startswith(before.const_bytes) and g.consts[:1] == ["hello"]
    assert g.id_bytes.startswith(before.id_bytes)
    assert [e[1] for e in g.lines] == [1, 2, 3, 4] and [e[1] for e in g.cols] == [1, 2, 2, 2]


def _wrap_fixture(ann: tuple = ()) -> bytes:
    """func w(s<ann>): a = s.split(" ") / b = " ".join(a)，函式後接類別層 SEP = " "。ann 是參數後的型別標註 token。"""
    T = gdc_const
    I, C = T.TK_IDENTIFIER, T.TK_CONSTANT
    ids = ["w", "s", "a", "split", "b", "join", "SEP", "String", "int"]
    toks = [
        (T.TK_FUNC, 0, 1), (I, 0, 1), (T.TK_PAREN_OPEN, 0, 1), (I, 1, 1), *ann, (T.TK_PAREN_CLOSE, 0, 1), (T.TK_COLON, 0, 1),
        (I, 2, 2), (T.TK_EQUAL, 0, 2), (I, 1, 2), (T.TK_PERIOD, 0, 2), (I, 3, 2), (T.TK_PAREN_OPEN, 0, 2), (C, 0, 2),
        (T.TK_PAREN_CLOSE, 0, 2),
        (I, 4, 3), (T.TK_EQUAL, 0, 3), (C, 0, 3), (T.TK_PERIOD, 0, 3), (I, 5, 3), (T.TK_PAREN_OPEN, 0, 3), (I, 2, 3),
        (T.TK_PAREN_CLOSE, 0, 3),
        (I, 6, 4), (T.TK_EQUAL, 0, 4), (C, 0, 4),
    ]
    k = len(ann)
    return _mk_gdc(ids, [" "], toks, {0: (1, 1), 6 + k: (2, 2), 14 + k: (3, 2), 22 + k: (4, 1)})


_COLON, _EQ = (gdc_const.TK_COLON, 0, 1), (gdc_const.TK_EQUAL, 0, 1)
_STR, _INT, _SPACE = (gdc_const.TK_IDENTIFIER, 7, 1), (gdc_const.TK_IDENTIFIER, 8, 1), (gdc_const.TK_CONSTANT, 0, 1)
# 參數型別標註 → 掛不掛得上（標了 String 以外的型別，掛上翻譯會編譯失敗）
WRAP_ANN = {
    "string": ((_COLON, _STR), True),
    "string_default": ((_COLON, _STR, _EQ, (gdc_const.TK_IDENTIFIER, 6, 1)), True),
    "int": ((_COLON, _INT), False),
    "infer": ((_COLON, _EQ, _SPACE), False),
}


def test_gdc_wrap_redirect_stays_inside_function_body() -> None:
    out, count = gdc_const.patch_gdc_bytes(_wrap_fixture(), "scripts/ui/t.gdc", {}, [("w", "s", "#w")], ["w"])
    assert count == 3
    assert _render(gdc_const.parse_gdc(out)) == [
        "func w ( s ) :",
        "s = TranslationServer . translate ( s , 'scripts/ui/t.gdc#w' ) ; a = s . split ( " + repr("\u200b") + " )",
        "b = '' . join ( a )",
        "SEP = ' '",  # 類別層的 " " 不在函式本體裡，不改
    ]


@pytest.mark.parametrize("param", ["a", "t"])
def test_gdc_wrap_redirect_skipped_when_hook_does_not_match(param: str) -> None:
    """遊戲更新改了參數名（掛鉤對不上）：切字不重導向，否則英文會變成整段不換行。"""
    raw = _wrap_fixture()
    assert gdc_const.patch_gdc_bytes(raw, "scripts/ui/t.gdc", {}, [("w", param, "#w")], ["w"]) == (raw, 0)


@pytest.mark.parametrize("ann", WRAP_ANN)
def test_gdc_hook_skipped_when_param_typed_other_than_string(ann: str) -> None:
    """遊戲更新把參數改成 int 之類的型別：掛鉤與切字重導向整個略過，腳本才編得過。"""
    toks, hooked = WRAP_ANN[ann]
    raw = _wrap_fixture(toks)
    out, count = gdc_const.patch_gdc_bytes(raw, "scripts/ui/t.gdc", {}, [("w", "s", "#w")], ["w"])
    assert (count == 3) if hooked else ((out, count) == (raw, 0))


@pytest.fixture(scope="module")
def sink_files() -> dict[Path, list[str]]:
    if not DUMPS[0].exists():
        pytest.skip("需要本機傾印")
    extra = set(SINKS["hooks"]) | set(SINKS["file_calls"])
    result = {}
    for dump in DUMPS:
        files = set(gdc_const.scan_sink_files(dump, SINKS["calls"]))
        result[dump] = sorted(files | {rel for rel in extra if (dump / rel).exists()})
    return result


def test_sinks_files_match_dump_scan(sink_files: dict[Path, list[str]]) -> None:
    assert SINKS["calls"] == gdc_const.SINK_CALLS
    assert sorted(set().union(*sink_files.values())) == SINKS["files"]
    # 逐檔呼叫的函式名打錯時，同檔其他呼叫照包、兩份修補器同錯也一致，只有這裡抓得到（量一種字、畫另一種字）
    for dump, files in sink_files.items():
        for rel, hooks in SINKS["hooks"].items():
            wrap = {fn for fn, _, ctx in hooks if ctx == "#w"}
            if wrap and rel in files:
                g = gdc_const.parse_gdc((dump / rel).read_bytes())
                assert wrap <= set(gdc_const.split_space_funcs(g)), rel
        for rel, own in SINKS["file_calls"].items():
            if rel in files:
                g = gdc_const.parse_gdc((dump / rel).read_bytes())
                assert [n for n, k in own.items() if not gdc_const.find_call_spans(g, {n: k})] == [], rel


@pytest.mark.skipif(not GDRE_EXE.exists(), reason="需要 gdre_tools")
@pytest.mark.parametrize("dump", DUMPS)
def test_gdc_patch_all_sinks_decompile_roundtrip(tmp_path: Path, dump: Path, sink_files: dict[Path, list[str]]) -> None:
    """所有修補檔修補前後各反編譯一次：行數相同；不同的行只能是插入的翻譯呼叫或自繪換行的切字重導向。"""
    src_dir, dst_dir = tmp_path / "src", tmp_path / "dst"
    src_dir.mkdir()
    dst_dir.mkdir()
    for rel in sink_files[dump]:
        raw = (dump / rel).read_bytes()
        calls, hooks, wrap = _patch_args(rel)
        patched, count = gdc_const.patch_gdc_bytes(raw, rel, calls, hooks, wrap)
        assert count > 0, rel
        name = rel.replace("/", "__")
        (src_dir / name).write_bytes(raw)
        (dst_dir / name).write_bytes(patched)
    texts: dict[str, dict[str, list[str]]] = {}
    for d in (src_dir, dst_dir):
        out_dir = tmp_path / f"out_{d.name}"
        res = subprocess.run(
            [str(GDRE_EXE), "--headless", "--bytecode=4.7.0", f"--output={out_dir}", *[f"--decompile={p}" for p in sorted(d.iterdir())]],
            env=_gdre_env(tmp_path), capture_output=True, text=True, check=False, timeout=900,
        )
        assert res.returncode == 0, res.stderr
        texts[d.name] = {p.name: p.read_text(encoding="utf-8").splitlines() for p in out_dir.rglob("*.gd")}
        assert len(texts[d.name]) == len(sink_files[dump])
    for name, la in texts["src"].items():
        lb = texts["dst"][name]
        assert len(la) == len(lb), name
        for x, y in zip(la, lb):
            if x != y:
                # 跨行引數的末行只多出語境與右括號；移除後必須逐字相同。
                suffix = f', "{name.replace("__", "/")}c")'
                assert (
                    "TranslationServer.translate(" in y
                    or y.replace(suffix, "", 1) == x
                    or y == x.replace('split(" "', 'split("\u200b"').replace('" "', '""')
                ), (name, x, y)


@pytest.mark.skipif(not GDRE_EXE.exists(), reason="需要 gdre_tools")
@pytest.mark.parametrize("dump", DUMPS)
def test_patcher_gd_matches_python_bit_for_bit(tmp_path: Path, dump: Path, sink_files: dict[Path, list[str]]) -> None:
    out_dir = tmp_path / "gdout"
    # 合成案例：掛鉤對得上（只改函式本體）、對不上或參數型別不合（整個不改，GDScript 版回傳空陣列）
    for name, ann in ({"plain": ()} | {n: a for n, (a, _) in WRAP_ANN.items()}).items():
        (tmp_path / f"wrap_{name}.gdc").write_bytes(_wrap_fixture(ann))
    extra = [{"dst": f"syn_{p}", "src": "wrap_plain.gdc", "hooks": [["w", p, "#w"]]} for p in ("s", "a")]
    extra += [{"dst": f"syn_{n}", "src": f"wrap_{n}.gdc", "hooks": [["w", "s", "#w"]]} for n in WRAP_ANN]
    (tmp_path / "extra.json").write_text(json.dumps(extra), encoding="utf-8")
    (tmp_path / "files.json").write_text(json.dumps(sink_files[dump]), encoding="utf-8")
    _run_gd_script(
        tmp_path,
        """extends SceneTree
func _init():
	var root := OS.get_environment("DZH_ROOT")
	var P = load(root + "/mod/defilade_zh/patcher.gd")
	var sinks: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(root + "/data/sinks.json"))
	var out_dir := OS.get_environment("DZH_OUT")
	var d := OS.get_environment("DZH_DIR")
	DirAccess.make_dir_recursive_absolute(out_dir)
	for rel in JSON.parse_string(FileAccess.get_file_as_string(d + "/files.json")):
		var hooks: Array = sinks.hooks.get(rel, [])
		var wf: Array = []
		for h in hooks:
			if h[2] == "#w":
				wf.append(h[0])
		var res: PackedByteArray = P.patch_gdc_bytes(FileAccess.get_file_as_bytes(OS.get_environment("DZH_DUMP") + "/" + rel), rel, sinks.calls.merged(sinks.file_calls.get(rel, {}), true), hooks, wf)
		var f := FileAccess.open(out_dir + "/" + rel.replace("/", "__"), FileAccess.WRITE)
		f.store_buffer(res.slice(12).decompress(res.decode_u32(8), FileAccess.COMPRESSION_ZSTD))
		f.close()
	for c in JSON.parse_string(FileAccess.get_file_as_string(d + "/extra.json")):
		var r2: PackedByteArray = P.patch_gdc_bytes(FileAccess.get_file_as_bytes(d + "/" + c.src), "scripts/ui/t.gdc", {}, c.hooks, ["w"])
		var f2 := FileAccess.open(out_dir + "/" + c.dst, FileAccess.WRITE)
		f2.store_buffer(r2 if r2.is_empty() else r2.slice(12).decompress(r2.decode_u32(8), FileAccess.COMPRESSION_ZSTD))
		f2.close()
	quit()
""",
        {"DZH_ROOT": ROOT.as_posix(), "DZH_OUT": out_dir.as_posix(), "DZH_DIR": tmp_path.as_posix(), "DZH_DUMP": dump.as_posix()},
    )
    for rel in sink_files[dump]:
        calls, hooks, wrap = _patch_args(rel)
        patched, _ = gdc_const.patch_gdc_bytes((dump / rel).read_bytes(), rel, calls, hooks, wrap)
        assert (out_dir / rel.replace("/", "__")).read_bytes() == gdc_const._decompress_gdc(patched)[1], rel
    for c in extra:
        patched, n = gdc_const.patch_gdc_bytes((tmp_path / c["src"]).read_bytes(), "scripts/ui/t.gdc", {}, [tuple(h) for h in c["hooks"]], ["w"])
        assert (out_dir / c["dst"]).read_bytes() == (gdc_const._decompress_gdc(patched)[1] if n else b""), c["dst"]
    assert (out_dir / "syn_a").read_bytes() == b"" and (out_dir / "syn_int").read_bytes() == b""


# 三種退路（$TN 必譯組、多行逐行查、長段落切句查）：translator.gd 與 patterns.PatternSet.resolve 要給同樣結果
FALLBACK_EXACT = {
    "TANK": "戰車",
    "3 IN": "進場 3 人",
    "2 ON TOP": "頂部 2 人",
    "OVER": "越過",
    "NEEDS A MEDIC": "需要醫護兵",
    "[color=#666]LINE TWO[/color]\n": "[color=#666]第二行[/color]\n",
    "Alpha one. Beta two. ": "甲一。乙二。",
    "Gamma three.": "丙三。",
    "Look at the top. ": "看上方。",
    "Here at home. Still here. ": "還在家。",
    "THE FARM": "農場",
    "RAID": "突襲",
    "POINT": "據點",
    "Winter": "冬季",
    "WINTER": "寒冬",
    "Epsilon five.": "戊五。",
    "  Zeta has none.": "  己沒有。",
    "MOVE UP": "向上移動",
}
FALLBACK_PATS = [
    {"regex": r"^(.+)\nbattle time  (\d+:\d+)$", "replace": "$t1\n戰鬥時間  $2", "key": "battle"},
    {"regex": r"^(.+)  (\d+) of (\d+) left$", "replace": "$t1  剩餘 $2 / $3", "key": "left"},
    {"regex": r"^SQUAD (\d+)$", "replace": "第 $1 小隊", "key": "SQUAD"},
    {"regex": r"^(\d+) IN · (\d+) ON TOP$", "replace": "車內 $1 人 · 車頂 $2 人", "key": "TOP"},
    {"regex": "^(\\d+) TYRES? BLOWN$", "replace": "爆胎 $1 個", "key": "BLOWN"},
    {"regex": "^([^,a-z]+), ([^a-z]+)$", "replace": "$T1，$T2", "contains": ", "},
    {"regex": "^(.*?) at (.*?)\\. (.*?)$", "replace": "$t1在$t2。$t3", "key": "at"},
    {"regex": "^(.*?)(.*?)Delta four\\.$", "replace": "$t1$t2丁四。", "key": "Delta"},
    {"regex": "^building a (.+) mission$", "replace": "建立$t1任務", "key": "mission"},
    {"regex": "^(RAID) (.+)$", "replace": "$T1$T2", "key": "RAID"},
    {"regex": "^POINT (.+)$", "replace": "據點 $t1", "key": "POINT"},
    {"regex": "^(.+)   (\\d+) MEN$", "replace": "$t1   $2 人", "key": "MEN"},
    {"regex": "^Put down a (.+)$", "replace": "擊倒 $t1", "key": "Put"},
    {"regex": "^([A-Z ]+) is on (.+)\\.$", "replace": "$t1 綁定 $t2。", "key": "on"},
]
FALLBACK_CASES = {
    "SQUAD 1  22 of 40 left       SQUAD 2  1 of 30 left\nbattle time  12:04":
        "第 1 小隊  剩餘 22 / 40       第 2 小隊  剩餘 1 / 30\n戰鬥時間  12:04",
    "3 IN · 2 ON TOP": "車內 3 人 · 車頂 2 人",
    "TANK · NEEDS A MEDIC": "戰車 · 需要醫護兵",
    "TANK, OVER": "戰車，越過",  # $TN 每段都要有譯文
    "TANK, NOPE": "",  # 有一段翻不到就整條不套
    # 逐行查：帶結尾換行的原字串也查得到，翻不到的行保留原文、空行不動
    "[b]HEAD[/b]\n3 TYRES BLOWN\n[color=#666]LINE TWO[/color]\n\nNEEDS A MEDIC": "[b]HEAD[/b]\n爆胎 3 個\n[color=#666]第二行[/color]\n\n需要醫護兵",
    "Alpha one. Beta two. Gamma three.": "甲一。乙二。丙三。",
    "Alpha one. Beta two. Look at the top. Gamma three.": "甲一。乙二。看上方。丙三。",
    "Here at home. Still here. Gamma three.": "還在家。丙三。",
    "TANK at X. Y": "戰車在X。Y",
    "Alpha one. Beta two. Gamma three. Delta four.": "甲一。乙二。丙三。 丁四。",  # %s%s 的 $t 組也切句；段尾空白補回
    "Alpha one. Nope two.": "",  # 有一段翻不到就整段不翻
    # 遊戲 to_lower()／句首大寫過的字：原大小寫翻不到就整串或該組轉大寫再查
    "tank": "戰車",
    "building a tank mission": "建立戰車任務",
    "building a nope mission": "建立nope任務",  # 翻不到用原文（不轉大寫）
    "Put down a tank": "擊倒 戰車",
    "Put down a point b": "擊倒 據點 B",
    "Put down a nope": "擊倒 nope",
    "Raid the farm": "突襲農場",
    "Raid point A": "突襲據點 A",
    "TANK   40 MEN": "戰車   40 人",
    "NOPE   40 MEN": "NOPE   40 人",
    "you   40 men": "",  # 轉大寫那一趟不能吐出遊戲沒顯示過的 YOU
    "Raid the farm\nnope\ntank": "突襲農場\nnope\n戰車",
    "Winter · tank": "冬季 · 戰車",  # 每層先查原大小寫：只差大小寫的詞條譯文可能不同
    # 兩格空白開頭的 msgid：句間空白借回來查，前一段去掉段尾空白；一格或三格都不借中
    "Epsilon five.  Zeta has none.": "戊五。  己沒有。",
    "Epsilon five. Zeta has none.": "",
    "Epsilon five.   Zeta has none.": "",
    # 切句段內的 $tN：按鍵名 W 沒有連續英文字母可照留，CTRL 這種英文字翻不到就整句不套
    "Epsilon five. MOVE UP is on W.": "戊五。 向上移動 綁定 W。",
    "Epsilon five. MOVE UP is on CTRL.": "",
}


def test_python_resolve_mirrors_translator_fallbacks() -> None:
    ps = patterns_mod.PatternSet([patterns_mod.Pattern(**p) for p in FALLBACK_PATS])
    assert {s: ps.resolve(s, FALLBACK_EXACT) for s in FALLBACK_CASES} == FALLBACK_CASES


@pytest.mark.skipif(not GDRE_EXE.exists(), reason="需要 gdre_tools（內建 Godot）執行 translator.gd")
def test_translator_lookup_chain_patterns_wrap_and_misses(tmp_path: Path) -> None:
    bundle = {
        "ui": {
            "OPTIONS": "選項",
            "script\u0004NEEDS A MEDIC": "需要醫護兵",
            "script\u0004OVER": "越過",
            "script\u0004TANK": "戰車",
            "%s joined": "%s 加入了",
            "to %s": "發送給 %s",
            "to your side": "傳給隊友",
            "      reading back, PAGE DOWN for the newest": "      按 PAGE DOWN 回到最新",
            "%s left": "%s 已離開",
            "scripts/ui/a.gdc\u0004OVER": "結束",
            "scripts/ui/patch_notes_view.gdc\u0004NEW": "新增",
            "script\u0004LONG": "按 ESC 開啟「戰術選單」，並輸入代碼。",
            "script\u0004CLOCK": "剩下1,000人（約12:30）。",
            **{"script\u0004" + k: v for k, v in FALLBACK_EXACT.items()},
        }
    }
    pats = [*FALLBACK_PATS, {"regex": "^(.+) (\\d+)$", "replace": "$t1 $2"}]
    (tmp_path / "m.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "p.json").write_text(json.dumps(pats, ensure_ascii=False), encoding="utf-8")
    cases = [
        ["OPTIONS", ""], ["NEEDS A MEDIC", ""], ["OPTIONS", "scripts/ui/b.gdc"], ["OVER", "scripts/ui/a.gdc"],
        ["NEW", "scripts/ui/patch_notes_view.gdc"], ["NEEDS A MEDIC", "scripts/ui/patch_notes_view.gdc"],
        ["NEEDS A MEDIC", "scripts/ui/patch_notes_view.gdc#w"],
        ["OVER", "scripts/ui/b.gdc"], ["3 TYRES BLOWN", "scripts/ui/b.gdc"], ["TANK 12", ""], ["NOPE 12", ""],
        ["UNKNOWN WORDS", "scripts/ui/b.gdc"], ["HELLO WORLD", "scripts/ui/a.gdc#w"], ["LONG", "scripts/ui/a.gdc#w"],
        ["已是中文", "scripts/ui/b.gdc"], ["王小明 joined", "scripts/ui/chat_box.gdc"], ["CLOCK", "scripts/ui/a.gdc#w"],
        ["TANK left", "scripts/ui/chat_box.gdc"], ["TANK left", "scripts/ui/b.gdc"], ["tank", "scripts/ui/chat_box.gdc"],
        ["to TANK      reading back, PAGE DOWN for the newest", ""], ["to your side      reading back, PAGE DOWN for the newest", ""],
        *[[s, "scripts/ui/b.gdc"] for s in FALLBACK_CASES],
    ]
    (tmp_path / "cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    _run_gd_script(
        tmp_path,
        """extends SceneTree
func _init():
	var d := OS.get_environment("DZH_DIR")
	var tr = load(OS.get_environment("DZH_ROOT") + "/mod/defilade_zh/translator.gd").new()
	tr.log_missing = true
	tr.load_bundle(d + "/m.json", d + "/p.json")
	var out := []
	for c in JSON.parse_string(FileAccess.get_file_as_string(d + "/cases.json")):
		out.append(String(tr._get_message(StringName(c[0]), StringName(c[1]))))
	var f := FileAccess.open(d + "/out.json", FileAccess.WRITE)
	f.store_string(JSON.stringify(out))
	f.close()
	tr.flush_misses(d + "/misses.tsv")
	quit()
""",
        {"DZH_ROOT": ROOT.as_posix(), "DZH_DIR": tmp_path.as_posix()},
    )
    got = dict(zip([f"{s}|{c}" for s, c in cases], json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))))
    assert got["OPTIONS|"] == "選項"
    assert got["NEEDS A MEDIC|"] == "需要醫護兵"  # Control 自動翻譯也查得到 script 條目
    assert got["OPTIONS|scripts/ui/b.gdc"] == "選項"  # 自繪文字查不到 script 時退到 ui
    assert got["OVER|scripts/ui/a.gdc"] == "結束"  # 逐檔譯文優先
    assert got["OVER|scripts/ui/b.gdc"] == "越過"
    assert got["NEW|scripts/ui/patch_notes_view.gdc"] == "新增"
    assert got["NEEDS A MEDIC|scripts/ui/patch_notes_view.gdc"] == ""  # 更新說明只換逐檔條目，其他字留給 Control 翻
    assert got["NEEDS A MEDIC|scripts/ui/patch_notes_view.gdc#w"].replace("\u200b", "") == "需要醫護兵"  # 主選單卡片的自繪內文照常翻
    assert got["3 TYRES BLOWN|scripts/ui/b.gdc"] == "爆胎 3 個"
    assert got["TANK 12|"] == "戰車 12"  # $t1 再翻一次
    assert got["NOPE 12|"] == "NOPE 12"  # $t1 翻不到就用原文
    assert got["UNKNOWN WORDS|scripts/ui/b.gdc"] == ""  # 沒有譯文：交回 TranslationServer 顯示原文
    assert got["HELLO WORLD|scripts/ui/a.gdc#w"] == "HELLO \u200bWORLD"  # 沒有譯文也要在空白後可斷行
    parts = got["LONG|scripts/ui/a.gdc#w"].split("\u200b")
    assert "".join(parts) == bundle["ui"]["script\u0004LONG"]
    assert "ESC " in parts and all(p[0] not in "，。、？！；：」』）》】" and not p.endswith("「") for p in parts)
    assert got["王小明 joined|scripts/ui/chat_box.gdc"] == "王小明 加入了"
    assert got["TANK left|scripts/ui/chat_box.gdc"] == "TANK 已離開"
    assert got["TANK left|scripts/ui/b.gdc"] == ""
    assert got["tank|scripts/ui/chat_box.gdc"] == ""  # 玩家打的字不做大小寫回退
    assert got["to TANK      reading back, PAGE DOWN for the newest|"] == "發送給 TANK      按 PAGE DOWN 回到最新"
    assert got["to your side      reading back, PAGE DOWN for the newest|"] == "傳給隊友      按 PAGE DOWN 回到最新"
    assert got["CLOCK|scripts/ui/a.gdc#w"].split("\u200b") == ["剩", "下", "1,000", "人", "（約", "12:30）。"]
    for src, want in FALLBACK_CASES.items():
        assert got[src + "|scripts/ui/b.gdc"] == want, src
    misses = (tmp_path / "misses.tsv").read_text(encoding="utf-8").splitlines()
    assert misses[0] == "count\tctx\ttext"
    assert "1\tscripts/ui/b.gdc\tUNKNOWN WORDS" in misses
    assert "1\tscripts/ui/b.gdc\t[b]HEAD[/b]" in misses  # 只記沒翻到的那一行
    assert not any("已是中文" in m or "OVER" in m or "TYRES" in m for m in misses)


def test_case_aliases_cover_capitalize_and_keep_existing() -> None:
    words = {
        "script\u0004KA-52": "KA-52",
        "script\u0004MaxxPro": "MaxxPro 防地雷車",
        "script\u0004 IS IN": "已進場",
        "script\u0004AH-64 %s": "AH-64 %s",
        "script\u0004TOS-1A": "TOS-1A",
        "script\u0004Tos 1a": "甲",  # 原文就是這種大小寫的條目，優先於 capitalize 別名
        "script\u0004Winter": "冬季",
        "script\u0004WINTER": "寒冬",
    }
    patterns_mod.add_case_aliases(words)
    assert words["script\u0004KA 52"] == "KA-52"
    assert words["script\u0004MAXXPRO"] == words["script\u0004MAXX PRO"] == "MaxxPro 防地雷車"
    assert words["script\u0004TOS 1A"] == "甲"
    assert "script\u0004IS IN" not in words and "script\u0004AH 64 %S" not in words
    assert words["script\u0004WINTER"] == "寒冬"


@pytest.mark.skipif(not GDRE_EXE.exists(), reason="需要 gdre_tools（內建 Godot）執行 String.capitalize")
def test_godot_capitalize_matches_engine(tmp_path: Path) -> None:
    # capitalize 別名靠 Python 重寫的引擎函式；寫錯了遊戲畫的 Tos 1a、Ah 64 就查不到
    words = sorted({k.rpartition("\u0004")[2] for k in build_mod.compile_lang_bundle(ROOT, "zh_TW")[0]["ui"]})
    words = [w for w in words if "%" not in w and len(w) <= 40 and " ".join(w.split()) == w]
    (tmp_path / "in.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
    _run_gd_script(
        tmp_path,
        """extends SceneTree
func _init():
	var d := OS.get_environment("DZH_DIR")
	var out := []
	for w in JSON.parse_string(FileAccess.get_file_as_string(d + "/in.json")):
		out.append(String(w).capitalize())
	var f := FileAccess.open(d + "/out.json", FileAccess.WRITE)
	f.store_string(JSON.stringify(out))
	f.close()
	quit()
""",
        {"DZH_DIR": tmp_path.as_posix()},
    )
    got = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert len(words) > 5000 and "TOS-1A" in words
    assert [(w, patterns_mod.godot_capitalize(w), g) for w, g in zip(words, got) if patterns_mod.godot_capitalize(w) != g] == []


@pytest.mark.skipif(not GDRE_EXE.exists(), reason="需要 gdre_tools（內建 Godot）執行 patcher.gd")
def test_patcher_captions_split_clauses_keep_timing_and_rebuild_chunks(tmp_path: Path) -> None:
    src = [{"w": "Get", "t": 1.0, "d": 0.5}, {"w": "down.", "t": 1.5, "d": 0.5}]
    inp = {
        "src": src,
        "lines": {"A": "Get down.", "B": "Untranslated.", "C": "Recorded."},
        "base": {"lines": {"C": {"file": "c.ogg", "duration": 3.0, "words": [{"w": "Recorded.", "t": 0.2, "d": 1.0}]}}},
        "ui": {"script\u0004Get down.": "趴下！", "scripts/modes/first_battle_lines.gdc\u0004Recorded.": "錄好了。"},
        "tut": json.dumps({"clips": [{"file": "t.ogg", "words": src, "chunks": [[0], [1]], "cues": [{"t": 1.2, "target": "none"}]}]}),
    }
    (tmp_path / "in.json").write_text(json.dumps(inp, ensure_ascii=False), encoding="utf-8")
    _run_gd_script(
        tmp_path,
        """extends SceneTree
class Voice extends Node:
	var line := "X05"
	var words: Array
	var chunks := [[0], [1]]
	var duration := 3.25
func _init():
	var d := OS.get_environment("DZH_DIR")
	var P = load(OS.get_environment("DZH_ROOT") + "/mod/defilade_zh/patcher.gd")
	var inp: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(d + "/in.json"))
	var trn = load(OS.get_environment("DZH_ROOT") + "/mod/defilade_zh/translator.gd").new()
	trn.load_bundle(d + "/in.json", "")
	var v := Voice.new()
	v.words = inp.src
	P.translate_tip(v, [], trn)
	var original: bool = is_same(v.words, inp.src)
	v.line = "TIP1"
	v.words = inp.src.duplicate()
	var seen: Array = P.translate_tip(v, [], trn)
	var tip := [v.words, v.chunks, v.duration, is_same(P.translate_tip(v, seen, trn), seen)]
	v.words = [{"w": "Unknown.", "t": 0.0, "d": 0.3}]
	P.translate_tip(v, seen, trn)
	tip.append(v.words[0].w)
	tip.append(original)
	v.free()
	var ph := func(s: String) -> Dictionary: return {"words": [{"w": s, "t": 0.12, "d": 0.5}], "duration": 2.0}
	var out := {
		"cap": P.cjk_caption("看夠了。那棟房子後面有敵方步兵，正往這邊來。讓你的兵進壕溝。", inp.src),
		"coach": JSON.parse_string(P.coach_lines_json(inp.lines, inp.base, inp.ui, ph, 0.55)),
		"tip": tip,
		"tut": JSON.parse_string(P._patch_tutorial_json(inp.tut, {"t.ogg": "趴下。快！"})),
	}
	var f := FileAccess.open(d + "/out.json", FileAccess.WRITE)
	f.store_string(JSON.stringify(out))
	f.close()
	quit()
""",
        {"DZH_ROOT": ROOT.as_posix(), "DZH_DIR": tmp_path.as_posix()},
    )
    out = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    cap = out["cap"]
    # 只在標點後斷（排版會在字之間加空白）；計時攤在英文的 1.0～2.0 秒；同一句滿 10 字就分段
    assert [w["w"] for w in cap["words"]] == ["看夠了。", "那棟房子後面有敵方步兵，", "正往這邊來。", "讓你的兵進壕溝。"]
    assert cap["words"][0]["t"] == 1.0 and cap["words"][-1]["t"] + cap["words"][-1]["d"] == pytest.approx(2.0, abs=0.02)
    assert cap["chunks"] == [[0, 1, 2], [3]]
    assert out["tip"] == [[{"w": "趴下！", "t": 1.0, "d": 1.0}], [[0]], 3.25, True, "Unknown.", True]
    lines = out["coach"]["lines"]
    assert set(lines) == {"A", "C"}  # 沒有譯文的台詞不放，遊戲照舊用英文
    assert lines["A"] == {"duration": pytest.approx(1.45), "words": [{"w": "趴下！", "t": 0.12, "d": 0.5}]}
    assert lines["C"]["file"] == "c.ogg" and lines["C"]["duration"] == 3.0  # 有錄音的沿用錄音計時
    assert lines["C"]["words"] == [{"w": "錄好了。", "t": 0.2, "d": 1.0}]
    clip = out["tut"]["clips"][0]
    assert [w["w"] for w in clip["words"]] == ["趴下。", "快！"] and clip["chunks"] == [[0, 1]]
    assert clip["cues"] == [{"t": 1.2, "target": "none"}]


def test_compile_bundle_has_no_constant_replacements(tmp_path: Path) -> None:
    occ = [("scripts/ui/hover_plate.gd", "10")]
    book = [("Assets/Campaign/book/units.json", "rifles")]
    tut = [("Assets/Audio/tutorial/tutorial.json", "")]
    tw = [
        polib.POEntry(msgctxt="ui", msgid="OPTIONS", msgstr="選項", occurrences=occ),
        polib.POEntry(msgctxt="script", msgid="OVER", msgstr="越過", occurrences=occ),
        polib.POEntry(msgctxt="script:scripts/ui/hover_plate.gd", msgid="OVER", msgstr="結束", occurrences=occ),
        polib.POEntry(msgctxt="script", msgid="Rifle squad", msgstr="步槍班", occurrences=book),
        polib.POEntry(msgctxt="script", msgid="Get down.", msgstr="趴下。", comment="tutorial_clip:t01.ogg", occurrences=tut),
    ]
    repo = _make_mini_repo(tmp_path, tw, [])
    bundle, _ = build_mod.compile_lang_bundle(repo, "zh_TW")
    assert set(bundle) == {"lang", "ui", "sinks", "tutorial_clips"}
    assert bundle["ui"] == {
        "OPTIONS": "選項",
        "script\u0004OVER": "越過",
        "scripts/ui/hover_plate.gdc\u0004OVER": "結束",
        "script\u0004Rifle squad": "步槍班",
        "script\u0004RIFLE SQUAD": "步槍班",
    }
    assert bundle["tutorial_clips"] == {"t01.ogg": "趴下。"}
    assert bundle["sinks"] == SINKS


@pytest.mark.parametrize("lang,town,village,raid", [("zh_TW", "城鎮", "村莊", "突襲"), ("zh_CN", "城镇", "村庄", "突袭")])
def test_composed_hud_and_report_text(lang: str, town: str, village: str, raid: str) -> None:
    bundle, rows = build_mod.compile_lang_bundle(ROOT, lang)
    ui = bundle["ui"]
    assert ui["script\u0004END"] == "END"
    assert ui["scripts/ui/royale_pact_panel.gdc\u0004END"] == "解盟"
    # 熱鍵頁的 HOME 經 Dossier 會查兩次：第一次照抄，第二次不能再換成「已返營」；鍵盤圖直接畫，照抄即可
    shown = ui["scripts/ui/hotkeys_page.gdc\u0004HOME"]
    assert shown.strip("\u200b") == ui["scripts/ui/hotkey_board.gdc\u0004HOME"] == "HOME" and "script\u0004" + shown not in ui
    # 方向鍵和操控無人機的 LEFT、RIGHT 指令查到同一條，兩種都要讀得通；清單與鍵盤圖同字
    for key, way in (("UP", "上"), ("DOWN", "下"), ("LEFT", "左"), ("RIGHT", "右")):
        assert ui["scripts/ui/hotkeys_page.gdc\u0004" + key] == ui["scripts/ui/hotkey_board.gdc\u0004" + key] == "向" + way
    # 同字不同義：熱鍵指令和戰俘的「前線」、天氣和「清除」「雪地」
    page, bar = "scripts/ui/hotkeys_page.gdc\u0004", "scripts/ui/campaign_top_bar.gdc\u0004"
    assert ui[page + "FORWARD"] == ("前進" if lang == "zh_TW" else "前进") != ui["script\u0004FORWARD"]
    assert ui[bar + "CLEAR"] != ui["script\u0004CLEAR"] and ui[bar + "SNOW"] != ui["script\u0004SNOW"]
    assert "script\u0004raid" not in ui and "script\u0004over" not in ui
    ps = patterns_mod.PatternSet([patterns_mod.Pattern(**p) for p in rows])
    exact = {k.split("\u0004", 1)[1]: v for k, v in ui.items() if k.startswith("script\u0004")}
    neutral, enemy = ("無人控制", "敵軍") if lang == "zh_TW" else ("无人控制", "敌军")
    for src, noun in (("TOWN", town), ("VILLAGE", village)):
        assert ps.resolve(f"5 {src}S UNHELD", exact) == f"5 座{noun}{neutral}"
        assert ps.resolve(f"{src} UNHELD", exact) == noun + neutral
        assert ps.resolve(f"2 OF 5 {src}S HELD", exact) == f"已控制 2/5 座{noun}"
        assert ps.resolve(f"{src} HELD", exact) == "已控制" + noun
        assert ps.resolve(f"ENEMY HOLDS {src}", exact) == f"{enemy}控制{noun}"
        assert ps.resolve(f"ENEMY HOLDS 2 {src}S", exact) == f"{enemy}控制 2 座{noun}"
    assert ps.resolve("RAID CALLED OFF", exact) == raid + "已取消"
    for side, tw, cn in (
        ("on our left", "左", "左"), ("on our right", "右", "右"), ("in front of us", "前", "前"),
        ("behind us", "後", "后"), ("behind us, on our left", "左後", "左后"), ("behind us, on our right", "右後", "右后"),
    ):
        message = f"They are laying a bridge {side}."
        expected = f"敵軍正在我們{tw}方架橋" if lang == "zh_TW" else f"敌军正在我们{cn}方架桥"
        assert ps.resolve(message, exact) == expected + "。"
        assert ps.resolve(message[:-1].upper(), exact) == expected
    prefix = "scripts/ui/after_action.gdc\u0004"
    exact.update({k.removeprefix(prefix): v for k, v in ui.items() if k.startswith(prefix)})
    assert ps.resolve("Raid called off", exact) == raid + "已取消"
    report = ps.resolve("The raid is called off: it was not strong enough to win. Nobody came.", exact)
    assert report == raid + "已取消：" + exact["it was not strong enough to win."] + exact["Nobody came."]
    # 存檔頁：清單右欄整行大寫、失敗理由轉大寫後接在前句後面
    exact.update({k: v for k, v in ui.items() if "\u0004" not in k})
    row = ps.resolve("NEWEST DAMAGED · SKIRMISH RTS · VILLAGE · 12:30 · TODAY 06:12", exact)
    assert row == f"{exact['NEWEST DAMAGED · ']}{exact['SKIRMISH RTS']} · {village} · 12:30 · 今天 06:12"
    why = ps.resolve("NOT SAVED: CANNOT WRITE (12).", exact)
    assert why == ("存檔失敗：無法寫入（12）。" if lang == "zh_TW" else "存档失败：无法写入（12）。")


@pytest.mark.parametrize("lang", ["zh_TW", "zh_CN"])
def test_names_command_sides_and_report_lines(lang: str) -> None:
    """issue 58：士兵姓名和詞條同字、陣營按鈕只翻一邊、戰後報告整句英文。查表順序同 translator.gd _exact。"""
    tw = lang == "zh_TW"
    bundle, rows = build_mod.compile_lang_bundle(ROOT, lang)
    ui = bundle["ui"]
    ps = patterns_mod.PatternSet([patterns_mod.Pattern(**p) for p in rows])

    def show(src: str, file: str = "") -> str:
        view = {k: v for k, v in ui.items() if "\u0004" not in k}
        for ctx in ("script", file):
            view.update({k.split("\u0004", 1)[1]: v for k, v in ui.items() if ctx and k.startswith(ctx + "\u0004")})
        return ps.resolve(src, view)

    aar, card = "scripts/ui/after_action.gdc", "scripts/ui/dossier.gdc"
    pvt, recruit, lt = ("二兵", "新兵", "中尉") if tw else ("列兵", "新兵", "中尉")
    # 遊戲姓名表裡曾經有同字詞條的姓和名；名單大寫、戰後報告首字大寫
    for name in ("REYES KOWALSKI OKAFOR SANTOS BAKER DUBOIS HANSEN NOVAK LINDQVIST BRENNAN SCHMIDT TANAKA ADEBAYO MORENO ROSSI KIM"
                 " OSEI MARTIN PRICE PETROV JAMES DMITRI IVAN SERGEI NIKOLAI PAVEL ANDREI MIKHAIL YURI OLEG VIKTOR FYODOR"
                 " AKHTAR HAIDER ILIC KOVAL SOUSA ARTHUR CHARLES EDWARD FRANCIS GEORGE HENRY HUGH LEV RICHARD ROBERT THOMAS WALTER").split():
        for form in (name, name.capitalize()):
            assert show(form, card) == "" and show(form) == "", form
            assert show(f"PVT {form}", card) == f"{pvt} {form}"
    assert show("SCHMIDT. DOES IT MATTER?", card).startswith("SCHMIDT。")
    assert show("RECRUIT KARIM", card) == f"{recruit} KARIM" and show("Recruit Karim", aar) == f"{recruit} Karim"
    assert show("LT PETROV", card) == f"{lt} PETROV" and show("LT COL", card) == "中校"
    # 戰後報告照片下面是軍階加全名
    assert show("Recruit Karim Aliyev", aar) == f"{recruit} Karim Aliyev" and show("LT Ivan Petrov", aar) == f"{lt} Ivan Petrov"
    # 真的當單字用的地方照翻
    assert show("PRICE", "scripts/ui/workshop_page.gdc") == ("價格" if tw else "价格")

    sides = {"BLUE": "藍方", "RED": "紅方", "REBELS": "叛軍", "BLUE II": "藍方 II", "RED II": "紅方 II", "MILITIA": "民兵"} if tw else {
        "BLUE": "蓝方", "RED": "红方", "REBELS": "叛军", "BLUE II": "蓝方 II", "RED II": "红方 II", "MILITIA": "民兵"}
    for side, word in sides.items():
        for file in ("scripts/ui/sandbox_mind.gdc", card):
            assert show(f"COMMAND {side}", file) == ("指揮" if tw else "指挥") + word

    # 標題：人和小隊是陣亡，據點與基地才是失守
    assert show("Taken", aar) == "被俘"
    assert show("B lost", aar) == "B 失守" and show("Base lost", aar) == "基地失守"
    assert show("Squad 2 lost", aar) == ("第 2 小隊全軍覆沒" if tw else "第 2 小队全军覆没")
    for src, zh_tw, zh_cn in (
        ("Put down 1, the longest at 126 m", "擊倒 1 人，最遠達 126 公尺", "击倒 1 人，最远达 126 米"),
        ("Took 1 prisoner", "俘虜 1 人", "俘虏 1 人"),
        ("Squad 2   01:09", "第 2 小隊   01:09", "第 2 小队   01:09"),
        # 地點為空、字母結尾、「附近」三種，前後空格都要對
        ("We lost our base at our base.", "我方的基地失守。", "我方的基地失守。"),
        ("Their base north-east of B fell.", "敵方的基地在據點 B 的東北方被攻陷。", "敌方的基地在据点 B 的东北方被攻陷。"),
        ("PFC Price took 3 prisoners, the first.", "一等兵 Price 前後共俘虜了 3 人。", "一等兵 Price 先后共俘虏 3 人。"),
        ("They took PVT Price prisoner at B.", "敵軍在據點 B 俘虜了 二兵 Price。", "敌军在据点 B 俘虏了 列兵 Price。"),
        ("They took one of ours prisoner near B.", "敵軍在據點 B 附近俘虜了 我方一名士兵。", "敌军在据点 B 附近俘虏了 我方一名士兵。"),
        # 陣亡句套戰績、連續擊倒套晉升：最深的巢狀
        ("PVT Price, a rifleman of Squad 2, was killed north-east of B at 1:01:09. He had put down 3, destroyed an M1A2 and taken 1 prisoner.",
         "第 2 小隊的步槍兵 二兵 Price 於 1:01:09 在據點 B 的東北方陣亡。此前他已擊倒 3 人、摧毀一輛 M1A2，並俘虜 1 人。",
         "第 2 小队的步枪兵 列兵 Price 于 1:01:09 在据点 B 的东北方阵亡。此前他已击倒 3 人、摧毁一辆 M1A2，并俘虏 1 人。"),
        ("Recruit Karim put down 4 men in 12 seconds at B. Karim rose to Fighter for it.",
         "12 秒內，新兵 Karim 在據點 B 連續擊倒了 4 人。Karim 因此晉升為戰士。",
         "12 秒内，新兵 Karim 在据点 B 接连击倒了 4 人。Karim 因此晋升为战士。"),
        # 車種自己也要套樣板，多一層
        ("Made Corporal at 01:09 at B, for a share in an M1A2 destroyed", "於 01:09在據點 B，因參與摧毀 一輛 M1A2，獲任命為下士",
         "于 01:09在据点 B，因参与摧毁 一辆 M1A2，被任命为下士"),
        ("JR SGT Petrov was made Sergeant at 01:09 at B, for a share in an M119 Howitzer destroyed.",
         "下士 Petrov 於 01:09在據點 B，因參與摧毀 一門M119 榴彈砲，獲任命為中士。",
         "下士 Petrov 于 01:09在据点 B，因参与摧毁 一门M119 榴弹炮，被任命为中士。"),
    ):
        assert show(src, aar) == (zh_tw if tw else zh_cn)


def test_auto_patterns_cover_plural_slots_numbers_and_skip_loose_templates() -> None:
    po = polib.POFile()
    for msgid, msgstr in [
        ("%d TYRE%s BLOWN", "%d 條輪胎%s 爆胎"),
        ("A MINUTE, %d LORR%s", "每分鐘 %d 輛卡車%s"),
        ("{NAME}, GO {SIDE}! {ROUTE}!", "{NAME}，往{SIDE}走！{ROUTE}！"),
        ("%.1f M", "%.1f 公尺"),
        ("%d M", "%d 公尺"),
        ("[color=%s]%s DOWN[/color]", "[color=%s]%s 倒地[/color]"),
        ("%s.", "%s。"),
        ("%d IN   %d MAGS   %d NADES%s", "%d 發   %d 個彈匣   %d 枚手榴彈%s"),
        ("%s joined", "%s 加入了"),
        ("STATUS: %s", "狀態：%s"),
        ("R+RIGHT-CLICK", "R+滑鼠右鍵"),
        ("behind your vehicles: they reverse. R twice", "在載具後方按一下即可倒車。連按兩下 R"),
        ("%s has lost its last base", "%s 已失去最後一座基地"),
        ("%s JOINED THE SQUAD", "%s 歸隊"),
        ("%s joined the squad", "%s 加入小隊"),
        ("Next%s%s.", "下一步%s%s。"),
        ("%s · %s'S GAME · %d MS", "%s · %s 的遊戲 · %d 毫秒"),
        ("%s'S GAME IS NOT RESPONDING · %d S", "%s 的遊戲沒有回應 · %d 秒"),
        ("%s's computer", "%s 的電腦"),
        ("Waiting for %s to be ready.", "等待 %s 就緒。"),
        ("%s left the lobby. Press START again.", "%s 已離開大廳。請再按一次「開始」。"),
        ("%s Try again, or ask %s.", "%s 請再試一次，或詢問 %s。"),
        ("%s. %s's game, %d ms", "%s。%s 的對戰，%d 毫秒"),
        ("%s. Open %s", "%s。開啟%s"),
        (". Open %s", "。打開%s"),
    ]:
        po.append(polib.POEntry(msgctxt="script", msgid=msgid, msgstr=msgstr))
    pats = patterns_mod.auto_patterns(po)
    ps = patterns_mod.PatternSet(pats)
    lookup = {"LEFT": "左", "JONES": "瓊斯", "  SMOKE": "  煙霧彈", "RED": "紅方"}

    def run(s: str) -> str | None:
        i = ps.first_hit(s)
        return None if i is None else patterns_mod.expand(pats[i].replace, pats[i].compiled.search(s), lookup)

    assert run("3 TYRES BLOWN") == "3 條輪胎爆胎"  # 複數字尾不進譯文，夾在中文之間的空白一併拿掉
    assert run("1 TYRE BLOWN") == "1 條輪胎爆胎"
    assert run("A MINUTE, 2 LORRIES") == "每分鐘 2 輛卡車"
    assert run("SMITH, GO LEFT! THE DITCH!") == "SMITH，往左走！THE DITCH！"  # {SLOT} 依名稱對應並再翻一次
    assert run("1.5 M") == "1.5 公尺" and run("12 M") == "12 公尺"  # 有小數的先試，整數不被搶
    assert run("[color=#c33]JONES DOWN[/color]") == "[color=#c33]瓊斯 倒地[/color]"  # BBCode 屬性值不翻
    assert run("ANYTHING.") is None  # 「%s.」會吃掉任何句子，不產生樣板
    assert run("F8+RIGHT-CLICK") == "F8+滑鼠右鍵"
    assert run("behind your vehicles: they reverse. F8 twice") == "在載具後方按一下即可倒車。連按兩下 F8"
    assert run("RED · LEFT'S GAME · 35 MS") == "紅方 · LEFT 的遊戲 · 35 毫秒"
    assert run("RED'S GAME IS NOT RESPONDING · 5 S") == "RED 的遊戲沒有回應 · 5 秒"
    assert run("RED's computer") == "RED 的電腦"
    assert run("Waiting for RED to be ready.") == "等待 RED 就緒。"
    assert ps.resolve("RED left the lobby. Press START again.", lookup) == "RED 已離開大廳。請再按一次「開始」。"
    assert ps.resolve("Wrong password. Try again, or ask RED.", lookup | {"Wrong password.": "密碼錯誤。"}) == (
        "密碼錯誤。 請再試一次，或詢問 RED。"
    )
    assert run("LEFT. RED's game, 5 ms") == "左。RED 的對戰，5 毫秒"
    assert run("NextABC.") == "下一步ABC。"
    assert run("Next.") == "下一步。"
    assert run(". Open RED") == "。打開紅方"
    assert run("JONES. Open RED") == "瓊斯。開啟紅方"
    # 字母緊接的 %s 也可能是以空白開頭的附註，不只是複數字尾
    assert run("30 IN   4 MAGS   2 NADES") == "30 發   4 個彈匣   2 枚手榴彈"
    assert run("30 IN   4 MAGS   2 NADES  SMOKE") == "30 發   4 個彈匣   2 枚手榴彈  煙霧彈"
    assert run("王小明 joined") is None  # 加入和離開只在聊天系統訊息套用，不是通用句型
    assert run("STATUS: ") == "狀態："  # 文字槽可以是空的
    assert run("已經是中文") is None
    # 遊戲把整句 to_upper() 再畫：大寫字面的變體也套得到，但排在原本就是大寫的條目之後
    assert run("RED HAS LOST ITS LAST BASE") == "紅方 已失去最後一座基地"
    assert run("RED JOINED THE SQUAD") == "紅方 歸隊"


def test_verify_passes_clean_bilingual_entries(tmp_path: Path) -> None:
    tw = [
        polib.POEntry(msgctxt="ui", msgid="SINGLE PLAYER", msgstr="單人遊戲", occurrences=[("scripts/ui/tester_menu.gd", "872")]),
        polib.POEntry(msgctxt="script", msgid="NEEDS A MEDIC", msgstr="需要醫護兵", occurrences=[("scripts/ui/hover_plate.gd", "487")]),
        polib.POEntry(msgctxt="script", msgid="ATGM READY (%d)", msgstr="反戰車飛彈就緒（%d）", occurrences=[("scripts/ui/hover_plate.gd", "490")]),
        # 規則的例外不能誤報：步兵战车／作战车辆、人名裡的「米」、數字＋公尺
        polib.POEntry(msgctxt="script", msgid="the Bradley IFV", msgstr="布萊德雷步兵戰車", occurrences=[("scripts/ui/hover_plate.gd", "491")]),
        polib.POEntry(msgctxt="script", msgid="fighting vehicles", msgstr="輛戰鬥車輛", occurrences=[("scripts/ui/hover_plate.gd", "492")]),
        polib.POEntry(msgctxt="script", msgid="Mikhail is %d m out", msgstr="米哈伊爾在 %d 公尺外", occurrences=[("scripts/ui/hover_plate.gd", "493")]),
        # 照抄原文的條目不是譯文，不套用兩岸用語規則
        polib.POEntry(msgctxt="script", msgid="“DEFILADE”", msgstr="“DEFILADE”", occurrences=[("scripts/ui/hover_plate.gd", "494")]),
    ]
    cn = [
        polib.POEntry(msgctxt="ui", msgid="SINGLE PLAYER", msgstr="单人游戏", occurrences=[("scripts/ui/tester_menu.gd", "872")]),
        polib.POEntry(msgctxt="script", msgid="NEEDS A MEDIC", msgstr="需要医疗兵", occurrences=[("scripts/ui/hover_plate.gd", "487")]),
        polib.POEntry(msgctxt="script", msgid="ATGM READY (%d)", msgstr="反坦克导弹就绪（%d）", occurrences=[("scripts/ui/hover_plate.gd", "490")]),
        polib.POEntry(msgctxt="script", msgid="the Bradley IFV", msgstr="布雷德利步兵战车", occurrences=[("scripts/ui/hover_plate.gd", "491")]),
        polib.POEntry(msgctxt="script", msgid="fighting vehicles", msgstr="辆作战车辆", occurrences=[("scripts/ui/hover_plate.gd", "492")]),
        polib.POEntry(msgctxt="script", msgid="Mikhail is %d m out", msgstr="米哈伊尔在 %d 米外", occurrences=[("scripts/ui/hover_plate.gd", "493")]),
        polib.POEntry(msgctxt="script", msgid="“DEFILADE”", msgstr="“DEFILADE”", occurrences=[("scripts/ui/hover_plate.gd", "494")]),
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
        ("結束", "结束", "script:scripts/ui/other.gd", "OVER", "逐檔條目"),
        ("結束", "结束", "ui:scripts/ui/hover_plate.gd", "OVER", "msgctxt/zh_TW"),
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


# 簡繁轉換工具實際的輸出（OpenCC t2s／s2t），verify 要擋下
@pytest.mark.parametrize(
    ("lang", "text", "banned"),
    [
        ("zh_CN", "按住鼠标中键并拖曳", "拖曳"),
        ("zh_CN", "还有 %d 公尺", "公尺"),
        ("zh_CN", "「伏击」会让他们埋伏", "「"),
        ("zh_CN", "可调用战车与武装皮卡", "战车"),
        ("zh_TW", "還有 %d 米", "re:"),
        ("zh_TW", "間隔五米！", "re:"),
        ("zh_TW", "“伏擊”", "“"),
        ("zh_TW", "讓你計程車兵進駐房屋", "計程車兵"),
    ],
)
def test_verify_catches_converter_leftovers(tmp_path: Path, lang: str, text: str, banned: str) -> None:
    msgid, clean = ("STAY %d", "留下 %d") if "%d" in text else ("STAY", "留下")
    strs = {"zh_TW": clean, "zh_CN": clean} | {lang: text}
    occ = [("scripts/ui/hover_plate.gd", "10")]
    repo = _make_mini_repo(
        tmp_path,
        [polib.POEntry(msgctxt="script", msgid=msgid, msgstr=strs["zh_TW"], occurrences=occ)],
        [polib.POEntry(msgctxt="script", msgid=msgid, msgstr=strs["zh_CN"], occurrences=occ)],
    )
    fails, _ = verify_mod.run_verify(repo)
    assert fails and all(f.startswith(f"[兩岸用語/{lang}]") for f in fails), fails
    assert any(banned in f for f in fails), fails


def test_verify_reports_broken_locale_regex(tmp_path: Path) -> None:
    repo = _make_mini_repo(tmp_path, [], [])
    with (repo / "glossary" / "locale.tsv").open("a", encoding="utf-8", newline="\n") as fh:
        fh.write("zh_TW\tre:(\t\t\t\n")
    fails, _ = verify_mod.run_verify(repo)
    assert fails and all(f.startswith("[locale]") for f in fails), fails


@pytest.mark.parametrize(
    ("rel", "line"),
    [
        ("scripts/x.py", "import opencc"),
        ("pyproject.toml", 'dependencies = ["zhconv>=1.4"]'),
        (".github/workflows/x.yml", "run: uv run --with hanziconv python t.py"),
        ("install.ps1", "[Microsoft.VisualBasic.Strings]::StrConv($s, [Microsoft.VisualBasic.VbStrConv]::SimplifiedChinese)"),
        ("install.ps1", "$t = [Microsoft.VisualBasic.Strings]::StrConv($s, 'TraditionalChinese')"),
        ("scripts/icu.py", 'Transliterator.createInstance("Simplified-Traditional")'),
    ],
)
def test_verify_rejects_chinese_converters(tmp_path: Path, rel: str, line: str) -> None:
    repo = _make_mini_repo(tmp_path, [], [])
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(line + "\n", encoding="utf-8")
    fails, _ = verify_mod.run_verify(repo)
    assert fails and all(f.startswith("[簡繁轉換工具]") for f in fails), fails


def test_verify_converter_scan_skips_itself_and_bytecode(tmp_path: Path) -> None:
    repo = _make_mini_repo(tmp_path, [], [])
    (repo / "scripts" / "__pycache__").mkdir(parents=True)
    (repo / "scripts" / "__pycache__" / "x.cpython-312.pyc").write_bytes(b"\x00opencc\x00")
    (repo / "scripts" / "verify.py").write_text('CONVERTER_RE = "opencc"\n', encoding="utf-8")
    fails, _ = verify_mod.run_verify(repo)
    assert fails == []


@pytest.mark.parametrize(("msgid", "bad"), [("  +%d", "+%d 人"), ("ROUND\nOVER", "回合結束")])
def test_verify_requires_same_edge_spaces_and_newlines(tmp_path: Path, msgid: str, bad: str) -> None:
    occ = [("scripts/ui/hover_plate.gd", "10")]
    good = "  +%d 人" if msgid.startswith(" ") else "回合\n結束"
    repo = _make_mini_repo(
        tmp_path,
        [polib.POEntry(msgctxt="script", msgid=msgid, msgstr=bad, occurrences=occ)],
        [polib.POEntry(msgctxt="script", msgid=msgid, msgstr=good, occurrences=occ)],
    )
    fails, _ = verify_mod.run_verify(repo)
    assert fails and all(f.startswith("[空白換行/zh_TW]") for f in fails), fails


def test_translate_batch_export_lists_only_blank_and_fuzzy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # export 匯出的格子，就是 merge 要求三模型候選的格子
    occ = [("scripts/core/game.gd", "1")]
    entries = lambda: [
        polib.POEntry(msgctxt="script", msgid="FIRE", msgstr="", occurrences=occ),
        polib.POEntry(msgctxt="script", msgid="MOVE", msgstr="前進", occurrences=occ),
        polib.POEntry(msgctxt="script", msgid="HOLD", msgstr="守住", flags=["fuzzy"], occurrences=occ),
    ]
    repo = _make_mini_repo(tmp_path / "repo", entries(), entries())
    monkeypatch.setattr(translate_batch, "ROOT", repo)
    out = tmp_path / "out"
    assert translate_batch.cmd_export(type("A", (), {"batch_size": 120, "out": out, "all": False})()) == 0
    rows = (out / "batch_001.tsv").read_text(encoding="utf-8").splitlines()[1:]
    assert [r.split("\t")[3] for r in rows] == ["FIRE", "HOLD"]


MODEL_TSV_HEAD = "id\tctx\tlocations\ten\tzh_TW\tzh_CN\tglossary_hits\tnote\n"
DIFF_HEAD = "status\tctx\ten\topus_TW\tneon_TW\tastra_TW\topus_CN\tneon_CN\tastra_CN\tzh_TW\tzh_CN\n"
FINAL_HEAD = "id\tctx\ten\tzh_TW\tzh_CN\n"


def test_translate_batch_diff_flags_missing_model_and_merge_keeps_spaces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 拼接片段 "  +%d" 的前導空白是原文的一部分；Neon 漏翻一格時那一格不能只靠兩個模型定案
    rows = {
        "opus": "1\tscript\ta:1\t  +%d\t  +%d 人\t  +%d 人\t\t\n2\tscript\ta:2\tBASE LOST\t基地失守\t基地失守\t\t\n",
        "neon": "1\tscript\ta:1\t  +%d\t  +%d 人\t  +%d 人\t\t\n2\tscript\ta:2\tBASE LOST\t基地失守\n",  # 模型輸出被截斷的短列
        "astra": "1\tscript\ta:1\t  +%d\t  +%d 人\t  +%d 人\t\t\n2\tscript\ta:2\tBASE LOST\t基地失守\t基地失守\t\t\n",
    }
    for m, body in rows.items():
        (tmp_path / f"{m}.tsv").write_text(MODEL_TSV_HEAD + body, encoding="utf-8")
    out = tmp_path / "diff.tsv"
    args = type("A", (), {m: tmp_path / f"{m}.tsv" for m in rows} | {"out": out})()
    assert translate_batch.cmd_diff(args) == 1
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[1].startswith("AGREE\tscript\t  +%d\t") and lines[1].endswith("\t  +%d 人\t  +%d 人")
    assert lines[2].startswith("MISSING\tscript\tBASE LOST\t") and lines[2].endswith("\t基地失守\t")

    occ = [("scripts/core/game.gd", "1")]
    entries = lambda: [polib.POEntry(msgctxt="script", msgid=en, msgstr="", occurrences=occ) for en in ("  +%d", "BASE LOST")]
    repo = _make_mini_repo(tmp_path / "repo", entries(), entries())
    monkeypatch.setattr(translate_batch, "ROOT", repo)
    assert translate_batch.cmd_merge(type("A", (), {"files": [out]})()) == 0
    tw = {e.msgid: e.msgstr for e in polib.pofile(str(repo / "data" / "zh_TW.po"))}
    cn = {e.msgid: e.msgstr for e in polib.pofile(str(repo / "data" / "zh_CN.po"))}
    assert tw == {"  +%d": "  +%d 人", "BASE LOST": "基地失守"}
    assert cn == {"  +%d": "  +%d 人", "BASE LOST": ""}


@pytest.mark.parametrize(
    ("body", "rc"),
    [
        (FINAL_HEAD + "1\tscript\tFIRE\t開火\t开火\n", 1),  # 新字串只附定案
        (
            DIFF_HEAD
            + "AGREE\tscript\tFIRE\t開火\t開火\t開火\t开火\t开火\t开火\t開火\t开火\n"
            + "DIFF\tscript\tHOLD\t固守\t固守\t固守\t坚守\t\t坚守\t固守\t坚守\n",
            1,
        ),  # fuzzy 那條少了 Neon 的簡中：整批不寫，合法的 FIRE 也不寫
        (FINAL_HEAD + "1\tscript\tMOVE\t移動\t移动\n", 0),  # 修正已翻譯的條目
        (FINAL_HEAD + "1\tscript\tHOLD\t固守\t坚守\n", 1),  # fuzzy 等同新字串
    ],
)
def test_translate_batch_merge_requires_three_models_for_new_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str, rc: int) -> None:
    occ = [("scripts/core/game.gd", "1")]

    def entries(moved: str, held: str) -> list[polib.POEntry]:
        return [
            polib.POEntry(msgctxt="script", msgid="FIRE", msgstr="", occurrences=occ),
            polib.POEntry(msgctxt="script", msgid="MOVE", msgstr=moved, occurrences=occ),
            polib.POEntry(msgctxt="script", msgid="HOLD", msgstr=held, flags=["fuzzy"], occurrences=occ),
        ]

    repo = _make_mini_repo(tmp_path / "repo", entries("前進", "守住"), entries("前进", "守住"))
    monkeypatch.setattr(translate_batch, "ROOT", repo)
    before = {lang: (repo / "data" / f"{lang}.po").read_bytes() for lang in ("zh_TW", "zh_CN")}
    (tmp_path / "in.tsv").write_text(body, encoding="utf-8")
    assert translate_batch.cmd_merge(type("A", (), {"files": [tmp_path / "in.tsv"]})()) == rc
    after = {lang: (repo / "data" / f"{lang}.po").read_bytes() for lang in ("zh_TW", "zh_CN")}
    if rc:
        assert after == before
    else:
        moved = {lang: next(e.msgstr for e in polib.pofile(str(repo / "data" / f"{lang}.po")) if e.msgid == "MOVE") for lang in before}
        assert moved == {"zh_TW": "移動", "zh_CN": "移动"}


@pytest.mark.parametrize(("rel", "ok"), [("scripts/weapons/scope_view.gd", True), ("scripts/ui/scope_view.gd", False)])
def test_verify_per_file_script_ctx_must_name_a_sink_file(tmp_path: Path, rel: str, ok: bool) -> None:
    occ = [("scripts/ui/hover_plate.gd", "10"), (rel, "20")]
    tw = [polib.POEntry(msgctxt=f"script:{rel}", msgid="OVER", msgstr="偏上", occurrences=occ)]
    cn = [polib.POEntry(msgctxt=f"script:{rel}", msgid="OVER", msgstr="偏上", occurrences=occ)]
    fails, _ = verify_mod.run_verify(_make_mini_repo(tmp_path, tw, cn))
    assert (fails == []) is ok
    assert ok or all("逐檔條目" in f for f in fails)


@pytest.mark.parametrize(
    ("file_calls", "tag"),
    [({"scripts/ui/not_listed.gdc": {"words": 3}}, "不在 files"), ({"scripts/ui/trench_bar.gdc": {"words": -1}}, "必須是")],
)
def test_verify_rejects_bad_file_calls(tmp_path: Path, file_calls: dict, tag: str) -> None:
    # 檔不在 files 時執行期不會修補它，逐檔呼叫靜默失效
    repo = _make_mini_repo(tmp_path, [], [])
    p = repo / "data" / "sinks.json"
    sinks = json.loads(p.read_text(encoding="utf-8"))
    sinks["file_calls"] = file_calls
    p.write_text(json.dumps(sinks, ensure_ascii=False), encoding="utf-8", newline="\n")
    fails, _ = verify_mod.run_verify(repo)
    hits = [f for f in fails if "file_calls" in f]
    assert len(hits) == 1 and tag in hits[0], fails


@pytest.mark.skipif(not (ROOT / "dist" / "hid.dll").exists(), reason="需先編譯 dist/hid.dll")
def test_hid_dll_deps_and_marker_export() -> None:
    dll_path = ROOT / "dist" / "hid.dll"
    deps, has_marker = build_mod.inspect_pe_imports_and_marker(dll_path)
    assert has_marker is True
    assert [d.upper() for d in deps] == ["KERNEL32.DLL"]
    loaded = ctypes.CDLL(str(dll_path))
    assert loaded.defilade_zh_loader_version() == 100


@pytest.mark.skipif(not GDRE_EXE.exists(), reason="需要 gdre_tools（內建 Godot）執行 update.gd")
def test_update_check_reads_tag_from_redirect_and_compares_numerically(tmp_path: Path) -> None:
    rel = "https://github.com/Minidoracat/Defilade_zh/releases"
    parse_cases = [
        ["Content-Type: text/html", f"Location: {rel}/tag/v0.2.2"],
        [f"location: {rel}/tag/v0.2.2  "],
        [f"Location: {rel}"],  # 還沒有任何 Release：轉去列表頁
        ["Content-Length: 0"],
        ["Location: /releases/tag/v0.2.5"],  # 鏡像回相對網址
    ]
    newer_cases = [
        ["v0.2.4", "v0.2.3"], ["v0.2.3", "v0.2.3"], ["v0.2.2", "v0.2.3"], ["v0.10.0", "v0.9.9"], ["v1.0.0", "v0.99.99"],
        ["v0.2.4", "v0.2.3-dev"], ["v0.2.4-beta", "v0.2.3"], ["v0.2.4/x", "v0.2.3"], ["V0.2.4", "v0.2.3"],
        ["v12345.0.0", "v0.2.3"], ["", "v0.2.3"], ["v0.2.4", ""],
    ]
    (tmp_path / "cases.json").write_text(json.dumps([parse_cases, newer_cases]), encoding="utf-8")
    _run_gd_script(
        tmp_path,
        """extends SceneTree
func _init():
	var d := OS.get_environment("DZH_DIR")
	var U = load(OS.get_environment("DZH_ROOT") + "/mod/defilade_zh/update.gd")
	var cases = JSON.parse_string(FileAccess.get_file_as_string(d + "/cases.json"))
	var out := [[], []]
	for h in cases[0]:
		out[0].append(U.parse(PackedStringArray(h)))
	for c in cases[1]:
		out[1].append(U.newer(c[0], c[1]))
	var f := FileAccess.open(d + "/out.json", FileAccess.WRITE)
	f.store_string(JSON.stringify(out))
	f.close()
	quit()
""",
        {"DZH_ROOT": ROOT.as_posix(), "DZH_DIR": tmp_path.as_posix()},
    )
    parsed, newer = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert parsed == ["v0.2.2", "v0.2.2", "", "", "v0.2.5"]
    assert newer == [True, False, False, True, True, True, False, False, False, False, False, False]


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 Node.js")
def test_mirror_worker_whitelist_and_upstreams() -> None:
    subprocess.run(["node", str(ROOT / "tests" / "mirror_test.mjs")], check=True, timeout=60)


@pytest.mark.parametrize("shell", ["powershell", "pwsh"])
def test_install_ps1_cached_launcher(tmp_path: Path, installer_site, shell: str) -> None:
    if not shutil.which(shell):
        pytest.skip(f"需要 {shell}")
    base, files, hits = installer_site
    path = "/api/scripts/install.ps1"
    game = tmp_path / "My game"
    game.mkdir()
    (game / "Defilade.exe").touch()

    def run(command: str):
        # PowerShell 7 的 Clear-Host 要移動實體游標；擷取輸出時以換頁字元分隔畫面。
        return subprocess.run(
            [shell, "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; function Clear-Host { [Console]::Write([char]12) }; " + command],
            env={**os.environ, "APPDATA": str(tmp_path / "appdata")},
            input="L\n1\nQ\n", capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )

    entry = f"irm {base}/install.ps1"
    real = files[path]
    files[path] = 200, b"Write-Output 'older'\r\n# Defilade_zh install.ps1 EOF\r\n"
    first = run(f"{entry} | iex")
    assert first.returncode == 0 and "older" in first.stdout, first.stderr

    files[path] = real
    menu = run(f"& ([scriptblock]::Create(({entry}))) -GameDir '{game}' -ZipPath 'local file.zip' -Uninstall:$false")
    assert menu.returncode == 0 and "安裝來源：local file.zip" in menu.stdout and str(game) in menu.stdout, menu.stdout + menu.stderr
    assert hits[::2] == ["/install.ps1"] * 2
    assert hits[1] != hits[3] and all(p.startswith(path + "?ref=main&t=") for p in hits[1::2]), hits

    stale = """$old = "Write-Output 'stale-installer'`n# Defilade_zh install.ps1 EOF"
$response = @{StatusCode=200;Content=$old;RawContentStream=[IO.MemoryStream]::new([Text.Encoding]::UTF8.GetBytes($old))}
"""
    for status, suffix in [(200, b""), (503, b"\n# Defilade_zh install.ps1 EOF")]:
        files[path] = status, b"Write-Output 'ran-unexpectedly'" + suffix
        bad = run(stale + f"{entry} | iex")
        assert bad.returncode != 0 and "ran-unexpectedly" not in bad.stdout and "stale-installer" not in bad.stdout, bad.stdout + bad.stderr
        assert hits[-1].startswith(path + "?"), hits

    files["/scripts/install.ps1"] = real
    for status in (403, 429):
        files[path] = status, b"rate limited"
        backup = run(f"& ([scriptblock]::Create(({entry}))) -GameDir '{game}' -ZipPath 'local file.zip'")
        assert backup.returncode == 0 and "安裝來源：local file.zip" in backup.stdout, backup.stdout + backup.stderr
        assert hits[-1] == "/scripts/install.ps1"


@pytest.mark.skipif(shutil.which("powershell") is None, reason="需要 Windows PowerShell")
@pytest.mark.parametrize("mirror", ["github", "ok", "tampered", "down", "menu_tampered"])
def test_install_ps1_mirror_line_and_github_fallback(tmp_path: Path, mirror: str) -> None:
    import hashlib
    import http.server
    import io
    import threading
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hid.dll", b"MZ defilade_zh_loader_version")
        zf.writestr("defilade_zh/bootstrap.gd", "")
        zf.writestr("defilade_zh/VERSION", "v9.9.9\n")
        zf.writestr("defilade_zh/config.cfg", 'lang = "auto"\n')
    data = buf.getvalue()
    name = "Defilade_zh-win64-v9.9.9.zip"
    sums = f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode()
    hits: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self) -> None:
            self._reply(head=True)

        def do_GET(self) -> None:
            self._reply(head=False)

        def _reply(self, head: bool) -> None:
            hits.append(self.path)
            port = self.server.server_port
            files = {
                f"/m/releases/download/v9.9.9/{name}": data if mirror == "ok" else data[:-1] + b"x",
                "/m/releases/download/v9.9.9/SHA256SUMS.txt": sums,
                "/api/repos/Minidoracat/Defilade_zh/releases/latest": json.dumps({"tag_name": "v9.9.9", "assets": [
                    {"name": name, "browser_download_url": f"http://127.0.0.1:{port}/gh/{name}"},
                    {"name": "SHA256SUMS.txt", "browser_download_url": f"http://127.0.0.1:{port}/gh/SHA256SUMS.txt"}]}).encode(),
                f"/gh/{name}": data,
                "/gh/SHA256SUMS.txt": sums,
            }
            if self.path == "/m/releases/latest":
                self.send_response(302)
                self.send_header("Location", "/releases/tag/v9.9.9")
                self.end_headers()
                return
            if mirror == "menu_tampered":
                files["/api/repos/Minidoracat/Defilade_zh/releases/tags/v9.9.9"] = files.pop(
                    "/api/repos/Minidoracat/Defilade_zh/releases/latest")
            body = files.get(self.path)
            self.send_response(200 if body is not None else 404)
            if self.path.startswith("/api/"):
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body or b"")))
            self.end_headers()
            if body and not head:
                self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    # github：照 repo 裡的腳本（鏡像那一行是空的）；其他：模擬 Worker 把那一行換成鏡像網址（down：連不上的埠）。GitHub API 指到假伺服器
    code = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
    for old, new in [('$Mirror = ""', '$Mirror = ""' if mirror == "github" else f'$Mirror = "{base}/m"' if mirror != "down" else '$Mirror = "http://127.0.0.1:9"'),
                     ("https://api.github.com", f"{base}/api")]:
        assert old in code
        code = code.replace(old, new)
    script = tmp_path / "install.ps1"
    script.write_text(code, encoding="utf-8")
    game = tmp_path / "game"
    game.mkdir()
    (game / "Defilade.exe").write_bytes(b"")
    driver = tmp_path / "drive.ps1"
    driver.write_text(
        f"""$ErrorActionPreference = "Stop"
$env:APPDATA = '{tmp_path / "appdata"}'
$code = [Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes('{script}'))
& ([scriptblock]::Create($code)) -GameDir '{game}' {"" if mirror == "menu_tampered" else "-NoMenu -Lang zh_CN"} | Out-Null
""",
        encoding="utf-8-sig",
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver)],
            input="1\n3\n\nQ\n" if mirror == "menu_tampered" else None,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
    finally:
        server.shutdown()
    assert out.returncode == 0, out.stdout + out.stderr
    assert (game / "defilade_zh" / "VERSION").read_text(encoding="utf-8").strip() == "v9.9.9", out.stdout + out.stderr
    used_api = any(p.startswith("/api/") for p in hits)
    assert used_api == (mirror != "ok"), hits
    assert any(p.startswith("/m/") for p in hits) == (mirror in ("ok", "tampered", "menu_tampered")), hits
    if mirror == "menu_tampered":
        assert [p for p in hits if p.endswith("/latest")] == ["/m/releases/latest"]


@pytest.mark.skipif(shutil.which("powershell") is None, reason="需要 Windows PowerShell")
def test_install_ps1_update_keeps_lang_and_uninstall_cleans(tmp_path: Path) -> None:
    import zipfile

    pkg = tmp_path / "pkg.zip"
    with zipfile.ZipFile(pkg, "w") as zf:
        zf.writestr("hid.dll", b"MZ defilade_zh_loader_version")
        zf.writestr("defilade_zh/bootstrap.gd", "")
        zf.writestr("defilade_zh/VERSION", "v9.9.9\n")
        zf.writestr("defilade_zh/config.cfg", (ROOT / "mod" / "defilade_zh" / "config.cfg").read_text(encoding="utf-8"))
    game = tmp_path / "game"
    game.mkdir()
    (game / "Defilade.exe").write_bytes(b"")
    cache = tmp_path / "appdata" / "Godot" / "app_userdata" / "Defilade" / "defilade_zh"
    cache.mkdir(parents=True)
    # 照 irm 的方式取文字：UTF-8 解碼但不去掉 BOM（檔頭有 BOM 時 param 區塊會解析失敗）
    driver = tmp_path / "drive.ps1"
    driver.write_text(
        f"""$ErrorActionPreference = "Stop"
$code = [Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes('{ROOT / "scripts" / "install.ps1"}'))
$env:APPDATA = '{tmp_path / "appdata"}'
$a = @{{ GameDir = '{game}'; ZipPath = '{pkg}' }}
$cfg = '{game / "defilade_zh" / "config.cfg"}'
function Lang {{ (Select-String -Path $cfg -Pattern '^lang').Line }}
& ([scriptblock]::Create($code)) @a -Lang zh_CN | Out-Null; "1=" + (Lang)
# 玩家關掉版本檢查：更新後也要保留
(Get-Content $cfg -Encoding UTF8) -replace '^check_update = true', 'check_update = false' | Set-Content $cfg -Encoding UTF8
& ([scriptblock]::Create($code)) @a -NoMenu | Out-Null; "2=" + (Lang) + "|" + (Select-String -Path $cfg -Pattern '^check_update').Line
Set-Content -Path '{game / "hid.dll"}' -Value other
try {{ & ([scriptblock]::Create($code)) @a -NoMenu | Out-Null; "3=installed" }} catch {{ "3=refused" }}
Set-Content -Path '{game / "hid.dll"}' -Value defilade_zh_loader_version
& ([scriptblock]::Create($code)) -GameDir '{game}' -Uninstall | Out-Null; "4=" + ((Get-ChildItem '{game}').Name -join ",")
""",
        encoding="utf-8-sig",
    )
    out = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    lines = [ln for ln in out.stdout.splitlines() if ln[:2] in ("1=", "2=", "3=", "4=")]
    assert lines == ['1=lang = "zh_CN"', '2=lang = "zh_CN"|check_update = false', "3=refused", "4=Defilade.exe"], out.stdout + out.stderr
    assert cache.exists()  # 手動指定目錄，無法排除其他安裝仍在使用


@pytest.mark.parametrize("shell", ["powershell", "pwsh"])
def test_install_ps1_smart_app_control_notice(tmp_path: Path, shell: str) -> None:
    import zipfile

    if not shutil.which(shell):
        pytest.skip(f"需要 {shell}")
    with zipfile.ZipFile(tmp_path / "pkg.zip", "w") as zf:
        zf.writestr("hid.dll", b"MZ defilade_zh_loader_version")
        zf.writestr("defilade_zh/bootstrap.gd", "")
        zf.writestr("defilade_zh/config.cfg", 'lang = "auto"\n')
    game = tmp_path / "game"
    game.mkdir()
    (game / "Defilade.exe").touch()
    # 用替身餵登錄值，不讀也不改真的設定；missing 走真的 cmdlet，拿到真的「值不存在」錯誤
    driver = tmp_path / "drive.ps1"
    driver.write_text(f"""$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:APPDATA = '{tmp_path / "appdata"}'
function Get-Culture {{ @{{Name = 'en-US'}} }}
function Get-ItemProperty($Path, $LiteralPath, $Name, $ErrorAction) {{
    if ($Path -like '*Control Panel\\Desktop') {{ return @{{PreferredUILanguages = @($ui)}} }}
    if ("$LiteralPath|$Name" -ne 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\CI\\Policy|VerifiedAndReputablePolicyState') {{ throw "unexpected: $LiteralPath|$Name" }}
    if ($state -eq 'denied') {{ throw [Security.SecurityException]::new('denied') }}
    if ($state -eq 'missing') {{ return Microsoft.PowerShell.Management\\Get-ItemProperty -LiteralPath HKCU:\\Software -Name $Name -ErrorAction $ErrorAction }}
    return [pscustomobject]@{{VerifiedAndReputablePolicyState = [int]$state}}
}}
$code = [Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes('{ROOT / "scripts" / "install.ps1"}'))
foreach ($ui in 'zh-TW', 'zh-CN', 'en-US') {{
    foreach ($state in '0', '1', '2', 'missing', 'denied') {{
        "@@$ui $state"
        & ([scriptblock]::Create($code)) -GameDir '{game}' -ZipPath '{tmp_path / "pkg.zip"}' -NoMenu *>&1 | ForEach-Object {{ "$_" }}
    }}
}}
""", encoding="utf-8-sig")
    out = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert out.returncode == 0 and not out.stderr, out.stdout + out.stderr
    runs = {head: lines for head, *lines in (part.splitlines() for part in out.stdout.split("@@")[1:])}
    assert len(runs) == 15, out.stdout
    for ui, name in (("zh-TW", "「智慧型應用程式控制」"), ("zh-CN", "“智能应用控制”"), ("en-US", "Smart App Control")):
        off = runs[f"{ui} 0"]
        assert off and name not in "".join(off), off
        assert runs[f"{ui} 2"] == runs[f"{ui} missing"] == runs[f"{ui} denied"] == off, out.stdout
        *rest, notice = runs[f"{ui} 1"]
        assert rest == off and name in notice and "https://github.com/Minidoracat/Defilade_zh#win11-sac" in notice, out.stdout


@pytest.fixture
def windows_menu(tmp_path: Path):
    if not shutil.which("powershell"):
        pytest.skip("需要 Windows PowerShell")
    # 兩個 Steam 遊戲庫各裝一份正式版，選單要先挑一份
    steam, external = tmp_path / "steam", tmp_path / "External Drive"
    full = steam / "steamapps" / "common" / "Defilade"
    other = external / "steamapps" / "common" / "Defilade"
    for game in (full, other):
        game.mkdir(parents=True)
        (game / "Defilade.exe").touch()
        (game.parents[1] / "appmanifest_5246700.acf").write_text('"installdir" "Defilade"', encoding="utf-8")
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        f'"path" "{steam}"\n"path" "{external}"\n', encoding="utf-8")
    driver = tmp_path / "menu.ps1"
    driver.write_text(f"""param([string]$Target = 'All', [string]$GameDir = '', [string]$Lang = '', [switch]$Uninstall, [string]$Online = '')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:APPDATA = '{tmp_path / "appdata"}'
function Get-ItemProperty($Path) {{
    if ($Path -like '*Valve\\Steam') {{ return @{{SteamPath = '{steam}'}} }}
    return @{{PreferredUILanguages = @('en-US')}}
}}
$attempts = [Collections.Queue]::new()
foreach ($tag in $Online.Split(',')) {{ $attempts.Enqueue($tag) }}
function Invoke-RestMethod {{
    Write-Host 'Looking up...'
    $tag = $attempts.Dequeue()
    if ($tag -eq 'down') {{ throw 'offline' }}
    $assets = @(@{{name="Defilade_zh-win64-$tag.zip"}}, @{{name='SHA256SUMS.txt'}})
    if ($tag -eq 'v0.0.1') {{ $assets = @() }}
    return @{{tag_name=$tag; assets=$assets}}
}}
$zip = if ($Online) {{ '' }} else {{ '{tmp_path / "pkg.zip"}' }}
$code = [IO.File]::ReadAllText('{ROOT / "scripts" / "install.ps1"}')
& ([scriptblock]::Create($code)) -ZipPath $zip -Target $Target -GameDir $GameDir -Lang $Lang -Uninstall:$Uninstall
""", encoding="utf-8-sig")

    def menu(keys: str, *args: str) -> str:
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver), *args]
        out = subprocess.run(cmd, input=keys, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        assert out.returncode == 0, out.stdout + out.stderr
        return out.stdout

    return menu, full, other


def test_install_ps1_menu_versions_and_paths(windows_menu) -> None:
    menu, full, other = windows_menu
    for game, version in ((full, "v0.9.9"), (other, "v0.10.0")):
        (game / "hid.dll").write_bytes(b"defilade_zh_loader_version")
        mod = game / "defilade_zh"
        mod.mkdir()
        (mod / "bootstrap.gd").touch()
        (mod / "VERSION").write_text(version)
        (mod / "config.cfg").write_text('lang = "zh_TW"')

    out = menu("L\n1\nL\n2\nL\n3\nQ\n", "-Online", "v0.10.0")
    assert out.count("Looking up...") == 1
    assert "\x1b" not in out
    assert "Latest patch: v0.10.0" in out and "Installed v0.9.9  New version available" in out
    assert "補丁最新版：v0.10.0" in out and "补丁最新版：v0.10.0" in out
    assert "已安裝 v0.9.9  有新版" in out and "已安装 v0.10.0  已是最新版" in out
    assert "补丁语言：繁体中文" in out and str(full) in out and str(other) in out

    (other / "hid.dll").unlink()
    shutil.rmtree(other / "defilade_zh")
    out = menu("L\n1\n2\nT\n1\nQ\n", "-Online", "v0.10.0")
    assert "[1] 安裝中文化 v0.10.0" in out and "[1] 更新到 v0.10.0" in out
    assert out.count("Looking up...") == 1 and "先選 [2] 再選 [4]" in out

    out = menu("L\n1\n1\nR\nL\n2\n1\n\nQ\n", "-Online", "down,v0.9.0", "-GameDir", str(full))
    assert out.count("Looking up...") == 2 and "[R] 重新查詢" in out
    offline = out.rsplit("無法查詢補丁最新版。", 1)[-1].split("正在查詢補丁最新版", 1)[0]
    assert "[1]" not in offline and "[2] 切換補丁語言" in offline and "可用按鍵" in offline
    assert "本地版本较新" in out and "可能会降级" in out and "更新到" not in out
    assert (full / "defilade_zh/VERSION").read_text() == "v0.9.9"

    (full / "defilade_zh/VERSION").write_text("v0.10.0-dev")
    out = menu("L\n1\n1\n\nQ\n", "-Online", "v0.10.0", "-GameDir", str(full))
    assert "v0.10.0-dev  版本不明" in out and "可能會降版" in out
    out = menu("L\n1\nQ\n", "-Online", "v0.0.1", "-GameDir", str(full))
    last = out.rsplit("Defilade 中文化安裝工具", 1)[-1]
    assert "缺少安裝檔" in last and "[1]" not in last and "[R]" in last


def test_install_ps1_menu_selects_one_game_across_libraries(tmp_path: Path, windows_menu) -> None:
    import zipfile

    menu, full, other = windows_menu
    cache = tmp_path / "appdata" / "Godot" / "app_userdata" / "Defilade" / "defilade_zh"
    cache.mkdir(parents=True)
    (cache / "update_skip").write_bytes(b"v1")
    with zipfile.ZipFile(tmp_path / "pkg.zip", "w") as zf:
        zf.writestr("hid.dll", b"MZ defilade_zh_loader_version")
        zf.writestr("defilade_zh/bootstrap.gd", "")
        zf.writestr("defilade_zh/config.cfg", 'lang = "auto"\n')
        zf.writestr("defilade_zh/VERSION", "v2")

    menu("", "-GameDir", str(other), "-Lang", "zh_CN")
    assert (other / "defilade_zh/config.cfg").read_text().strip() == 'lang = "zh_CN"'
    assert not (full / "defilade_zh").exists()
    # 重選第一份，初裝後更新、取消移除，再切回第二份停用補丁。
    out = menu("L\n3\n2\nT\n1\n1\n0\n1\n2\n\n1\ny\n\n3\n\n\nT\n2\n2\n4\n\nQ\n")
    assert "Looking up..." not in out and "This could downgrade" in out
    assert "[1] Full game" in out and "[2] Full game" in out and "No patch needed" in out
    assert f"Remove the patch and its settings from Full game  {full}" in out
    assert (full / "defilade_zh/config.cfg").read_text().strip() == 'lang = "zh_TW"', out
    assert (other / "defilade_zh/config.cfg").read_text().strip() == 'lang = "en"', out
    menu("2\n3\ny\n\nQ\n")
    assert not (other / "hid.dll").exists() and not (other / "defilade_zh").exists()
    assert (full / "defilade_zh/config.cfg").read_text().strip() == 'lang = "zh_TW"'
    assert (cache / "update_skip").read_bytes() == b"v1"
    menu("", "-Target", "Full", "-Uninstall")
    assert not (full / "hid.dll").exists() and not cache.exists()


@pytest.mark.skipif(shutil.which("powershell") is None, reason="需要 Windows PowerShell")
def test_install_ps1_menu_removes_leftovers(tmp_path: Path) -> None:
    # 只剩 defilade_zh/（hid.dll 被刪掉）時偵測不到已安裝，選單仍要能用 [3] 清掉殘留
    game = tmp_path / "game"
    (game / "defilade_zh").mkdir(parents=True)
    (game / "defilade_zh" / "bootstrap.gd").write_text("", encoding="utf-8")
    (game / "Defilade.exe").write_bytes(b"")
    cache = tmp_path / "appdata" / "Godot" / "app_userdata" / "Defilade" / "defilade_zh"
    cache.mkdir(parents=True)
    driver = tmp_path / "menu.ps1"
    driver.write_text(
        f"""$env:APPDATA = '{tmp_path / "appdata"}'
$code = [Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes('{ROOT / "scripts" / "install.ps1"}'))
& ([scriptblock]::Create($code)) -GameDir '{game}' -ZipPath '{tmp_path / "unused.zip"}'
""",
        encoding="utf-8-sig",
    )
    out = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver)],
        input="3\ny\n\nQ\n", capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert "[3]" in out.stdout, out.stdout + out.stderr
    assert sorted(p.name for p in game.iterdir()) == ["Defilade.exe"], out.stdout + out.stderr
    assert cache.exists()


def _fake_game(tmp_path: Path, dll: bytes | None, mod: bool) -> tuple[Path, Path, Path]:
    game = tmp_path / "game"
    game.mkdir(parents=True)
    if dll is not None:
        (game / "hid.dll").write_bytes(dll)
    if mod:
        (game / "defilade_zh").mkdir()
        (game / "defilade_zh" / "bootstrap.gd").write_text("installed", encoding="utf-8")
        (game / "defilade_zh" / "config.cfg").write_text('lang = "zh_CN"\n', encoding="utf-8")
    src = tmp_path / "src"
    src.mkdir()
    (src / "bootstrap.gd").write_text("repo", encoding="utf-8")
    dll_src = tmp_path / "hid_src.dll"
    dll_src.write_bytes(b"MZ defilade_zh_loader_version repo")
    return game, src, dll_src


def _snapshot(d: Path) -> dict[str, bytes]:
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def test_mod_in_game_never_touches_player_install(tmp_path: Path) -> None:
    ours = b"MZ defilade_zh_loader_version v0.1.0"
    # 已安裝：原地使用，位元組完全不變（含語言設定）
    game, src, dll_src = _fake_game(tmp_path / "a", ours, mod=True)
    before = _snapshot(game)
    with dump_mod.mod_in_game(game, src, dll_src) as installed:
        assert installed and _snapshot(game) == before
    assert _snapshot(game) == before

    # 沒安裝：暫放 repo 版本，結束後清乾淨
    game, src, dll_src = _fake_game(tmp_path / "b", None, mod=False)
    with dump_mod.mod_in_game(game, src, dll_src) as installed:
        assert not installed and (game / "defilade_zh" / "bootstrap.gd").read_text(encoding="utf-8") == "repo"
        assert (game / "hid.dll").exists()
    assert list(game.iterdir()) == []

    # 只有我們的 hid.dll：dll 留著，暫放的 mod 刪掉
    game, src, dll_src = _fake_game(tmp_path / "c", ours, mod=False)
    with dump_mod.mod_in_game(game, src, dll_src):
        pass
    assert [p.name for p in game.iterdir()] == ["hid.dll"] and (game / "hid.dll").read_bytes() == ours

    # 別人的 hid.dll：拒絕，什麼都不動
    game, src, dll_src = _fake_game(tmp_path / "d", b"MZ other loader", mod=False)
    with pytest.raises(RuntimeError), dump_mod.mod_in_game(game, src, dll_src):
        pass
    assert [p.name for p in game.iterdir()] == ["hid.dll"]

    # 上次中途當掉留下的暫放：先清掉再照常放
    game, src, dll_src = _fake_game(tmp_path / "e", b"MZ defilade_zh_loader_version stale", mod=False)
    (game / "defilade_zh").mkdir()
    (game / "defilade_zh" / dump_mod.PLACED).write_text("dll", encoding="utf-8")
    with dump_mod.mod_in_game(game, src, dll_src) as installed:
        assert not installed and (game / "hid.dll").read_bytes() == dll_src.read_bytes()
    assert list(game.iterdir()) == []

    # with 本體出錯（例如自檢逾時）：暫放的照樣清乾淨
    game, src, dll_src = _fake_game(tmp_path / "f", None, mod=False)
    with pytest.raises(TimeoutError), dump_mod.mod_in_game(game, src, dll_src):
        raise TimeoutError
    assert list(game.iterdir()) == []


def test_steam_build_parsing_and_issue_markers() -> None:
    assert game_watch.read_manifest('"buildid"\t\t"27136715"\n"StateFlags"\t\t"4"') == ("27136715", True)
    assert game_watch.read_manifest('"StateFlags" "1026"\n"buildid" "27136716"') == ("27136716", False)
    api = {"status": "success", "data": {"1": {"depots": {"branches": {"public": {"buildid": "27136715", "timeupdated": "9"}}}}}}
    assert steam_watch.parse_api(api, "1") == ("27136715", 9)
    assert steam_watch.parse_api({"status": "success", "data": {"2": {"common": {}}}}, "2") is None  # 還沒上市
    info = (
        'AppID : 1, change number : 5\n"depots" { "11" { "manifests" { "public" { "gid" "777" } } }\n'
        '"branches" { "beta" { "buildid" "30" } "public" { "buildid" "20" "timeupdated" "8" } } }\n'
        "AppID : 2, change number : 6\n\"common\" { }\n"
    )
    assert steam_watch.parse_app_info(info, "1") == ("20", 8)
    assert steam_watch.parse_app_info(info, "2") is None
    assert steam_watch.is_newer("28140000", "27136715") and steam_watch.is_newer("1", None)
    assert not steam_watch.is_newer("27136715", "27136715") and not steam_watch.is_newer("2814", "27136715")
    issues = [{"number": 1, "body": steam_watch.marker("hub", "1", "28140000") + "\n..."}]
    assert steam_watch.match_issue(issues, steam_watch.marker("hub", "1", "2814")) is None
    assert steam_watch.match_issue(issues, steam_watch.marker("hub", "1", "28140000"))["number"] == 1


def test_game_watch_code_checks_flag_breaking_changes(tmp_path: Path) -> None:
    T = gdc_const
    I, C = T.TK_IDENTIFIER, T.TK_CONSTANT
    wrap = _mk_gdc(
        ["wrap", "s", "split"], [" "],
        [(T.TK_FUNC, 0, 1), (I, 0, 1), (T.TK_PAREN_OPEN, 0, 1), (I, 1, 1), (T.TK_PAREN_CLOSE, 0, 1), (T.TK_COLON, 0, 1),
         (I, 1, 2), (T.TK_PERIOD, 0, 2), (I, 2, 2), (T.TK_PAREN_OPEN, 0, 2), (C, 0, 2), (T.TK_PAREN_CLOSE, 0, 2)],
        {0: (1, 1), 6: (2, 2)},
    )
    dump_dir = tmp_path / "dump"
    (dump_dir / "scripts" / "ui").mkdir(parents=True)
    (dump_dir / "scripts" / "ui" / "w.gdc").write_bytes(wrap)
    (dump_dir / "scripts" / "ui" / "v.gdc").write_bytes(wrap[:4] + struct.pack("<I", 100) + wrap[8:])
    (dump_dir / "scripts" / "ui" / "z.gdc").write_bytes(wrap[:8] + struct.pack("<I", 999) + b"\x28\xb5\x2f\xfdbroken")
    (dump_dir / "scripts" / "ui" / "m.gdc").write_bytes(_mk_gdc(["draw_char"], [], [(I, 0, 1)], {0: (1, 1)}))
    sinks = {"files": ["scripts/ui/w.gdc"], "hooks": {"scripts/ui/coach.gdc": [["lines_of", "s", "#w"]]}}
    facts = game_watch.gdc_facts(dump_dir, sinks["hooks"])
    assert facts["parse_fail"] == ["scripts/ui/v.gdc", "scripts/ui/z.gdc"]  # 版本不對、zstd 壞掉都不能讓分析整個失敗
    assert facts["hook_missing"] == ["scripts/ui/coach.gdc"]
    assert facts["game_vars"] == [f"{r}: 檔案不見了" for r in game_watch.GAME_VARS]
    (dump_dir / "scripts" / "weapons").mkdir()
    (dump_dir / "scripts" / "weapons" / "fpv_pilot.gdc").write_bytes(_mk_gdc(["current"], [], [(I, 0, 1)], {0: (1, 1)}))
    (dump_dir / "scripts" / "ui" / "menu_style.gdc").write_bytes(_mk_gdc(["_fonts"], [], [(I, 0, 1)], {0: (1, 1)}))
    (dump_dir / "scripts" / "ui" / "tester_menu.gdc").write_bytes(_mk_gdc(["TesterMenu", "_mark"], [], [(I, 0, 1)], {0: (1, 1)}))
    (dump_dir / "scripts" / "ui" / "language.gdc").write_bytes(_mk_gdc(["current", "use"], [], [(I, 0, 1)], {0: (1, 1)}))
    assert game_watch.gdc_facts(dump_dir, sinks["hooks"])["game_vars"] == [
        "scripts/ui/tester_menu.gdc: 找不到 _main_page", "scripts/weapons/fpv_pilot.gdc: 找不到 _font",
    ]
    # 逐檔呼叫：包裝函式改名或檔不見都要報，否則那個檔的逐檔譯文靜默退回全域譯文
    fc = game_watch.gdc_facts(dump_dir, {}, file_calls={"scripts/ui/w.gdc": {"split": 0, "words": 3}, "scripts/ui/gone.gdc": {"words": 3}})
    assert fc["hook_missing"] == ["scripts/ui/gone.gdc"]
    assert fc["hook_skips"] == ["scripts/ui/w.gdc: 找不到 words() 的文字引數"]
    sc = {"target": "已安裝的 v0.1.0", "files": sinks["files"], "result": (1, 0, [])}

    both = dict(sinks, files=["scripts/ui/w.gdc", "scripts/ui/coach.gdc"])
    # 應檢兩檔卻只載一檔是異常；安裝包本來就只有一檔時則不是。
    for boot, ok in [(dict(sc, files=both["files"]), False), (sc, True)]:
        checks = game_watch.code_checks(both, both, dict(facts, patchable=both["files"]),
                                        None, build_mod.GODOT_TAG, boot, [])
        assert next(c for c in checks if c.name == "掛上中文化後的自檢").ok is ok

    fresh = {c.name: c.ok for c in game_watch.code_checks(sinks, sinks, facts, None, build_mod.GODOT_TAG, sc, [])}
    assert fresh == {
        "遊戲引擎版本": True, ".gdc 格式": False, "切字函式掛鉤": False, "模組讀的遊戲變數": False, "要修補的檔案清單": True,
        "抽不到原文的來源檔": True, "新的自繪換行函式": None, "修補器沒處理的文字繪製 API": False, "掛上中文化後的自檢": True,
    }
    base = dict(facts, split_funcs=[])
    moved = {"files": ["scripts/ui/w.gdc", "scripts/ui/new.gdc"], "hooks": sinks["hooks"]}
    lost = ["Assets/Audio/radio/lines/lines.json"]
    checks = {c.name: c for c in game_watch.code_checks(
        sinks, moved, facts, base, "4.8-stable", dict(sc, result=(40, 2, ["a.gdc", "b.gdc"])), lost
    )}
    assert checks["新的自繪換行函式"].items == ["scripts/ui/w.gdc:wrap"]
    assert checks["要修補的檔案清單"].items == ["+ scripts/ui/new.gdc"]
    assert checks["修補器沒處理的文字繪製 API"].ok  # 基準已經有的不算新問題
    assert not checks["遊戲引擎版本"].ok and checks["掛上中文化後的自檢"].items == ["a.gdc", "b.gdc"]
    assert checks["切字函式掛鉤"].items == ["scripts/ui/coach.gdc: 檔案不見了"] and checks["抽不到原文的來源檔"].items == lost

    # 修補檔少了、掛鉤檔不見了都要報
    shrunk = {"files": [], "hooks": sinks["hooks"]}
    gone = {c.name: c.ok for c in game_watch.code_checks(sinks, shrunk, facts, None, build_mod.GODOT_TAG, sc, [])}
    assert not gone["切字函式掛鉤"] and not gone["要修補的檔案清單"]


def test_game_watch_text_checks_and_log_parsing(tmp_path: Path) -> None:
    repo, new = polib.POFile(), polib.POFile()
    repo.append(polib.POEntry(msgctxt="ui", msgid="OLD"))
    new.append(polib.POEntry(msgctxt="ui", msgid="OLD"))
    new.append(polib.POEntry(msgctxt="script", msgid="NEW LINE", occurrences=[("scripts/ui/x.gd", "3")]))
    audit = tmp_path / "audit.tsv"
    audit.write_text("file\tkind\tline\ttext\nscripts/ui/x.gd\tunknown\t9\tmaybe\n", encoding="utf-8")
    checks, added = game_watch.text_checks(repo, new, audit, tmp_path, {"hashes": {}}, None)
    by = {c.name: c for c in checks}
    assert not by["新增原文"].ok and by["新增原文"].items == ["scripts/ui/x.gd：1 條"] and added == ["[script] 'NEW LINE'"]
    assert not by["新的待分類字串"].ok
    assert by["抽取範圍外的新檔"].ok is None and by["移除的原文（參考）"].detail.startswith("0 條")

    ok_log = "Godot Engine v4.7.1.stable.defilade_mt7v.a13 (2026)\n[Defilade_zh] 腳本自檢 40 檔，失敗 0，12198 ms\n"
    bad_log = "[Defilade_zh] 腳本自檢 40 檔，失敗 2，900 ms\nWARNING: [Defilade_zh] 修補後無法編譯，下次開機改用原版: a.gdc, b.gdc\n"
    assert game_watch.engine_version(ok_log) == "4.7.1-stable" and game_watch.engine_version("Godot Engine v4.8.stable.x") == "4.8-stable"
    assert game_watch.parse_selfcheck(ok_log) == (40, 0, [])
    assert game_watch.parse_selfcheck(bad_log) == (40, 2, ["a.gdc", "b.gdc"])
    assert game_watch.parse_selfcheck("Godot Engine v4.7.1.stable\n") is None

    game = Path("C:/Program Files (x86)/Steam/steamapps/common/Defilade")
    leaky = f"{ROOT}\\temp\\watch 失敗；{game}\\hid.dll；{Path.home()}\\x"
    clean = game_watch.sanitize(leaky, game)
    assert clean == "<repo>\\temp\\watch 失敗；<game>\\hid.dll；<home>\\x"
    # 例外訊息裡的路徑是 repr（雙反斜線）
    err = str(FileNotFoundError(2, "No such file", str(ROOT / "temp" / "a.json")))
    assert game_watch.sanitize(err, game) == "[Errno 2] No such file: '<repo>\\\\temp\\\\a.json'"


def test_game_watch_text_checks_against_base_and_lost_sources(tmp_path: Path) -> None:
    C = gdc_const.TK_CONSTANT
    new_dump = tmp_path / "dump"
    for rel, consts in {
        "scripts/sim/new_ai.gdc": ["ENEMY TANK DESTROYED", "fire_rate"],  # 抽取範圍外、像顯示文字 → 要報
        "scripts/sim/known.gdc": ["NEW LINE"],  # 已經在 pot 裡 → 不報
        "scripts/ui/new_panel.gdc": ["HOLD THE LINE"],  # 在抽取範圍內，由「新增原文」負責
    }.items():
        (new_dump / rel).parent.mkdir(parents=True, exist_ok=True)
        (new_dump / rel).write_bytes(_mk_gdc(["x"], consts, [(C, i, 1) for i in range(len(consts))], {0: (1, 1)}))
    (new_dump / "scripts" / "sim" / "broken.gdc").write_bytes(b"GDSC\x65\x00\x00\x00\xe7\x03\x00\x00junk")
    base = tmp_path / "base"
    base.mkdir()
    (base / "facts.json").write_text(json.dumps({"hashes": {"scripts/sim/old.gdc": "h"}}), encoding="utf-8")
    header = "file\tkind\tline\ttext\n"
    (base / "audit.tsv").write_text(header + "scripts/ui/x.gd\tunknown\t9\tmaybe\n", encoding="utf-8")
    audit = tmp_path / "audit.tsv"
    audit.write_text(header + "scripts/ui/x.gd\tunknown\t9\tmaybe\nscripts/ui/x.gd\tunknown\t12\tother\n", encoding="utf-8")
    repo, new = polib.POFile(), polib.POFile()
    repo.append(polib.POEntry(msgctxt="ui", msgid="OLD"))
    new.append(polib.POEntry(msgctxt="script", msgid="NEW LINE", occurrences=[("scripts/sim/known.gd", "1")]))
    facts = {
        "hashes": {p.relative_to(new_dump).as_posix(): "h" for p in new_dump.rglob("*.gdc")},
        "parse_fail": ["scripts/sim/broken.gdc"],
    }
    checks, _ = game_watch.text_checks(repo, new, audit, new_dump, facts, base)
    by = {c.name: c for c in checks}
    assert by["新的待分類字串"].detail.startswith("1 條")  # 基準已經有的不算
    assert by["抽取範圍外的新檔"].items == ["scripts/sim/new_ai.gdc：1 個像顯示文字的字串"]
    assert by["移除的原文（參考）"].ok and by["移除的原文（參考）"].detail.startswith("1 條")

    # 資料檔格式一變，extract 會靜默抽不到：repo 有原文、檔案還在、這次卻一條都沒有
    data = tmp_path / "data_dump"
    for rel in ("Assets/radio/lines.json", "Assets/book/units.json", "scripts/ui/y.gdc"):
        (data / rel).parent.mkdir(parents=True, exist_ok=True)
        (data / rel).write_text("{}", encoding="utf-8")
    repo_pot = polib.POFile()
    for i, occ in enumerate(["Assets/radio/lines.json", "Assets/book/units.json:tos", "scripts/ui/y.gd", "scripts/ui/gone.gd"]):
        repo_pot.append(polib.POEntry(msgid=f"S{i}", occurrences=[(occ, "")]))
    assert game_watch.lost_sources(repo_pot, polib.POFile(), data) == [
        "Assets/book/units.json", "Assets/radio/lines.json", "scripts/ui/y.gd",  # gone.gd 檔案也不見了，不算
    ]
    still = polib.POFile()
    still.append(polib.POEntry(msgid="S0", occurrences=[("Assets/radio/lines.json", "")]))
    assert "Assets/radio/lines.json" not in game_watch.lost_sources(repo_pot, still, data)


class _FakeGh:
    """記住 issue 與留言的假 gh，只實作 steam_watch 會呼叫的子指令；mutations 數會改 GitHub 狀態的呼叫。"""

    def __init__(self) -> None:
        self.issues: dict[int, dict] = {}
        self.mutations = 0

    def __call__(self, *args: str, stdin: str | None = None) -> str:
        if args[0] == "api":
            return "\n".join(json.dumps({"number": n, "state": i["state"], "body": i["body"]}) for n, i in self.issues.items())
        if args[0] == "label":
            return ""
        if args[1] == "create":
            self.mutations += 1
            n = len(self.issues) + 1
            self.issues[n] = {"title": args[3], "body": stdin, "state": "open", "comments": []}
            return f"https://github.com/o/r/issues/{n}\n"
        issue = self.issues[int(args[2])]
        if args[1] == "view":
            return json.dumps({"comments": [{"body": c} for c in issue["comments"]]})
        self.mutations += 1
        if args[1] == "comment":
            issue["comments"].append(stdin)
        else:
            issue["state"] = {"close": "closed", "reopen": "open"}[args[1]]
        return ""


def test_post_report_issue_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeGh()
    monkeypatch.setattr(steam_watch, "gh", fake)
    monkeypatch.setattr(steam_watch, "load_builds", lambda: {"5246700": {"name": "正式版", "buildid": "100"},
                                                            "1": {"name": "未上市", "buildid": None}})

    def post(bid: str, text: str | None, code: str | None) -> None:
        steam_watch.post_report({"appid": "5246700", "buildid": bid, "summary": f"摘要 {text} {code}",
                                 "text": text, "code": code}, False)

    def state() -> dict[int, tuple[str, int]]:
        return {n: (i["state"], len(i["comments"])) for n, i in fake.issues.items()}

    post("200", "缺譯", "掛鉤壞了")  # 偵測 #1、補譯 #2、程式 #3
    assert [i["title"].split(" ")[0] for i in fake.issues.values()] == ["[遊戲更新]", "[補譯]", "[程式]"]
    assert "#2" in fake.issues[1]["comments"][0] and "#3" in fake.issues[1]["comments"][0]
    n = fake.mutations
    post("200", "缺譯", "掛鉤壞了")  # 同一份重送：零動作
    assert fake.mutations == n

    post("300", None, "傾印連續失敗 3 次")  # 偵測 #4、程式 #5
    post("300", "缺譯", None)  # 修好後重跑：開補譯 #6，失敗那則留言後關閉
    assert state()[5] == ("closed", 1) and state()[6] == ("open", 0)
    assert state()[4] == ("open", 2) and "#6" in fake.issues[4]["comments"][1]
    post("300", "缺譯", "新的程式問題")  # 又不一樣：關掉的程式 issue 留言並重開
    assert state()[5] == ("open", 2) and "新的程式問題" in fake.issues[5]["comments"][1]

    post("400", None, None)  # 都不需要：留言後關閉偵測 issue
    assert state()[7] == ("closed", 1)
    fake.issues[7]["state"] = "open"  # 維護者手動重開
    post("400", None, None)  # 重送不會把它關回去
    assert state()[7] == ("open", 1)

    # 已經支援過的版本查不到公開分支：來源出錯，要讓 job 失敗；還沒上市的查不到是正常的
    monkeypatch.setattr(steam_watch, "fetch_api", lambda appid: None)
    with pytest.raises(RuntimeError):
        steam_watch.detect("api", "", True)
    monkeypatch.setattr(steam_watch, "fetch_api", lambda appid: ("100", 0) if appid == "5246700" else None)
    assert steam_watch.detect("api", "", True) == 0


def test_game_watch_process_retries_and_resends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(game_watch, "WATCH", tmp_path / "watch")
    man = tmp_path / "appmanifest_5246700.acf"
    monkeypatch.setattr(game_watch, "manifest_of", lambda inst: man)
    inst = game_watch.GameInstall(5246700, "正式版", tmp_path / "game")
    builds = {"5246700": {"name": "正式版", "buildid": "100"}}
    sent: list[dict] = []
    tries = {"n": 0}

    def steam(bid: str, flags: str = "4") -> None:
        man.write_text(f'"buildid" "{bid}"\n"StateFlags" "{flags}"', encoding="utf-8")

    def fail(*_: object) -> dict:
        tries["n"] += 1
        raise game_watch.AnalysisError("傾印", "hid.dll 沒載入")

    def ok(appid: str, game: Path, bid: str, builds: dict) -> dict:
        return {"appid": appid, "buildid": bid, "summary": "s", "text": "缺譯", "code": None}

    monkeypatch.setattr(game_watch, "dispatch", lambda rep, game: sent.append(rep))
    monkeypatch.setattr(game_watch, "analyze", fail)
    steam("200")
    assert game_watch.process(inst, builds) is None and game_watch.process(inst, builds) is None and not sent
    res = game_watch.process(inst, builds)  # 第 3 次失敗：送失敗報告，當程式 issue
    assert res["posted"] and sent[0]["code"] and sent[0]["text"] is None and "傾印" in sent[0]["summary"]
    assert game_watch.process(inst, builds)["posted"] and tries["n"] == 3 and len(sent) == 1  # 之後不再重試

    steam("300", "1026")  # Steam 還在更新
    assert game_watch.process(inst, builds) is None and tries["n"] == 3

    def bump(appid: str, game: Path, bid: str, builds: dict) -> dict:
        steam("301")  # 分析途中 Steam 又更新
        return ok(appid, game, bid, builds)

    steam("300")
    monkeypatch.setattr(game_watch, "analyze", bump)
    assert game_watch.process(inst, builds) is None and not game_watch.work_dir("5246700", "300").exists()

    def down(rep: dict, game: Path) -> None:
        raise RuntimeError("gh 斷線")

    monkeypatch.setattr(game_watch, "analyze", ok)
    monkeypatch.setattr(game_watch, "dispatch", down)
    assert game_watch.process(inst, builds)["posted"] is False
    monkeypatch.setattr(game_watch, "analyze", fail)  # 下一輪直接重送，不重新分析
    monkeypatch.setattr(game_watch, "dispatch", lambda rep, game: sent.append(rep))
    assert game_watch.process(inst, builds)["posted"] and sent[-1]["buildid"] == "301" and tries["n"] == 3

    steam("100")  # 已支援的 build：分析但不送
    monkeypatch.setattr(game_watch, "analyze", ok)
    assert game_watch.process(inst, builds)["post"] is False and len(sent) == 2


@pytest.fixture(autouse=True)
def no_launch_rule(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """跑測試的電腦可能放了「不開遊戲」的設定，不讓它影響測試。"""
    monkeypatch.setattr(game_paths, "LAUNCH_RULE", tmp_path_factory.getbasetemp() / "no-launch-rule.json")


def test_launch_rule_stops_every_tool_that_opens_the_game(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    game = tmp_path / "game"
    game.mkdir()
    (game / "Defilade.exe").touch()
    (game / "hid.dll").write_bytes(b"defilade_zh_loader_version")
    (game / "defilade_zh").mkdir()
    opened: list[object] = []
    monkeypatch.setattr(dump_mod.subprocess, "run", lambda cmd, **_: opened.append(cmd))  # 三支共用同一個 subprocess 模組
    old = tmp_path / "dump" / "old.gdc"
    old.parent.mkdir()
    old.touch()
    man = tmp_path / "appmanifest_5246700.acf"
    man.write_text('"buildid" "200"\n"StateFlags" "4"', encoding="utf-8")
    monkeypatch.setattr(game_watch, "WATCH", tmp_path / "watch")
    monkeypatch.setattr(game_watch, "manifest_of", lambda inst: man)
    monkeypatch.setattr(game_watch, "request_detect", lambda: None)
    inst, builds = game_watch.GameInstall(5246700, "正式版", game), {"5246700": {"name": "正式版", "buildid": "100"}}
    out = tmp_path / "probe.json"
    out.touch()
    monkeypatch.setattr(sys, "argv", ["dev_game.py", "probe", "--game-dir", str(game), "--probe", "p.gd", "--out", str(out)])

    rule, lease = tmp_path / "launch.json", tmp_path / "lease.json"
    monkeypatch.setattr(game_paths, "LAUNCH_RULE", rule)

    def granted(**grant: object) -> None:
        rule.write_text(json.dumps({"lease": str(lease)}), encoding="utf-8")
        lease.write_text(json.dumps({"granted": [grant] if grant else []}), encoding="utf-8")

    now = time.time()
    mine = {"occupy": True, "run": "非 PZ 遊戲：Defilade：傾印", "start": now - 60}
    blocked = {
        "這台不開": lambda: rule.write_text('{"deny": "另一台會被登出"}', encoding="utf-8"),
        "設定檔壞掉": lambda: rule.write_text("{", encoding="utf-8"),
        "沒人排到": granted,
        "有名額但還在等計時輪": lambda: granted(occupy=True, run=mine["run"], until=now + 3600),
        "過期": lambda: granted(**mine, until=now - 1),
        "別的遊戲": lambda: granted(**mine | {"run": "非 PZ 遊戲：矮人要塞"}, until=now + 60),
    }
    for name, setup in blocked.items():
        setup()
        with pytest.raises(RuntimeError, match="沒有開遊戲"):
            dump_mod.run_dump(game, tmp_path / "dump", log_dir=tmp_path)
        with pytest.raises(RuntimeError, match="沒有開遊戲"):
            game_watch.run_selfcheck(game, tmp_path / "work")
        assert dev_game.main() == 1, name
        assert game_watch.process(inst, builds) is None, name
        assert not opened and old.exists() and out.exists(), name  # 沒開遊戲，舊的傾印與結果也沒先刪掉
    work = game_watch.work_dir("5246700", "200")
    assert [p.name for p in work.iterdir()] == ["waiting.json"]  # 記成待分析，不算失敗
    assert (tmp_path / "watch" / "watch.log").read_text(encoding="utf-8").count("還沒分析") == 1  # 每 15 分鐘一輪，只記一次

    def lapse(*_: object) -> dict:  # 傾印完名額到期，自檢才被擋
        granted()
        return game_watch._step("自檢", game_watch.run_selfcheck, game, work)

    granted(**mine, until=now + 60)
    assert game_paths.launch_blocked() is None
    monkeypatch.setattr(game_watch, "analyze", lapse)
    assert game_watch.process(inst, builds) is None and not (work / "error.json").exists() and not opened

    granted(**mine, until=now + 60)
    monkeypatch.setattr(game_watch, "analyze", lambda appid, *_: {"appid": appid, "text": None, "code": None})
    monkeypatch.setattr(game_watch, "dispatch", lambda *_: None)
    assert game_watch.process(inst, builds)["posted"]  # 能開之後同一版照常補做
    assert [p.name for p in work.iterdir()] == ["result.json"]

    granted()
    assert game_watch.process(inst, builds, force=True) is None and (work / "result.json").exists()  # 不能重跑就別刪舊結果
    assert game_watch.process(inst, builds)["posted"]  # 已有結果的照常讀得到


def test_blocked_build_asks_for_detection_until_it_works_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rule, man = tmp_path / "launch.json", tmp_path / "appmanifest_5246700.acf"
    rule.write_text('{"deny": "另一台會被登出"}', encoding="utf-8")
    monkeypatch.setattr(game_paths, "LAUNCH_RULE", rule)
    monkeypatch.setattr(game_watch, "WATCH", tmp_path / "watch")
    monkeypatch.setattr(game_watch, "manifest_of", lambda inst: man)
    inst, builds = game_watch.GameInstall(5246700, "正式版", tmp_path / "game"), {"5246700": {"name": "正式版", "buildid": "100"}}
    calls: list[tuple[list[str], dict]] = []
    online = False

    def gh(cmd: list[str], **kw: object) -> subprocess.CompletedProcess:
        calls.append((cmd, json.loads(kw["input"])))
        return subprocess.CompletedProcess(cmd, 0 if online else 1, "", "連不上")

    monkeypatch.setattr(game_watch.subprocess, "run", gh)

    def tick(buildid: str, **kw: bool) -> int:
        man.write_text(f'"buildid" "{buildid}"\n"StateFlags" "4"', encoding="utf-8")
        assert game_watch.process(inst, builds, **kw) is None
        return len(calls)

    assert tick("100") == 0  # 已支援的 build 不用開單
    assert tick("200", post=False) == 0  # --no-post 不對外
    assert tick("200") == 1 and tick("200") == 2  # 斷網或 gh 失敗：下一輪再試
    online = True
    assert tick("200") == 3 and tick("200") == 3  # 成功一次就不再觸發
    assert tick("201") == 4 and tick("201") == 4  # 下一版另外算
    assert tick("202") == 5
    game_watch.cleanup(builds)
    assert tick("200") == 5  # 遊戲退回舊版，清理過也記得通知過了
    assert calls[-1] == (["gh", "workflow", "run", "game-watch.yml", "--json"], {"source": "steamcmd"})


def test_mirror_watch_flags_broken_mirror() -> None:
    def site(broken: str = ""):
        def get(url: str) -> tuple[int, str, str]:
            host, path = url.rsplit("/", 1)[0], url.rsplit("/", 1)[1]
            if url == broken:
                return 502, "", ""
            if path == "latest":
                return 302, "/releases/tag/v0.2.5", ""
            line = f'$Mirror = "{host}"' if path == "install.ps1" else f'MIRROR="{host}"'
            return 200, "", f"#!x\n{line}\nrest\n"
        return get

    assert mirror_watch.problems(site()) == []
    bad = f"{mirror_watch.MIRRORS[1]}/install.sh"
    assert mirror_watch.problems(site(bad)) == [f"{bad}：HTTP 502"]

    def no_line(url: str) -> tuple[int, str, str]:  # Worker 沒換到網域（例如送出原樣的空行）
        return (200, "", 'MIRROR=""\n') if url.endswith(".sh") else site()(url)
    assert len(mirror_watch.problems(no_line)) == 2

    def no_tag(url: str) -> tuple[int, str, str]:  # GitHub 那邊沒有 release 時 Location 不是 tag
        return (302, "/releases", "") if url.endswith("latest") else site()(url)
    assert len(mirror_watch.problems(no_tag)) == 2
