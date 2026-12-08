"""反編譯本機傾印的 .gdc、精準分類抽取玩家可見文字，並更新 data/defilade.pot 與繁簡 .po。

核心安全原則（由全量 1,514 檔反編譯實證確立）：
1. 任何在該腳本中用於比較、字典鍵、.contains/.begins_with/.has、節點/屬性/meta 查詢、
   或落在已知跨檔比對鍵（DEMO_FRONT / WorldWords.refusal / Faction.NAME 等）的字串，
   一律歸類為 logic（絕不替換 .gdc 常數）。
2. 會進入標準 Godot Control（MenuStyle/Button/Label/RichTextLabel/OptionButton/tooltip）
   的字串一律歸類為 ui，走 TranslationServer 保留 node.text 原文。
   （MenuStyle.heading / MenuStyle.section 會在執行期呼叫 .to_upper()，因此同步輸出大寫鍵。）
3. 僅不經 TranslationServer 的自繪文字（Dossier.words / WorldWords / GLASS / draw_string
   及其專用資料腳本、Campaign/book 名稱、tutorial.json 旁白）才歸類為 script（走本機疊加包）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import polib

ROOT = Path(__file__).resolve().parent.parent

# ── 檔案層級分類規則 ──────────────────────────────────────────────────────────

# 純開發者除錯、效能實驗室、贊助者名單、引擎日誌與網路測試腳本（不翻譯）
EXCLUDED_FILES: set[str] = {
    "scripts/ui/dev_panel.gd",
    "scripts/ui/explosion_panel.gd",
    "scripts/ui/ui_panel.gd",
    "scripts/ui/perf_overlay.gd",
    "scripts/ui/ui_guide_spots.gd",
    "scripts/ui/credits_patrons.gd",
    "scripts/ui/credits_roll.gd",
    "scripts/ui/screen_fit.gd",
    "scripts/ui/ui_guide_map.gd",
    "scripts/ui/atgm_place.gd",
    "scripts/ui/unit_marks.gd",
    "scripts/ui/rts_radar.gd",
    "scripts/ui/bubble_glass.gd",
    "scripts/ui/squad_deck.gd",
    "scripts/ui/site_menu.gd",
    "scripts/ui/post_marks.gd",
    "scripts/ui/team_roster.gd",
    "scripts/ui/rts_panel.gd",
    "scripts/ui/skirmish_note.gd",
    "scripts/ui/sandbox_note.gd",
    "scripts/ui/campaign_note.gd",
    "scripts/ui/general_plan_view.gd",
    "scripts/ui/sim_lab_page.gd",
}

# scripts/ui/ 以外，明確包含玩家可見文字（自繪或資料表）的腳本與其預設層級
# 值為 "script" 或 "ui"
NON_UI_PLAYER_FILES: dict[str, str] = {
    "scripts/ai/squad_talk.gd": "script",
    "scripts/ai/interrogation.gd": "script",
    "scripts/ai/assault_play.gd": "script",
    "scripts/units/veterancy.gd": "script",
    "scripts/vehicles/rearm_ring.gd": "script",
    "scripts/weapons/fpv_pilot.gd": "script",
    "scripts/weapons/scope_view.gd": "script",
    "scripts/world/capture_post.gd": "script",
    "scripts/world/campaign_front.gd": "ui",
    "scripts/world/capital.gd": "ui",
    "scripts/world/desert_map.gd": "ui",
    "scripts/world/desert_river.gd": "ui",
    "scripts/world/east_towns.gd": "ui",
    "scripts/world/industrial_town.gd": "ui",
    "scripts/world/map_door.gd": "ui",
    "scripts/world/real_autumn.gd": "ui",
    "scripts/world/real_east.gd": "ui",
    "scripts/world/soviet_city.gd": "ui",
    "scripts/world/wild_flank.gd": "ui",
    "scripts/modes/first_battle_lines.gd": "script",
    "scripts/modes/first_battle_steps.gd": "script",
    "scripts/modes/sandbox.gd": "script",
    "scripts/modes/tactical_pause.gd": "script",
    "scripts/modes/campaign_end.gd": "script",
    "scripts/modes/campaign_news.gd": "script",
    "scripts/modes/city_assault.gd": "ui",
    "scripts/modes/defend.gd": "ui",
    "scripts/modes/defend_setup.gd": "ui",
    "scripts/modes/front_infantry.gd": "ui",
    "scripts/modes/hunt.gd": "ui",
    "scripts/modes/infantry_mode.gd": "ui",
    "scripts/modes/royale.gd": "ui",
    "scripts/modes/royale_loot.gd": "ui",
    "scripts/modes/rts_lobby.gd": "ui",
    "scripts/modes/sandbox_goals.gd": "ui",
    "scripts/modes/sandbox_lobby.gd": "ui",
    "scripts/modes/skirmish_lab.gd": "ui",
    "scripts/logistics/ai_supply.gd": "ui",
    "scripts/logistics/general_roster.gd": "script",
    "scripts/logistics/general_mind.gd": "script",
    "scripts/logistics/facility.gd": "script",
    "scripts/logistics/high_command.gd": "script",
    "scripts/core/demo_front.gd": "ui",
    "scripts/core/match_config.gd": "ui",
    "scripts/core/faction.gd": "ui",
    "scripts/core/quality.gd": "ui",
    "scripts/core/game.gd": "ui",
    "scripts/core/steam_gate.gd": "ui",
    "scripts/fx/hq_voice.gd": "script",
}

# 明確為純 Control 顯示的 scripts/ui/ 檔案（其內全部顯示字串一律走 TranslationServer ui 層）
CONTROL_UI_FILES: set[str] = {
    "scripts/ui/tester_menu.gd",
    "scripts/ui/pause_menu.gd",
    "scripts/ui/menu.gd",
    "scripts/ui/loadout_menu.gd",
    "scripts/ui/force_menu.gd",
    "scripts/ui/army_menu.gd",
    "scripts/ui/match_end.gd",
    "scripts/ui/help_panel.gd",
    "scripts/ui/loading_tips.gd",
    "scripts/ui/credits_page.gd",
    "scripts/ui/replays_page.gd",
    "scripts/ui/clip_share_panel.gd",
    "scripts/ui/clip_rec_hud.gd",
    "scripts/ui/fob_menu.gd",
    "scripts/ui/outpost_panel.gd",
    "scripts/ui/tent_menu.gd",
    "scripts/ui/ride_menu.gd",
    "scripts/ui/gun_panel.gd",
    "scripts/ui/drone_panel.gd",
    "scripts/ui/load_progress.gd",
    "scripts/ui/match_pause_banner.gd",
    "scripts/ui/general_league_board.gd",
    "scripts/ui/general_league_pane.gd",
    "scripts/ui/general_match_pick.gd",
    "scripts/ui/general_mind_pane.gd",
    "scripts/ui/skirmish_sheet_pane.gd",
    "scripts/ui/hud.gd",
    "scripts/ui/chat_box.gd",
    "scripts/ui/zone_ring.gd",
    "scripts/ui/auto_battler_page.gd",
    "scripts/ui/lobby_parts.gd",
}

# 特定檔案中應整塊跳過的常數名稱（隨機西式人名庫、內部狀態名、音效設定表、試玩版比對鍵）
SKIP_CONST_BLOCKS: dict[str, set[str]] = {
    "scripts/units/veterancy.gd": {"FIRST", "LAST", "PATRONYMIC"},
    "scripts/ai/squad_talk.gd": {"NAMES", "REST", "ROPE_PRIO"},
    "scripts/ai/interrogation.gd": {"STAGE_NAME"},
    "scripts/core/demo_front.gd": {"LOOK_NAME", "OPEN_MODES", "FIRST_OPEN", "REPLAY_MARK", "GENERAL"},
    "scripts/fx/hq_voice.gd": {"FX", "STYLE", "ALARM", "RANK", "AGAIN", "LEVEL", "CRACKLES"},
}

# 僅抽取特定常數區塊的檔案（其餘皆為技術常數）
ONLY_CONST_BLOCKS: dict[str, set[str]] = {
    "scripts/fx/hq_voice.gd": {"WORDS"},
    "scripts/core/quality.gd": {"PRESET_NAME"},
    "scripts/core/game.gd": {"CLEANUP_NAME"},
    "scripts/logistics/ai_supply.gd": {"LABEL", "LABEL_SIDE", "NOTE"},
    "scripts/world/campaign_front.gd": {"SIZE_NAME"},
    "scripts/world/capital.gd": {"WORD"},
    "scripts/world/desert_map.gd": {"WORD"},
    "scripts/world/desert_river.gd": {"WORD"},
    "scripts/world/east_towns.gd": {"WORD"},
    "scripts/world/industrial_town.gd": {"WORD"},
    "scripts/world/map_door.gd": {"WORD"},
    "scripts/world/real_autumn.gd": {"WORD"},
    "scripts/world/real_east.gd": {"WORD"},
    "scripts/world/soviet_city.gd": {"WORD"},
    "scripts/world/wild_flank.gd": {"WORD"},
    "scripts/modes/city_assault.gd": {"WORD"},
    "scripts/modes/defend.gd": {"WORD"},
    "scripts/modes/defend_setup.gd": {"LABEL"},
    "scripts/modes/front_infantry.gd": {"WORD"},
    "scripts/modes/hunt.gd": {"WORD"},
    "scripts/modes/infantry_mode.gd": {"WORD"},
    "scripts/modes/royale.gd": {"WORD"},
    "scripts/modes/royale_loot.gd": {"WORD"},
    "scripts/modes/rts_lobby.gd": {"WORD"},
    "scripts/modes/sandbox_goals.gd": {"WORD"},
    "scripts/modes/sandbox_lobby.gd": {"WORD"},
    "scripts/modes/skirmish_lab.gd": {"WORD"},
}

# 跨檔案禁止進 script 常數層替換的已知邏輯比對鍵
CROSS_FILE_FORBIDDEN_SCRIPT: set[str] = {
    "SINGLE PLAYER",
    "MULTIPLAYER",
    "DEFILADE CLIPS",
    "REPLAYS",
    "OPTIONS",
    "CREDITS",
    "QUIT",
    "TUTORIAL",
    "SKIRMISH RTS",
    "FRONTLINES",
    "SANDBOX",
    "PERFORMANCE",
    "BACK",
    "HOST",
    "JOIN",
    "BLUE",
    "RED",
    "GREEN",
    "AMBER",
    "BLUFOR",
    "OPFOR",
    "REBELS",
}

# ── 語句與字串內容過濾規則 ────────────────────────────────────────────────────

# 整行屬於日誌、斷言、除錯、著色器、正規表示式或引擎設定的語句（直接跳過）
NON_DISPLAY_LINE_RE = re.compile(
    r"^\s*(?:print|print_rich|print_debug|printerr|push_error|push_warning|assert|_log|log_)\s*\("
    r"|^\s*(?:PlayLog|SentryReport|ReportBudget)\."
    r"|RegEx\.create_from_string\s*\("
    r"|shader_type\s+"
    r"|^\s*preload\s*\("
    r"|^\s*(?:const|var)\s+[A-Za-z0-9_]+\s*:\s*=\s*preload\s*\("
)

# 邏輯／鍵值／技術用途偵測（在抹去字串字面值後的程式碼行上比對，禁止改 .gdc 常數）
LOGIC_LINE_RE = re.compile(
    r"(?:==|!=|\bin\b|\bmatch\b|\bpreload\s*\(|\bload\s*\("
    r"|\.(?:contains|begins_with|ends_with|find|rfind|has|get|has_meta|get_meta|set_meta"
    r"|has_method|call|call_deferred|connect|emit_signal|get_node|get_node_or_null"
    r"|add_theme_|get_theme_|is_action|get_setting|set_setting|compile|has_feature"
    r"|get_value|set_value|has_section_key|erase|remove_meta|tween_property)\s*\("
    r"|^\s*\"\"\s*(?:,\s*\"\"\s*)*:\s*$"
    r"|\b[A-Za-z0-9_)\]]+\s*\[\s*\"\"|\.(?:name|resource_name)\s*="
    r"|UserArgs\.|Input\.|InputMap\.|ProjectSettings\.|OS\.get_environment|OS\.has_feature"
    r"|ClassDB\.|Engine\.has_singleton|Engine\.get_singleton)"
)

# 標準 Godot Control UI（應走 TranslationServer 保留 node.text 原文）
UI_CONTROL_RE = re.compile(
    r"(?:_make_button|_mode_row|_option\s*\("
    r"|MenuStyle\.(?:wordmark|heading|note|hint|section|label|button|item|option_row|stepper_row|slider_row|set_value|field|chip|arrow)\s*\("
    r"|\.text\s*=|\.tooltip_text\s*=|\.placeholder_text\s*=|\.add_item\s*\(|\.title\s*=|\.dialog_text\s*=)"
)

# 僅在 Control ui 檔案中代表技術／非顯示用途的嚴格規則（不因三元運算子 == 而誤殺提示文）
UI_TECH_LINE_RE = re.compile(
    r"(?:\bpreload\s*\(|\bload\s*\("
    r"|\.(?:contains|begins_with|ends_with|find|rfind|has|get|has_meta|get_meta|set_meta"
    r"|has_method|call|call_deferred|connect|emit_signal|get_node|get_node_or_null"
    r"|add_theme_|get_theme_|is_action|get_setting|set_setting|compile|has_feature"
    r"|get_value|set_value|has_section_key|erase|remove_meta|tween_property)\s*\("
    r"|^\s*\"\"\s*(?:,\s*\"\"\s*)*:\s*$"
    r"|\.(?:name|resource_name)\s*="
    r"|UserArgs\.|Input\.|InputMap\.|ProjectSettings\.|OS\.get_environment|OS\.has_feature"
    r"|ClassDB\.|Engine\.has_singleton|Engine\.get_singleton)"
)

# 明確自繪 API（不含一般變數賦值，供 Control 混合檔精準判斷）
EXPLICIT_DRAWN_RE = re.compile(
    r"(?:\b_row\s*\(|Dossier\.words\s*\(|WorldWords\.(?:plate|held_words)\s*\(|GLASS\.draw"
    r"|\bdraw_string\s*\(|\bdraw_multiline_string\s*\()"
)

# 會呼叫 .to_upper() 的 MenuStyle / 標題輔助函式
MENU_UPPER_RE = re.compile(r"(?:MenuStyle\.(?:heading|section)|_section)\s*\(\s*\"((?:\\.|[^\"\\])*)\"")

# 自繪文字（不經過 Godot TranslationServer，必須走 .gdc 常數疊加）
DRAWN_TEXT_RE = re.compile(
    r"(?:\b_row\s*\(|Dossier\.words\s*\(|Dossier\.width\s*\(|Dossier\.fit\s*\("
    r"|WorldWords\.(?:plate|held_words)\s*\(|GLASS\.draw"
    r"|\bdraw_string\s*\(|\bdraw_multiline_string\s*\("
    r"|(?:gear|bits|lines|rows)\.append\s*\(|\b(?<!\.)(?:tag|title|name|sub|why|doing|seat|say|note)\s*[\+:]?=)"
)

# 明顯非翻譯對象的技術字串過濾
SKIP_VALUE_RE = re.compile(
    r"^(?:"
    r"\s*"
    r"|--[a-zA-Z0-9_=-]+"
    r"|res://.*|user://.*|https?://.*"
    r"|/?[a-z0-9_]+(?:/[a-z0-9_.-]+)+"
    r"|/[A-Za-z0-9_.-]+\.(?:gd|gdc|png|jpg|wav|ogg|json|res|scn|cfg|gdshader)"
    r"|[a-z][a-z0-9_]*_[a-z0-9_]+"
    r"|[a-z][a-z0-9_]*:[a-z0-9_:]*"  # 屬性／標記路徑如 color:a, keys:camera
    r"|[A-Z]{1,3}[0-9]{2,4}"  # 音效／台詞代碼如 BS001, HC059, T01, F01, T16
    r"|SQ_[A-Z0-9_]+"  # 編隊代碼如 SQ_RIFLES
    r"|[0-9a-fA-F]{6}"  # 6 碼色碼如 e6194b
    r"|[0-9\s.,:/%+\-xX×·—–•()\[\]{}<>#*|~§]+"
    r"|%(?:\d+\$)?[-+0 #]*(?:\d+)?(?:\.\d+)?[sdifuxX%]"
    r"|(?:%(?:\d+\$)?[-+0 #]*(?:\d+)?(?:\.\d+)?[sdifuxX%]|\s|[/·:|\\\-xX×\"()])+"
    r"|ABCDEFGHIJKLMNOPQRSTUVWXYZ.*"
    r"|shader_type\s+.*"
    r"|\[[a-z0-9_-]+\].*"  # 日誌前綴如 [boot], [nettest], [report]
    r"|[A-Za-z0-9_.%\-]+\.(?:gd|gdc|png|jpg|wav|ogg|json|res|scn|cfg|gdshader|ttf|woff2|import|zip|log|txt|csv|tsv)"
    r")$"
)

# 單一 PascalCase 節點／類別名稱（例如 OutpostPanel, MatchEnd, ChatChip, PauseBanner）
PASCAL_NODE_RE = re.compile(r"^[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+$")


@dataclass
class ExtractedItem:
    msgid: str
    msgctxt: str  # "ui" | "script"
    occurrences: list[tuple[str, str]] = field(default_factory=list)
    comment: str = ""


def unescape_gd_string(raw: str) -> str:
    return (
        raw.replace(r"\\", "\u0000")
        .replace(r"\"", '"')
        .replace(r"\n", "\n")
        .replace(r"\t", "\t")
        .replace("\u0000", "\\")
    )


def should_skip_literal(text: str) -> bool:
    s = text.strip()
    if len(s) < 2:
        return True
    if not any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in s):
        return True
    if "\nshader_type" in text or "uniform " in text or "void fragment()" in text:
        return True
    if SKIP_VALUE_RE.match(s):
        return True
    # 單一小寫識別字（如 "supply", "left", "right", "note", "dial", "field"）
    if re.fullmatch(r"[a-z][a-z0-9_]{1,28}", s):
        return True
    # 底線開頭的內部節點／函式名（如 "_icon", "_bg", "_menu_backdrop"）
    if s.startswith("_") and " " not in s:
        return True
    # 常見指令／檔名格式字串（如 "cost_%d", "side%d", "%s|%s|%d"）
    if re.fullmatch(r"[a-z0-9_]+%[sdif0-9.]+", s):
        return True
    if "tools/" in s and (".py" in s or ".gd" in s):
        return True
    return False


def scan_gd_line(line: str) -> tuple[list[tuple[str, bool]], str]:
    """以字元狀態機掃描單行 GDScript：
    - 略過註解 # ... 與 StringName &"..." / NodePath ^"..."
    - 回傳 ([(字串字面值, 是否為字典鍵)], 字串內容已抹空成 "" 的程式碼行)
    """
    literals: list[tuple[str, bool]] = []
    masked: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "#":
            break
        if ch in ("&", "^") and i + 1 < n and line[i + 1] == '"':
            masked.append(ch)
            masked.append('""')
            i += 2
            while i < n:
                if line[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if line[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if ch == '"':
            i += 1
            buf: list[str] = []
            while i < n:
                if line[i] == "\\" and i + 1 < n:
                    buf.append(line[i : i + 2])
                    i += 2
                    continue
                if line[i] == '"':
                    i += 1
                    break
                buf.append(line[i])
                i += 1
            # 判斷是否為字典鍵：字串結束後跳過空白緊接 ":"（且非 ":="）
            j = i
            while j < n and line[j] in (" ", "\t"):
                j += 1
            is_dict_key = j < n and line[j] == ":" and (j + 1 >= n or line[j + 1] != "=")
            # 排除 match 分支 `"FOO":` 或三元以外的 dict key — 兩者皆不可改寫常數！
            literals.append((unescape_gd_string("".join(buf)), is_dict_key))
            masked.append('""')
            continue
        masked.append(ch)
        i += 1
    return literals, "".join(masked)


def _fold_string_concats(content: str) -> str:
    """將相鄰的一般常數字串拼接（\"a\" \\ + \"b\" 或 \"a\" + \"b\"）摺疊成單一完整字串，
    保留原行數（以換行補足）以免行號位移，且不觸碰三引號 \"\"\"...\"\"\" 區塊。
    """
    concat_re = re.compile(
        r'(?<![&^"])"((?:\\.|[^"\\\n])*)"(?!")((?:[ \t]*\\?[ \t]*\n)*[ \t]*\+[ \t]*(?:\\?[ \t]*\n)*[ \t]*)"(?!")((?:\\.|[^"\\\n])*)"(?!")'
    )
    # 以三引號切分，偶數段為一般程式碼（執行摺疊），奇數段為三引號內容（原樣保留）
    parts = content.split('"""')
    for idx in range(0, len(parts), 2):
        cur = parts[idx]
        while True:
            changed = False

            def _repl(m: re.Match[str]) -> str:
                nonlocal changed
                changed = True
                newlines = m.group(2).count("\n")
                return f'"{m.group(1)}{m.group(3)}"' + ("\n" * newlines)

            nxt = concat_re.sub(_repl, cur)
            if not changed:
                break
            cur = nxt
        parts[idx] = cur
    return '"""'.join(parts)


