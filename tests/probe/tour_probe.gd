extends RefCounted
## 實機巡檢探針：在有畫面的遊戲裡照步驟清單點選單、截圖，配合 config.cfg 的 log_missing 收沒翻到的字串。
## 發布版會忽略遊戲自己的命令列旗標（UserArgs.sealed），所以只能從主選單一路點進去。
## 環境變數：
##   DEFILADE_ZH_TOUR      步驟清單 JSON 檔
##   DEFILADE_ZH_TOUR_OUT  截圖與 tour_<lang>_<步驟清單檔名>.json 的輸出資料夾
## 步驟：["wait", 秒]、["until", 按鈕英文原文, 最多等幾秒]、["shot", 名稱]、["press", 按鈕英文原文]、["key", "Escape"]、
##       ["click", x 比例, y 比例]、["buttons"]、["fpv"]（讓我方無人機操作員起飛、進 FPV 畫面）、["fpvinfo"]（記錄 OSD 字型的 fallbacks）、
##       ["trench"]（照建造轉盤選「戰壕」，進挖壕模式、顯示戰壕列）、["tr", 原文, ctx]（記錄執行期查到的譯文）、
##       ["language"]（記錄正式版原生字典與補丁語系，可附第二個參數臨時切換原生語言，不存檔）、
##       ["loaded", 最多等幾秒]（確認讀取遮罩出現又消失，避免把載入進度當成對戰畫面）、
##       ["credit", "info"|"hover"|"rclick"|"click", 連結序號]（主選單署名列：記錄狀態，或把滑鼠移到連結上、按右鍵、按左鍵）、
##       ["update", 同上]（新版提示卡，連結序號：0 關閉、1 複製指令、2 GitHub、3 Nexus、4 這版不再提醒）

var _host: Node
var _out := ""
var _log: Array = []


func run(host: Node) -> void:
	_host = host
	_out = OS.get_environment("DEFILADE_ZH_TOUR_OUT")
	DirAccess.make_dir_recursive_absolute(_out)
	var tour_path := OS.get_environment("DEFILADE_ZH_TOUR")
	var steps: Variant = JSON.parse_string(FileAccess.get_file_as_string(tour_path))
	if not steps is Array:
		_log.append({"error": "tour steps unreadable"})
		steps = []
	for st: Array in steps:
		var kind := String(st[0])
		var entry := {"step": st}
		match kind:
			"wait":
				await host.get_tree().create_timer(float(st[1])).timeout
			"until":
				var limit := Time.get_ticks_msec() + int(float(st[2]) * 1000.0)
				while _find_button(String(st[1])) == null and Time.get_ticks_msec() < limit:
					await host.get_tree().create_timer(0.5).timeout
				entry["ok"] = _find_button(String(st[1])) != null
			"loaded":
				var root := host.get_tree().root
				var limit := Time.get_ticks_msec() + int(float(st[1]) * 1000.0)
				var seen := false
				while Time.get_ticks_msec() < limit:
					if root.find_child("Loading", true, false) != null:
						seen = true
					elif seen:
						break
					await host.get_tree().create_timer(0.5).timeout
				entry["ok"] = seen and root.find_child("Loading", true, false) == null
			"shot":
				await RenderingServer.frame_post_draw
				var img := host.get_viewport().get_texture().get_image()
				entry["ok"] = img.save_png(_out.path_join("%s_%s.png" % [TranslationServer.get_locale(), st[1]])) == OK
			"press":
				var b := _find_button(String(st[1]))
				entry["ok"] = b != null
				if b != null:
					b.pressed.emit()
				else:
					entry["visible"] = _visible_buttons()
			"key":
				for down in [true, false]:
					var ev := InputEventKey.new()
					ev.keycode = OS.find_keycode_from_string(String(st[1]))
					ev.physical_keycode = ev.keycode
					ev.pressed = down
					Input.parse_input_event(ev)
					await host.get_tree().process_frame
			"click":
				var pos := Vector2(DisplayServer.window_get_size()) * Vector2(float(st[1]), float(st[2]))
				for down in [true, false]:
					var ev := InputEventMouseButton.new()
					ev.button_index = MOUSE_BUTTON_LEFT
					ev.position = pos
					ev.global_position = pos
					ev.pressed = down
					Input.parse_input_event(ev)
					await host.get_tree().process_frame
			"buttons":
				entry["visible"] = _visible_buttons()
			"fpv":
				entry["result"] = await _fly_fpv()
				entry["ok"] = _fpv_script().get("current") != null
			"fpvinfo":
				var pilot: Variant = _fpv_script().get("current")
				if is_instance_valid(pilot):
					var f: FontVariation = (pilot as Object).get("_font")
					entry["base"] = str(f.base_font) if f != null else "no _font"
					entry["fallbacks"] = [] if f == null else f.fallbacks.map(func(x: Font) -> String: return "%s %s" % [x.get_font_name(), str((x as FontVariation).variation_opentype) if x is FontVariation else ""])
				entry["ok"] = is_instance_valid(pilot)
			"trench":
				var cmd := _find_by_class(&"CommandLayer")
				if cmd != null:
					cmd.call("_ring_chose", 0)  # Tool.TRENCH
					await host.get_tree().create_timer(1.0).timeout
					var bar: Variant = cmd.get("_trench_bar")
					entry["visible"] = bar != null and (bar as CanvasItem).is_visible_in_tree()
				entry["ok"] = cmd != null and bool(cmd.call("brush_active"))
			"tr":
				entry["out"] = TranslationServer.translate(StringName(String(st[1])), StringName(String(st[2])))
			"language":
				var native := load("res://scripts/ui/language.gd")
				if st.size() > 1:
					entry["ok"] = Callable(native, "use").call(st[1])
					await host.get_tree().process_frame
					await host.get_tree().process_frame
				entry["index"] = host.get_index()
				entry["tiltshift"] = host.get_tree().root.has_node("TiltShift")
				entry["native"] = native.get("current")
				entry["custom_draw"] = load("res://scripts/ui/dossier.gd").get("lang_on")
				entry["locale"] = TranslationServer.get_locale()
				entry["title"] = TranslationServer.translate("SINGLE PLAYER")
			"credit", "update":
				var node_name := "DefiladeZhCredit" if st[0] == "credit" else "DefiladeZhUpdate"
				entry.merge(await _links(node_name, String(st[1]), int(st[2]) if st.size() > 2 else 0))
		_log.append(entry)
	var f := FileAccess.open(_out.path_join("tour_%s_%s.json" % [TranslationServer.get_locale(), tour_path.get_file().get_basename()]), FileAccess.WRITE)
	f.store_string(JSON.stringify(_log, " "))
	f.close()


