extends Translation
## 單一自訂 Translation：精確查表 -> 正則樣板 -> 除錯漏翻記錄，結果依 (ctx, 原文) 兩層快取。
## 只註冊這一個物件，避免 Godot 4 TranslationDomain 的 HashSet 查詢順序不確定。
## ctx 來源：
## - ""：Control 自動翻譯，依序查 ui -> script。
## - "scripts/<檔>.gdc"：.gdc 掛鉤送來的自繪文字，依序查逐檔 -> script -> ui。
## - 結尾 "#w"：自繪換行函式的輸入，結果在合法斷行點插入 U+200B（沒有譯文就用原文）。

const MAX_CACHE := 8192
const MAX_MISSES := 4096
const WRAP_SUFFIX := "#w"
const NO_START := "，。、？！；：」』）》】.,?!:;…—–·%％)]}”’"
const NO_END := "「『（《【([{“‘"
const WORD_CHARS := "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_./+-',:"
const CHAT_CTX := "scripts/ui/chat_box.gdc"     # 玩家打的字：不做大小寫回退
const NOTES_CTX := "scripts/ui/patch_notes_view.gdc"  # 更新說明：只查逐檔譯文
# 製作名單頁用 Label 顯示的人名（credits_page.gd 的 _names、_row）：類別 -> 常數名
const CREDIT_NAMES := {
	&"CreditsPatrons": ["NAMES"],
	&"CreditsRoll": ["TRAILER", "ZH_TRANSLATORS", "LEAD_BACKER", "LEAD_TESTERS", "PLAYTESTERS", "LOGO", "KOFI"],
}

var exact_default: Dictionary = {}       # msgid -> msgstr（ui）
var exact_ctx: Dictionary = {}           # "ctx\u0004msgid" -> msgstr（script 與逐檔 scripts/<檔>.gdc）
var patterns: Array = []                 # [{regex, replace, prefix, contains}]
var log_missing: bool = false
var calls := 0                           # 開發統計：_get_message 呼叫次數
var resolve_usec := 0                    # 開發統計：快取沒命中時解析花的微秒

var _pat_by_key: Dictionary = {}         # 樣板裡的英文單字 -> [樣板]
var _pat_rest: Array = []                # 沒有索引單字的樣板（每次都試）
var _cache: Dictionary = {}              # StringName ctx -> {StringName 原文 -> StringName 結果，&"" 表示沒有譯文}
var _cache_size := 0
var _misses: Dictionary = {}             # "ctx\t原文" -> 次數
var _skip_rx: RegEx = null
var _cjk_rx: RegEx = null
var _word_rx: RegEx = null
var _seg_rx: RegEx = null
var _word2_rx: RegEx = null
var _upper := false                      # 正在試整串轉大寫：$tN 組翻不到又含英文單字就不套


func _init() -> void:
	_skip_rx = RegEx.new()
	# 過濾純數字、純符號、時間/版本/FPS 動態跳動字串，避免汙染漏翻記錄
	_skip_rx.compile("^([0-9\\s.,:/%+-]+|v[0-9]+\\.[0-9]+.*|.*\\bFPS\\b.*)$")
	_cjk_rx = RegEx.new()
	_cjk_rx.compile("[\\x{2e80}-\\x{9fff}\\x{ff00}-\\x{ffef}\\x{200b}]")
	_word_rx = RegEx.new()
	_word_rx.compile("[A-Za-z][A-Za-z']*")
	_seg_rx = RegEx.new()
	_seg_rx.compile("[.!?;:][ \\t\\n\\r\\f\\v]+")
	_word2_rx = RegEx.new()
	_word2_rx.compile("[A-Za-z]{2}|\\d [A-Za-z]")


