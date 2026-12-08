extends RefCounted
## 依語系掛載思源黑體（zh_TW -> NotoSansTC，zh_CN -> NotoSansSC）：
## 掛到 ThemeDB.fallback_font 的 fallbacks 最前面；macOS 另外掛到遊戲介面字型 Inter。

# 用原始路徑載入才會拿到介面用的那一份（ResourceCache 以原始路徑為鍵）；
# 直接載 res://.godot/imported/ 的 .fontdata 會得到另一份，掛上去也沒用。
const _INTER := "res://Assets/UI/fonts/Inter.woff2"
# 介面還沒載入 Inter 時留住這一份，介面之後載入才會拿到同一份
static var _keep: Array[Font] = []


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

	# Inter 缺中文字。Windows 版遊戲靠系統字型回退補字（微軟正黑體／雅黑，粗細跟著介面走）；
	# macOS 版遊戲的回退找到的是 PingFangUI.ttc，引擎載不進來（實機整排方框），只能把思源黑體掛上去，粗細固定 450。
	if OS.get_name() == "macOS":
		var inter_res: Resource = load(_INTER) if ResourceLoader.exists(_INTER) else null
		if not (inter_res is FontFile):
			push_warning("[Defilade_zh] 找不到介面字型 %s，中文會顯示成方框" % _INTER)
		else:
			var inter_font: FontFile = inter_res
			var next_fb: Array[Font] = [cjk]
			for existing in inter_font.fallbacks:
				if existing != null and existing != cjk:
					next_fb.append(existing)
			inter_font.fallbacks = next_fb
			_keep = [inter_font]

	var fallback_font := ThemeDB.fallback_font
	if fallback_font is FontFile:
		var fb_file: FontFile = fallback_font
		var fb_list: Array[Font] = [cjk]
		for existing in fb_file.fallbacks:
			if existing != null and existing != cjk:
				fb_list.append(existing)
		fb_file.fallbacks = fb_list
