extends RefCounted
## 依語系掛載思源黑體（zh_TW -> NotoSansTC，zh_CN -> NotoSansSC），粗細跟著那段文字的拉丁字型（_cjk_for）：
## 掛到 ThemeDB.fallback_font、遊戲介面 MenuStyle 每個粗細與 FPV 無人機 OSD 字型的 fallbacks；macOS 另外掛到介面字型 Inter 本體。

# 用原始路徑載入才會拿到介面用的那一份（ResourceCache 以原始路徑為鍵）；
# 直接載 res://.godot/imported/ 的 .fontdata 會得到另一份，掛上去也沒用。
const _INTER := "res://Assets/UI/fonts/Inter.woff2"
# 介面還沒載入 Inter 時留住這一份，介面之後載入才會拿到同一份
static var _keep: Array[Font] = []

# 介面字型都來自 MenuStyle.font(粗細, …)：每種粗細一個 FontVariation，快取在它的 static var _fonts
const _MENU_STYLE := "res://scripts/ui/menu_style.gd"
# OpenType 'wght' 軸。鍵一定要用 int tag：寫成 &"wght"／"wght" 引擎不認，思源黑體會停在預設的 Thin 100（Mac 實機探針）
const _WGHT := 2003265652
static var _noto: FontFile = null
static var _menu_style: Script = null
static var _by_weight := {}  # 粗細 -> 該粗細的思源黑體
static var _seen := -1
# FPV 無人機 OSD 用 _build_view() 執行期建的 SystemFont（Menlo／Consolas…）畫字，FpvPilot.current 是正在顯示的那一個
const _FPV := "res://scripts/weapons/fpv_pilot.gd"
static var _fpv: Script = null


static func apply(base_dir: String, lang: String) -> void:
	var font_name := "NotoSansTC[wght].ttf" if lang == "zh_TW" else "NotoSansSC[wght].ttf"
	var custom_path := base_dir.path_join("fonts/custom.ttf")
	var font_path := custom_path if FileAccess.file_exists(custom_path) else base_dir.path_join("fonts").path_join(font_name)
	if not FileAccess.file_exists(font_path):
		push_warning("[Defilade_zh] 找不到字型檔，改用系統字型回退: " + font_path)
		return

	var data := FileAccess.get_file_as_bytes(font_path)
	if data.is_empty():
		push_warning("[Defilade_zh] 載入字型失敗: " + font_path)
		return
	var ff := FontFile.new()
	ff.data = _match_line_height(data)
	_noto = ff
	if ResourceLoader.exists(_MENU_STYLE):
		_menu_style = load(_MENU_STYLE)
	if ResourceLoader.exists(_FPV):
		_fpv = load(_FPV)

	# Inter 缺中文字。macOS 版遊戲的系統字型回退找到的是 PingFangUI.ttc，引擎載不進來（實機整排方框），
	# MenuStyle 的粗細還沒同步前（第一幀、Dossier 複製的數字字型）靠 Inter 本體這一份補字。
	if OS.get_name() == "macOS":
		var inter_res: Resource = load(_INTER) if ResourceLoader.exists(_INTER) else null
		if not (inter_res is FontFile):
			push_warning("[Defilade_zh] 找不到介面字型 %s，中文會顯示成方框" % _INTER)
		else:
			var inter_font: FontFile = inter_res
			var next_fb: Array[Font] = [_cjk_for(450)]
			for existing in inter_font.fallbacks:
				if existing != null and existing != next_fb[0]:
					next_fb.append(existing)
			inter_font.fallbacks = next_fb
			_keep = [inter_font]

	var fallback_font := ThemeDB.fallback_font
	if fallback_font is FontFile:
		var fb_file: FontFile = fallback_font
		var fb_list: Array[Font] = [_cjk_for(fb_file.font_weight)]
		for existing in fb_file.fallbacks:
			if existing != null and existing != fb_list[0]:
				fb_list.append(existing)
		fb_file.fallbacks = fb_list


