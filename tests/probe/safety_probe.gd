extends RefCounted
## 顯示端翻譯安全探針：由 scripts/dev_game.py probe 在已部署的遊戲裡以 headless 執行。
## 同一份探針分別用 --lang en 與 zh_TW 跑，比對兩份結果：
## - consts：每個被修補腳本（含不修補的對照檔）的常數表雜湊必須完全相同（遊戲常數一條都不換）；
## - shouts：語音挑選拿到的行號必須相同；
## - sentence、width、fit：中文版必須回中文，寬度依中文計算；
## - trench_*：戰壕列用自己的 ctx（sinks.file_calls）量 FIRE，中文版 trench_kind_w == trench_fire_w != trench_fire_other_w，英文版三者相同；
## - us_*：單次翻譯成本（微秒），用來估每幀成本。

const CONTROL_FILES := ["scripts/ai/squad_talk.gdc", "scripts/fx/battle_shouts.gdc", "scripts/core/net.gdc"]
const SHOUTS := ["GO! GO! GO!", "FALL BACK!", "PUSH! PUSH!", "BACK! BACK!", "GRENADE! GET DOWN!", "CONTACT FRONT!"]
const DOSSIER_CTX := "scripts/ui/dossier.gdc"


func run(host: Node) -> void:
	var r := {"locale": TranslationServer.get_locale()}
	var base_dir := String(host.get("_base_dir"))
	var bundle: Variant = JSON.parse_string(FileAccess.get_file_as_string(base_dir.path_join("messages_zh_TW.json")))
	var files: Array = bundle.get("sinks", {}).get("files", []) if bundle is Dictionary else []
	var consts := {}
	for rel in files + CONTROL_FILES:
		if not FileAccess.file_exists("res://" + String(rel)) and not CONTROL_FILES.has(rel):
			continue  # 遊戲更新已移除、sinks.json 還沒跟上的腳本
		var s: Variant = load("res://" + String(rel).trim_suffix("c"))
		consts[rel] = _plain(s.get_script_constant_map()).sha256_text() if s is Script else "LOAD_FAIL"
	r["consts"] = consts

	var shouts := {}
	for text in SHOUTS:
		var per_bank := {}
		for bank in BattleShouts.VOICED:
			per_bank[String(bank)] = Array(BattleShouts.lines_for(bank, text))
		shouts[text] = per_bank
	r["shouts"] = shouts
	r["sentence"] = BubbleGlass.sentence("GO! GO! GO!")

	var f: Font = ThemeDB.fallback_font
	r["width_dossier"] = Dossier.width(f, "FALL BACK!", 16)
	r["width_raw_en"] = f.get_string_size("FALL BACK!", HORIZONTAL_ALIGNMENT_LEFT, -1, 16).x
	r["width_raw_tr"] = f.get_string_size(TranslationServer.translate("FALL BACK!", DOSSIER_CTX), HORIZONTAL_ALIGNMENT_LEFT, -1, 16).x
	r["fit"] = Dossier.fit(f, "GO! GO! GO!", 16, 400.0)
	r["typeset"] = Dossier.typeset("GO! GO! GO!")
	var bar := TrenchBar.new()
	r["trench_kind_w"] = bar._kind_rect(0).size.x - 14.0  # _kind_rect 先 Dossier.type()，caps_font 才有值
	r["trench_fire_w"] = Dossier.width(Dossier.caps_font, TranslationServer.translate("FIRE", "scripts/ui/trench_bar.gdc"), 9)
	r["trench_fire_other_w"] = Dossier.width(Dossier.caps_font, "FIRE", 9)
	bar.free()

	var n := 100000
	var t0 := Time.get_ticks_usec()
	for i in n:
		TranslationServer.translate("FALL BACK!", DOSSIER_CTX)
	r["us_hit"] = float(Time.get_ticks_usec() - t0) / n
	t0 = Time.get_ticks_usec()
	for i in n:
		Dossier.width(f, "FALL BACK!", 16)
	r["us_width_patched"] = float(Time.get_ticks_usec() - t0) / n
	t0 = Time.get_ticks_usec()
	for i in n:
		f.get_string_size("FALL BACK!", HORIZONTAL_ALIGNMENT_LEFT, -1, 16)
	r["us_width_raw"] = float(Time.get_ticks_usec() - t0) / n
	var m := 3000
	t0 = Time.get_ticks_usec()
	for i in m:
		TranslationServer.translate("%d M TO GO" % i, DOSSIER_CTX)
	r["us_miss"] = float(Time.get_ticks_usec() - t0) / m

	var out := FileAccess.open(OS.get_environment("DEFILADE_ZH_PROBE_OUT"), FileAccess.WRITE)
	out.store_string(JSON.stringify(r, "  "))
	out.close()


## 常數值轉成穩定文字：物件只記類別與資源路徑，不記執行期位址。
static func _plain(v: Variant) -> String:
	if v is Object:
		var o: Object = v
		return "<%s:%s>" % [o.get_class(), (o as Resource).resource_path if o is Resource else ""]
	if v is Dictionary:
		var parts := PackedStringArray()
		for k in v:
			parts.append(_plain(k) + "=" + _plain(v[k]))
		return "{" + ",".join(parts) + "}"
	if v is Array:
		var parts := PackedStringArray()
		for x in v:
			parts.append(_plain(x))
		return "[" + ",".join(parts) + "]"
	return var_to_str(v)