def _iter_logical_lines(content: str, fold_concats: bool = False) -> list[tuple[int, str, list[tuple[str, bool]], str]]:
    """掃描整個 .gd 檔案，正確處理跨行三引號 \"\"\"...\"\"\" 字串與選擇性字串拼接摺疊。"""
    if fold_concats:
        content = _fold_string_concats(content)
    raw_lines = content.splitlines()
    out: list[tuple[int, str, list[tuple[str, bool]], str]] = []
    i = 0
    n = len(raw_lines)
    while i < n:
        ln = raw_lines[i]
        lineno = i + 1
        # 偵測三引號（非註解中）
        code_part = ln.split("#", 1)[0]
        tq = code_part.find('"""')
        if tq != -1:
            # 檢查是否同行結束
            after = ln[tq + 3 :]
            end_in_same = after.find('"""')
            if end_in_same != -1:
                text = unescape_gd_string(after[:end_in_same])
                masked = ln[:tq] + '""' + after[end_in_same + 3 :]
                out.append((lineno, ln, [(text, False)], masked))
                i += 1
                continue
            buf_lines = [after]
            prefix = ln[:tq]
            i += 1
            suffix = ""
            while i < n:
                cur = raw_lines[i]
                end_pos = cur.find('"""')
                if end_pos != -1:
                    buf_lines.append(cur[:end_pos])
                    suffix = cur[end_pos + 3 :]
                    i += 1
                    break
                buf_lines.append(cur)
                i += 1
            text = unescape_gd_string("\n".join(buf_lines))
            out.append((lineno, ln, [(text, False)], prefix + '""' + suffix))
            continue

        lits, masked = scan_gd_line(ln)
        out.append((lineno, ln, lits, masked))
        i += 1
    return out