func load_bundle(messages_path: String, patterns_path: String) -> bool:
	exact_default.clear()
	exact_ctx.clear()
	patterns.clear()
	_pat_by_key.clear()
	_pat_rest.clear()
	_cache.clear()
	_cache_size = 0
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
				var pat := {
					"regex": rx,
					"replace": repl,
					"prefix": String(item.get("prefix", "")),
					"contains": String(item.get("contains", "")),
				}
				var idx := patterns.size()
				patterns.append(pat)
				var key := String(item.get("key", ""))
				if key == "":
					_pat_rest.append(idx)
				else:
					if not _pat_by_key.has(key):
						_pat_by_key[key] = []
					_pat_by_key[key].append(idx)
	_keep_credit_names()
	return true


## 製作名單的人名原樣顯示：原大小寫查不到的名字登記成原文，就不會被大小寫回退翻成詞條（贊助者 no → 零、Sam → SAM）。
## 讀遊戲自己的常數，repo 不存名單；遊戲改版找不到類別或常數時略過。
func _keep_credit_names() -> void:
	for c in ProjectSettings.get_global_class_list():
		var keys: Variant = CREDIT_NAMES.get(c["class"])
		if keys == null:
			continue
		var s := load(c["path"]) as Script
		if s == null:
			continue
		var consts := s.get_script_constant_map()
		for k in keys:
			var v: Variant = consts.get(k)
			for n in (v if v is Array else [v]):
				if n is String and n != "" and _exact(n, "") == "":
					exact_default[n] = n


func _get_message(src_message: StringName, context: StringName) -> StringName:
	calls += 1
	var sub: Variant = _cache.get(context)
	if sub != null:
		var hit: Variant = sub.get(src_message)
		if hit != null:
			return hit
	var t0 := Time.get_ticks_usec()
	var res := _resolve(String(src_message), String(context))
	resolve_usec += Time.get_ticks_usec() - t0
	if sub == null or _cache_size >= MAX_CACHE:
		if _cache_size >= MAX_CACHE:
			_cache.clear()
			_cache_size = 0
		sub = {}
		_cache[context] = sub
	sub[src_message] = res
	_cache_size += 1
	return res


func _get_plural_message(
	src_message: StringName,
	src_plural_message: StringName,
	n: int,
	context: StringName
) -> StringName:
	var hit := _get_message(src_message if n == 1 else src_plural_message, context)
	if hit != &"":
		return hit
	return _get_message(src_message, context)


func _resolve(src: String, ctx: String) -> StringName:
	if src == "":
		return &""
	# Language.as_word 的 kind 是原版術語分類；不讓通用 UI 詞或樣板先占用自繪詞。
	if ctx != "" and not ctx.begins_with("scripts/") and ctx != "script" and not ctx.ends_with(WRAP_SUFFIX):
		return StringName(exact_ctx.get(ctx + "\u0004" + src, ""))
	# 更新說明是 Control，翻不到的會照一般 ui 條目再查一次；這裡只給逐檔譯文，小標 SAVES、SOLDIERS 才不會先查到自繪文字的意思。
	if ctx == NOTES_CTX:
		return StringName(exact_ctx.get(ctx + "\u0004" + src, ""))
	if ctx == CHAT_CTX:
		for suffix in [" left", " joined"]:
			if src.ends_with(suffix) and src.length() > suffix.length():
				var line := _exact("%s" + suffix, ctx)
				if line != "":
					return StringName(line.replace("%s", src.trim_suffix(suffix)))
	if ctx == "" and src.begins_with("ON THE SCREEN NOW:  "):
		var sides := src.trim_prefix("ON THE SCREEN NOW:  ").split("  against  ")
		for i in sides.size():
			var cut := sides[i].rfind(" ")
			while cut > 0:
				var team := sides[i].left(cut)
				var side := _exact(team, ctx)
				if side == "" and team.begins_with("SQUAD ") and team.substr(6).is_valid_int():
					side = _translate_text(team, ctx, 1)
				if side != "":
					var officer := sides[i].substr(cut + 1)
					var title := _exact(officer, ctx) if officer.begins_with("THE ") else ""
					sides[i] = side + " " + (title if title != "" else officer)
					break
				cut = sides[i].rfind(" ", cut - 1)
		return StringName(_exact("ON THE SCREEN NOW:  ", ctx) + "  VS  ".join(sides))
	if ctx == "" and src.begins_with("to "):
		const BACK := "      reading back, PAGE DOWN for the newest"
		var audience := src.trim_suffix(BACK)
		var hint := _exact(audience, ctx)
		if hint == "":
			hint = _exact("to %s", ctx).replace("%s", audience.trim_prefix("to "))
		if hint != "":
			return StringName(hint + (_exact(BACK, ctx) if audience != src else ""))
	var wrap := ctx.ends_with(WRAP_SUFFIX)
	var file_ctx := ctx.trim_suffix(WRAP_SUFFIX) if wrap else ctx
	var out := _translate_any_case(src, file_ctx, 0)
	if ctx == "scripts/ui/front_line_bar.gdc":
		out = out.trim_suffix("。")
		var who := src.find(": ")
		if who > 0 and who <= 28:
			var cut := out.find("：")
			if cut > 0 and cut <= 28:
				out = out.left(cut) + ": " + out.substr(cut + 1).strip_edges()
	if out == "" and log_missing:
		_record_miss(src, file_ctx)
	if wrap:
		return StringName(wrap_breaks(out if out != "" else src))
	return StringName(out)


