extends Node
## Defilade_zh Autoload 主入口：
## 1. 若 DEFILADE_ZH_MODE=dump，執行傾印模式並退出（供本機抽字串與環境探測）
## 2. 否則偵測語言（config.cfg / OS.get_locale()）、掛載語系專屬疊加包、註冊單一 Translation 與字型
## 3. 監聽語系變更並於退出前註銷 Translation 防止崩潰；主選單首頁頁腳加中文化版本、作者與回報連結（credit.gd），有新版時右上角出現更新卡（update.gd）
## 4. 若 DEFILADE_ZH_MODE=probe（開發用），載入 DEFILADE_ZH_PROBE 指定的腳本並呼叫 run(self) 後退出

const _TRANSLATOR_SCRIPT := preload("translator.gd")
const _PATCHER_SCRIPT := preload("patcher.gd")
const _FONT_SCRIPT := preload("font_patch.gd")
const _CREDIT_SCRIPT := preload("credit.gd")

var _base_dir: String = ""
var _lang: String = "zh_TW"
var _log_missing: bool = false
var _check_update: bool = true
var _translator: Translation = null
var _miss_timer: float = 0.0
var _released: bool = false
var _locale_pending := false
var _frames := 0
var _calls_seen := 0
var _resolve_seen := 0
var _max_calls := 0
var _max_resolve := 0
var _slow_frames := 0


func _resolve_base_dir() -> String:
	var sp: String = get_script().resource_path
	if sp != "":
		return sp.get_base_dir()
	return OS.get_executable_path().get_base_dir().path_join("defilade_zh")


func _load_config() -> void:
	var cfg := ConfigFile.new()
	var cfg_path := _base_dir.path_join("config.cfg")
	var raw_lang := "auto"
	if cfg.load(cfg_path) == OK:
		raw_lang = String(cfg.get_value("defilade_zh", "lang", "auto")).strip_edges()
		_log_missing = bool(cfg.get_value("defilade_zh", "log_missing", false))
		_check_update = bool(cfg.get_value("defilade_zh", "check_update", true))
	else:
		_check_update = false  # 檔案不在或寫錯（例 check_update = False）時讀不到玩家的選擇，不連線

	var env_lang := OS.get_environment("DEFILADE_ZH_LANG").strip_edges()
	if env_lang != "":
		raw_lang = env_lang

	_lang = _normalize_lang(raw_lang)


static func _normalize_lang(raw: String) -> String:
	var lower := raw.to_lower().replace("-", "_")
	if lower == "en" or lower == "off" or lower == "disabled":
		return "en"
	if lower == "zh_cn" or lower == "zh_sg" or lower == "zh_hans" or lower == "sc":
		return "zh_CN"
	if lower == "zh_tw" or lower == "zh_hk" or lower == "zh_mo" or lower == "zh_hant" or lower == "tc":
		return "zh_TW"
	# auto：依作業系統語系決定
	var sys := OS.get_locale().to_lower().replace("-", "_")
	if sys.begins_with("zh_cn") or sys.begins_with("zh_sg") or sys.contains("hans"):
		return "zh_CN"
	if sys.begins_with("zh"):
		return "zh_TW"
	return "zh_TW"


func _init() -> void:
	_base_dir = _resolve_base_dir()
	if OS.get_environment("DEFILADE_ZH_MODE") == "dump":
		_run_dump()
		return
	_load_config()
	if _lang == "en":
		return
	_load_break_data()
	var msg_path := _base_dir.path_join("messages_%s.json" % _lang)
	_PATCHER_SCRIPT.ensure_and_mount(_lang, msg_path)


## 遊戲沒附 ICU 斷行資料（Godot 的 icudt_godot.dat），沒有它 TextServer 只在空白斷行：中文整段被硬切，「，」也會落到行首。
## 資料版本要和引擎內建的 ICU 相同（Godot 4.7.1-stable）。要在任何文字排版之前載入：實測先排過一次版再載，之後仍只在空白斷行。
func _load_break_data() -> void:
	var ts := TextServerManager.get_primary_interface()
	var path := _base_dir.path_join("icudt_godot.dat")
	if ts != null and ts.has_feature(TextServer.FEATURE_USE_SUPPORT_DATA) and ts.get_support_data().is_empty() and FileAccess.file_exists(path):
		if not ts.load_support_data(path):
			push_warning("[Defilade_zh] 無法載入斷行資料: " + path)