def save_po_lf(po: polib.POFile, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = str(po).replace("\r\n", "\n").replace("\r", "\n")
    path.write_text(text, encoding="utf-8", newline="\n")


def _file_default_layer(rel_path: str, content: str) -> str | None:
    """決定此檔案的預設文字層級：'ui'、'script' 或 None（非玩家介面檔案，僅靠顯式規則）。"""
    if rel_path in EXCLUDED_FILES:
        return None
    if rel_path in NON_UI_PLAYER_FILES:
        return NON_UI_PLAYER_FILES[rel_path]
    if rel_path in CONTROL_UI_FILES:
        return "ui"
    if rel_path.startswith("scripts/ui/"):
        # 未列在 CONTROL_UI_FILES 的 scripts/ui/ 檔：依是否主要為 Control 判斷
        has_drawn = bool(re.search(r"\b(?:_row\s*\(|Dossier\.words|WorldWords\.|GLASS\.draw|draw_string)\b", content))
        has_ctrl = bool(UI_CONTROL_RE.search(content))
        if has_ctrl and not has_drawn:
            return "ui"
        return "script"
    return None


def classify_gd_file(
    rel_path: str,
    content: str,
    player_facing: bool = True,
) -> tuple[list[ExtractedItem], list[tuple[str, str, int, str]]]:
    """對單一反編譯 .gd 檔做字串分類。

    回傳:
      - 可翻譯項目（ui 或 script）
      - 審查紀錄清單: (rel_path, kind[logic|unknown|skipped], line_no, text)
    """
    uses: dict[str, set[str]] = defaultdict(set)
    locs: dict[str, list[tuple[str, str]]] = defaultdict(list)

    default_layer = _file_default_layer(rel_path, content) if player_facing else None
    skip_consts = SKIP_CONST_BLOCKS.get(rel_path, set())
    only_consts = ONLY_CONST_BLOCKS.get(rel_path)

    # Control ui 腳本透過 TranslationServer 比對完整字串，因此需先摺疊常數 "+" 拼接
    scanned = _iter_logical_lines(content, fold_concats=(default_layer == "ui"))

    # 追蹤頂層 const 區塊名稱與括號深度（用於精準跳過人名表／只抽指定常數表）
    cur_const: str | None = None
    brace_depth = 0
    const_decl_re = re.compile(r"^(?:static\s+)?const\s+([A-Za-z0-9_]+)\s*[:=]")

    for idx, (lineno, raw_ln, lits, masked) in enumerate(scanned):
        # 更新 const 區塊追蹤
        m_const = const_decl_re.match(masked)
        if m_const:
            cur_const = m_const.group(1)
            brace_depth = 0
        if cur_const is not None:
            brace_depth += masked.count("[") + masked.count("{") + masked.count("(")
            brace_depth -= masked.count("]") + masked.count("}") + masked.count(")")

        in_skip_const = cur_const in skip_consts
        in_allowed_const = (only_consts is None) or (cur_const in only_consts)

        # 若整行是日誌／推錯／著色器，直接跳過抽取（但若在 const 外且結束了括號仍要維護狀態）
        if NON_DISPLAY_LINE_RE.search(masked):
            if cur_const is not None and brace_depth <= 0 and not m_const:
                cur_const = None
            elif cur_const is not None and brace_depth <= 0 and not masked.rstrip().endswith(("\\", ",", "[", "{", "(")):
                cur_const = None
            continue

        if lits and not in_skip_const and in_allowed_const:
            prev_masked = scanned[idx - 1][3] if idx >= 1 else ""
            prev_open = (
                prev_masked.count("(") > prev_masked.count(")")
                or prev_masked.rstrip().endswith((",", "(", "\\"))
            )
            ctx_window = (prev_masked + "\n" + masked) if prev_open else masked

            # MenuStyle.heading / MenuStyle.section 會在執行期 .to_upper()
            upper_texts: set[str] = set()
            for um in MENU_UPPER_RE.finditer(raw_ln):
                upper_texts.add(unescape_gd_string(um.group(1)))

            is_logic_line = bool(UI_TECH_LINE_RE.search(masked) if default_layer == "ui" else LOGIC_LINE_RE.search(masked))
            is_ui_line = bool(UI_CONTROL_RE.search(masked))
            is_drawn_line = bool(EXPLICIT_DRAWN_RE.search(masked) if default_layer == "ui" else DRAWN_TEXT_RE.search(masked))
            is_ui_ctx = bool(UI_CONTROL_RE.search(ctx_window))
            is_drawn_ctx = bool(EXPLICIT_DRAWN_RE.search(ctx_window) if default_layer == "ui" else DRAWN_TEXT_RE.search(ctx_window))

            for text, is_dict_key in lits:
                if should_skip_literal(text):
                    continue
                # MenuStyle.heading("Display") -> 實際送到 TranslationServer 的是 "DISPLAY"
                emit_text = text.upper() if text in upper_texts else text
                locs[emit_text].append((rel_path, str(lineno)))

                if is_dict_key or is_logic_line:
                    uses[emit_text].add("logic")
                elif PASCAL_NODE_RE.fullmatch(emit_text.strip()):
                    # 純 PascalCase 節點／類別名（如 OutpostPanel）不抽入譯文，歸入 logic 審查
                    uses[emit_text].add("logic")
                elif is_ui_line:
                    uses[emit_text].add("ui")
                elif is_drawn_line:
                    uses[emit_text].add("script")
                elif is_ui_ctx:
                    uses[emit_text].add("ui")
                elif is_drawn_ctx:
                    uses[emit_text].add("script")
                elif default_layer is not None:
                    # 玩家介面檔案內的常數陣列／字典值／回傳字串，依檔案角色歸類
                    uses[emit_text].add(default_layer)
                else:
                    uses[emit_text].add("unknown")

        if cur_const is not None and brace_depth <= 0 and not masked.rstrip().endswith(("\\", ",", "[", "{", "(")):
            cur_const = None

    items: list[ExtractedItem] = []
    audit: list[tuple[str, str, int, str]] = []

    for text, kinds in uses.items():
        first_line = int(locs[text][0][1])
        # 安全優先序：只要同時出現在邏輯／字典鍵裡，就絕不放進 script 層
        if "logic" in kinds:
            if "ui" in kinds:
                # Control 走 TranslationServer 不會改變 node.text，所以就算同檔有比對也安全
                items.append(ExtractedItem(text, "ui", locs[text]))
            else:
                audit.append((rel_path, "logic", first_line, text))
        elif "ui" in kinds:
            items.append(ExtractedItem(text, "ui", locs[text]))
        elif "script" in kinds:
            if text in CROSS_FILE_FORBIDDEN_SCRIPT:
                # 跨檔禁止改寫 .gdc 常數的鍵值，自動降級為 ui 層或排入 logic 審查
                if default_layer == "ui":
                    items.append(ExtractedItem(text, "ui", locs[text]))
                else:
                    audit.append((rel_path, "logic", first_line, text))
            else:
                items.append(ExtractedItem(text, "script", locs[text]))
        else:
            audit.append((rel_path, "unknown", first_line, text))

    return items, audit


def extract_campaign_book_json(rel_path: str, data: object) -> list[ExtractedItem]:
    """僅抽取 Assets/Campaign/book/*.json 內的 defs[*].name 顯示名稱。"""
    if not isinstance(data, dict):
        return []
    defs = data.get("defs")
    if not isinstance(defs, list):
        return []
    out: list[ExtractedItem] = []
    for idx, entry in enumerate(defs):
        if isinstance(entry, dict):
            name = entry.get("name")
            if isinstance(name, str) and not should_skip_literal(name):
                item_id = str(entry.get("id", idx))
                out.append(ExtractedItem(name, "script", [(rel_path, item_id)]))
    return out


def extract_tutorial_json(rel_path: str, data: object) -> list[ExtractedItem]:
    """將 Assets/Audio/tutorial/tutorial.json 的逐字時間軸合併成每段完整教學旁白句。"""
    if not isinstance(data, dict):
        return []
    clips = data.get("clips")
    if not isinstance(clips, list):
        return []
    out: list[ExtractedItem] = []
    for clip in clips:
        if not isinstance(clip, dict):
            continue
        fname = str(clip.get("file", "")).strip()
        words = clip.get("words")
        if not fname or not isinstance(words, list) or not words:
            continue
        sentence = " ".join(str(w.get("w", "")).strip() for w in words if isinstance(w, dict) and w.get("w"))
        if sentence:
            out.append(
                ExtractedItem(
                    sentence,
                    "script",
                    [(rel_path, "")],
                    comment=f"tutorial_clip:{fname}",
                )
            )
    return out


def decompile_dump(
    dump_dir: Path,
    decomp_dir: Path,
    gdre_exe: Path,
    bytecode: str,
    batch_size: int = 40,
    workers: int = 4,
) -> int:
    gdc_files = sorted(dump_dir.rglob("*.gdc"))
    if not gdc_files:
        return 0
    decomp_dir.mkdir(parents=True, exist_ok=True)

    by_dir: dict[Path, list[Path]] = defaultdict(list)
    for gdc in gdc_files:
        by_dir[gdc.relative_to(dump_dir).parent].append(gdc)

    jobs: list[tuple[int, Path, list[Path]]] = []
    job_idx = 0
    for rel_parent, files in sorted(by_dir.items()):
        out_dir = decomp_dir / rel_parent
        out_dir.mkdir(parents=True, exist_ok=True)
        for start in range(0, len(files), batch_size):
            jobs.append((job_idx, out_dir, files[start : start + batch_size]))
            job_idx += 1

    def run_job(job: tuple[int, Path, list[Path]]) -> int:
        idx, out_dir, batch = job
        iso = ROOT / "temp" / "_gdre_appdata" / f"w{idx % workers}"
        iso.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["APPDATA"] = str(iso)
        env["LOCALAPPDATA"] = str(iso)
        cmd = [
            str(gdre_exe),
            "--headless",
            f"--bytecode={bytecode}",
            f"--output={out_dir}",
            *[f"--decompile={gdc}" for gdc in batch],
        ]
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            names = ", ".join(p.name for p in batch[:3])
            raise RuntimeError(
                f"gdre_tools 反編譯批次失敗（{names}...，exit {res.returncode}）：{res.stderr.strip() or res.stdout.strip()}"
            )
        return len(batch)

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(run_job, j) for j in jobs]
        for fut in as_completed(futs):
            done += fut.result()
    return done