func _exact(src: String, ctx: String) -> String:
	if ctx == "":
		var v: Variant = exact_default.get(src)
		if v != null:
			return v
		return String(exact_ctx.get("script\u0004" + src, ""))
	var w: Variant = exact_ctx.get(ctx + "\u0004" + src)
	if w != null:
		return w
	if ctx.begins_with("scripts/"):
		w = exact_ctx.get("script\u0004" + src)
		if w != null:
			return w
	return String(exact_default.get(src, ""))


## 遊戲常把詞句 to_lower()、capitalize() 或句首大寫後再畫：原大小寫翻不到時整串轉大寫再試一次
## （建置時每條譯文都有大寫別名，capitalize 拆開的連字號／數字也存成大寫鍵）。轉大寫那一趟不能吐出
## 遊戲沒顯示過的大寫英文，所以 $tN 組翻不到又含英文單字時整條樣板不套（scripts/patterns.py PatternSet.resolve 同步）。
func _translate_any_case(src: String, ctx: String, depth: int) -> String:
	var out := _translate_text(src, ctx, depth)
	if out != "" or _upper or ctx == CHAT_CTX:
		return out
	var up := src.to_upper()
	if up == src:
		return ""
	_upper = true
	out = _translate_text(up, ctx, depth)
	_upper = false
	return out


