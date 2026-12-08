extends RefCounted
## 實機巡檢探針：在有畫面的遊戲裡照步驟清單點選單、截圖，配合 config.cfg 的 log_missing 收沒翻到的字串。
## 發布版會忽略遊戲自己的命令列旗標（UserArgs.sealed），所以只能從主選單一路點進去。
## 環境變數：
##   DEFILADE_ZH_TOUR      步驟清單 JSON 檔
##   DEFILADE_ZH_TOUR_OUT  截圖與 tour_<lang>_<步驟清單檔名>.json 的輸出資料夾
## 步驟：["wait", 秒]、["until", 按鈕英文原文, 最多等幾秒]、["shot", 名稱]、["press", 按鈕英文原文]、["key", "Escape"]、
##       ["click", x 比例, y 比例]、["buttons"]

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
