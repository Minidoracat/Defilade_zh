extends HTTPRequest
## 版本檢查：第一次進主選單 2 秒後問一次最新的中文化版本；比目前新、玩家沒按「這版不再提醒」時，主選單首頁右上角出現更新卡。
## 繁中只送一個 GET 到 github.com；簡中先問鏡像（作者的 Cloudflare 上只轉發這個 repo，網址形狀和 github.com 相同；mirror/_worker.js），
## 查不到再依序問下一個，最後是 github.com（不送遊戲或個人資料、不跟轉址、不讀內文），從 /releases/latest 轉址的 Location 讀出 tag；
## tag 不是 vX.Y.Z 就當沒查到，只拿來比較和顯示。複製的指令與開的網址用回應的那個來源（玩家連得到的），但只從下面的常數裡取。
## 都查不到（逾時、被擋、格式不對）什麼都不顯示。
## config.cfg 的 check_update = false 時 bootstrap 不建這個節點；上傳 Nexus Mods 的包不含這個檔（Nexus 規定不得自動檢查更新）。

const URL := "https://github.com/Minidoracat/Defilade_zh/releases/latest"
# 簡中玩家多在中國大陸，常連不上 GitHub。自訂網域在部分省份被擋（2026-12-10 福州聯通），pages.dev 也列上
const _MIRRORS := ["https://defilade.minidoracat.com", "https://defilade-zh.pages.dev"]
const _RAW := "https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main"
const _NEXUS := "https://www.nexusmods.com/defilade/mods/36?tab=files"
const _CREDIT := preload("credit.gd")
const _SKIP := "user://defilade_zh/update_skip"  # 內容是不再提醒的 tag
const _CMD_WIN := "irm %s/install.ps1 | iex"
const _CMD_MAC := "/bin/bash -c \"$(curl -fsSL %s/install.sh)\""
const _TEXT := {
	"zh_TW": {"title": "中文化有新版 %s", "how": "目前是 %s。\n關閉遊戲後，在 %s 貼上這行指令：", "term": "終端機", "copy": "複製指令", "copied": "已複製指令",
		"hub": "GitHub 下載", "mirror": "鏡像下載", "nexus": "Nexus 下載", "copied_url": "已複製網址", "skip": "這版不再提醒", "close": "關閉"},
	"zh_CN": {"title": "汉化有新版 %s", "how": "当前是 %s。\n关闭游戏后，在 %s 粘贴这行命令：", "term": "终端", "copy": "复制命令", "copied": "已复制命令",
		"hub": "GitHub 下载", "mirror": "镜像下载", "nexus": "Nexus 下载", "copied_url": "已复制链接", "skip": "此版本不再提醒", "close": "关闭"},
}
const _W := 340.0  # 1600×900 的邏輯座標；右上角這塊不碰選單與「更新說明」面板
const _EDGE := 28

var latest := ""  # 比目前新的 tag；"" = 還沒查到或沒有新版
var _ver: String
var _t: Dictionary
var _ask: Array  # 還沒問的網址，依序問到查出 tag 為止
var _url := ""  # 正在問的網址
var _src := ""  # 查到新版的鏡像（_MIRRORS 之一）；"" = GitHub 回的
var _asked := false
var _closed := false  # 按了「關閉」：這次開遊戲不再顯示
var _mark: Label
var _page: Control
var _card: Control


func _init(lang: String, ver: String) -> void:
	_t = _TEXT[lang]
	_ver = ver
	_ask = [URL]
	if lang == "zh_CN":  # 簡中先問鏡像
		for i in _MIRRORS.size():
			_ask.insert(i, _MIRRORS[i] + "/releases/latest")
	var env := OS.get_environment("DEFILADE_ZH_UPDATE_URL")  # 只給探針指定第一個要問的網址
	if env != "":
		_ask[0] = env
	name = "DefiladeZhUpdateCheck"
	process_mode = PROCESS_MODE_ALWAYS  # 遊戲暫停時也要收完回應
	timeout = 10.0
	max_redirects = 0
	body_size_limit = 65536
	request_completed.connect(_done)


## credit.gd 在每次建好主選單時呼叫：有新版就掛卡；第一次呼叫時發出查詢。
func on_menu(mark: Label, page: Control) -> void:
	_mark = mark
	_page = page
	page.visibility_changed.connect(_sync)
	_show()
	if _asked:
		return
	_asked = true
	# 開發版（-dev）與 headless 不查，探針指定網址時照查
	if OS.get_environment("DEFILADE_ZH_UPDATE_URL") == "" and (DisplayServer.get_name() == "headless" or nums(_ver, true).is_empty()):
		return
	# 不能一進主選單就送：HTTPRequest 的逾時計時器不受時間倍率影響，開機那幾幀的 process step 超過 10 秒，會立刻判逾時
	await get_tree().create_timer(2.0).timeout
	_next()


func _next() -> void:
	_url = _ask.pop_front()
	request(_url, ["User-Agent: Defilade_zh"])


func _done(_result: int, _code: int, headers: PackedStringArray, _body: PackedByteArray) -> void:
	var tag := parse(headers)
	if tag == "" and not _ask.is_empty():
		_next()
		return
	if newer(tag, _ver) and tag != FileAccess.get_file_as_string(_SKIP).strip_edges():
		for m: String in _MIRRORS:
			if _url.begins_with(m + "/"):
				_src = m
		latest = tag
		_show()