func _buttons(n: Node, acc: Array) -> void:
	if n is BaseButton and (n as CanvasItem).is_visible_in_tree() and not (n as BaseButton).disabled:
		acc.append(n)
	for c in n.get_children():
		_buttons(c, acc)


func _find_button(text: String) -> BaseButton:
	var acc: Array = []
	_buttons(_host.get_tree().root, acc)
	for b: BaseButton in acc:
		if String(b.get("text")).strip_edges() == text:
			return b
	return null


func _visible_buttons() -> Array:
	var acc: Array = []
	_buttons(_host.get_tree().root, acc)
	return acc.map(func(b: BaseButton) -> String: return String(b.get("text")).strip_edges())


func _fpv_script() -> Script:
	return load("res://scripts/weapons/fpv_pilot.gd")


func _find_by_class(cls: StringName) -> Node:
	for n in _host.get_tree().root.find_children("*", "", true, false):
		var s: Script = n.get_script()
		if s != null and s.get_global_name() == cls:
			return n
	return null

## 照遊戲 command.gd 的 _fly_fpv()：找我方成員裡有 body.drone_op 的，呼叫 FpvPilot.request(game, op)。
## 沒有就照遊戲測試情境 _run_drone_orders() 用 _spawn_squad 生成一個 DRONE 小隊（只在探針裡，玩家不會這樣）。
func _fly_fpv() -> String:
	var g: Node = null
	for n in _host.get_tree().root.find_children("*", "", true, false):
		var s: Script = n.get_script()
		if s != null and s.get_global_name() == &"Game":
			g = n
			break
	if g == null:
		return "no Game node"
	var note := ""
	if _operators(g).is_empty():
		var team: int = g.get("player_team")
		g.call("_spawn_squad", team, (g.get("squads") as Array).size(), g.call("_home", team), [SoldierClass.Kind.DRONE])
		await _host.get_tree().create_timer(3.0).timeout
		note = "spawned DRONE squad; "
	var ops := _operators(g)
	for op in ops:
		_fpv_script().call("request", g, op)
		if _fpv_script().get("current") != null:
			return note + "flying (%d operator(s))" % ops.size()
	return note + "no pilot; %d operator(s)" % ops.size()


func _operators(g: Node) -> Array:
	var ops := []
	for sq in g.get("squads"):
		if sq.get("team") != g.get("player_team"):
			continue
		for m in sq.get("members"):
			if is_instance_valid(m) and m.get("body") != null:
				var op: Variant = m.body.get("drone_op")
				if op != null and is_instance_valid(op):
					ops.append(op)
	return ops


## 主選單署名列（credit.gd）與新版提示卡（update.gd）。滑鼠事件照視窗像素送，和真的滑鼠一樣經過 GUI 命中測試。
func _links(node_name: String, action: String, i: int) -> Dictionary:
	var row := _host.get_tree().root.find_child(node_name, true, false) as Control
	var r := {"ok": row != null}
	if row == null:
		return r
	var vp := _host.get_viewport()
	var texts := row.find_children("*", "", true, false).filter(func(c: Node) -> bool: return c is Label or c is LinkButton)
	var links := texts.filter(func(c: Node) -> bool: return c is LinkButton)
	r["visible"] = row.is_visible_in_tree()
	r["texts"] = texts.map(func(c: Node) -> String: return String(c.get("text")))
	r["rect"] = [row.get_global_rect().position.x, row.get_global_rect().position.y, row.size.x, row.size.y]
	if action == "info" or i >= links.size():
		return r
	var b: LinkButton = links[i]
	var pos := b.get_global_rect().get_center() / vp.get_visible_rect().size * Vector2(DisplayServer.window_get_size())
	var move := InputEventMouseMotion.new()
	move.position = pos
	move.global_position = pos
	Input.parse_input_event(move)
	await _host.get_tree().process_frame
	if action == "hover":
		return r
	var focus_before := vp.gui_get_focus_owner()
	for down in [true, false]:
		var ev := InputEventMouseButton.new()
		ev.button_index = MOUSE_BUTTON_RIGHT if action == "rclick" else MOUSE_BUTTON_LEFT
		ev.position = pos
		ev.global_position = pos
		ev.pressed = down
		Input.parse_input_event(ev)
		await _host.get_tree().process_frame
	r["focus_same"] = vp.gui_get_focus_owner() == focus_before
	r["text_after"] = b.text if is_instance_valid(b) else null  # 「關閉」「這版不再提醒」會釋放整張卡
	r["clipboard"] = DisplayServer.clipboard_get()
	return r