def build_pot(items: list[ExtractedItem], pot_path: Path) -> polib.POFile:
    merged: dict[tuple[str, str], ExtractedItem] = {}
    for it in items:
        key = (it.msgctxt, it.msgid)
        if key not in merged:
            merged[key] = ExtractedItem(it.msgid, it.msgctxt, list(it.occurrences), it.comment)
        else:
            existing = set(merged[key].occurrences)
            for occ in it.occurrences:
                if occ not in existing:
                    merged[key].occurrences.append(occ)
                    existing.add(occ)

    pot = polib.POFile()
    pot.metadata = {
        "Project-Id-Version": "Defilade_zh",
        "Content-Type": "text/plain; charset=UTF-8",
        "Content-Transfer-Encoding": "8bit",
    }
    for (_, _), it in sorted(
        merged.items(),
        key=lambda kv: (kv[0][0], kv[1].occurrences[0] if kv[1].occurrences else ("", ""), kv[0][1]),
    ):
        entry = polib.POEntry(
            msgctxt=it.msgctxt,
            msgid=it.msgid,
            msgstr="",
            occurrences=sorted(set(it.occurrences)),
            comment=it.comment,
        )
        pot.append(entry)

    save_po_lf(pot, pot_path)
    return pot


def merge_into_po(pot: polib.POFile, po_path: Path, lang: str) -> tuple[int, int, int]:
    """將新 pot 合併進既有的 zh_TW.po 或 zh_CN.po，保留已譯條目與歷史翻譯記憶。"""
    if po_path.exists():
        po = polib.pofile(str(po_path))
    else:
        po = polib.POFile()
        po.metadata = {
            "Project-Id-Version": "Defilade_zh",
            "Language": lang,
            "Content-Type": "text/plain; charset=UTF-8",
            "Content-Transfer-Encoding": "8bit",
            "Plural-Forms": "nplurals=1; plural=0;",
        }

    before_keys = {(e.msgctxt or "", e.msgid) for e in po if not e.obsolete}
    po.merge(pot)
    after_keys = {(e.msgctxt or "", e.msgid) for e in po if not e.obsolete}

    added = len(after_keys - before_keys)
    removed = len(before_keys - after_keys)
    fuzzy = sum(1 for e in po if not e.obsolete and "fuzzy" in e.flags)
    save_po_lf(po, po_path)
    return added, fuzzy, removed


