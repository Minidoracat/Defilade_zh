extends RefCounted
## 主選單署名探針：由 scripts/dev_game.py probe 在已部署的遊戲裡以 headless 執行。
## 中文版要看到：DefiladeZhCredit 掛在版本列底下、首頁可見、整行在畫面內、三段同高（基線一致的代理指標）、
## 開頭是 VERSION 的版本號、連結 FOCUS_NONE、右鍵複製後字變「已複製」且 2 秒後換回、進選項頁隱藏、回首頁出現。
## 英文版（--lang en）exists 要是 false。滑鼠懸停與剪貼簿 headless 量不到，改在實機跑 tour_probe.gd 的 credit 步驟（懸停看截圖）。


func run(host: Node) -> void:
	var r := {"locale": TranslationServer.get_locale()}
	var tree := host.get_tree()
	var menu: Node = null
	for i in 600:  # 最多約 10 秒
		menu = tree.root.find_child("TesterMenu", true, false)
		if menu != null and menu.is_node_ready():
			break
		await tree.process_frame
	r["menu"] = menu != null
	var mark := menu.get("_mark") as Label if menu != null else null
	var row := mark.get_node_or_null("DefiladeZhCredit") as Control if mark != null else null
	r["exists"] = row != null
	if row != null:
		await tree.create_timer(1.5).timeout  # 等開機淡入與 _place_hint
		var vp := row.get_viewport_rect().size
		var rect := row.get_global_rect()
		r["visible"] = row.is_visible_in_tree()
		r["viewport"] = [vp.x, vp.y]
		r["rect"] = [rect.position.x, rect.position.y, rect.size.x, rect.size.y]
		r["mark_rect"] = [mark.global_position.x, mark.global_position.y, mark.size.y]
		r["inside"] = Rect2(Vector2.ZERO, vp).encloses(rect)
		var texts := []
		var heights := []
		var links := []
		for c: Control in row.get_children():
			texts.append(c.get("text"))
			heights.append(c.get_minimum_size().y)  # size.y 會被 HBox 拉成列高，量不出字型落差
			if c is LinkButton:
				links.append(c)
		r["texts"] = texts
		r["heights"] = heights
		r["version"] = FileAccess.get_file_as_string(String(host.get("_base_dir")).path_join("VERSION")).strip_edges()
		r["focus_none"] = links.all(func(b: LinkButton) -> bool: return b.focus_mode == Control.FOCUS_NONE)
		r["uri_empty"] = links.all(func(b: LinkButton) -> bool: return b.uri == "")

		var b: LinkButton = links[0]
		var before := b.text
		var click := InputEventMouseButton.new()
		click.button_index = MOUSE_BUTTON_RIGHT
		click.pressed = true
		b.gui_input.emit(click)
		r["copied_text"] = b.text
		await tree.create_timer(2.3).timeout
		r["restored"] = b.text == before

		menu.call("_show_page", true)
		await tree.process_frame
		r["hidden_in_options"] = not row.is_visible_in_tree()
		menu.call("_show_page", false)
		await tree.process_frame
		r["shown_on_main"] = row.is_visible_in_tree()

	var out := FileAccess.open(OS.get_environment("DEFILADE_ZH_PROBE_OUT"), FileAccess.WRITE)
	out.store_string(JSON.stringify(r, "  "))
	out.close()