## /releases/latest 轉址的 Location 結尾就是最新的 tag；沒有就回 ""。
static func parse(headers: PackedStringArray) -> String:
	for h in headers:
		if h.to_lower().begins_with("location:") and h.contains("/releases/tag/"):
			return h.get_slice("/releases/tag/", 1).strip_edges()
	return ""


## v1.2.3 → [1, 2, 3]；格式不對回 []。whole：後面不能再有別的字（-dev、路徑、空白）。
static func nums(v: String, whole: bool) -> Array:
	var m := RegEx.create_from_string("^v([0-9]{1,4})\\.([0-9]{1,4})\\.([0-9]{1,4})" + ("$" if whole else "")).search(v)
	return [int(m.get_string(1)), int(m.get_string(2)), int(m.get_string(3))] if m != null else []


## tag 要是完整的 vX.Y.Z；目前版本可以帶 -dev（比數字部分）。
static func newer(tag: String, cur: String) -> bool:
	var a := nums(tag, true)
	var b := nums(cur, false)
	return a.size() == 3 and b.size() == 3 and a > b


func _show() -> void:
	if latest == "" or _closed or not is_instance_valid(_mark) or is_instance_valid(_card):
		return
	_card = _make_card()
	_mark.get_parent().add_child(_card)  # 選單根節點：進對局時跟著選單一起釋放
	_card.minimum_size_changed.connect(_fit)
	_fit()
	_sync()
	# 自動換行的字第一幀還沒有寬度，卡片會被撐到上千像素高：先透明，排好版再淡入
	_card.modulate.a = 0.0
	_card.create_tween().tween_property(_card, ^"modulate:a", 1.0, 0.3).set_delay(0.1)


## 貼右上角；換行排好後高度會變，跟著重貼（Control 不會自己縮回去）。
func _fit() -> void:
	_card.set_anchors_and_offsets_preset(Control.PRESET_TOP_RIGHT, Control.PRESET_MODE_MINSIZE, _EDGE)


## 只在主選單首頁顯示。
func _sync() -> void:
	if is_instance_valid(_card) and is_instance_valid(_page):
		_card.visible = _page.visible


func _dismiss(skip: bool) -> void:
	_closed = true
	if skip:
		DirAccess.make_dir_recursive_absolute(_SKIP.get_base_dir())
		var f := FileAccess.open(_SKIP, FileAccess.WRITE)
		if f != null:
			f.store_string(latest)
	_card.queue_free()


func _make_card() -> PanelContainer:
	var mac := OS.get_name() == "macOS"
	var cmd: String = (_CMD_MAC if mac else _CMD_WIN) % (_src if _src != "" else _RAW)
	var pages := [_src + "/releases/latest" if _src != "" else URL, _NEXUS]
	var names := [_t.mirror if _src != "" else _t.hub, _t.nexus]
	var font := _mark.get_theme_font(&"font")
	var mute := _mark.get_theme_color(&"font_color")
	var card := PanelContainer.new()
	card.name = "DefiladeZhUpdate"
	card.auto_translate_mode = Node.AUTO_TRANSLATE_MODE_DISABLED  # 已是中文：不查翻譯，也不進漏翻記錄
	card.custom_minimum_size.x = _W
	card.grow_horizontal = Control.GROW_DIRECTION_BEGIN  # 否則右緣會超出畫面
	var box := StyleBoxFlat.new()
	box.bg_color = Color(0.016, 0.02, 0.025, 0.86)
	box.border_color = Color(_CREDIT.LINK, 0.45)
	box.set_border_width_all(1)
	box.corner_radius_top_right = 10
	box.corner_detail = 1
	box.set_content_margin_all(16)
	card.add_theme_stylebox_override(&"panel", box)
	var col := VBoxContainer.new()
	col.add_theme_constant_override(&"separation", 8)
	card.add_child(col)

	var head := HBoxContainer.new()
	col.add_child(head)
	var title := _label(_t.title % latest, _CREDIT.INK)
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	head.add_child(title)
	var close := _CREDIT.link(_t.close, mute)
	close.pressed.connect(_dismiss.bind(false))
	head.add_child(close)
	var how := _label(_t.how % [_ver, _t.term if mac else "PowerShell"], mute)
	how.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	col.add_child(how)
	var line := _label(cmd, Color(_CREDIT.INK, 0.8))
	line.autowrap_mode = TextServer.AUTOWRAP_ARBITRARY  # 網址沒有空白，照字元換行
	col.add_child(line)

	var row := HBoxContainer.new()
	row.add_theme_constant_override(&"separation", 14)
	col.add_child(row)
	var cb := _CREDIT.link(_t.copy)
	cb.pressed.connect(func() -> void: _CREDIT.copy(cb, cmd, _t.copy, _t.copied))
	row.add_child(cb)
	for i in pages.size():
		var b := _CREDIT.link(names[i])
		_CREDIT.wire(b, pages[i], _t.copied_url)
		row.add_child(b)
	var skip := _CREDIT.link(_t.skip, mute)
	skip.size_flags_horizontal = Control.SIZE_SHRINK_BEGIN
	skip.pressed.connect(_dismiss.bind(true))
	col.add_child(skip)

	for c: Control in card.find_children("*", "Control", true, false):
		c.add_theme_font_override(&"font", font)
		c.add_theme_font_size_override(&"font_size", 14 if c == title else 11 if c == line else 12)
	return card


func _label(text: String, colour: Color) -> Label:
	var l := Label.new()
	l.auto_translate_mode = Node.AUTO_TRANSLATE_MODE_DISABLED  # 要在設 text 前，理由同 credit.gd 的 link()
	l.text = text
	l.add_theme_color_override(&"font_color", colour)
	return l
