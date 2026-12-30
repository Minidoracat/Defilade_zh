"""反編譯本機傾印的 .gdc、分類抽取玩家可見文字，並更新 data/defilade.pot 與繁簡 .po。

顯示端翻譯：遊戲常數一條都不換，所有譯文都在顯示端查表（TranslationServer），所以這裡只決定
「要不要翻」與「條目分類」，不再負責保護遊戲邏輯：
1. 會進入 Godot Control（MenuStyle/Button/Label/RichTextLabel/OptionButton/tooltip）的字串歸 ui。
   （MenuStyle.heading / MenuStyle.section 與 credits 的 _section 會在執行期呼叫 .to_upper()，因此同步輸出大寫鍵；
    名單本身不翻，只收 credits_roll.gd 的區段標題和說明。）
2. 自繪文字（Dossier / WorldWords / GLASS / draw_string 與其資料腳本、Campaign/book 名稱、
   tutorial.json 旁白、radio lines.json 無線電字幕）歸 script；patcher 在繪製呼叫包
   TranslationServer.translate 時查得到。
3. 只用在比較、字典鍵、查表的值，長得像顯示字（全大寫詞組或一般句子）也收，因為組句後會被畫出；
   技術字串（路徑、事件代號、格式鍵等）不收。
4. 一詞多義在 SPLIT_CTX 指定「畫這個字的檔」，另出 msgctxt "script:<檔>" 條目。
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

from gdc_const import scan_sink_files

ROOT = Path(__file__).resolve().parent.parent
BYTECODE = "4.7.0"  # gdre_tools 反編譯用的 GDScript 位元組碼版本；遊戲換引擎版本時要跟著改

# ── 檔案層級分類規則 ──────────────────────────────────────────────────────────

# 純開發者除錯、效能實驗室、贊助者名單、引擎日誌與網路測試腳本（不翻譯）
EXCLUDED_FILES: set[str] = {
    "scripts/ai/bridge_head.gd",  # 狀態與診斷理由；玩家通報在 defend_bridge._word
    "scripts/core/net_stop_test.gd",
    "scripts/core/net_hull_attack_test.gd",
    # v0.1.277 新檔：只有對局紀錄、錯誤回報附件與節點名稱
    "scripts/ai/strike_on.gd",
    "scripts/core/net_facts.gd",
    "scripts/core/report_facts.gd",
    "scripts/core/same_player.gd",
    "scripts/modes/base_gone.gd",
    "scripts/modes/war_keeps.gd",
    "scripts/core/net_mark_strength.gd",  # 只有 [nettest] 日誌
    "scripts/fx/sheet_cell.gd",  # 只有 [sheetcell] 日誌
    "scripts/ui/dev_panel.gd",
    "scripts/ui/explosion_panel.gd",
    "scripts/ui/ui_panel.gd",
    "scripts/ui/perf_overlay.gd",
    "scripts/ui/ui_guide_spots.gd",
    "scripts/ui/credits_patrons.gd",
    "scripts/ui/credits_roll.gd",
    "scripts/ui/language.gd",  # 原生語系識別碼、正規表示式與原語言自稱；可譯原文取自 messages 的鍵
    "scripts/ui/screen_fit.gd",
    "scripts/ui/ui_guide_map.gd",
    "scripts/ui/atgm_place.gd",
    "scripts/ui/unit_marks.gd",
    "scripts/ui/rts_radar.gd",
    "scripts/ui/bubble_glass.gd",
    "scripts/ui/site_menu.gd",
    "scripts/ui/post_marks.gd",
    "scripts/ui/rts_panel.gd",
    "scripts/ui/skirmish_note.gd",
    "scripts/ui/sandbox_note.gd",
    "scripts/ui/general_plan_view.gd",
    "scripts/ui/sim_lab_page.gd",
    # squad_deck／team_roster／campaign_note 原本也排除；只在顯示端翻譯，比較不受翻譯影響，改為照常抽取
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
    "scripts/weapons/ied_looks.gd": "script",  # WORD：擺放 IED 時 tab 上的外觀名稱（"IED  ·  TYRES"）
    "scripts/weapons/scope_view.gd": "script",
    "scripts/world/capture_post.gd": "script",
    "scripts/world/conquest_sites.gd": "script",  # 據點名 THE FARM 等，畫成 "A  THE FARM"，也組進戰報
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
    "scripts/modes/rts_conquest.gd": "script",  # news.emit 的旗點戰報，經 dossier 畫出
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
    "scripts/core/quick_match.gd": "ui",
    "scripts/core/lobby_door.gd": "ui",
    "scripts/core/build_order.gd": "script",
    "scripts/core/steam_gate.gd": "ui",
    "scripts/fx/hq_voice.gd": "script",
    # 跨檔資料來源：名稱表被其他檔組句後畫出（在顯示端翻）
    "scripts/ai/squad.gd": "script",
    "scripts/vehicles/vehicle.gd": "script",
    "scripts/units/soldier_class.gd": "script",
    "scripts/logistics/outpost_garrison.gd": "script",
    "scripts/modes/first_battle.gd": "script",
    "scripts/core/load_slices.gd": "ui",
    "scripts/ai/field_order.gd": "script",
    # rts_brain／rts_force／rts_economy／rts_commander 整檔不收：大多只流進 SkirmishLab 的將領思路面板，
    # 內容是 AI 診斷格式（sup=%.0f%s bases=%d…）；戰報目標詞與投降理由改由 DISPLAY_LITERALS 逐條收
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
    "scripts/ui/wiki/wiki_words.gd",
    "scripts/ui/wiki/wiki_page.gd",
}

# 士兵與將領的姓名表：一律不抽取、不翻譯。查表不看出處，任何一處抽了同一個字，全遊戲叫這名字的人都會被翻，
# 所以每張表都要列在這裡；和別處詞條同字的由 name_clashes 印警告，再用逐檔條目分開（例：工作坊的 PRICE）
NAME_CONSTS: dict[str, set[str]] = {
    "scripts/units/veterancy.gd": {"FIRST", "LAST", "PATRONYMIC"},
    "scripts/ai/squad_talk.gd": {"NAMES"},
    "scripts/ai/interrogation.gd": {"NAMES"},
    "scripts/ui/campaign_staff.gd": {"GIVEN"},
}

# 特定檔案中應整塊跳過的常數名稱（內部狀態名、音效設定表、demo_front 的比對鍵）
SKIP_CONST_BLOCKS: dict[str, set[str]] = {
    "scripts/ui/wiki/wiki_words.gd": {"LIVE", "PICTURES", "POINTERS"},
    "scripts/ai/squad_talk.gd": {"REST", "ROPE_PRIO"},
    "scripts/ai/interrogation.gd": {"STAGE_NAME"},
    "scripts/core/demo_front.gd": {"LOOK_NAME", "OPEN_MODES", "FIRST_OPEN", "REPLAY_MARK", "GENERAL"},
    "scripts/fx/hq_voice.gd": {"FX", "STYLE", "ALARM", "RANK", "AGAIN", "LEVEL", "CRACKLES"},
}

# 僅抽取特定常數區塊的檔案（其餘皆為技術常數）
ONLY_CONST_BLOCKS: dict[str, set[str]] = {
    "scripts/fx/hq_voice.gd": {"WORDS"},
    "scripts/core/quality.gd": {"PRESET_NAME"},
    "scripts/core/game.gd": {"CLEANUP_NAME"},
    "scripts/core/lobby_door.gd": {"WORDS_KICKED", "WORDS_WRONG", "HELLO_KICKED", "HELLO_LOCKED"},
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
    "scripts/ai/squad.gd": {"BREACH_NAME"},
    "scripts/vehicles/vehicle.gd": {"KIND_NAME_BASE"},
    "scripts/units/soldier_class.gd": {"NAME"},
    "scripts/logistics/outpost_garrison.gd": {"ROLE_NAME"},
    "scripts/modes/first_battle.gd": {"NOTICE_WORDS"},
    "scripts/core/load_slices.gd": {"FIRST_LINE"},
    "scripts/ai/field_order.gd": {"GOAL_NAME"},
}

# 只有這些檔保留單一小寫英文字（組句用的名詞，例如「我有 24 men」的 men）
KEEP_LOWER_WORD_FILES: set[str] = {"scripts/logistics/general_mind.gd"}

# 不管在哪個檔、也不受 ONLY_CONST_BLOCKS 限制，一定會顯示的呼叫引數（呼叫可能跨好幾行）
FORCED_CALLS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b_show_loading\s*\("), "ui"),  # 載入卡片的 Label
    (re.compile(r'\.call\(\s*"plate"|\bplate\(\s*"'), "script"),  # 教學提示牌 lesson_plate
    (re.compile(r"\bSupplyDropMark\.say\s*\("), "script"),  # 空投提示
    (re.compile(r"\b(?:war\.say|_say_once|chat\.add_system)\s*\(|\bp\.say\s*="), "script"),
    (re.compile(r'\bp\.act\("op_end",'), "script"),
]
# 這些函式裡的字串會被畫出：town_word() 回傳給「%s UNHELD」組句；教學 _world()/world() 產生地圖標記的字
DISPLAY_FUNCS: dict[str, set[str]] = {
    "scripts/ai/defend_bridge.gd": {"_word"},
    "scripts/logistics/supply_net.gd": {"town_word"},
    "scripts/modes/first_battle.gd": {"_world"},
    "scripts/modes/first_battle_acts.gd": {"world"},
    "scripts/core/game.gd": {"rts_defeat_reason"},  # 勝負橫幅第二行（to_upper() 後畫出）
    "scripts/core/early_access.gd": {"foot"},  # 正式版選單頁尾，版本由遊戲代入
    "scripts/core/net_game.gd": {"_status_words"},  # 多人狀態列的長版、短版與等待提示
    "scripts/core/net_lobby.gd": {"host", "join", "_on_created", "enter_words", "can_start"},
    "scripts/core/watch_seat.gd": {"LINE", "ROW", "row_words"},
    "scripts/core/lobby_host.gd": {"busy_words", "mirror", "ack_due", "left_words", "loading_words", "wait_words"},
    "scripts/core/match_seats.gd": {"nobody_word"},
    "scripts/units/recon_team.gd": {"status"},  # 戰場的 HIDDEN 與大廳的密碼篩選不同義
}

# 同檔還有模擬、除錯日誌、名稱表。只有以下函式的顯示文案及具名常數表可進譯庫。
DISPLAY_BLOCKS: dict[str, str] = {
    "ai/campaign_commander": "WAY_NAME",
    "ai/campaign_hq": "NAMES PHASE_NAME _run stand_down",
    "ai/campaign_lines": "RANK_NAME STAGE_NAME add_player_line work",
    "ai/campaign_mind_care": "_sector_name",
    "ai/campaign_mind_intent": "PHASES",
    "ai/close_assault": "_prompt",
    "ai/direct_control": "word",
    "ai/front_assault": "_launch",
    "ai/mech_squad": "load_text",
    "ai/order_why": "WORDS",
    "ai/prisoner_pens": "_flush_freed _pay",
    "ai/prisoner_walk": "arrive",
    "ai/soldier_brain": "state_name status_word",
    "ai/squad_drill": "word",
    "logistics/army_cap": "WARN_BIG lobby_word words",
    "logistics/campaign_air": "_lay_strip _over_target _strike strip_why_not",
    "logistics/campaign_ambush": "_trucks hit_convoy",
    "logistics/campaign_ammo": "order",
    "logistics/campaign_artillery": "_follow _tick aim order set_will",
    "logistics/campaign_depots": "taken",
    "logistics/campaign_dispatch": "order",
    "logistics/campaign_economy": "order",
    "logistics/campaign_exchange": "_ai_order _cross _price answer order raided",
    "logistics/campaign_generals": "RANK_RADIO RANK_WORD _fit_commander _order_budget _order_objective _order_stance _order_stretch _order_supreme _promote _promote_why _say_stance",
    "logistics/campaign_groups": "order",
    "logistics/campaign_intel": "order",
    "logistics/campaign_logistics": "_free_pen why_not why_not_on_paint",
    "logistics/campaign_morale": "_break _surrender order",
    "logistics/campaign_night": "order",
    "logistics/campaign_prisoners": "_freed_on_road _say_road_freed _say_train fold",
    "logistics/campaign_radar": "_fix live",
    "logistics/campaign_raids": "_at_pen _where order",
    "logistics/campaign_rally": "order",
    "logistics/campaign_recovery": "_shop _workshops",
    "logistics/campaign_smoke": "order",
    "logistics/campaign_supply_watch": "step",
    "logistics/campaign_takes": "step",
    "logistics/campaign_unit": "ORDER_NAME",
    "logistics/campaign_victory": "_city_hold _concede _win order step",
    "logistics/campaign_war": "_close_fights _free_held _reinforce order set_full_control",
    "logistics/campaign_waypoints": "order",
    "logistics/campaign_weather": "SEASONS",
    "logistics/campaign_will": "step",
    "logistics/capture_points": "_news ground_error",
    "logistics/digger_book": "error",
    "logistics/docks_visual": "_probe ground_error placement_error site_for",
    "logistics/fob": "_tag_capture site_words",
    "logistics/fob_house": "placement_error plan",
    "logistics/front_apart": "link_error",
    "logistics/front_cap": "words",
    "logistics/front_drive_in": "send",
    "logistics/front_fobs_anywhere": "war_why_not",
    "logistics/front_lorry_supply": "ghost_words",
    "logistics/front_morale": "_home _mins _rail",
    "logistics/front_reserve": "add order",
    "logistics/front_worth": "word_of",
    "logistics/front_zones": "_read _say_turn battle_why_not ghost_words why_not why_not_on",
    "logistics/host_room": "words",
    "logistics/jdam_strike": "call_in why_not",
    "logistics/jet_strike": "call_in why_not",
    "logistics/napalm_strike": "call_in why_not",
    "logistics/outpost_fight": "took",
    "logistics/outpost_garrison": "ROLE_GIVES can_buy",
    "logistics/outpost_link": "pick_why why_not",
    "logistics/outpost_medics": "can_buy",
    "logistics/outpost_runners": "can_buy",
    "logistics/para_drop": "call_down",
    "logistics/quarters_room": "error_for why_not",
    "logistics/salvage": "_pay",
    "logistics/shahed_strike": "call_in why_not",
    "logistics/skirmish_cap": "waiting word",
    "logistics/squad_cards": "men_line",
    "logistics/tunnel_quarters": "held_word",
    "logistics/supply_net": "_on_town_taken",
    "mission/mission_card": "_draw",
    "mission/mission_system": "_judge run_then",
    "modes/campaign": "deploy_reserve submit_from",
    "modes/campaign_chase": "start",
    "modes/campaign_fob_site": "blocked",
    "modes/campaign_live_fobs": "_lose_destroyed",
    "modes/campaign_live_split": "split",
    "modes/campaign_news": "tick",
    "modes/campaign_radar_ring": "warn",
    "modes/city_assault": "HULLS_NO_TANK RULES UNITS_1214 rules",
    "modes/defend": "KIND_NOTE RULE_NOTE _point_falls _theirs_of _tick_fight end_lines forfeit",
    "modes/defend_arrive": "_come_on",
    "modes/defend_cards": "squad_down teams",
    "modes/defend_incoming": "way_word",
    "modes/defend_setup": "map_line value",
    "modes/front_collapse": "wanted",
    "modes/front_defend": "_hq",
    "modes/hunt": "buy_for hull_down men_down",
    "modes/hunt_shop": "TEAMS _book order",
    "modes/hunt_slots": "can_start",
    "modes/infantry_mode": "RULES map_line",
    "modes/royale": "_story _talk _tick_crates on_casualty take_healed turn",
    "modes/royale_loot": "VERB order use_kit",
    "modes/royale_pact": "ai_answer give offer",
    "modes/royale_shop": "BOOK BOOK_MADE_OVER order",
    "modes/royale_wounded": "order",
    "modes/rts_lobby": "rows side_word summary",
    "modes/sandbox_ground": "NOTE",
    "modes/sandbox_lobby": "SEAT_NAME summary",
    "modes/skirmish_sheet": "WORDS _price_row",
    "modes/survival": "_tick_breach _tick_lost",
    "units/atgm_site": "_in_trench find word",
    "units/atgm_team": "refusal_on status",
    "units/drone_operator": "status",
    "units/loadout": "blocker",
    "units/mortar_team": "refusal refusal_on status",
    "units/service_record": "temperament",
    "units/special_forces": "busy_words why_not",
    "vehicles/bridge_layer": "_depot_words order_lay site_near status_words",
    "vehicles/digger_work": "LAY_WORDS status_of status_words",
    "vehicles/grad_launcher": "refusal stuck_note stuck_why",
    "vehicles/heavy_artillery_launcher": "label refusal",
    "vehicles/heli_barrage": "refusal",
    "vehicles/heli_land": "word",
    "vehicles/helicopter": "_show_rearm",
    "vehicles/howitzer_launcher": "label order_note refusal",
    "vehicles/hull_aim": "WORD",
    "vehicles/kit_armour": "THREAT_NAME",
    "vehicles/radar_truck": "placement_error",
    "vehicles/scud_launcher": "label refusal",
    "vehicles/tos_launcher": "refusal",
    "vehicles/vehicle_crew": "status",
    "vehicles/way_pace": "WORDS",
    "weapons/ied_field": "place_error",
    "weapons/mine_field": "call_in why_not",
    "world/bunker": "GEOMETRIC _fit_n fit unpack",
    "world/campaign_front": "set_bounds",
    "world/hill_sites": "KIND_NAME",
    "world/net_line": "why",
    "world/sandbag_parapet": "fit",
    "world/tank_pit": "placement_error",
    "world/tower": "placement_error",
    "world/trench": "dump_error nest_lip",
    "world/trench_fit": "why_at",
    "world/trench_runs": "lip_site",
    "world/tunnel_entrance": "_cell_error trench_site",
    "world/tunnel_exit": "error",
    "world/tunnel_net": "fixture_error",
    "core/boot_guard": "words",
    "core/damaged_files": "words",
    "core/hotkeys": "refusal key_text",
    "core/replay_play": "banner state_words watch",
    "core/card_memory": "note",
    "core/early_access": "SUBTITLE",
    "core/graphics_fallback": "note",
    "core/hotkey_book": "CTX GESTURES GROUPS GROUP_SAY MORE ROWS TABS",
    "core/kit_presets": "slot_name",
    "core/late_seat": "check",
    "core/lobby_friend": "OVERLAY_OFF WORDS",
    "core/lobby_games": "map_line map_name",
    "core/lobby_host": "speeds_words",
    "core/lost_card": "note",
    "core/mp_split": "BATTLE_GONE NOT_UP",
    "core/new_content": "BOT_REFUSED REFUSED",
    "core/net_game": "_lobby_starting _menu_copy_invite _menu_copy_return _menu_host _menu_mode _on_client_left _refresh_menu _tick_overlay on_round_built",
    "core/net_garrison": "WHY",
    "core/net_order_ledger": "WORDS",
    "core/net_post_runners": "WHY",
    "core/perf_lab_switches": "missing",
    "core/perf_loads": "ROWS busy missing reading_words why_not",
    "core/perf_map_parts": "PARTS ROAD_WORDS busy count_words missing why_not",
    "core/perf_map_pick": "note why_not",
    "core/perf_zoom": "ROWS _check_done _check_tick _process reach_words why_not",
    "core/replay_file": "head_of read",
    "core/save_codec": "SAY_NO_ROOM SAY_TOO_BIG",
    # 存檔頁把失敗理由轉大寫接在「NOT SAVED: %s.」等句後
    "core/save_game": "_run_load built load_game load_into pack_now read save save_now setup_check",
    "core/save_session": "LABEL",
    "core/save_store": "_read_all _write_locked delete recover write",
    "core/save_watch": "SAY",
    "core/solo_split": "_save_asked _save_call _save_ended _save_word quiet_word save_through",
    "core/split_life": "DIED",
    "core/steam_join": "gave_up_words line",
    "core/versus_leaver": "left",
    "core/zoom_res": "up_word",
    "ui/perf_overlay": "_place_off _text",
    "ui/post_marks": "_gather",
    "ui/rts_radar": "_draw_town_marks _fob_label",
}
for path, blocks in DISPLAY_BLOCKS.items():
    DISPLAY_FUNCS.setdefault(f"scripts/{path}.gd", set()).update(blocks.split())

# 在比較式、第二行或送入其他函式前已組好的少數顯示字串，不擴張到整個函式。
DISPLAY_LITERALS: dict[str, set[str]] = {
    "scripts/core/clip_cut.gd": {"A piece of Steam's recording ended short while the clip was being saved.",
        "A piece of Steam's recording is not built as expected.",
        "A piece of Steam's recording went while the clip was being saved.", "Steam had nothing recorded there.",
        "Steam had nothing whole recorded there.", "Steam's recording has no clock.",
        "Steam's recording has no picture header.", "Steam's recording is laid out in a way this cannot join yet.",
        "The clip came out the wrong size.", "The clip could not be written.",
    },
    "scripts/core/clip_recorder.gd": {"CLIP NOT SENT  ·  %s", "CLIP SAVED  ·  IT GOES UP AFTER THE ONE BEFORE",
        "CLIP SAVED  ·  IT GOES UP WHEN THE MATCH ENDS", "Defilade clip", "ON DEFILADE CLIPS  ·  %s",
        "SAVING THE CLIP", "SAVING THE LAST CLIP  ·  ONE MOMENT", "SENDING TO DEFILADE CLIPS",
        "SENDING TO DEFILADE CLIPS  ·  %d%%", "STEAM HAD NOTHING RECORDED FOR THAT",
        "STEAM'S RECORDING COULD NOT BE READ", "THAT WAS TOO SHORT",
        "THAT WAS TOO SHORT TO SAVE  ·  RECORD A LITTLE LONGER", "THE CLIP COULD NOT BE SAVED  ·  %s",
    },
    "scripts/core/clip_share.gd": {
        "In an online match, share from the end screen. An upload now would slow everyone's game.",
        "Steam did not sign this game in. Start it through Steam and try again.",
        "That file could not be opened. Is it still being recorded?",
        "The clip wall answered with something the game does not understand.",
        "The clip wall could not be reached. Check the connection and try again.", "The clip wall said no (%d).",
        "The game could not start the request.", "The link was not confirmed in time. Press SHARE A CLIP again.",
        "The upload stopped part way. Try again.", "The wall does not know this game yet. Try again.",
    },
    "scripts/core/game.gd": {"%s ended the battle", "%s forfeited the match", "%s holds the field",
        "%s left the match.",
        "joining the mission ...",  # 寫在 if 開頭的續行，強制呼叫的續行規則抽不到
    },
    "scripts/core/net.gd": {
        " (Your router gives every connection its own port, so this may not work: Tailscale will.)",
        " (still replaying the war so far, %d s after LIVE)",
        " Is their game on the HOST page? Still trying ... (There is no RETURN CODE: the internet test servers did not answer this computer, so UDP may be blocked here.)",
        " Their router may be keeping you out. Send them this RETURN CODE. They paste it on their HOST page under LET PLAYER IN:\n%s\nStill trying ...",
        "Could not connect to %s",
        "Could not reach %s in %d minutes. If they let you in with your RETURN CODE and it still did not work, one of the two routers will not allow it. Use Tailscale (both install it, then type their 100.x address).",
        "Could not reach %s.",
        "Could not reach the host over Steam in %d s. Ask them whether their game is up, then JOIN THE MATCH again.",
        "If a player's CONNECT gets no answer, their screen gives them a RETURN CODE: paste it below and press LET PLAYER IN.",
        "Internet: checking how players outside can reach you (a few seconds) ...",
        "Internet: players outside can join you directly. A test packet from a stranger got in.",
        "Internet: players outside may not get straight in.",
        "Internet: the test servers did not answer over UDP. A firewall may be blocking the game.",
        "Internet: your router did not open port %d (%s).",
        "Internet: your router did not open port %d, and the test servers did not answer over UDP. A firewall may be blocking the game. Forward UDP %d here, or use Tailscale.",
        "Internet: your router gives every connection its own port (symmetric NAT), so players outside will likely not get in. Use Tailscale, or forward UDP %d here.",
        "Internet: your router opened port %d (not confirmed from outside).",
        "Internet: your router opened port %d, but another router or your provider's shared address (%s) is in front of it.",
        "Internet: your router opened port %d, but the test servers did not answer, so it is not confirmed from outside.",
        "Internet: your router says port %d is open, but a test packet from outside was kept out (the router's firewall, or your provider).",
        "Letting in %s, %d s. They keep their JOIN page open.",
        "Letting in %s. They keep their JOIN page open; it connects by itself.", "Loading %s's map ...",
        "No answer from %s yet (%d s).", "Press HOST first.", "Tailscale ",
        "That is an invite code. Paste the RETURN CODE your player's screen shows (it starts RET).",
        "That is not a RETURN CODE. They look like RET-XXXXX-XXXXX.", "The host closed the game.",
        "The host stopped answering.",
        "The macOS firewall blocks ALL incoming connections: System Settings > Network > Firewall > Options, turn off Block all incoming connections.",
        "The macOS firewall blocks this game: System Settings > Network > Firewall > Options, set it to Allow incoming connections.",
        "Your map came out different from the host's (%s). Both players need the same build.",
        "no network address found", "no router answered, UPnP may be off", "the router refused (UPnP error %d)",
    },
    "scripts/core/perf_lab.gd": {"acting", "animation", "bases", "blasts", "blood", "blood marks", "cover spots",
        "craters", "danger", "decisions", "driving", "effects drawn", "guns", "helicopters",
        "map pieces (walls, boxes)", "men down or dead", "men on their feet", "movement", "objects", "paths",
        "plans", "poses", "scene nodes", "sheds", "shells and rockets", "sight", "sparks",
        "their ticks' effects landing", "vehicles", "wrecks",
    },
    "scripts/core/perf_loads.gd": {"battle", "drawing"},
    "scripts/core/perf_map_parts.gd": {"footpaths", "roads", "streets", "walkways"},
    "scripts/core/play_log.gd": {"MARKED  ·  %s", "could not write %s", "no play log is being kept",
        "what happened?   ENTER to save  ·  ESC to skip",
    },
    "scripts/core/quality.gd": {"OpenGL (compatibility)"},
    "scripts/core/replay_play.gd": {" -- ANOTHER PROTOCOL, it may not read",
        "PAUSE  SPACE      SPEED  ,  .      THEIR VIEW  V      MENU  ESC", "the match never began in it",
    },
    "scripts/ui/aar_story.gd": {"crews", "east", "eighth", "fifth", "first", "fourth", "hull", "hulls", "ninth",
        "north", "prisoner", "prisoners", "second", "sections", "seventh", "sixth", "south", "squad", "squads",
        "tenth", "third", "vehicle", "vehicles", "west",
    },
    "scripts/ui/chat_box.gd": {"everybody"},
    "scripts/ui/hunt_page.gd": {"      another seat  ›", "YOUR ARMY   ·   %d of %d men   ·   %s of %s supply%s",
        "black", "empty", "off", "on", "watching", "you",
    },
    "scripts/ui/perf_loads_page.gd": {
        "Type how many, then ADD: they go down %s. Each row reads the frame once the work has settled. Loads stack, so several down at once is a combination.",
        "cleared · ", "none", "off",
    },
    "scripts/ui/perf_map_page.gd": {
        "Pick a map and LOAD it to run LOADS, SWITCHES and CHECK MY PC on it. TAKE AWAY takes a part out of the picture and reads the frame either side. The men still see and hit what is taken away.",
        "same",
    },
    "scripts/ui/perf_zoom_page.gd": {
        "Times each row's cut (your stop, or its last where it is as now) against the game as it is, by turns, at this camera, then every cut at once: about two minutes. Hold the camera still while it runs.",
        "Zoom out past FROM ZOOM and drag a row to cut it there; each row reads what your move saved. TIME EACH CUT times them all. Only your screen changes, and closing PERFORMANCE puts everything back.",
    },
    "scripts/ui/ui_guide_spots.gd": {"LAUNCHER", "Sets off the charge you placed down here."},
    "scripts/ui/aar_general.gd": {"%s to their line, then in first: to draw the fire.", "%s beside the first, round %s."},
    "scripts/ui/after_action.gd": {", playing %s", "%s'S %s%s"},
    "scripts/modes/campaign_news.gd": {"%s has fallen to the enemy."},
    "scripts/units/drone_operator.gd": {"AIRBORNE"},
    "scripts/fx/battle_shouts.gd": {"FLANKING LEFT", "FLANKING RIGHT"},
    "scripts/modes/defend_plays.gd": {"FAR LEFT", "FAR RIGHT"},
    "scripts/logistics/rts_commander.gd": {"%s surrendered: nothing left to fight with"},  # 投降理由，進勝負橫幅與戰報
    "scripts/logistics/front_morale.gd": {"FOB LOST", "ENEMY FOB GONE"},  # 士氣增減的理由
    # 戰報目標詞（RtsForce._tname，座標由 AarGeneral 去掉）；其餘的 their %s、point %s 已有大寫樣板
    "scripts/logistics/rts_force.gd": {"their structure", "their gate", "a sweep of their ground", "where they were seen",
        "their guns, %d crews"},
    # MapGen.summary 與 InfantryMode.map_line 接上的城市產生器欄位
    # 全大寫的是步兵征服的據點名，由佔領列與據點牌畫出（infantry_flags → pt.word）
    "scripts/world/city_gen.gd": {"a river", "two rivers", "a few parks", "parks", "parks everywhere", "works on its flanks",
        "big works on its flanks", "few houses round it", "houses round it", "old towns all round it",
        "NORTH MALL", "SOUTH MALL", "WEST WORKS", "EAST WORKS", "WEST PARK", "EAST PARK", "NORTH TOWN", "SOUTH TOWN"},
    "scripts/world/infantry_city.gd": {", the sea all round it", ", cliffs all round it"},
    "scripts/world/borgo_plan.gd": {"PIAZZA DELLA FONTE", "VIA DEI FIORI", "MERCATO", "MERCATO DEL PORTO", "PIAZZA DEL SOLE",
        "IL FRUTTETO", "PORTA NORD", "PORTA SUD"},
    "scripts/world/italian_valleys.gd": {"RIVA OVEST", "RIVA EST", "SAN LUCA", "PRATO LUNGO", "OLMO", "VIGNA", "PINETA", "LE FONTI"},
    "scripts/world/breakthrough_valley.gd": {"LE FORNAIE", "LIMONAIA", "I GELSI"},
    "scripts/world/mall_gen.gd": {"CENTRE COURT", "FOOD COURT", "CINEMA"},
    # 空心山：地圖標記兼據點名、轟炸被山擋下的理由（前面另接 "AIR STRIKE  " 等，見 DERIVED_TEXTS）
    "scripts/world/mountain_flag.gd": {"THE HOLLOW MOUNTAIN"},
    "scripts/world/mountain_shield.gd": {"THE ROCK STOPS IT", "ONLY WHERE YOU CAN SEE"},
    # 不能蓋在這裡的理由，由 command.gd 畫在游標旁
    "scripts/world/old_stones.gd": {"ON OLD RUINS"},
    "scripts/logistics/supply_net.gd": {"AGAINST THE CLIFF", "TOO NEAR THE CLIFF EDGE", "BLOCKS THE WAY UP", "ON THE RUINS",
        "NO ROAD UP THIS HILL", "NO ROAD UP HERE", "NOT ON HIGH GROUND", "ON A FACILITY", "ON A BUNKER", "ENTRANCE BLOCKED",
        "BLOCKS THE DEPOT"},
}

# 遊戲畫出前才改寫（取代、切段、轉大寫）的字串，原始碼裡沒有字面：該行含錨點時一併收這些衍生 msgid。
DERIVED_TEXTS: dict[str, list[tuple[str, tuple[str, ...], str]]] = {
    # 更新說明的小標 New 是「新增」，同字的 ui 條目是「指令配置」的值「新版」；translator.gd 的 NOTES_CTX 只查這個逐檔條目
    "scripts/ui/patch_notes_view.gd": [("(b.t as String).to_upper()", ("NEW",), "script:scripts/ui/patch_notes_view.gd")],
    # ThreeSides.said_reason：出局理由去掉隊名和 has／have 再轉大寫，ITS 依身分換成 YOUR／THEIR
    "scripts/modes/three_sides.gd": [("static func said_reason", (
        "LOST ITS LAST BASE", "LOST YOUR LAST BASE", "LOST THEIR LAST BASE", "NO INFANTRY LEFT AND NO BASE",
        "RUN OUT OF TICKETS", "NO BASE AND NOBODY LEFT", "SURRENDERED: NOTHING LEFT TO FIGHT WITH"), "script")],
    # TesterMenu.set_net_state 在正式版把 your tester 換成 the other player
    "scripts/core/net_game.gd": [("Send it to your tester", (
        "Copied %s. Send it to the other player; they paste it on their JOIN page.",), "script")],
    # LobbyPage 只取 RtsLobby.rows 的「X   ·   值」前段，改成首字大寫的 Control 標籤
    "scripts/modes/rts_lobby.gd": [('"EMPTY SEATS   ·   %s"', ("EMPTY SEATS",), "ui")],
    # MapGen.summary 以 " · " 接上海岸欄位；分欄翻譯時是不帶 " · " 的短語
    "scripts/world/infantry_city.gd": [("const RING_SUMMARY", ("by the sea", "walled by cliffs"), "script")],
    # MapGen.summary 的湖泊、山脊兩欄用 %s 接複數 s，和其他欄一樣逐欄翻譯；大廳的說明句尾多一個句點
    "scripts/world/map_gen.gd": [('" · %d lake%s · %d ridges"', ("%d lake", "%d lakes", "%d ridges", "%d ridges.", "dusk."), "script")],
    # 理由後面另接 ", try once more"，整串再轉大寫畫出
    "scripts/core/save_store.gd": [('", try once more"', ("the written save did not read back, try once more",), "script")],
    # HotkeysPage 換鍵提示 "%s %s %s." 中間填 get／gets
    "scripts/ui/hotkeys_page.gd": [
        ('"get" if others.size() > 1 else "gets"', ("%s gets %s.", "%s get %s."), "script"),
        # 左側清單的鍵名來自 Hotkeys.WORDS；這五個字的全域譯文是「上來、倒地、左側、右側、已返營」。
        # 操控無人機的指令名稱也叫 LEFT、RIGHT，同一頁分不開，所以方向鍵譯成鍵名和指令都通的「向左、向右」
        ("txt = HOTKEYS.text(k)", ("UP", "DOWN", "LEFT", "RIGHT", "HOME"), "script:scripts/ui/hotkeys_page.gd"),
        # 指令名稱來自 HotkeyBook.ROWS；全域譯文是戰俘的「前線」與按鈕「返回」
        ('Dossier.fit(body, String(row.get("name", "")), 13', ("FORWARD", "BACK"), "script:scripts/ui/hotkeys_page.gd"),
    ],
    "scripts/ui/hotkey_board.gd": [
        # 鍵帽上的縮寫名；TAKE OFF 是沙盒移除單位，全域譯文是「起飛」，WHEEL 是指令輪盤，全域譯文是「滾動滾輪」
        ('first.get("short", first.get("name", ""))', ("FORWARD", "BACK", "TAKE OFF", "WHEEL"),
         "script:scripts/ui/hotkey_board.gd")],
    # CampaignWeather.SKY_NAME 轉大寫畫在日期旁；CLEAR、SNOW 的全域譯文是「清除」「雪地」
    "scripts/ui/campaign_top_bar.gd": [('"sky": sky_word.to_upper()',
        ("CLEAR", "OVERCAST", "SNOW", "BLIZZARD", "FOG", "THAW"), "script:scripts/ui/campaign_top_bar.gd")],
    "scripts/logistics/campaign_weather.gd": [('"The weather: %s coming in."', ("blizzard", "fog", "thaw"), "script")],
    # HullAim.WORD 的主砲裝填中，由 HullAimTool 畫在游標旁；其他檔的 LOADING 是「載入中」
    "scripts/ui/hull_aim_tool.gd": [("HullAim.word(why)", ("LOADING",), "script:scripts/ui/hull_aim_tool.gd")],
    # 兵牌只畫人數後面那一段，窄的時候再從 " · " 拆行
    "scripts/ui/rts_sidebar.gd": [("static func _wrap_men", ("TRACKED SHIELD · RIFLES", "TRACKED SHIELD"), "script")],
    # 商場的據點名：方位字接 " COURT"
    "scripts/world/mall_arcade.gd": [('word + " COURT"', ("NORTH COURT", "SOUTH COURT", "WEST COURT", "EAST COURT"), "script")],
    # AarStory._a(HULL_WORD) 拼出的車種：沒有原大小寫的條目會轉大寫查到 A LORRY（base_worth 的「每輛卡車」）
    "scripts/ui/aar_story.gd": [('"TRUCK": "lorry"', ("a lorry",), "script")],
    # AarStory 的標題 Taken 是士兵被俘；沒有這條會轉大寫查到全域 TAKEN（簡中是「攻占」）
    "scripts/ui/after_action.gd": [('var hd: Array = b.get("hd"', ("Taken",), "script:scripts/ui/after_action.gd")],
    # 只給這頁用：PRICE 也是士兵的姓，全域有譯文的話名單會出現「二兵 價格」
    "scripts/ui/workshop_page.gd": [('"PRICE"', ("PRICE",), "script:scripts/ui/workshop_page.gd")],
    # MountainShield.why 的理由直接接在指令名後面，中間兩個空格不是切句點
    "scripts/ui/strike_clicks.gd": [('"AIR STRIKE  " + MountainShield.why(',
        ("AIR STRIKE  ONLY WHERE YOU CAN SEE", "AIR STRIKE  THE ROCK STOPS IT"), "script")],
    "scripts/ui/command.gd": [('MountainShield.why(from, "NOT IN SIGHT")', ("AIR STRIKE  NOT IN SIGHT",), "script")],
    "scripts/ui/mine_drop_aim.gd": [('"MINE DROP  " + MountainShield.why(',
        ("MINE DROP  ONLY WHERE YOU CAN SEE", "MINE DROP  THE ROCK STOPS IT"), "script")],
    "scripts/ui/napalm_aim.gd": [('"NAPALM  " + MountainShield.why(',
        ("NAPALM  ONLY WHERE YOU CAN SEE", "NAPALM  THE ROCK STOPS IT"), "script")],
    # 士兵上次移動的原因：沙盒「小隊」面板的 LAST MOVED BECAUSE 欄把 SoldierBrain._why 轉大寫畫出。
    # shortcut: 只收 build 27764010 新增、預設會出現的代碼；更早的（SHOT-FROM 等，至少 31 個）仍是英文，要補時一起收
    "scripts/ai/snap_shot.gd": [('_why = "bay-shot"', ("BAY-SHOT",), "script")],
    "scripts/ai/hatch_up.gd": [('_why = "hatch-up"', ("HATCH-UP",), "script")],
    "scripts/ai/house_shot.gd": [('_why = "house-shot"', ("HOUSE-SHOT",), "script")],
    "scripts/ai/loose_go.gd": [('_why = "loose-go"', ("LOOSE-GO",), "script")],
    "scripts/ai/post_home.gd": [('_why = "post-home"', ("POST-HOME",), "script")],
}

FUNC_DECL_RE = re.compile(r"^(?:static\s+)?func\s+([A-Za-z0-9_]+)")

# 一詞多義：在這些檔畫出時另用 msgctxt "script:<檔>" 的譯文（執行期查「畫這個字的檔」）
SPLIT_CTX: dict[str, set[str]] = {
    "OVER": {"scripts/weapons/scope_view.gd"},  # 彈道偏上；其他檔是「已結束」
    "FIRE": {"scripts/ui/trench_bar.gd"},  # 戰壕種類「射擊壕」；其他檔是「開火」（file_calls 讓它用自己的 ctx）
    "END": {"scripts/ui/royale_pact_panel.gd"},  # 解除同盟；熱鍵表保留鍵名
    "FREE": {"scripts/ui/command_wheel.gd"},
    "HOLD": {"scripts/ui/command_wheel.gd"},
    "TRAIN": {"scripts/ui/campaign_base_panel.gd"},
    "CLEAR": {"scripts/ui/perf_loads_page.gd"},
    "UP": {"scripts/ui/hotkey_board.gd"},  # 熱鍵鍵盤圖的鍵名（與熱鍵頁清單同字）；其他檔是「上來」
    "DOWN": {"scripts/ui/hotkey_board.gd"},  # 熱鍵鍵盤圖的鍵名（與熱鍵頁清單同字）；其他檔是「倒地」
    "LEFT": {"scripts/ui/hotkey_board.gd"},  # 熱鍵鍵盤圖的鍵名（與熱鍵頁清單同字）；其他檔是「左側」
    "RIGHT": {"scripts/ui/hotkey_board.gd"},  # 熱鍵鍵盤圖的鍵名（與熱鍵頁清單同字）；其他檔是「右側」
    "HOME": {"scripts/ui/hotkey_board.gd"},  # 熱鍵鍵盤圖的鍵名（與熱鍵頁清單同字）；其他檔是「已返營」
    "EMPTY": {"scripts/ui/hotkeys_page.gd"},  # 清掉按鍵的按鈕；其他檔是沒彈藥或沒人
    "COMMAND": {"scripts/ui/hotkeys_page.gd"},  # 熱鍵頁的欄名；無線電通聯網與沙盒是「指揮」
    "LIVE": {"scripts/ui/perf_lab_panel.gd", "scripts/ui/sandbox_mind.gd"},  # 即時數據；補給線狀態是「暢通」
    "TAKEN": {"scripts/ui/campaign_staff.gd"},  # 將軍攻下的戰區數；戰爭日誌與部隊卡是「被俘」
    "TOW": {"scripts/ui/campaign_map_roads.gd"},  # 拖救殘骸的標記；其他檔是拖式飛彈
}

# ── 語句與字串內容過濾規則 ────────────────────────────────────────────────────

# 整行屬於日誌、斷言、除錯、著色器、正規表示式或引擎設定的語句（直接跳過）
NON_DISPLAY_LINE_RE = re.compile(
    r"^\s*(?:print|print_rich|print_debug|printerr|push_error|push_warning|assert|_log|log_)\s*\("
    r"|\b(?:_no|_call_off|WHOLE_SQUAD\.all_in)\s*\("  # assault_play 的診斷理由：顯示的是 WAIT_WORDS 表裡的值
    r"|^\s*(?:PlayLog|SentryReport|ReportBudget)\."
    r"|RegEx\.create_from_string\s*\("
    r"|shader_type\s+"
    r"|^\s*preload\s*\("
    r"|^\s*(?:const|var)\s+[A-Za-z0-9_]+\s*:\s*=\s*preload\s*\("
    r"|ScreenFit\.allow_over\s*\("
    r"|\bfont_names\s*=|(?:\.|^\s*)name\s*=\s*\""
)

# 邏輯／鍵值／技術用途偵測（在抹去字串字面值後的程式碼行上比對；只用在這類行的值要長得像顯示字才收）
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

# 會呼叫 .to_upper() 的 MenuStyle / 標題輔助函式（credits_page 的 _section(box, "…") 第一個引數是容器）
MENU_UPPER_RE = re.compile(r"(?:MenuStyle\.(?:heading|section)|_section)\s*\(\s*(?:[A-Za-z_]\w*\s*,\s*)?\"((?:\\.|[^\"\\])*)\"")
CREDIT_HEAD_RE = re.compile(r"\"head\"\s*:\s*\"((?:\\.|[^\"\\])*)\"")
CREDIT_ROLE_RE = re.compile(r"\[\s*\"(?:\\.|[^\"\\])*\"\s*,\s*\"((?:\\.|[^\"\\])*)\"\s*\]")

# 自繪文字（不經過 Control 自動翻譯；patcher 在繪製呼叫包 TranslationServer.translate）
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
    r"|/?[A-Za-z0-9_.-]*\.(?:gd|gdc|png|jpg|wav|ogg|json|res|scn|cfg|gdshader)"  # 含拼路徑用的 ".res"
    r"|[a-z][a-z0-9_]*_[a-z0-9_]+"
    r"|[a-z][a-z0-9_]*:[a-z0-9_:]*"  # 屬性／標記路徑如 color:a, keys:camera
    r"|[A-Z]{1,3}[0-9]{2,4}"  # 音效／台詞代碼如 BS001, HC059, T01, F01, T16
    r"|SQ_[A-Z0-9_]+"  # 編隊代碼如 SQ_RIFLES
    r"|v%d\.%d\.%d"  # 遊戲版號本身不是譯文
    r"|[0-9a-fA-F]{6}"  # 6 碼色碼如 e6194b
    r"|[0-9\s.,:/%+\-xX×·—–•()\[\]{}<>#*|~§]+"
    r"|%(?:\d+\$)?[-+0 #]*(?:\d+)?(?:\.\d+)?[sdifuxX%]"
    r"|(?:%(?:\d+\$)?[-+0 #]*(?:\d+)?(?:\.\d+)?[sdifuxX%]|\s|[/·:|\\\-xX×\"()])+"
    r"|ABCDEFGHIJKLMNOPQRSTUVWXYZ.*"
    r"|shader_type\s+.*"
    r"|\[[a-z0-9_-]+\].*"  # 日誌前綴如 [boot], [nettest], [report]
    r"|[A-Za-z0-9_.%\-]+\.(?:gd|gdc|png|jpg|wav|ogg|json|res|scn|cfg|gdshader|ttf|woff2|import|zip|log|txt|csv|tsv)"
    # 非顯示字串：技術模板（fob:%d、v_%s:%d、%d,%d,%d,%d;）、格式鍵、節點標記、模型檔、事件與語音代號、管線分隔鍵
    r"|(?=[^%]*%)(?=.*[_:;,|])(?:%[-+0]*\d*(?:\.\d+)?[sdif]|[a-z0-9_,:;|/.\-])+"
    r"|\{[A-Za-z_]+\}|@[a-z_]+|.*\.glb|\.[a-z]+"  # 末項是接在路徑後的副檔名，如 .at
    r"|[A-Z]+(?:_[A-Z]+)+|[A-Z]\d{2}[a-z]"
    r"|[a-z_]+(?:\|[a-z_]+)+|[a-z_]+/"
    r"|[a-z]{1,8}=%.*"  # 狀態摘要如 cq=%s f%s
    r")$"
)

# 組句與名稱表裡長得像顯示字的值：全大寫詞組（可含佔位符）或兩個字以上的一般句子
DISPLAY_CAPS_RE = re.compile(r"^(?=.*[A-Z]{2})[^a-z]*$")
DISPLAY_SENTENCE_RE = re.compile(r"^[\"'“(]?[A-Za-z][A-Za-z'’-]*(?: [A-Za-z'’,.!?:;()%-]+)+[.!?…]?$")

# 單一 PascalCase 節點／類別名稱（例如 OutpostPanel, MatchEnd, ChatChip, PauseBanner）
PASCAL_NODE_RE = re.compile(r"^[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+$")

_PH_OR_TAG_RE = re.compile(r"%[-+0]*\d*(?:\.\d+)?[sdif]|\{[A-Za-z_]+\}|\[/?[a-z]+[^\]]*\]")


def looks_displayed(text: str) -> bool:
    s = text.strip()
    # 大廳組句中的小寫片段夾在條件式或欄位查詢裡，不能放寬到所有格式字串。
    if s in ("%d of %d in", "%s's computer"):
        return True
    return bool(DISPLAY_CAPS_RE.match(_PH_OR_TAG_RE.sub("", s)) or DISPLAY_SENTENCE_RE.match(s))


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


def should_skip_literal(text: str, keep_lower: bool = False) -> bool:
    s = text.strip()
    if len(s) < 2:
        return True
    if not any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in s):
        return True
    if "\nshader_type" in text or "uniform " in text or "void fragment()" in text:
        return True
    if SKIP_VALUE_RE.match(s):
        return True
    # 單一小寫識別字（如 "supply", "left", "right", "note", "dial", "field"）；組句名詞檔只留純字母單字
    if re.fullmatch(r"[a-z][a-z0-9_]{1,28}", s) and not (keep_lower and re.fullmatch(r"[a-z]{2,}", s)):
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
        r'(?<![&^"])"((?:\\.|[^"\\\n])*)"(?!")((?:[ \t]*\\?[ \t]*\n)*[ \t]*\+[ \t]*(?:\\?[ \t]*\n)*[ \t]*)"(?!")((?:\\.|[^"\\\n])*)"(?!")(?!\s*\.join\()'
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


TRIPLE_QUOTE_RE = re.compile(r'"""(.*?)"""', re.S)


def _flatten_triple_quotes(content: str) -> str:
    """gdre 把結尾是換行的字串反編譯成跨行的 \"\"\"…\"\"\"；改寫成一般單行字串，逐行掃描才看得到。
    拿掉的換行補在該行開頭，後面各行的行號不變。"""
    out = content
    for m in reversed(list(TRIPLE_QUOTE_RE.finditer(content))):
        body = m.group(1)
        esc = re.sub(r'(?<!\\)"', r'\\"', body.replace("\n", "\\n"))
        line_start = out.rfind("\n", 0, m.start()) + 1
        out = out[:line_start] + "\n" * body.count("\n") + out[line_start : m.start()] + f'"{esc}"' + out[m.end() :]
    return out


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
    content = _flatten_triple_quotes(content)
    wiki_words = rel_path in ("scripts/ui/wiki/wiki_words.gd", "scripts/ui/wiki/wiki_before.gd")
    if wiki_words:
        # 卡片只顯示陣營、名稱與生產地；keys 是查表用的單位代號。
        content = re.sub(r'"keys"\s*:\s*\[[^\]\n]*\]', "", content)
    default_layer = _file_default_layer(rel_path, content) if player_facing else None
    skip_consts = SKIP_CONST_BLOCKS.get(rel_path, set()) | NAME_CONSTS.get(rel_path, set())
    # 不在玩家檔清單、只為了 DISPLAY_FUNCS 進來的檔：只收強制顯示的行
    only_consts = ONLY_CONST_BLOCKS.get(rel_path) if player_facing else set()
    keep_lower = rel_path in KEEP_LOWER_WORD_FILES
    # 組句模板的槽名（{CLOCK} 的 CLOCK）在同檔當字典鍵用，不是顯示字
    slot_names = set(re.findall(r"\{([A-Z_]+)\}", content))

    # Control ui 腳本透過 TranslationServer 比對完整字串，因此需先摺疊常數 "+" 拼接
    scanned = _iter_logical_lines(content, fold_concats=(default_layer == "ui" or rel_path.startswith("scripts/ui/perf_")))

    # 追蹤頂層 const 區塊名稱與括號深度（用於精準跳過人名表／只抽指定常數表）
    cur_const: str | None = None
    brace_depth = 0
    const_decl_re = re.compile(r"^(?:static\s+)?const\s+([A-Za-z0-9_]+)\s*[:=]")
    display_funcs = DISPLAY_FUNCS.get(rel_path, set())
    literals = DISPLAY_LITERALS.get(rel_path, set())
    derived = DERIVED_TEXTS.get(rel_path, [])
    # FrontLorrySupply.hq() 在戰役把 railhead 改寫成 HQ 再畫：收呼叫它的函式與常數表裡的字（不收 _warm_fonts 這類）
    hq_funcs: set[str | None] = set()
    func_name: str | None = None
    for ln in content.splitlines():
        if ln[:1] not in (" ", "\t", ""):
            m_hq = FUNC_DECL_RE.match(ln)
            func_name = m_hq.group(1) if m_hq else None
        if 'front_lorry_supply.gd").hq(' in ln:
            hq_funcs.add(func_name)
    if rel_path == "scripts/ui/front_line_bar.gd":
        hq_funcs |= {"_gate_word", "_still_word"}  # 先由這兩個函式挑句子，呼叫端再改寫
    hq_texts: set[str] = set()
    derived_hit: set[str] = set()
    cur_func: str | None = None
    forced_open = 0
    forced_layer = "ui"
    skip_open = 0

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

        # 一定顯示的呼叫（可能跨好幾行）與顯示函式：不受檔案清單與 ONLY_CONST_BLOCKS 限制
        if raw_ln[:1] not in (" ", "\t", ""):
            m_func = FUNC_DECL_RE.match(masked)
            cur_func = m_func.group(1) if m_func else None
        if rel_path == "scripts/ui/aar_general.gd" and cur_func == "compile":
            continue  # 戰報日誌的解析樣式，不是顯示文字
        if rel_path == "scripts/ui/wiki/wiki_page.gd" and masked.lstrip().startswith(
            ("return w.get(", "return _baked(", "name = ", "if ResourceLoader.load_threaded_request(")
        ):
            continue  # 常數名稱、節點名稱與資源型別
        if wiki_words and cur_const in ("CHAPTERS", "BEFORE"):
            # 頁面標題原樣顯示，內文和公告共用 PatchNotes.parse，從不顯示整頁字串。
            for text, is_key in lits:
                if not is_key:
                    for line, heading in _display_blocks(text):
                        word = line.upper() if heading else line
                        locs[word].append((rel_path, str(lineno)))
                        uses[word].add("ui")
            lits = []
        for text, _ in lits:
            # 戰報在傳給前線字幕之前會改寫主詞、勝負和補給地點。
            if (rel_path.startswith(("scripts/logistics/", "scripts/ai/")) and re.search(r"\brailheads?\b", text, re.I)
                    and (cur_func in display_funcs or "war.say(" in raw_ln)):
                hq = re.sub("railheads?", lambda m: "HQs" if m[0].lower().endswith("s") else "HQ", text, flags=re.I)
                locs[hq].append((rel_path, str(lineno)))
                uses[hq].add("script")
            if "_win(" in raw_ln and rel_path in ("scripts/logistics/campaign_victory.gd", "scripts/logistics/campaign_will.gd"):
                lost = text.replace("the enemy's", "our").replace("is ours", "is theirs").replace("the enemy has conceded", "we have conceded")
                if lost != text:
                    for reason in {lost, lost.replace("railhead", "HQ")}:
                        locs[reason].append((rel_path, str(lineno)))
                        uses[reason].add("script")
            if text in ("hit", "ambushed", "prisoner", "prisoners", "train", "lorry") and rel_path.startswith("scripts/logistics/campaign_") and '" if ' in raw_ln:
                locs[text].append((rel_path, str(lineno)))
                uses[text].add("script")
            if text in literals:
                locs[text].append((rel_path, str(lineno)))
                uses[text].add("ui" if rel_path == "scripts/units/drone_operator.gd" else "script")
        if rel_path == "scripts/core/quick_match.gd" and cur_func == "start_words":
            for text, _ in lits:
                for part in text.splitlines() if "\n" in text else ():
                    locs[part].append((rel_path, str(lineno)))
                    uses[part].add("ui")
                    if "%s's computer" in part:
                        host_line = part.replace("%s", "the host")
                        locs[host_line].append((rel_path, str(lineno)))
                        uses[host_line].add("ui")
        if hq_funcs and (cur_const is not None or cur_func in hq_funcs):
            hq_texts.update(text for text, _ in lits)
        for anchor, texts, layer in derived:
            if anchor in raw_ln:
                derived_hit.add(anchor)
                for text in texts:
                    locs[text].append((rel_path, str(lineno)))
                    uses[text].add(layer)
        if rel_path == "scripts/core/faction.gd" and cur_const == "NOTE":
            # CampaignPage 把陣營說明轉大寫、去句點，在 " WITH " 前斷成兩行畫出
            for text, _ in lits:
                note = text.upper().removesuffix(".")
                cut = note.find(" WITH ")
                for part in (note,) if cut < 0 else (note[:cut], note[cut + 1 :]):
                    locs[part].append((rel_path, str(lineno)))
                    uses[part].add("script")
        if rel_path == "scripts/ui/chat_box.gd" and '"everybody"' in raw_ln:
            locs["to everybody"].append((rel_path, str(lineno)))
            uses["to everybody"].add("ui")
        if rel_path == "scripts/modes/defend_incoming.gd" and '"DOWN "' in raw_ln:
            for direction in ("DOWN %s", "FROM THE %s", "%s AND %s"):
                locs[direction].append((rel_path, str(lineno)))
                uses[direction].add("script")
        if rel_path == "scripts/ui/language.gd" and cur_func == "as_word" and raw_ln.startswith("static func"):
            for word in ("LEFT", "LOST", "SQUAD", "SQUADS"):
                locs[word].append((rel_path, str(lineno)))
                uses[word].add("script:" + rel_path)
        if rel_path == "scripts/ui/command_wheel.gd" and "StanceMenu.SHORT" in raw_ln:
            for word in ("FREE", "HOLD"):
                locs[word].append((rel_path, str(lineno)))
                uses[word].add("script")
        m_call = next((layer for rx, layer in FORCED_CALLS if rx.search(raw_ln)), None)
        if rel_path == "scripts/core/net.gd" and re.search(r"\b_(say|reject)\(", masked):
            m_call = "ui"
        if m_call:
            forced_open = masked.count("(") - masked.count(")")
            forced = forced_layer = m_call
        elif forced_open > 0:
            forced_open += masked.count("(") - masked.count(")")
            forced = forced_layer
        else:
            forced = "script" if cur_func in display_funcs or cur_const in display_funcs else None
        if forced and lits:
            if not m_call and masked.lstrip().startswith(("if ", "elif ", "_problem(", "desc.append(", "else reason.replace(")):
                continue
            if rel_path == "scripts/ai/defend_bridge.gd" and cur_func == "_word":
                # 戰役無線電保留句點，前線字幕先去掉句點再轉大寫。
                lits = lits + [(s[:-1], flag) for s, flag in lits if s.endswith(".")]
            for text, is_key in lits:
                if is_key or NON_DISPLAY_LINE_RE.search(masked) or re.fullmatch(r"\w+\.\w+|\.saved?|\.view|battle\+map|cfg\.|%s/g%d%s|F%d", text):
                    continue
                if not should_skip_literal(text, keep_lower=keep_lower or text in {
                        "dug", "laid", " lost", "assembling", "exploiting", "consolidating", "nowhere"}):
                    locs[text].append((rel_path, str(lineno)))
                    uses[text].add(forced)
            continue

        # 日誌呼叫跨好幾行時，括號關上前的續行也一樣跳過
        if skip_open > 0:
            skip_open += masked.count("(") - masked.count(")")
            continue
        # 若整行是日誌／推錯／著色器，直接跳過抽取（但若在 const 外且結束了括號仍要維護狀態）
        if NON_DISPLAY_LINE_RE.search(masked):
            skip_open = max(0, masked.count("(") - masked.count(")"))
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

            field_hint = "MenuStyle.field(" in masked
            for text, is_dict_key in lits:
                if should_skip_literal(text, keep_lower=keep_lower or field_hint):
                    continue
                # MenuStyle.heading("Display") -> 實際送到 TranslationServer 的是 "DISPLAY"
                emit_text = text.upper() if text in upper_texts else text
                locs[emit_text].append((rel_path, str(lineno)))

                if is_dict_key or is_logic_line:
                    uses[emit_text].add("key" if is_dict_key else "logic")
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

    for anchor, _, _ in derived:
        if anchor not in derived_hit:  # 遊戲改版改了寫法：衍生 msgid 會無聲消失
            print(f"[WARN] {rel_path} 找不到 DERIVED_TEXTS 錨點 {anchor!r}", file=sys.stderr)
    for text in hq_texts:
        shown = uses.get(text, set()) & {"ui", "script"}
        if shown and re.search(r"railheads?", text, re.I):
            hq = re.sub("railheads?", lambda m: "HQs" if m[0].lower().endswith("s") else "HQ", text, flags=re.I)
            locs[hq].extend(locs[text])
            uses[hq].update(shown)

    items: list[ExtractedItem] = []
    audit: list[tuple[str, str, int, str]] = []

    for text, kinds in uses.items():
        first_line = int(locs[text][0][1])
        # 常數不換、只在顯示端翻，「被邏輯用到」不再是排除理由；只用在邏輯的值要長得像顯示字才收。
        # 只當字典鍵用的小寫句（WAIT_WORDS、REASONS 的查表鍵）顯示的是表裡的值，不收。
        logic_only = bool(kinds) and kinds <= {"logic", "key"}
        if "script:" + rel_path in kinds:
            items.append(ExtractedItem(text, "script:" + rel_path, locs[text]))
        elif "ui" in kinds:
            items.append(ExtractedItem(text, "ui", locs[text]))
        elif "script" in kinds:
            items.append(ExtractedItem(text, "script", locs[text]))
        elif (
            logic_only
            and default_layer is not None
            and text not in slot_names
            and looks_displayed(text)
            and not ("logic" not in kinds and text[:1].islower())
        ):
            items.append(ExtractedItem(text, default_layer, locs[text]))
        else:
            audit.append((rel_path, "logic" if logic_only else "unknown", first_line, text))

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


def extract_credit_heads(rel_path: str, src: str) -> list[ExtractedItem]:
    """credits_roll.gd 被整檔排除（名單、作品名不翻），只收 credits_page 會原樣畫出的說明文字：
    區段標題與頁尾、配音職務、作品用途及第三方元件名稱附帶的說明。"""
    heads = [unescape_gd_string(h).upper() for h in CREDIT_HEAD_RE.findall(src)]
    heads += [h.upper() for h in re.findall(r'const \w+_HEAD\s*:?\s*=\s*"([^"]+)"', src)]
    texts = re.findall(r"(?:\"foot\"\s*:|const CC_BY_FOOT\s*:?\s*=)\s*\"((?:\\.|[^\"\\])*)\"", src)
    for name, block in re.findall(r"^const ((?:\w+_)?VOICES|WORKS|COMPONENTS)\s*:?\s*=\s*\[(.*?)^\]", src, re.M | re.S):
        if name == "COMPONENTS":
            # _part 只把第一欄當標題；版權與授權條款保留原文。
            texts.extend(re.findall(r'^\s*\[\s*"([^"\n]+ \((?:in|the) [^"\n]+\))"\s*,', block, re.M))
        elif name == "WORKS":
            # 第二欄可能是作品名；只收用途說明及帶有說明的專名。
            for role in CREDIT_ROLE_RE.findall(block):
                if role[:1].islower() or re.search(r"^[A-Z]+'s? [a-z]|, (?:with|the) |\bcontributors\b| motion capture$", role):
                    texts.append(role)
        else:
            texts.extend(role for role in CREDIT_ROLE_RE.findall(block) if role)
    return [ExtractedItem(t, "ui", [(rel_path, "")]) for t in dict.fromkeys(heads + [unescape_gd_string(t) for t in texts])]


def _display_blocks(text: str):
    """按 PatchNotes.parse 拆成（顯示文字，是否為清單標題）。"""
    marks = ("- ", "* ", "• ")
    lines = []
    for raw in text.splitlines():
        line = re.sub(r":[a-z0-9_+-]+:", "", raw).strip()
        lines.append("" if line.startswith("@") else re.sub(" +", " ", line))
    for i, line in enumerate(lines):
        if not line:
            continue
        if line.startswith(marks):
            yield line[2:].strip(), False
        else:
            yield line, i + 1 < len(lines) and lines[i + 1].startswith(marks)


def extract_patch_notes(rel: str, src: str) -> list[ExtractedItem]:
    """只抽更新頁與首頁卡片顯示的文字，不收版本識別、標記和內嵌 JSON。"""
    baked = re.search(r'^const BAKED\s*:?\s*=\s*(".*")\s*$', src, re.M)
    if not baked:
        return []
    entries = json.loads(baked[1])
    if not entries:
        return []
    months = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
    items = []
    ref = [(rel, str(src.count("\n", 0, baked.start()) + 1))]
    for entry in json.loads(entries):
        _, month, day = map(int, entry["date"].split("-"))
        items.append(ExtractedItem(f"{day} {months[month - 1]}", "ui", ref))
        labels = []
        first = ""
        for line, heading in _display_blocks(entry["text"]):
            if line in (f"v{entry['version']}", entry["date"]):
                continue
            if heading:
                if not line.lower().startswith(("still ", "known issue")) and line.lower() != "not done yet":
                    labels.append(line)
                line = line.upper()
            first = first or line
            items.append(ExtractedItem(line, "ui", ref))
        teaser = ", ".join(labels[:3]) or first
        if teaser:
            items.append(ExtractedItem(teaser, "script", ref))
    return items


RADIO_TAKE_NUM_RE = re.compile(r" [1-4]\?")


def extract_radio_lines(rel_path: str, data: object, chatter_src: str) -> list[ExtractedItem]:
    """無線電字幕：lines.json 的 text 與 radio_chatter.gd 的 VOCAL_WORDS。

    照 radio_chatter._words() 把 Sargent 改 Sergeant、把「 1?」這類錄音編號去掉，
    再照 radio_chip.line() 轉大寫（經 Dossier 畫出，查表拿到的是大寫字）。
    """
    texts = list((data.get("text") or {}).values()) if isinstance(data, dict) else []
    m = re.search(r"const VOCAL_WORDS\s*:?\s*=\s*\{([^}]*)\}", chatter_src)
    if m:
        texts += re.findall(r':\s*"((?:[^"\\]|\\.)*)"', m.group(1))
    out: list[ExtractedItem] = []
    for t in dict.fromkeys(texts):
        if not isinstance(t, str):
            continue
        s = RADIO_TAKE_NUM_RE.sub("?", t.replace("Sargent", "Sergeant")).upper()
        if not should_skip_literal(s):
            out.append(ExtractedItem(s, "script", [(rel_path, "")]))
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


def name_clashes(decompiled_dirs: list[Path], pot: polib.POFile) -> list[str]:
    """姓名表裡和全域詞條同字（不分大小寫）的字：這些姓名在遊戲裡會被翻成詞條。"""
    names: set[str] = set()
    for root in decompiled_dirs:
        for rel, consts in NAME_CONSTS.items():
            path = root / rel
            if not path.exists():
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            for const in consts:
                m = re.search(rf"^const {const}\b.*?(?=^\S|\Z)", content, re.M | re.S)
                found = re.findall(r'"([^"\n]+)"', m[0]) if m else []
                if not found:
                    print(f"[WARN] {rel} 找不到姓名表 {const}", file=sys.stderr)
                names |= {n.upper() for n in found}
    return [f"{e.msgid}（{e.occurrences[0][0]}）" for e in pot if e.msgctxt in ("ui", "script") and e.msgid.upper() in names]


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

    # 一詞多義：畫在 SPLIT_CTX 指定檔的同一原文另出一條逐檔條目
    for (_, msgid), it in list(merged.items()):
        for f in SPLIT_CTX.get(msgid, ()):
            occ = [o for o in it.occurrences if o[0] == f]
            if occ:
                merged.setdefault((f"script:{f}", msgid), ExtractedItem(msgid, f"script:{f}", occ, it.comment))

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
    ap.add_argument(
        "--dump-dir", type=Path, action="append",
        help="可重複，和 --decompiled-dir 依序配對，抽出的原文取聯集（預設 temp/dump）",
    )
    ap.add_argument("--decompiled-dir", type=Path, action="append", help="可重複（預設 temp/decompiled）")
    ap.add_argument(
        "--gdre",
        type=Path,
        default=Path(os.environ.get("GDRE_TOOLS", str(ROOT / "tools" / "gdre" / "gdre_tools.exe"))),
    )
    ap.add_argument("--bytecode", default=BYTECODE)
    ap.add_argument("--skip-decompile", action="store_true", help="直接使用已存在的 --decompiled-dir")
    ap.add_argument("--pot", type=Path, default=ROOT / "data" / "defilade.pot")
    ap.add_argument("--no-merge", action="store_true", help="只產出 .pot，不合併進 zh_TW.po / zh_CN.po")
    ap.add_argument("--audit", type=Path, default=ROOT / "temp" / "extract_audit.tsv", help="分類稽核表輸出位置")
    ap.add_argument("--sinks-out", type=Path, help="算出的修補清單一律寫到這裡（預設：有變動才更新 data/sinks.json）")
    args = ap.parse_args()

    dumps: list[Path] = args.dump_dir or [ROOT / "temp" / "dump"]
    decomps: list[Path] = args.decompiled_dir or [ROOT / "temp" / "decompiled"]
    if len(dumps) != len(decomps):
        print("[ERROR] --dump-dir 與 --decompiled-dir 的數量要一樣（依序配對）", file=sys.stderr)
        return 1

    if not args.skip_decompile and any(d.exists() for d in dumps) and not args.gdre.exists():
        print(f"[ERROR] 找不到 gdre_tools：{args.gdre}（可用 --gdre 或 GDRE_TOOLS 指定）", file=sys.stderr)
        return 1

    all_items: list[ExtractedItem] = []
    all_audit: set[tuple[str, str, int, str]] = set()  # 多組傾印相同的行只記一次
    sinks_path = ROOT / "data" / "sinks.json"
    sinks = json.loads(sinks_path.read_text(encoding="utf-8"))
    sink_files: set[str] = set()
    lang_path = "Assets/lang/zh_CN.json"
    lang_keys: set[str] = set()

    for dump_dir, decompiled_dir in zip(dumps, decomps):
        if not args.skip_decompile and dump_dir.exists():
            cnt = decompile_dump(dump_dir, decompiled_dir, args.gdre, args.bytecode)
            print(f"[✓] 已反編譯 {cnt} 個 .gdc 到 {decompiled_dir}")

        if decompiled_dir.exists():
            for gd in sorted(decompiled_dir.rglob("*.gd")):
                rel = gd.relative_to(decompiled_dir).as_posix()
                selected = rel in DISPLAY_FUNCS or rel in DISPLAY_LITERALS or rel in DERIVED_TEXTS or rel == "scripts/ui/language.gd"
                if rel in EXCLUDED_FILES and not selected:
                    continue
                content = gd.read_text(encoding="utf-8", errors="replace")
                player = rel not in EXCLUDED_FILES and (rel.startswith("scripts/ui/") or rel in NON_UI_PLAYER_FILES)
                if not (player or selected or any(rx.search(content) for rx, _ in FORCED_CALLS)):
                    continue
                items, audit = classify_gd_file(rel, content, player_facing=player)
                all_items.extend(items)
                all_audit.update(audit)

        if not dump_dir.exists():
            continue
        # 要修補的 .gdc：含繪製／量測呼叫的檔，加上切字函式掛鉤檔（多組傾印取聯集；修補時遊戲裡沒有的檔會跳過）
        sink_files |= set(scan_sink_files(dump_dir, sinks["calls"]))

        lang_file = dump_dir / lang_path
        if lang_file.exists():
            doc = json.loads(lang_file.read_text(encoding="utf-8-sig"))
            messages = doc.get("messages") if isinstance(doc, dict) else None
            if not isinstance(messages, dict) or not messages:
                raise ValueError(f"{lang_file} 缺少非空的 messages 字典")
            lang_keys.update(messages)  # 只取英文鍵；繁簡譯文各自翻譯

        book_dir = dump_dir / "Assets" / "Campaign" / "book"
        if book_dir.exists():
            for jf in sorted(book_dir.glob("*.json")):
                rel = jf.relative_to(dump_dir).as_posix()
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    continue
                all_items.extend(extract_campaign_book_json(rel, data))

        tut_json = dump_dir / "Assets" / "Audio" / "tutorial" / "tutorial.json"
        if tut_json.exists():
            try:
                data = json.loads(tut_json.read_text(encoding="utf-8"))
                all_items.extend(extract_tutorial_json("Assets/Audio/tutorial/tutorial.json", data))
            except json.JSONDecodeError:
                pass

        radio_json = dump_dir / "Assets" / "Audio" / "radio" / "lines" / "lines.json"
        if radio_json.exists():
            chatter = decompiled_dir / "scripts" / "fx" / "radio_chatter.gd"
            all_items.extend(
                extract_radio_lines(
                    "Assets/Audio/radio/lines/lines.json",
                    json.loads(radio_json.read_text(encoding="utf-8")),
                    chatter.read_text(encoding="utf-8", errors="replace") if chatter.exists() else "",
                )
            )

        notes_rel = "scripts/core/patch_notes.gd"
        notes = decompiled_dir / notes_rel
        if notes.exists():
            all_items.extend(extract_patch_notes(notes_rel, notes.read_text(encoding="utf-8")))
        credits_roll = decompiled_dir / "scripts" / "ui" / "credits_roll.gd"
        if credits_roll.exists():
            all_items.extend(extract_credit_heads("scripts/ui/credits_roll.gd", credits_roll.read_text(encoding="utf-8", errors="replace")))

    # 全部傾印掃完才補漏，避免蓋過原有的 ui／script 語境。{DIR}=... 只顯示等號後的文字。
    if lang_keys:
        seen = {it.msgid for it in all_items}
        for key in sorted(lang_keys):
            slot = re.fullmatch(r"\{(\w+)\}=(.*)", key, re.DOTALL)
            text = slot[2] if slot else key
            if text not in seen and re.search(r"[A-Za-z]", text):
                all_items.append(ExtractedItem(text, "script", [(lang_path, slot[1] if slot else "")]))
                seen.add(text)

    if any(d.exists() for d in dumps):
        files = sorted(sink_files | set(sinks["hooks"]) | set(sinks.get("file_calls", {})))
        if args.sinks_out or files != sinks["files"]:
            out_path = args.sinks_out or sinks_path
            sinks["files"] = files
            out_path.write_text(json.dumps(sinks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
            print(f"[✓] 更新 {out_path}：{len(files)} 個要修補的 .gdc")

    pot = build_pot(all_items, args.pot)
    if clashes := name_clashes(decomps, pot):
        print(f"[WARN] {len(clashes)} 個姓名和詞條同字、會被翻譯，改成逐檔條目（DERIVED_TEXTS）：{'、'.join(clashes)}", file=sys.stderr)
    ui_cnt = sum(1 for e in pot if e.msgctxt == "ui")
    sc_cnt = sum(1 for e in pot if e.msgctxt == "script")
    logic_cnt = sum(1 for _, k, _, _ in all_audit if k == "logic")
    unk_cnt = sum(1 for _, k, _, _ in all_audit if k == "unknown")

    audit_path = args.audit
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
