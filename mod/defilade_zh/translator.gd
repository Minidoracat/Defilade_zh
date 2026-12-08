extends Translation
## 單一自訂 Translation：精確查表 -> 正則樣板（含快篩與上限快取）-> 除錯漏翻記錄。
## 只註冊這一個物件，避免 Godot 4 TranslationDomain 的 HashSet 查詢順序不確定。

const MAX_CACHE := 4096
const MAX_MISSES := 2048

var exact_default: Dictionary = {}       # msgid -> msgstr
var exact_ctx: Dictionary = {}           # "msgctxt\u0004msgid" -> msgstr
var patterns: Array = []                 # [{regex, replace, prefix, contains}]
var log_missing: bool = false

var _cache: Dictionary = {}              # String -> StringName
var _misses: Dictionary = {}             # String -> int (count)
var _skip_rx: RegEx = null


func _init() -> void:
	_skip_rx = RegEx.new()
	# 過濾純數字、純符號、時間/版本/FPS 動態跳動字串，避免汙染漏翻記錄
	_skip_rx.compile("^([0-9\\s.,:/%+-]+|v[0-9]+\\.[0-9]+.*|.*\\bFPS\\b.*)$")


func load_bundle(messages_path: String, patterns_path: String) -> bool:
	exact_default.clear()
	exact_ctx.clear()
	patterns.clear()
	_cache.clear()
	_misses.clear()

	if not FileAccess.file_exists(messages_path):
		push_warning("[Defilade_zh] 找不到翻譯檔: " + messages_path)
		return false
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(messages_path))
	if not (parsed is Dictionary):
		push_warning("[Defilade_zh] 翻譯檔格式錯誤: " + messages_path)
		return false
	var ui_dict: Variant = parsed.get("ui", {})
	if ui_dict is Dictionary:
		for k in ui_dict:
			var v: String = String(ui_dict[k])
			if v == "":
				continue
			var ks := String(k)
			if ks.contains("\u0004"):
				exact_ctx[ks] = v
			else:
				exact_default[ks] = v

	if FileAccess.file_exists(patterns_path):
		var p_parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(patterns_path))
		if p_parsed is Array:
			for item in p_parsed:
				if not (item is Dictionary):
					continue
				var rx_src := String(item.get("regex", ""))
				var repl := String(item.get("replace", ""))
				if rx_src == "" or repl == "":
					continue
				var rx := RegEx.new()
				if rx.compile(rx_src) != OK:
					push_warning("[Defilade_zh] 略過無效樣板: " + rx_src)
					continue
				patterns.append({
					"regex": rx,
					"replace": repl,
					"prefix": String(item.get("prefix", "")),
					"contains": String(item.get("contains", "")),
				})
	return true


func _lookup(src: String, ctx: String) -> StringName:
	if src == "":
		return &""
	if ctx != "":
		var ck := ctx + "\u0004" + src
		if exact_ctx.has(ck):
			return StringName(exact_ctx[ck])
	if exact_default.has(src):
		return StringName(exact_default[src])

	var cache_key := src if ctx == "" else (ctx + "\u0004" + src)
	if _cache.has(cache_key):
		return _cache[cache_key]

	var result: StringName = &""
	for pat in patterns:
		var pref: String = pat["prefix"]
		if pref != "" and not src.begins_with(pref):
			continue
		var cont: String = pat["contains"]
		if cont != "" and not src.contains(cont):
			continue
		var rx: RegEx = pat["regex"]
		var m := rx.search(src)
		if m != null:
			var out: String = pat["replace"]
			for i in range(m.get_group_count(), 0, -1):
				out = out.replace("$%d" % i, m.get_string(i))
			result = StringName(out)
			break

	if _cache.size() >= MAX_CACHE:
		_cache.clear()
	_cache[cache_key] = result

	if result == &"" and log_missing:
		_record_miss(src)
	return result


func _record_miss(src: String) -> void:
	if src.length() < 2 or _misses.size() >= MAX_MISSES:
		return
	if _skip_rx != null and _skip_rx.search(src) != null:
		return
	_misses[src] = int(_misses.get(src, 0)) + 1


func flush_misses(out_path: String) -> void:
	if _misses.is_empty():
		return
	DirAccess.make_dir_recursive_absolute(out_path.get_base_dir())
	var f := FileAccess.open(out_path, FileAccess.WRITE)
	if f == null:
		return
	f.store_line("count\ttext")
	for k in _misses:
		var clean := String(k).replace("\t", "\\t").replace("\n", "\\n")
		f.store_line("%d\t%s" % [int(_misses[k]), clean])
	f.close()


func _get_message(src_message: StringName, context: StringName) -> StringName:
	return _lookup(String(src_message), String(context))


func _get_plural_message(
	src_message: StringName,
	src_plural_message: StringName,
	n: int,
	context: StringName
) -> StringName:
	var src := String(src_message) if n == 1 else String(src_plural_message)
	var hit := _lookup(src, String(context))
	if hit != &"":
		return hit
	return _lookup(String(src_message), String(context))