## 每次繪製前呼叫，替遊戲執行期建立的字型掛上對應粗細的思源黑體（掛在 Inter 本體只能有一種粗細）。
## 遊戲改版找不到這些變數時什麼都不做：Windows 回到系統字型；macOS 介面用 Inter 本體那一份，FPV OSD 的中文會是方框。
static func sync_fonts() -> void:
	if _noto == null:
		return
	if _fpv != null:
		var pilot: Variant = _fpv.get("current")
		if is_instance_valid(pilot):
			var osd: Variant = (pilot as Object).get("_font")
			if osd is FontVariation and (osd as FontVariation).fallbacks.is_empty():
				var sys: Font = (osd as FontVariation).base_font
				# 系統字型回退會沿用 OSD 的字距（spacing_glyph 6），掛上的思源黑體也照用，中文才和英數一樣疏
				var cjk: FontVariation = _cjk_for((sys as SystemFont).font_weight if sys is SystemFont else 400).duplicate()
				cjk.spacing_glyph = (osd as FontVariation).spacing_glyph
				(osd as FontVariation).fallbacks = [cjk]
	if _menu_style == null:
		return
	# MenuStyle.font(粗細, …) 的 FontVariation 快取；只在數量變了才處理
	var fonts: Variant = _menu_style.get("_fonts")
	if not (fonts is Dictionary) or (fonts as Dictionary).size() == _seen:
		return
	_seen = (fonts as Dictionary).size()
	for v in (fonts as Dictionary).values():
		if v is FontVariation and (v as FontVariation).fallbacks.is_empty():
			(v as FontVariation).fallbacks = [_cjk_for(int((v as FontVariation).variation_opentype.get(_WGHT, 400)))]


## 配給某個粗細拉丁字型的思源黑體。照系統字型回退的挑法：超過 500 用 700，其餘 400
## （Windows 現行介面的微軟正黑體／雅黑只有這兩種粗細；1:1 對應的 550 看起來比現行細）。
static func _cjk_for(latin_weight: int) -> FontVariation:
	var w := 700 if latin_weight > 500 else 400
	if not _by_weight.has(w):
		var v := FontVariation.new()
		v.base_font = _noto
		v.variation_opentype = { _WGHT: w }
		_by_weight[w] = v
	return _by_weight[w]


## 思源黑體的 hhea 上下緣是 1.16／0.288 em，介面字型 Inter 約 0.97／0.24 em：含中文的每一行都比英文高約兩成，
## 遭遇戰選邊頁這種不能捲動的頁面，底部的「開始對戰」會被擠到提示列底下。載入前把 hhea 改成 Inter 的比例
## （中文字身在 -0.12～0.88 em，不會被切；檔案本身不改）。不是單一 TrueType／OpenType 檔或找不到 Inter 就原樣用。
static func _match_line_height(data: PackedByteArray) -> PackedByteArray:
	var inter: Resource = load(_INTER) if ResourceLoader.exists(_INTER) else null
	var magic := _u16(data, 0) << 16 | _u16(data, 2)
	if not (inter is Font) or not (magic == 0x00010000 or magic == 0x4F54544F):  # 'OTTO'
		return data
	var hhea := -1
	var upm := 0
	for i in _u16(data, 4):
		var rec := 12 + 16 * i
		if rec + 16 > data.size():
			return data
		var tag := data.slice(rec, rec + 4).get_string_from_ascii()
		var off := _u16(data, rec + 8) << 16 | _u16(data, rec + 10)
		if tag == "hhea":
			hhea = off
		elif tag == "head" and off + 20 <= data.size():
			upm = _u16(data, off + 18)
	if hhea < 0 or hhea + 8 > data.size() or upm == 0:
		return data
	var asc := roundi((inter as Font).get_ascent(1000) * upm / 1000.0)
	var desc := -roundi((inter as Font).get_descent(1000) * upm / 1000.0)
	data[hhea + 4] = (asc >> 8) & 0xFF
	data[hhea + 5] = asc & 0xFF
	data[hhea + 6] = (desc >> 8) & 0xFF
	data[hhea + 7] = desc & 0xFF
	return data


static func _u16(d: PackedByteArray, at: int) -> int:
	return d[at] << 8 | d[at + 1] if at + 2 <= d.size() else 0