## 回傳譯文；沒有譯文回傳 ""。樣板 replace 裡的 $tN 表示第 N 組再翻一次（翻不到就用原文），
## $TN 也是再翻一次，但翻不到就整條樣板不套、改試下一條（scripts/patterns.py expand 同步）。
## 含 U+200B，或含中文而沒有英文單字時不試樣板（scripts/patterns.py skip_patterns 同步）：中文玩家名＋英文模板照試。
func _translate_text(src: String, ctx: String, depth: int, segment := false) -> String:
	var hit := _exact(src, ctx)
	# 每層先查原大小寫：有 130 組 msgid 只差大小寫而譯文不同（Winter 冬季、WINTER 寒冬）。
	if hit == "" and ctx != CHAT_CTX:
		var up := src.to_upper()
		if up != src:
			hit = _exact(up, ctx)
	if hit != "" or depth > 2 or patterns.is_empty():
		return hit
	if src.contains("\u200b") or (_cjk_rx.search(src) != null and _word_rx.search(src) == null):
		return hit
	# 先讓外層 battle time 樣板取出戰果列；分欄不算樣板巢狀，保留 SQUAD n 的查表深度。
	if depth <= 1 and src.ends_with(" left") and src.contains(" left       "):
		var teams := src.split("       ")
		for i in teams.size():
			var line := _translate_text(teams[i], ctx, depth)
			if line != "":
				teams[i] = line
		return "       ".join(teams)
	# 先拼可完整翻譯的句子，避免「%s at %s. %s」等短樣板吞下整段教學。
	if depth <= 1 and not src.contains("\n") and src.contains(" "):
		var parts := _translate_sentences(src, ctx)
		if parts != "":
			return parts
	# 候選＝字串裡英文單字索引到的樣板＋沒有 key 的樣板，依清單順序試（scripts/patterns.py PatternSet 同步）
	var idx: Dictionary = {}
	for k in _pat_rest:
		idx[k] = true
	for wm in _word_rx.search_all(src):
		var cands: Variant = _pat_by_key.get(wm.get_string())
		if cands != null:
			for k in cands:
				idx[k] = true
	var order: Array = idx.keys()
	order.sort()
	for k in order:
		var out := _apply_pattern(patterns[k], src, ctx, depth, segment)
		if out != "":
			return out
	# 只有完整樣板全都沒中才拆欄，否則個別短詞會蓋掉整句的意思。
	if depth <= 1 and src.contains(" · "):
		const sep := " · "
		var fields := src.split(sep)
		var changed := false
		for i in fields.size():
			var part := fields[i].strip_edges()
			var val := _translate_text(part, ctx, depth + 1) if part != "" else ""
			if val != "":
				fields[i] = fields[i].replace(part, val)
				changed = true
			elif part.length() > 1 and _word_rx.search(part) != null:
				changed = false
				break
		if changed:
			return sep.join(fields)
	if depth == 0 and not _upper and src.contains("\n"):
		return _translate_lines(src, ctx)
	return ""


## 長段落由幾段各自有譯文的句子拼成（字串串接中間夾三元運算、%s%s 接兩句）：在句尾標點後的空白切開，
## 優先接在已翻好的前段後，至少兩段都有譯文才回傳；段尾空白查不到時去掉再查、譯文後補回（scripts/patterns.py 同步）。
func _translate_sentences(src: String, ctx: String) -> String:
	var cuts: Array[int] = [0]
	for m in _seg_rx.search_all(src):
		cuts.append(m.get_end())
	if cuts[-1] != src.length():
		cuts.append(src.length())
	if cuts.size() < 3:
		return ""
	var best: Dictionary = {0: ""}
	for j in range(1, cuts.size()):
		for i in range(j - 1, -1, -1):
			if not best.has(i) or (i == 0 and j == cuts.size() - 1):
				continue
			var seg := src.substr(cuts[i], cuts[j] - cuts[i])
			var t := _translate_text(seg, ctx, 2, true)
			var core := seg.rstrip(" \t\n\r\f\v")
			if t == "" and core != seg:
				t = _translate_text(core, ctx, 2, true)
				if t != "":
					t += seg.substr(core.length())
			# msgid 以兩格空白開頭（"  %s has no key now."）時，句間空白被切在前一段尾：借回來查，前一段就去掉段尾空白。
			# 單一空白開頭的多半是整句模板的後半（" An open seat …"），交給後面的整句樣板。
			var k := cuts[i]
			while t == "" and k > 0 and " \t\n\r\f\v".contains(src[k - 1]):
				k -= 1
			var borrowed := false
			if t == "" and k < cuts[i] - 1:
				t = _translate_text(src.substr(k, cuts[i] - k) + core, ctx, 2, true)
				borrowed = t != ""
				if borrowed:
					t += seg.substr(core.length())
			if t != "":
				best[j] = (String(best[i]).rstrip(" \t\n\r\f\v") if borrowed else String(best[i])) + t
				break
	return best.get(cuts.size() - 1, "")


