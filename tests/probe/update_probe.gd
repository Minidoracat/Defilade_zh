extends RefCounted
## 新版提示（mod/defilade_zh/update.gd）的 headless 探針：查詢節點、更新卡的位置與文字、換頁時隱藏、「這版不再提醒」寫檔。
## 用法：uv run scripts/dev_game.py probe --lang zh_TW --probe tests/probe/update_probe.gd --out temp/update_probe.json
## headless 預設不查，要設 DEFILADE_ZH_UPDATE_URL（例 https://github.com/Minidoracat/Defilade_zh/releases/latest）當第一個要問的網址；
## 它取代簡中的第一個鏡像；查不到時依序接著問 update.gd 的 _ask 剩下的網址（第二個鏡像、GitHub）。
## 部署的 VERSION 要比最新版舊才會出卡。DEFILADE_ZH_PROBE_SKIP=1 時按「這版不再提醒」。


func run(host: Node) -> void:
	var r := {}
	var tree := host.get_tree()
	var menu: Node = null
	for i in 600:  # 最多約 10 秒
		menu = tree.root.find_child("TesterMenu", true, false)
		if menu != null and menu.is_node_ready():
			break
		await tree.process_frame
	r["menu"] = menu != null
	var upd := host.get_node_or_null("DefiladeZhUpdateCheck")
	r["check_node"] = upd != null
	var card: Control = null
	var limit := Time.get_ticks_msec() + 16000  # 2 秒延遲＋10 秒逾時；沒出卡的情境就等滿
	while menu != null and upd != null and card == null and Time.get_ticks_msec() < limit:
		card = tree.root.find_child("DefiladeZhUpdate", true, false) as Control
		await tree.process_frame
	if upd != null:
		r["latest"] = upd.get("latest")
		r["asked"] = upd.get("_asked")
		r["http_status"] = upd.get_http_client_status()
	r["card"] = card != null
	r["credit"] = tree.root.find_child("DefiladeZhCredit", true, false) != null
	if card != null:
		await tree.create_timer(0.6).timeout  # 等淡入與換行排版
		var vp := card.get_viewport_rect().size
		var rect := card.get_global_rect()
		var page := menu.get("_main_page") as Control
		r["rect"] = [rect.position.x, rect.position.y, rect.size.x, rect.size.y]
		r["inside"] = Rect2(Vector2.ZERO, vp).encloses(rect)
		r["hits_page"] = rect.intersects(page.get_global_rect())
		r["alpha"] = card.modulate.a
		r["visible"] = card.is_visible_in_tree()
		r["parent_is_menu_root"] = card.get_parent() == (menu.get("_mark") as Control).get_parent()
		r["texts"] = card.find_children("*", "", true, false).filter(func(c: Node) -> bool: return c is Label or c is LinkButton).map(func(c: Node) -> String: return String(c.get("text")))
		var links := card.find_children("*", "LinkButton", true, false)
		r["focus_none"] = links.all(func(b: LinkButton) -> bool: return b.focus_mode == Control.FOCUS_NONE)
		menu.call("_show_page", true)
		await tree.process_frame
		r["hidden_in_options"] = not card.is_visible_in_tree()
		menu.call("_show_page", false)
		await tree.process_frame
		r["shown_on_main"] = card.is_visible_in_tree()
		if OS.get_environment("DEFILADE_ZH_PROBE_SKIP") == "1":
			(links.filter(func(b: LinkButton) -> bool: return b.text.contains("不再提醒"))[0] as LinkButton).pressed.emit()
			await tree.process_frame
			await tree.process_frame
			r["skip_file"] = FileAccess.get_file_as_string("user://defilade_zh/update_skip")
			r["card_gone"] = not is_instance_valid(card)

	var out := FileAccess.open(OS.get_environment("DEFILADE_ZH_PROBE_OUT"), FileAccess.WRITE)
	out.store_string(JSON.stringify(r, "  "))
	out.close()