def main() -> int:
    ap = argparse.ArgumentParser(description="反編譯並分類抽取 Defilade 原文，更新 .pot 與繁簡 .po")
    ap.add_argument("--dump-dir", type=Path, default=ROOT / "temp" / "dump")
    ap.add_argument("--decompiled-dir", type=Path, default=ROOT / "temp" / "decompiled")
    ap.add_argument(
        "--gdre",
        type=Path,
        default=Path(os.environ.get("GDRE_TOOLS", str(ROOT / "tools" / "gdre" / "gdre_tools.exe"))),
    )
    ap.add_argument("--bytecode", default="4.7.0")
    ap.add_argument("--skip-decompile", action="store_true", help="直接使用已存在的 --decompiled-dir")
    ap.add_argument("--pot", type=Path, default=ROOT / "data" / "defilade.pot")
    ap.add_argument("--no-merge", action="store_true", help="只產出 .pot，不合併進 zh_TW.po / zh_CN.po")
    args = ap.parse_args()

    if not args.skip_decompile and args.dump_dir.exists():
        if not args.gdre.exists():
            print(f"[ERROR] 找不到 gdre_tools：{args.gdre}（可用 --gdre 或 GDRE_TOOLS 指定）", file=sys.stderr)
            return 1
        cnt = decompile_dump(args.dump_dir, args.decompiled_dir, args.gdre, args.bytecode)
        print(f"[✓] 已反編譯 {cnt} 個 .gdc 到 {args.decompiled_dir}")

    all_items: list[ExtractedItem] = []
    all_audit: list[tuple[str, str, int, str]] = []

    if args.decompiled_dir.exists():
        for gd in sorted(args.decompiled_dir.rglob("*.gd")):
            rel = gd.relative_to(args.decompiled_dir).as_posix()
            if rel in EXCLUDED_FILES:
                continue
            if not (rel.startswith("scripts/ui/") or rel in NON_UI_PLAYER_FILES):
                continue
            items, audit = classify_gd_file(rel, gd.read_text(encoding="utf-8", errors="replace"))
            all_items.extend(items)
            all_audit.extend(audit)

    if args.dump_dir.exists():
        book_dir = args.dump_dir / "Assets" / "Campaign" / "book"
        if book_dir.exists():
            for jf in sorted(book_dir.glob("*.json")):
                rel = jf.relative_to(args.dump_dir).as_posix()
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    continue
                all_items.extend(extract_campaign_book_json(rel, data))

        tut_json = args.dump_dir / "Assets" / "Audio" / "tutorial" / "tutorial.json"
        if tut_json.exists():
            try:
                data = json.loads(tut_json.read_text(encoding="utf-8"))
                all_items.extend(extract_tutorial_json("Assets/Audio/tutorial/tutorial.json", data))
            except json.JSONDecodeError:
                pass

    pot = build_pot(all_items, args.pot)
    ui_cnt = sum(1 for e in pot if e.msgctxt == "ui")
    sc_cnt = sum(1 for e in pot if e.msgctxt == "script")
    logic_cnt = sum(1 for _, k, _, _ in all_audit if k == "logic")
    unk_cnt = sum(1 for _, k, _, _ in all_audit if k == "unknown")

    audit_path = ROOT / "temp" / "extract_audit.tsv"
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("file\tkind\tline\ttext\n")
        for rel, kind, line_no, text in sorted(all_audit):
            clean = text.replace("\t", "\\t").replace("\n", "\\n")
            fh.write(f"{rel}\t{kind}\t{line_no}\t{clean}\n")

    print(f"[✓] 已產生 {args.pot}：{len(pot)} 條（ui={ui_cnt}，script={sc_cnt}）")
    print(f"    排除 logic={logic_cnt}，待人工審核 unknown={unk_cnt}（見 {audit_path}）")

    if not args.no_merge:
        for lang, fname in (("zh_TW", "zh_TW.po"), ("zh_CN", "zh_CN.po")):
            added, fuzzy, removed = merge_into_po(pot, ROOT / "data" / fname, lang)
            print(f"    同步 data/{fname}：+{added} / fuzzy={fuzzy} / -{removed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