## 多行文字（HUD 逐行拼出的 RichText）整段查不到時逐行查；拼接用的原字串多半帶結尾換行，先帶 \n 查。
## 至少一行有譯文才回傳，翻不到的行保留原文並記成漏翻（scripts/patterns.py PatternSet.resolve 同步）。
func _translate_lines(src: String, ctx: String) -> String:
	var lines := src.split("\n")
	var missed: PackedStringArray = []
	for i in lines.size():
		var ln := lines[i]
		if ln == "":
			continue
		var t := _translate_text(ln + "\n", ctx, 1).trim_suffix("\n")
		if t == "":
			t = _translate_any_case(ln, ctx, 1)
		if t != "":
			lines[i] = t
		else:
			missed.append(ln)
	if missed.size() == lines.size() - lines.count(""):
		return ""
	if log_missing:
		for ln in missed:
			_record_miss(ln, ctx)
	return "\n".join(lines)


func _apply_pattern(pat: Dictionary, src: String, ctx: String, depth: int, segment: bool) -> String:
	var pref: String = pat["prefix"]
	if pref != "" and not src.begins_with(pref):
		return ""
	var cont: String = pat["contains"]
	if cont != "" and not src.contains(cont):
		return ""
	var m: RegExMatch = (pat["regex"] as RegEx).search(src)
	if m == null:
		return ""
	var out: String = pat["replace"]
	for i in range(m.get_group_count(), 0, -1):
		var grp := m.get_string(i)
		var tk := "$t%d" % i
		if out.contains(tk):
			var t := _translate_any_case(grp, ctx, depth + 1)
			# 試切段落時，不能把未譯的英文當成成功的斷點；轉大寫那一趟也不能留下轉大寫的英文（W、F1 等按鍵名照留）。
			if t == "" and grp != "" and (segment or _upper) and _word2_rx.search(grp) != null:
				return ""
			if t == "" and log_missing and not _upper:
				_record_miss(grp, ctx)
			out = out.replace(tk, t if t != "" else grp)
		var rk := "$T%d" % i
		if out.contains(rk):
			var r := _translate_any_case(grp, ctx, depth + 1)
			if r == "":
				return ""
			out = out.replace(rk, r)
		out = out.replace("$%d" % i, grp)
	return out


## 在合法斷行點插入 U+200B：英文單字與佔位符不拆、空白黏在前一段、遵守中文避頭尾。
## 換行函式的 split(" ") 已被 patcher 改成 split("\u200b")，所以英文原文也要在空白後斷。
static func wrap_breaks(text: String) -> String:
	var parts := PackedStringArray()
	var i := 0
	var n := text.length()
	while i < n:
		var j := i + 1
		var ch := text[i]
		if WORD_CHARS.contains(ch):
			while j < n and WORD_CHARS.contains(text[j]):
				j += 1
		elif ch == " " or ch == "\t" or ch == "\n":
			while j < n and (text[j] == " " or text[j] == "\t" or text[j] == "\n"):
				j += 1
		var atom := text.substr(i, j - i)
		if parts.is_empty() or NO_START.contains(ch) or ch == " " or ch == "\t" or ch == "\n" \
				or NO_END.contains(parts[parts.size() - 1].right(1)):
			if parts.is_empty():
				parts.append(atom)
			else:
				parts[parts.size() - 1] += atom
		else:
			parts.append(atom)
		i = j
	return "\u200b".join(parts)


func _record_miss(src: String, ctx: String) -> void:
	if src.length() < 2 or _misses.size() >= MAX_MISSES:
		return
	if _skip_rx.search(src) != null or _cjk_rx.search(src) != null:
		return
	var k := ctx + "\t" + src
	_misses[k] = int(_misses.get(k, 0)) + 1


func flush_misses(out_path: String) -> void:
	if _misses.is_empty():
		return
	DirAccess.make_dir_recursive_absolute(out_path.get_base_dir())
	var f := FileAccess.open(out_path, FileAccess.WRITE)
	if f == null:
		return
	f.store_line("count\tctx\ttext")
	for k in _misses:
		var clean := String(k).replace("\n", "\\n")
		f.store_line("%d\t%s" % [int(_misses[k]), clean])
	f.close()
