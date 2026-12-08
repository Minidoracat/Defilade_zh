extends RefCounted
## 依語系掛載思源黑體（zh_TW -> NotoSansTC，zh_CN -> NotoSansSC），
## 動態尋找遊戲的 Inter .fontdata（不寫死雜湊）並同步掛到 ThemeDB.fallback_font。


static func _find_inter_fontdata() -> String:
	var imp := "res://Assets/UI/fonts/Inter.woff2.import"
	if FileAccess.file_exists(imp):
		var cfg := ConfigFile.new()
		if cfg.load(imp) == OK:
			var p := String(cfg.get_value("remap", "path", ""))
			if p != "" and ResourceLoader.exists(p):
				return p
	var dir := DirAccess.open("res://.godot/imported")
	if dir != null:
		dir.list_dir_begin()
		var fn := dir.get_next()
		while fn != "":
			if fn.begins_with("Inter") and fn.ends_with(".fontdata"):
				dir.list_dir_end()
				return "res://.godot/imported/" + fn
			fn = dir.get_next()
		dir.list_dir_end()
	return ""


static func apply(base_dir: String, lang: String) -> void:
	var font_name := "NotoSansTC[wght].ttf" if lang == "zh_TW" else "NotoSansSC[wght].ttf"
	var custom_path := base_dir.path_join("fonts/custom.ttf")
	var font_path := custom_path if FileAccess.file_exists(custom_path) else base_dir.path_join("fonts").path_join(font_name)
	if not FileAccess.file_exists(font_path):
		push_warning("[Defilade_zh] 找不到字型檔，改用系統字型回退: " + font_path)
		return

	var ff := FontFile.new()
	if ff.load_dynamic_font(font_path) != OK:
		push_warning("[Defilade_zh] 載入字型失敗: " + font_path)
		return

	var cjk := FontVariation.new()
	cjk.base_font = ff
	cjk.variation_opentype = { &"wght": 450 }
	# 實機截圖後可微調 baseline_offset 與 spacing_top/bottom
	cjk.baseline_offset = 0.0

	var inter_path := _find_inter_fontdata()
	if inter_path != "":
		var inter_res: Resource = load(inter_path)
		if inter_res is FontFile:
			var inter_font: FontFile = inter_res
			var next_fb: Array[Font] = [cjk]
			for existing in inter_font.fallbacks:
				if existing != null and existing != cjk:
					next_fb.append(existing)
			inter_font.fallbacks = next_fb

	var fallback_font := ThemeDB.fallback_font
	if fallback_font is FontFile:
		var fb_file: FontFile = fallback_font
		var fb_list: Array[Font] = [cjk]
		for existing in fb_file.fallbacks:
			if existing != null and existing != cjk:
				fb_list.append(existing)
		fb_file.fallbacks = fb_list