func _ready() -> void:
	if OS.get_environment("DEFILADE_ZH_MODE") == "dump":
		get_tree().quit()
		return
	if OS.get_environment("DEFILADE_ZH_MODE") == "probe":
		_run_probe.call_deferred()
	if _lang == "en":
		set_process(false)
		return

	_FONT_SCRIPT.apply(_base_dir, _lang)
	RenderingServer.frame_pre_draw.connect(_FONT_SCRIPT.sync_fonts)
	var ver := FileAccess.get_file_as_string(_base_dir.path_join("VERSION")).strip_edges()  # build.py 打包時寫入
	var upd: Node = null
	var upd_path := _base_dir.path_join("update.gd")
	if _check_update and FileAccess.file_exists(upd_path):  # Nexus 包沒有這個檔，所以不用 preload
		upd = load(upd_path).new(_lang, ver)
		add_child(upd)
	get_tree().node_added.connect(_CREDIT_SCRIPT.watch.bind(_lang, ver, upd))

	var tr: Translation = _TRANSLATOR_SCRIPT.new()
	tr.locale = _lang
	tr.log_missing = _log_missing
	var msg_path := _base_dir.path_join("messages_%s.json" % _lang)
	var pat_path := _base_dir.path_join("patterns_%s.json" % _lang)
	if tr.load_bundle(msg_path, pat_path):
		_translator = tr
		TranslationServer.add_translation(_translator)
		TranslationServer.set_locale(_lang)
		get_tree().root.auto_translate_mode = Node.AUTO_TRANSLATE_MODE_ALWAYS
		get_tree().node_added.connect(_watch_display)
		_queue_locale_check()
	set_process(_log_missing)


func _watch_display(node: Node) -> void:
	if node.name == &"Voice" and node.get_script() != null and node.get_script().resource_path == "res://scripts/fx/coach_voice.gd":
		_watch_tips(node)
	elif node.name == &"MatchWaitCard":
		_watch_names(node.get_parent())


func _watch_tips(voice: Node) -> void:
	var seen: Array = []
	while is_instance_valid(voice) and voice.is_inside_tree() and _translator != null:
		seen = _PATCHER_SCRIPT.translate_tip(voice, seen, _translator)
		await get_tree().process_frame


## 等待卡會重用列。只有尚未連線的保留席位要翻「a player」，其他列一律保留玩家名稱。
func _watch_names(card: Node) -> void:
	await card.ready
	var rows: Variant = card.get("_list")
	if rows is VBoxContainer:
		rows.child_entered_tree.connect(func(row: Node) -> void:
			if row is HBoxContainer and row.get_child_count() == 2:
				var who := row.get_child(0) as Label
				var state := row.get_child(1) as Label
				who.auto_translate_mode = Node.AUTO_TRANSLATE_MODE_DISABLED
				row.pre_sort_children.connect(func() -> void:
					var vacant := state.text == "NOT CONNECTED YET" and who.text == "a player"
					who.auto_translate_mode = Node.AUTO_TRANSLATE_MODE_ALWAYS if vacant else Node.AUTO_TRANSLATE_MODE_DISABLED
				)
		)


func _process(delta: float) -> void:
	if not _log_missing or _translator == null:
		return
	# 開發統計：每幀翻譯呼叫數與解析耗時的峰值（命中一次約 0.4 µs，見 tests/probe/safety_probe.gd）
	var c: int = _translator.get("calls")
	var r: int = _translator.get("resolve_usec")
	_frames += 1
	_max_calls = maxi(_max_calls, c - _calls_seen)
	_max_resolve = maxi(_max_resolve, r - _resolve_seen)
	if r - _resolve_seen > 500:
		_slow_frames += 1
	_calls_seen = c
	_resolve_seen = r
	_miss_timer += delta
	if _miss_timer >= 15.0:
		_miss_timer = 0.0
		_flush_dev()


func _flush_dev() -> void:
	_translator.call("flush_misses", "user://defilade_zh/misses_%s.tsv" % _lang)
	var f := FileAccess.open("user://defilade_zh/stats_%s.json" % _lang, FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify({
			"frames": _frames, "calls": _calls_seen, "resolve_usec": _resolve_seen,
			"max_calls_per_frame": _max_calls, "max_resolve_usec_per_frame": _max_resolve,
			"frames_over_500us": _slow_frames,
		}))
		f.close()


func _queue_locale_check() -> void:
	if _locale_pending or _released or _translator == null:
		return
	_locale_pending = true
	_restore_locale.call_deferred()


