extends HBoxContainer
## 主選單首頁頁腳第 3 行：「中文化 v0.2.2 · Minidoracat  ·  翻譯回報  Discord 社群」（簡中多一個「B站反馈」）。
## 掛成遊戲版本列（TesterMenu._mark，Label）的子節點：位置、開機淡入、被「更新說明」蓋住、進對局釋放都跟著它，只讀遊戲變數。
## 遊戲改版拿不到 _mark／_main_page 就不顯示（scripts/game_watch.py 的 GAME_VARS 會報）。
## 不能寫遊戲的 class_name：bootstrap.gd preload 這個檔時疊加包還沒掛，引用會讓遊戲腳本以原版進快取。

const _LINE := 22.0  # 遊戲兩行頁腳的行距（tester_menu.gd 的 _place_hint）
# 每一段都要含中文字：純英文的段行高只算 Inter，基線會比含中文的段高約 2px
const _TEXT := {
	"zh_TW": ["中文化", "已複製網址"],
	"zh_CN": ["汉化", "已复制链接"],
}
const _ISSUES := "https://github.com/Minidoracat/Defilade_zh/issues/new/choose"
const _DISCORD := "https://discord.gg/Gur2V67"
# 簡中多一個 B站影片（中國大陸連不上 GitHub 與 Discord，留言回報）
const _LINKS := {
	"zh_TW": [["翻譯回報", _ISSUES], ["Discord 社群", _DISCORD]],
	"zh_CN": [["翻译反馈", _ISSUES], ["B站反馈", "https://www.bilibili.com/video/BV1YHCBz9EYq"], ["Discord 社区", _DISCORD]],
}
# 遊戲 MenuStyle 的 ACCENT／INK；連結平常是金色加底線，滑鼠移上去變白（update.gd 的更新卡也用）
const LINK := Color(0.87, 0.73, 0.44)
const INK := Color(0.94, 0.95, 0.96)

var _mark: Label
var _page: Control


## 接在 SceneTree.node_added：那時 TesterMenu 的 _ready 還沒跑（_mark 還沒建），等它 ready 再掛。
## upd 是 update.gd 的節點（沒開版本檢查或 Nexus 包時是 null），主選單建好後交給它掛更新卡。
static func watch(n: Node, lang: String, ver: String, upd: Node) -> void:
	if n is CanvasLayer and n.get_script() != null and (n.get_script() as Script).get_global_name() == &"TesterMenu":
		n.ready.connect(_attach.bind(n, lang, ver, upd), CONNECT_ONE_SHOT)


static func _attach(menu: Node, lang: String, ver: String, upd: Node) -> void:
	var mark := menu.get("_mark") as Label
	var page := menu.get("_main_page") as Control
	if mark != null and page != null:
		mark.add_child(new(mark, page, lang, ver))
		if upd != null:
			upd.on_menu(mark, page)


func _init(mark: Label, page: Control, lang: String, ver: String) -> void:
	_mark = mark
	_page = page
	name = "DefiladeZhCredit"
	auto_translate_mode = AUTO_TRANSLATE_MODE_DISABLED  # 已是中文：不查翻譯，也不進漏翻記錄
	mouse_filter = MOUSE_FILTER_IGNORE
	position.y = _LINE
	add_theme_constant_override(&"separation", 10)
	var by := Label.new()
	by.auto_translate_mode = AUTO_TRANSLATE_MODE_DISABLED  # 要在設 text 前：還沒進樹時沒有父節點可繼承，設 text 就會查翻譯
	by.text = "%s %s · Minidoracat  ·" % [_TEXT[lang][0], ver] if ver != "" else "%s Minidoracat  ·" % _TEXT[lang][0]
	by.add_theme_color_override(&"font_color", mark.get_theme_color(&"font_color"))
	add_child(by)
	for l: Array in _LINKS[lang]:
		var b := link(l[0])
		wire(b, l[1], _TEXT[lang][1])
		add_child(b)
	for c: Control in get_children():
		c.add_theme_font_override(&"font", mark.get_theme_font(&"font"))
		c.add_theme_font_size_override(&"font_size", mark.get_theme_font_size(&"font_size"))


func _ready() -> void:
	_page.visibility_changed.connect(_sync)
	_mark.item_rect_changed.connect(_sync)
	_sync()


## 只在主選單首頁、而且第 3 行放得進畫面時顯示（頁面內容長時遊戲會把版本列推到畫面底）。
func _sync() -> void:
	visible = _page.visible and _mark.global_position.y + _LINE + _mark.size.y + 8.0 <= get_viewport_rect().size.y


## 遊戲風格的文字連結；字型與字級由呼叫端設定。
static func link(text: String, colour: Color = LINK) -> LinkButton:
	var b := LinkButton.new()
	b.auto_translate_mode = AUTO_TRANSLATE_MODE_DISABLED  # 要在設 text 前，理由見 _init 的 by
	b.text = text
	b.focus_mode = FOCUS_NONE  # 預設 FOCUS_ACCESSIBILITY：拿到焦點時 Enter 會觸發連結，也會搶走選單的方向鍵
	for c in [&"font_color", &"font_pressed_color", &"font_hover_pressed_color"]:
		b.add_theme_color_override(c, colour)
	b.add_theme_color_override(&"font_hover_color", INK)
	return b


## 網址連結：左鍵開系統瀏覽器（開不起來就改複製網址），右鍵直接複製網址；done 是複製後暫時顯示的字。
static func wire(b: LinkButton, url: String, done: String) -> void:
	b.pressed.connect(_open.bind(b, url, b.text, done))
	b.gui_input.connect(_on_link_input.bind(b, url, b.text, done))


static func _open(b: LinkButton, url: String, label: String, done: String) -> void:
	if OS.shell_open(url) != OK:
		copy(b, url, label, done)


static func _on_link_input(e: InputEvent, b: LinkButton, url: String, label: String, done: String) -> void:
	if e is InputEventMouseButton and e.pressed and e.button_index == MOUSE_BUTTON_RIGHT:
		copy(b, url, label, done)
		b.accept_event()


## 複製 text，連結字暫時改成 done，2 秒後換回 label。
static func copy(b: LinkButton, text: String, label: String, done: String) -> void:
	DisplayServer.clipboard_set(text)
	b.text = done
	b.create_tween().tween_callback(b.set.bind(&"text", label)).set_delay(2.0)