func _restore_locale() -> void:
	if _released or _translator == null:
		return
	# 正式版另有自繪字典，即使同為 zh_CN 也要卸下。use 不像 choose 會寫回玩家偏好。
	const NATIVE := "res://scripts/ui/language.gd"
	if ResourceLoader.has_cached(NATIVE):
		var native := load(NATIVE)
		if native is Script:
			var current: Variant = native.get("current")
			if current is String and current != "en" and Callable(native, "use").is_valid():
				Callable(native, "use").call("en")
	if TranslationServer.get_locale() != _lang:
		TranslationServer.set_locale(_lang)
	_locale_pending = false


func _notification(what: int) -> void:
	if what == NOTIFICATION_TRANSLATION_CHANGED:
		# 合併原生切換期間的通知，也不讓自己發出的通知再次排程。
		_queue_locale_check()
	elif what == NOTIFICATION_WM_CLOSE_REQUEST:
		if _log_missing and _translator != null:
			_flush_dev()
	elif what == NOTIFICATION_PREDELETE:
		_release()


func _exit_tree() -> void:
	_release()


func _release() -> void:
	if _released:
		return
	_released = true
	if _translator != null:
		if _log_missing:
			_flush_dev()
		TranslationServer.remove_translation(_translator)
		_translator = null


## 開發用探針（scripts/dev_game.py probe）：在已套用翻譯的遊戲環境裡跑指定腳本。
func _run_probe() -> void:
	await get_tree().process_frame
	var path := OS.get_environment("DEFILADE_ZH_PROBE")
	var s: Variant = load(path) if path != "" else null
	if s is GDScript:
		await s.new().run(self)
	else:
		push_warning("[Defilade_zh] 找不到探針腳本: " + path)
	get_tree().quit()


## 傾印模式：只存出文字／腳本／設定類資源與引擎診斷資訊到 DEFILADE_ZH_DUMP_DIR。
func _run_dump() -> void:
	var out_dir := OS.get_environment("DEFILADE_ZH_DUMP_DIR")
	if out_dir == "":
		return
	DirAccess.make_dir_recursive_absolute(out_dir)

	var wanted_ext := {
		"gdc": true,
		"gd": true,
		"scn": true,
		"tscn": true,
		"res": true,
		"tres": true,
		"json": true,
		"gdextension": true,
		"import": true,
		"cfg": true,
	}
	var dumped := 0
	var stack: Array[String] = ["res://"]
	while not stack.is_empty():
		var cur: String = stack.pop_back()
		var d := DirAccess.open(cur)
		if d == null:
			continue
		d.list_dir_begin()
		var name := d.get_next()
		while name != "":
			if not name.begins_with(".") or name == ".godot":
				var full := cur.path_join(name) if cur != "res://" else ("res://" + name)
				if d.current_is_dir():
					if name != "imported" and name != "shader_cache":
						stack.append(full)
				else:
					var ext := name.get_extension().to_lower()
					if wanted_ext.has(ext):
						var rel := full.trim_prefix("res://")
						var dst := out_dir.path_join(rel)
						DirAccess.make_dir_recursive_absolute(dst.get_base_dir())
						var raw := FileAccess.get_file_as_bytes(full)
						var wf := FileAccess.open(dst, FileAccess.WRITE)
						if wf != null:
							wf.store_buffer(raw)
							wf.close()
							dumped += 1
			name = d.get_next()
		d.list_dir_end()

	# 寫入引擎診斷摘要（供檢驗 ICU 斷行、Sentry 狀態、autoload 清單）
	var ts := TextServerManager.get_primary_interface()
	var diag := {
		"dumped_files": dumped,
		"os_name": OS.get_name(),
		"os_locale": OS.get_locale(),
		"ts_locale": TranslationServer.get_locale(),
		"text_server": ts.get_name() if ts != null else "null",
		"has_break_iterators": ts.has_feature(TextServer.FEATURE_BREAK_ITERATORS) if ts != null else false,
		"sentry_dsn": str(ProjectSettings.get_setting("sentry/options/dsn", "<unset>")),
		"sentry_sample_rate": str(ProjectSettings.get_setting("sentry/options/sample_rate", "<unset>")),
	}
	var df := FileAccess.open(out_dir.path_join("_meta.json"), FileAccess.WRITE)
	if df != null:
		df.store_string(JSON.stringify(diag, "  "))
		df.close()
