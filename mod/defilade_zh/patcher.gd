extends RefCounted
## 本機 .gdc token 流修補（顯示端翻譯）與教學字幕 JSON 疊加包快取。
## 遊戲字串常數一條都不換：只在繪製／量測呼叫的文字引數外包 TranslationServer.translate，
## 並在切字函式開頭插入一行翻譯，比較、查表、網路封包、錄影與語音挑選拿到的仍是英文。
## sinks.file_calls 逐檔登記遊戲自己的繪製包裝函式（例：Dossier.words），讓那個檔用自己的 ctx 先翻（一詞多義）。
## 不散布任何改過的遊戲腳本或資源；每次開機比對原檔雜湊，遊戲或譯文更新時自動重建。
## 與 scripts/gdc_const.py 的 patch_gdc_bytes 逐位元一致（比對解壓後的主體）。

const PATCH_FORMAT := 6  # 修補演算法版本；改了演算法就加一，強制重建快取（rules_hash 另含本檔雜湊，忘了加也會重建）
const RESTART_MSG := {
	"zh_TW": "遊戲更新後，中文化有 %d 個腳本修補失敗。請重新啟動遊戲：這幾個腳本會改用原版，其他部分照常顯示中文。",
	"zh_CN": "游戏更新后，中文化有 %d 个脚本修补失败。请重新启动游戏：这几个脚本会改用原版，其他部分照常显示中文。",
}

const VARIANT_NIL := 0
const VARIANT_BOOL := 1
const VARIANT_INT := 2
const VARIANT_FLOAT := 3
const VARIANT_STRING := 4
const VARIANT_STRING_NAME := 21
const VARIANT_NODE_PATH := 22
const HEADER_FLAG_64 := 1

const TK_IDENTIFIER := 2
const TK_CONSTANT := 3
const TK_EQUAL := 28
const TK_FUNC := 60
const TK_BRACKET_OPEN := 73
const TK_BRACKET_CLOSE := 74
const TK_BRACE_OPEN := 75
const TK_BRACE_CLOSE := 76
const TK_PAREN_OPEN := 77
const TK_PAREN_CLOSE := 78
const TK_COMMA := 79
const TK_SEMICOLON := 80
const TK_PERIOD := 81
const TK_COLON := 84


class Gdc:
	var ver := 0
	var ids: Dictionary = {}  # 名稱 -> 第一個索引（含追加）
	var id_cnt := 0
	var const_cnt := 0
	var id_bytes := PackedByteArray()
	var const_bytes := PackedByteArray()
	var space_idxs: Dictionary = {}  # 值為 " " 的 TYPE_STRING 常數索引
	var empty_idx := -1  # 第一個值為 "" 的 TYPE_STRING 常數索引
	var lines := PackedInt32Array()  # [token 索引, 行號] 攤平
	var cols := PackedInt32Array()  # [token 索引, 欄位] 攤平
	var toks := PackedInt32Array()  # [type|0x80|data<<8, 行號] 攤平


static func _mk(ttype: int, data: int = 0) -> int:
	return (ttype & 0x7F) | 0x80 | (data << 8)


static func _is_opener(tt: int) -> bool:
	return tt == TK_PAREN_OPEN or tt == TK_BRACKET_OPEN or tt == TK_BRACE_OPEN


static func _is_closer(tt: int) -> bool:
	return tt == TK_PAREN_CLOSE or tt == TK_BRACKET_CLOSE or tt == TK_BRACE_CLOSE


static func _encode_string_variant(s: String) -> PackedByteArray:
	var utf8 := s.to_utf8_buffer()
	var pad := (4 - (utf8.size() % 4)) % 4
	var out := PackedByteArray()
	out.resize(8 + utf8.size() + pad)
	out.encode_u32(0, VARIANT_STRING)
	out.encode_u32(4, utf8.size())
	for i in utf8.size():
		out[8 + i] = utf8[i]
	return out


static func _encode_identifier(name: String) -> PackedByteArray:
	var out := PackedByteArray()
	out.resize(4 + name.length() * 4)
	out.encode_u32(0, name.length())
	for i in name.length():
		out.encode_u32(4 + i * 4, name.unicode_at(i) ^ 0xB6B6B6B6)
	return out


static func _skip_node_path(body: PackedByteArray, pos: int) -> int:
	if pos + 4 > body.size():
		return -1
	var nc := body.decode_u32(pos)
	pos += 4
	if (nc & 0x80000000) != 0:
		nc = nc & 0x7FFFFFFF
		if pos + 8 > body.size():
			return -1
		var sc := body.decode_u32(pos)
		pos += 8  # subname_count + flags
		for _i in (nc + sc):
			if pos + 4 > body.size():
				return -1
			var sl := body.decode_u32(pos)
			pos += 4
			var pad := (4 - (sl % 4)) % 4
			pos += sl + pad
	else:
		var pad := (4 - (nc % 4)) % 4
		pos += nc + pad
	if pos > body.size():
		return -1
	return pos


## 解析 GDSC v101；格式不符回傳 null（呼叫端安全跳過，絕不損壞位元組碼）。
static func parse_gdc(raw: PackedByteArray) -> Gdc:
	if raw.size() < 12 or raw.slice(0, 4).get_string_from_ascii() != "GDSC" or raw.decode_u32(4) != 101:
		return null
	var dsize := raw.decode_u32(8)
	var body := raw.slice(12).decompress(dsize, FileAccess.COMPRESSION_ZSTD) if dsize > 0 else raw.slice(12)
	if body.size() < 16:
		return null
	var g := Gdc.new()
	g.ver = raw.decode_u32(4)
	g.id_cnt = body.decode_u32(0)
	g.const_cnt = body.decode_u32(4)
	var line_cnt := body.decode_u32(8)
	var tok_cnt := body.decode_u32(12)
	var pos := 16
	for idx in g.id_cnt:
		if pos + 4 > body.size():
			return null
		var n := body.decode_u32(pos)
		pos += 4
		if pos + n * 4 > body.size():
			return null
		if n <= 64:  # 只需要比對短名稱（函式、參數、split 等）
			var s := ""
			for k in n:
				s += char(body.decode_u32(pos + k * 4) ^ 0xB6B6B6B6)
			if not g.ids.has(s):
				g.ids[s] = idx
		pos += n * 4
	var cpos := pos
	for cidx in g.const_cnt:
		if pos + 4 > body.size():
			return null
		var header := body.decode_u32(pos)
		pos += 4
		var vtype := header & 0xFFFF
		var flags := header >> 16
		if vtype == VARIANT_NIL:
			pass
		elif vtype == VARIANT_BOOL:
			pos += 4
		elif vtype == VARIANT_INT or vtype == VARIANT_FLOAT:
			pos += 8 if (flags & HEADER_FLAG_64) != 0 else 4
		elif vtype == VARIANT_STRING or vtype == VARIANT_STRING_NAME:
			if pos + 4 > body.size():
				return null
			var slen := body.decode_u32(pos)
			pos += 4
			if vtype == VARIANT_STRING:
				if slen == 1 and pos < body.size() and body[pos] == 0x20:
					g.space_idxs[cidx] = true
				elif slen == 0 and g.empty_idx < 0:
					g.empty_idx = cidx
			pos += slen + (4 - (slen % 4)) % 4
		elif vtype == VARIANT_NODE_PATH:
			pos = _skip_node_path(body, pos)
			if pos < 0:
				return null
		else:
			push_warning("[Defilade_zh] 略過含未支援常數型別 %d 的腳本" % vtype)
			return null
	if pos > body.size() or body.size() - pos != line_cnt * 16 + tok_cnt * 8:
		return null
	g.id_bytes = body.slice(16, cpos)
	g.const_bytes = body.slice(cpos, pos)
	g.lines = body.slice(pos, pos + line_cnt * 8).to_int32_array()
	g.cols = body.slice(pos + line_cnt * 8, pos + line_cnt * 16).to_int32_array()
	g.toks = body.slice(pos + line_cnt * 16).to_int32_array()
	return g


static func serialize_gdc(g: Gdc) -> PackedByteArray:
	var body := PackedByteArray()
	body.resize(16)
	body.encode_u32(0, g.id_cnt)
	body.encode_u32(4, g.const_cnt)
	body.encode_u32(8, g.lines.size() / 2)
	body.encode_u32(12, g.toks.size() / 2)
	body.append_array(g.id_bytes)
	body.append_array(g.const_bytes)
	body.append_array(g.lines.to_byte_array())
	body.append_array(g.cols.to_byte_array())
	body.append_array(g.toks.to_byte_array())
	var out := PackedByteArray()
	out.resize(12)
	out[0] = 0x47; out[1] = 0x44; out[2] = 0x53; out[3] = 0x43  # GDSC
	out.encode_u32(4, g.ver)
	out.encode_u32(8, body.size())
	out.append_array(body.compress(FileAccess.COMPRESSION_ZSTD))
	return out


static func _ident(g: Gdc, name: String) -> int:
	if g.ids.has(name):
		return g.ids[name]
	g.ids[name] = g.id_cnt
	g.id_bytes.append_array(_encode_identifier(name))
	g.id_cnt += 1
	return g.id_cnt - 1


static func _const(g: Gdc, text: String) -> int:
	g.const_bytes.append_array(_encode_string_variant(text))
	g.const_cnt += 1
	return g.const_cnt - 1


static func _match_close(toks: PackedInt32Array, open_idx: int) -> int:
	var depth := 0
	for i in range(open_idx, toks.size() / 2):
		var tt := toks[i * 2] & 0x7F
		if _is_opener(tt):
			depth += 1
		elif _is_closer(tt):
			depth -= 1
			if depth == 0:
				return i
	return -1


## 具名函式（func 後接識別字）的 token 範圍，攤平成 [func, 結束, …]：到下一個欄位不大於 func 那行的行首 token 為止。
static func _func_ranges(g: Gdc, fn_ids: Dictionary) -> PackedInt32Array:
	var toks := g.toks
	var n := toks.size() / 2
	var starts := g.cols.size() / 2
	var out := PackedInt32Array()
	for i in range(n - 1):
		if (toks[i * 2] & 0x7F) != TK_FUNC or (toks[i * 2 + 2] & 0x7F) != TK_IDENTIFIER or not fn_ids.has(toks[i * 2 + 2] >> 8):
			continue
		var k := -1
		for j in starts:
			if g.cols[j * 2] > i:
				break
			k = j
		var c0 := g.cols[k * 2 + 1] if k >= 0 else 1
		var end := n
		for j in range(k + 1, starts):
			if g.cols[j * 2] > i and g.cols[j * 2 + 1] <= c0:
				end = g.cols[j * 2]
				break
		out.append(i)
		out.append(end)
	return out


## 指定自繪換行函式本體內 split(" ") 的引數改指 "\u200b"、其餘 " " 改指 ""。回傳改了幾個 token。
static func _redirect_wrap_splits(g: Gdc, wrap_funcs: Array) -> int:
	if not g.ids.has("split"):
		return 0
	var split_id: int = g.ids["split"]
	var target: Dictionary = {}
	for fn in wrap_funcs:
		if g.ids.has(String(fn)):
			target[g.ids[String(fn)]] = true
	if target.is_empty() or g.space_idxs.is_empty():
		return 0
	var toks := g.toks
	var split_toks := PackedInt32Array()
	var join_toks := PackedInt32Array()
	var ranges := _func_ranges(g, target)
	for r in range(0, ranges.size(), 2):
		for i in range(ranges[r], ranges[r + 1]):
			var a := toks[i * 2]
			if (a & 0x7F) != TK_CONSTANT or not g.space_idxs.has(a >> 8):
				continue
			var is_split_arg := (
				i >= 2
				and (toks[i * 2 - 2] & 0x7F) == TK_PAREN_OPEN
				and (toks[i * 2 - 4] & 0x7F) == TK_IDENTIFIER
				and (toks[i * 2 - 4] >> 8) == split_id
			)
			if is_split_arg:
				split_toks.append(i)
			else:
				join_toks.append(i)
	if split_toks.is_empty():
		return 0
	var zws := _const(g, "\u200b")
	var empty := g.empty_idx if g.empty_idx >= 0 else _const(g, "")
	for i in split_toks:
		toks[i * 2] = (toks[i * 2] & 0xFF) | (zws << 8)
	for i in join_toks:
		toks[i * 2] = (toks[i * 2] & 0xFF) | (empty << 8)
	g.toks = toks
	return split_toks.size() + join_toks.size()


## 找出 calls 指定呼叫的文字引數範圍 [起, 迄)，攤平成 [起0, 迄0, 起1, 迄1, …]。引數內含 lambda 就跳過。
static func find_call_spans(g: Gdc, calls: Dictionary) -> PackedInt32Array:
	var want: Dictionary = {}
	for name in calls:
		if g.ids.has(String(name)):
			want[g.ids[String(name)]] = int(calls[name])
	var spans := PackedInt32Array()
	if want.is_empty():
		return spans
	var toks := g.toks
	var n := toks.size() / 2
	for i in range(1, n - 1):
		var a := toks[i * 2]
		if (a & 0x7F) != TK_IDENTIFIER or not want.has(a >> 8):
			continue
		if (toks[i * 2 + 2] & 0x7F) != TK_PAREN_OPEN or (toks[i * 2 - 2] & 0x7F) == TK_FUNC:
			continue
		var close := _match_close(toks, i + 1)
		if close < 0:
			continue
		var k: int = want[a >> 8]
		var arg := 0
		var start := i + 2
		var depth := 0
		var s := -1
		var e := -1
		for j in range(i + 2, close + 1):
			var tt := toks[j * 2] & 0x7F
			if j == close or (depth == 0 and tt == TK_COMMA):
				if arg == k:
					s = start
					e = j
					break
				arg += 1
				start = j + 1
			elif _is_opener(tt):
				depth += 1
			elif _is_closer(tt):
				depth -= 1
		if s < 0 or s >= e:
			continue
		var has_lambda := false
		for j in range(s, e):
			if (toks[j * 2] & 0x7F) == TK_FUNC:
				has_lambda = true
				break
		if has_lambda:
			continue
		# 系統列與玩家原話同為 add_text(text)，只翻前一句是 push_color(HINT_COLOUR) 的系統列及固定標籤。
		if (a >> 8) == g.ids.get("add_text", -1):
			var system: bool = (i >= 6 and (toks[s * 2] & 0x7F) == TK_IDENTIFIER and (toks[s * 2] >> 8) == g.ids.get("text", -1)
				and (toks[i * 2 - 12] & 0x7F) == TK_IDENTIFIER and (toks[i * 2 - 12] >> 8) == g.ids.get("push_color", -1)
				and (toks[i * 2 - 8] & 0x7F) == TK_IDENTIFIER and (toks[i * 2 - 8] >> 8) == g.ids.get("HINT_COLOUR", -1))
			if e != s + 1 or ((toks[s * 2] & 0x7F) != TK_CONSTANT and not system):
				continue
		# 在前線字幕佇列拆出說話者之前譯整句，不能包同檔其他非字串陣列。
		if (a >> 8) == g.ids.get("append", -1) and not (
			i >= 3 and (toks[i * 2 - 2] & 0x7F) == TK_PERIOD and (toks[i * 2 - 4] & 0x7F) == TK_IDENTIFIER
			and (toks[i * 2 - 4] >> 8) == g.ids.get("_news", -1)
		):
			continue
		spans.append(s)
		spans.append(e)
	return spans


## 參數直接在 open_idx 的括號內（前一個 token 是 ( 或 ,），沒標型別或標 String／StringName 才回 true。
## 其他型別（含 := 推斷）掛上翻譯會編譯失敗；與 gdc_const._hook_param_ok 一致。
static func _hook_param_ok(g: Gdc, open_idx: int, close: int, p_id: int) -> bool:
	var toks := g.toks
	var depth := 0
	for j in range(open_idx + 1, close):
		var tt := toks[j * 2] & 0x7F
		if _is_opener(tt):
			depth += 1
		elif _is_closer(tt):
			depth -= 1
		elif depth == 0 and tt == TK_IDENTIFIER and (toks[j * 2] >> 8) == p_id:
			var pt := toks[(j - 1) * 2] & 0x7F
			if pt != TK_PAREN_OPEN and pt != TK_COMMA:
				continue
			if (toks[(j + 1) * 2] & 0x7F) != TK_COLON:
				return true
			var ty := toks[(j + 2) * 2]
			if (ty & 0x7F) != TK_IDENTIFIER or ((ty >> 8) != g.ids.get("String", -2) and (ty >> 8) != g.ids.get("StringName", -2)):
				return false
			var after := toks[(j + 3) * 2] & 0x7F
			return after == TK_COMMA or after == TK_PAREN_CLOSE or after == TK_EQUAL
	return false


## 找函式本體第一個 token。hooks 每項是 [函式名, 參數名, ctx 後綴]；回傳 [[K, 參數識別字索引, 後綴], …]。
static func find_hook_points(g: Gdc, hooks: Array) -> Array:
	var points: Array = []
	var toks := g.toks
	var n := toks.size() / 2
	for h in hooks:
		var fn := String(h[0])
		var param := String(h[1])
		if not g.ids.has(fn) or not g.ids.has(param):
			continue
		var fn_id: int = g.ids[fn]
		var p_id: int = g.ids[param]
		for i in range(n - 2):
			if (toks[i * 2] & 0x7F) != TK_FUNC or (toks[i * 2 + 2] & 0x7F) != TK_IDENTIFIER:
				continue
			if (toks[i * 2 + 2] >> 8) != fn_id or (toks[i * 2 + 4] & 0x7F) != TK_PAREN_OPEN:
				continue
			var close := _match_close(toks, i + 2)
			if close < 0 or not _hook_param_ok(g, i + 2, close, p_id):
				continue
			if h[2] == "#kind" and not _hook_param_ok(g, i + 2, close, g.ids.get("kind", -1)):
				continue
			var colon := -1
			var depth := 0
			for j in range(close + 1, n):
				var tt := toks[j * 2] & 0x7F
				if _is_opener(tt):
					depth += 1
				elif _is_closer(tt):
					depth -= 1
				elif depth == 0 and tt == TK_COLON:
					colon = j
					break
			if colon < 0:
				continue
			points.append([colon + 1, p_id, String(h[2])])
	return points


## 修補單一 .gdc。回傳空陣列表示不需修改或格式不支援（安全跳過）。
## 換行函式的切字重導向只做在 #w 掛鉤找得到的函式：掛鉤對不上（遊戲更新改了參數）時整個函式留原樣。
static func patch_gdc_bytes(raw: PackedByteArray, ctx: String, calls: Dictionary, hooks: Array, wrap_funcs: Array) -> PackedByteArray:
	var g := parse_gdc(raw)
	if g == null:
		return PackedByteArray()
	var wrap_ok: Array = []
	for h in hooks:
		if String(h[2]) == "#w" and wrap_funcs.has(h[0]) and not find_hook_points(g, [h]).is_empty():
			wrap_ok.append(h[0])
	var changed := _redirect_wrap_splits(g, wrap_ok) if not wrap_ok.is_empty() else 0
	var spans := find_call_spans(g, calls) if not calls.is_empty() else PackedInt32Array()
	var points := find_hook_points(g, hooks) if not hooks.is_empty() else []
	if spans.is_empty() and points.is_empty():
		return serialize_gdc(g) if changed > 0 else PackedByteArray()

	var ts := _ident(g, "TranslationServer")
	var tr := _ident(g, "translate")
	var ctx_const := _const(g, ctx)
	var hook_at: Dictionary = {}
	for p in points:
		if p[2] == "#kind":
			hook_at[p[0]] = [p[1], _mk(TK_IDENTIFIER, g.ids["kind"])]
		else:
			hook_at[p[0]] = [p[1], _mk(TK_CONSTANT, _const(g, ctx + String(p[2])) if p[2] != "" else ctx_const)]
	var opens: Dictionary = {}
	var closes: Dictionary = {}
	for i in range(0, spans.size(), 2):
		opens[spans[i]] = int(opens.get(spans[i], 0)) + 1
		closes[spans[i + 1]] = int(closes.get(spans[i + 1], 0)) + 1

	var toks := g.toks
	var n := toks.size() / 2
	var out := PackedInt32Array()
	var newidx := PackedInt32Array()
	newidx.resize(n + 1)
	var wrap_open := PackedInt32Array([_mk(TK_IDENTIFIER, ts), 0, _mk(TK_PERIOD), 0, _mk(TK_IDENTIFIER, tr), 0, _mk(TK_PAREN_OPEN), 0])
	for i in n + 1:
		if closes.has(i):
			var ln := toks[(i - 1) * 2 + 1]
			for _c in int(closes[i]):
				out.append_array(PackedInt32Array([_mk(TK_COMMA), ln, _mk(TK_CONSTANT, ctx_const), ln, _mk(TK_PAREN_CLOSE), ln]))
		newidx[i] = out.size() / 2  # 行首登記落在插入的第一個 token
		if i == n:
			break
		var ln := toks[i * 2 + 1]
		if hook_at.has(i):
			# 與原本第一個敘述同一行、以分號隔開，不新增行表登記
			var p_id: int = hook_at[i][0]
			var context_token: int = hook_at[i][1]
			out.append_array(PackedInt32Array([
				_mk(TK_IDENTIFIER, p_id), ln, _mk(TK_EQUAL), ln,
				_mk(TK_IDENTIFIER, ts), ln, _mk(TK_PERIOD), ln, _mk(TK_IDENTIFIER, tr), ln,
				_mk(TK_PAREN_OPEN), ln, _mk(TK_IDENTIFIER, p_id), ln, _mk(TK_COMMA), ln,
				context_token, ln, _mk(TK_PAREN_CLOSE), ln, _mk(TK_SEMICOLON), ln,
			]))
		for _o in int(opens.get(i, 0)):
			for k in range(1, 8, 2):
				wrap_open[k] = ln
			out.append_array(wrap_open)
		out.append(toks[i * 2])
		out.append(toks[i * 2 + 1])

	g.lines = _remap(g.lines, newidx)
	g.cols = _remap(g.cols, newidx)
	g.toks = out
	return serialize_gdc(g)


static func _remap(tbl: PackedInt32Array, newidx: PackedInt32Array) -> PackedInt32Array:
	for j in range(0, tbl.size(), 2):
		tbl[j] = newidx[tbl[j]]
	return tbl


const CLAUSE_END := "，。、？！；：…—"
const CLAUSE_TAIL := "」』）》】”’"
const SENT_END := "。？！…"
const CLAUSE_MAX := 24   # 沒有標點的長句每幾個字斷一次
const CHUNK_CHARS := 28  # 一段字幕（同時顯示）的字數上限，約一行
const COACH_REL := "Assets/Audio/tutorial_mission/lines.json"
const COACH_SCRIPT := "res://scripts/modes/first_battle_lines.gd"
const COACH_CTX := "scripts/modes/first_battle_lines.gdc"


## 中文字幕切成子句。遊戲的字幕排版在「字」之間加一個空白，所以只在標點後斷，避免句中出現空隙。
static func _clauses(text: String) -> Array[String]:
	var out: Array[String] = []
	var buf := ""
	var n := text.length()
	var i := 0
	while i < n:
		var ch := text[i]
		buf += ch
		i += 1
		var end := CLAUSE_END.contains(ch)
		if end:
			while i < n and (CLAUSE_END.contains(text[i]) or CLAUSE_TAIL.contains(text[i])):
				buf += text[i]
				i += 1
		if end or buf.length() >= CLAUSE_MAX:
			if buf.strip_edges() != "":
				out.append(buf.strip_edges())
			buf = ""
	if buf.strip_edges() != "":
		out.append(buf.strip_edges())
	return out


## 把中文子句攤在英文逐字計時的區間上（依字數比例），並依句末與字數重新分段。
## 回傳 {"words": [{"w","t","d"}], "chunks": [[字索引]]}，格式與遊戲字幕 JSON 相同。
static func cjk_caption(text: String, src_words: Array) -> Dictionary:
	var parts := _clauses(text)
	var words: Array = []
	var chunks: Array = []
	if parts.is_empty() or src_words.is_empty() or not (src_words[0] is Dictionary) or not (src_words[-1] is Dictionary):
		return {"words": words, "chunks": chunks}
	var t0 := float(src_words[0].get("t", 0.0))
	var span := maxf(float(src_words[-1].get("t", t0)) + float(src_words[-1].get("d", 0.3)) - t0, 0.5)
	var total := 0
	for p in parts:
		total += p.length()
	var t := t0
	var cur: Array = []
	var cur_len := 0
	for i in parts.size():
		var p := parts[i]
		var d := span * float(p.length()) / float(total)
		words.append({"w": p, "t": snappedf(t, 0.01), "d": snappedf(maxf(d, 0.08), 0.01)})
		t += d
		if not cur.is_empty() and cur_len + p.length() > CHUNK_CHARS:
			chunks.append(cur)
			cur = []
			cur_len = 0
		cur.append(i)
		cur_len += p.length()
		if SENT_END.contains(p.rstrip(CLAUSE_TAIL).right(1)) and cur_len >= 10:
			chunks.append(cur)
			cur = []
			cur_len = 0
	if not cur.is_empty():
		chunks.append(cur)
	return {"words": words, "chunks": chunks}


## 即時提示不讀 lines.json。只在新的一句出現時換顯示陣列，播放時長、進度及語音代號仍由遊戲掌管。
static func translate_tip(voice: Node, seen: Array, translator: Translation) -> Array:
	var words: Variant = voice.get("words")
	if not (words is Array) or is_same(words, seen):
		return seen
	if words.is_empty() or not String(voice.get("line")).begins_with("TIP") or not (voice.get("chunks") is Array):
		return words
	var parts := PackedStringArray()
	for word in words:
		if not (word is Dictionary) or not (word.get("w") is String):
			return words
		parts.append(word.w)
	var en := " ".join(parts)
	var zh := String(translator.call("_exact", en, COACH_CTX))
	if zh == "" or zh == en:
		return words
	var cap := cjk_caption(zh, words)
	if cap.words.is_empty():
		return words
	voice.set("words", cap.words)
	voice.set("chunks", cap.chunks)
	return cap.words


## 教學影片字幕只用於顯示（逐字亮起），換成中文分段不影響遊戲邏輯。chunks 是字的索引，要一起換。
static func _patch_tutorial_json(orig_text: String, clip_map: Dictionary) -> String:
	var parsed: Variant = JSON.parse_string(orig_text)
	if not (parsed is Dictionary):
		return ""
	var clips: Variant = parsed.get("clips", null)
	if not (clips is Array):
		return ""
	var changed := false
	for clip in clips:
		if not (clip is Dictionary):
			continue
		var fname := String(clip.get("file", ""))
		if not clip_map.has(fname):
			continue
		var orig_words: Variant = clip.get("words", [])
		if not (orig_words is Array):
			continue
		var cap := cjk_caption(String(clip_map[fname]).strip_edges(), orig_words)
		if cap.words.is_empty():
			continue
		clip["words"] = cap.words
		clip["chunks"] = cap.chunks
		changed = true
	if not changed:
		return ""
	return JSON.stringify(parsed)


## 互動教學（first_battle）的教官字幕：沒有 lines.json 時遊戲把英文台詞按空白切字顯示。
## 疊加一份 lines.json：每句換成中文子句，計時沿用英文（有錄音就用錄音的逐字計時，否則用遊戲自己的估算）。
## 新條目沒有 file 欄位，coach_voice 不會當成有錄音；台詞 id 與英文常數都不動。
## lines：遊戲的 LINES（id -> 英文）；base：原有 lines.json（沒有就 {}）；placeholder(英文) 回傳遊戲估算的 {"words","duration"}。
static func coach_lines_json(lines: Dictionary, base: Dictionary, ui: Dictionary, placeholder: Callable, tail: float) -> String:
	var base_lines: Dictionary = base.get("lines", {}) if base.get("lines", {}) is Dictionary else {}
	var out_lines := base_lines.duplicate(true)
	var changed := false
	for id in lines:
		var en := String(lines[id])
		var zh := String(ui.get(COACH_CTX + "\u0004" + en, ui.get("script\u0004" + en, ui.get(en, "")))).strip_edges()
		if zh == "" or zh == en:
			continue
		var e: Dictionary = out_lines.get(id, {}) if out_lines.get(id, {}) is Dictionary else {}
		var src: Array = e.get("words", []) if e.get("words", []) is Array else []
		if src.is_empty():
			var ph: Variant = placeholder.call(en)
			if not (ph is Dictionary) or not (ph.get("words") is Array):
				continue
			src = ph.words
			e = {"duration": float(ph.get("duration", 0.0)) - tail}  # coach_voice 會再加回 TAIL
		var cap := cjk_caption(zh, src)
		if cap.words.is_empty():
			continue
		e["words"] = cap.words
		out_lines[id] = e
		changed = true
	if not changed:
		return ""
	var out := base.duplicate(true)
	out["lines"] = out_lines
	return JSON.stringify(out)


static func _coach_json(ui: Dictionary) -> String:
	if not ResourceLoader.exists(COACH_SCRIPT):
		return ""
	var script: Variant = load(COACH_SCRIPT)
	if not (script is Script):
		return ""
	var consts: Dictionary = (script as Script).get_script_constant_map()
	var has_ph := false
	for m in (script as Script).get_script_method_list():
		has_ph = has_ph or m.get("name", "") == "placeholder_text"
	if not (consts.get("LINES") is Dictionary) or not has_ph:
		return ""
	var base: Variant = {}
	if FileAccess.file_exists("res://" + COACH_REL):
		base = JSON.parse_string(FileAccess.get_file_as_string("res://" + COACH_REL))
	if not (base is Dictionary):
		return ""
	return coach_lines_json(consts.LINES, base, ui, Callable(script, "placeholder_text"), float(consts.get("TAIL", 0.0)))


static func _sha256_bytes(b: PackedByteArray) -> String:
	var h := HashingContext.new()
	h.start(HashingContext.HASH_SHA256)
	h.update(b)
	return h.finish().hex_encode()


static func _gd_key(rel: String) -> String:
	return "res://" + rel.get_basename() + ".gd"  # 遊戲用 .gd 路徑載入（.remap 指到 .gdc），快取鍵是 .gd


static func _write_json(path: String, data: Dictionary) -> bool:
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f == null:
		return false
	f.store_string(JSON.stringify(data))
	var ok := f.get_error() == OK
	f.close()
	return ok


## 掛上疊加包後，用遊戲自己的路徑逐一載入修補過的腳本（主場景緊接著就會載入它們，這裡只是提前）；回傳編不過的清單。
static func _verify_mounted(rels: Array) -> Array:
	var t0 := Time.get_ticks_msec()
	var bad: Array = []
	for rel in rels:
		var s: Variant = load(_gd_key(rel))
		if not (s is GDScript and (s as GDScript).can_instantiate()):
			bad.append(rel)
	print("[Defilade_zh] 腳本自檢 %d 檔，失敗 %d，%d ms" % [rels.size(), bad.size(), Time.get_ticks_msec() - t0])
	return bad


## 正式版教官台詞會連帶載入介面腳本，必須等腳本疊加包掛載後才讀。
static func _mount_coach(path: String, ui: Dictionary) -> bool:
	var data := _coach_json(ui).to_utf8_buffer()
	if data.is_empty():
		return true
	var zr := ZIPReader.new()
	if FileAccess.file_exists(path) and zr.open(path) == OK:
		var same := zr.read_file(COACH_REL) == data
		zr.close()
		if same:
			return ProjectSettings.load_resource_pack(path, true)
	var tmp := ProjectSettings.globalize_path("%s.%d.tmp" % [path, OS.get_process_id()])
	var zp := ZIPPacker.new()
	if zp.open(tmp) != OK:
		return false
	var ok := zp.start_file(COACH_REL) == OK
	if ok:
		ok = zp.write_file(data) == OK
		ok = zp.close_file() == OK and ok
	ok = zp.close() == OK and ok
	if not ok or DirAccess.rename_absolute(tmp, ProjectSettings.globalize_path(path)) != OK:
		DirAccess.remove_absolute(tmp)
		return false
	return ProjectSettings.load_resource_pack(path, true)


static func ensure_and_mount(lang: String, messages_path: String) -> bool:
	if not FileAccess.file_exists(messages_path):
		return false
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(messages_path))
	if not (parsed is Dictionary):
		return false
	var cache_dir := "user://defilade_zh"
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(cache_dir))
	if not _mount_scripts(cache_dir, lang, messages_path, parsed):
		return false
	var ui: Dictionary = parsed.get("ui", {}) if parsed.get("ui", {}) is Dictionary else {}
	if not _mount_coach("%s/coach_%s.zip" % [cache_dir, lang], ui):
		push_warning("[Defilade_zh] 掛載教官字幕失敗")
		return false
	return true


static func _mount_scripts(cache_dir: String, lang: String, messages_path: String, parsed: Dictionary) -> bool:
	var sinks: Dictionary = parsed.get("sinks", {}) if parsed.get("sinks", {}) is Dictionary else {}
	var calls: Dictionary = sinks.get("calls", {}) if sinks.get("calls", {}) is Dictionary else {}
	var file_calls: Dictionary = sinks.get("file_calls", {}) if sinks.get("file_calls", {}) is Dictionary else {}
	var hooks_map: Dictionary = sinks.get("hooks", {}) if sinks.get("hooks", {}) is Dictionary else {}
	var files: Array = sinks.get("files", []) if sinks.get("files", []) is Array else []
	var tut_clips: Dictionary = parsed.get("tutorial_clips", {}) if parsed.get("tutorial_clips", {}) is Dictionary else {}
	if files.is_empty() and tut_clips.is_empty():
		return true

	var zip_path := "%s/overlay_%s.zip" % [cache_dir, lang]
	var manifest_path := "%s/overlay_%s.json" % [cache_dir, lang]
	# 教官台詞另包，不必為了改譯文重建腳本。
	var self_path := messages_path.get_base_dir().path_join("patcher.gd")
	var self_hash := _sha256_bytes(FileAccess.get_file_as_bytes(self_path)) if FileAccess.file_exists(self_path) else ""
	var rules_hash := _sha256_bytes(("%d\n%s\n%s\n%s" % [PATCH_FORMAT, self_hash, JSON.stringify(sinks), JSON.stringify(tut_clips)]).to_utf8_buffer())

	var current_hashes: Dictionary = {}
	var orig: Dictionary = {}  # rel -> 原版位元組（重建與自檢退回用）
	for rel in files:
		var res_path := "res://" + String(rel)
		if FileAccess.file_exists(res_path):
			var b := FileAccess.get_file_as_bytes(res_path)
			orig[String(rel)] = b
			current_hashes[String(rel)] = _sha256_bytes(b)
	var tut_rel := "Assets/Audio/tutorial/tutorial.json"
	if not tut_clips.is_empty() and FileAccess.file_exists("res://" + tut_rel):
		current_hashes[tut_rel] = _sha256_bytes(FileAccess.get_file_as_bytes("res://" + tut_rel))

	# excluded：這組規則與原檔下修補後編不過的檔。zip 裡還有它們就表示排除還沒生效，要重建。
	var manifest: Dictionary = {}
	var excluded: Array = []
	var in_zip := PackedStringArray()
	var need_rebuild := true
	if FileAccess.file_exists(zip_path) and FileAccess.file_exists(manifest_path):
		var old_m: Variant = JSON.parse_string(FileAccess.get_file_as_string(manifest_path))
		if old_m is Dictionary and old_m.get("rules_sha256", "") == rules_hash and old_m.get("files", {}) == current_hashes:
			manifest = old_m
			excluded = old_m.get("excluded", []) if old_m.get("excluded", []) is Array else []
			var zr := ZIPReader.new()
			if zr.open(zip_path) == OK:
				in_zip = zr.get_files()
				zr.close()
				need_rebuild = in_zip.is_empty() or excluded.any(func(r: Variant) -> bool: return in_zip.has(String(r)))

	if need_rebuild:
		in_zip = PackedStringArray()
		var tmp_zip := "%s.%d.tmp" % [zip_path, OS.get_process_id()]
		var zp := ZIPPacker.new()
		if zp.open(tmp_zip) != OK:
			push_warning("[Defilade_zh] 無法建立疊加包: " + tmp_zip)
			return false
		for rel in files:
			if not orig.has(String(rel)) or excluded.has(rel):
				continue
			var hooks: Array = hooks_map.get(rel, []) if hooks_map.get(rel, []) is Array else []
			var wrap_funcs: Array = []
			for h in hooks:
				if String(h[2]) == "#w":
					wrap_funcs.append(String(h[0]))
			var own: Variant = file_calls.get(rel, {})
			var patched := patch_gdc_bytes(orig[String(rel)], String(rel), calls.merged(own, true) if own is Dictionary else calls, hooks, wrap_funcs)
			if not patched.is_empty():
				zp.start_file(String(rel))
				zp.write_file(patched)
				zp.close_file()
				in_zip.append(String(rel))

		if not tut_clips.is_empty() and current_hashes.has(tut_rel):
			var orig_tut := FileAccess.get_file_as_string("res://" + tut_rel)
			var out_tut := _patch_tutorial_json(orig_tut, tut_clips)
			if out_tut != "":
				zp.start_file(tut_rel)
				zp.write_file(out_tut.to_utf8_buffer())
				zp.close_file()
				in_zip.append(tut_rel)

		zp.close()

		if in_zip.is_empty():
			DirAccess.remove_absolute(ProjectSettings.globalize_path(tmp_zip))
			return true

		var abs_tmp := ProjectSettings.globalize_path(tmp_zip)
		var abs_zip := ProjectSettings.globalize_path(zip_path)
		if DirAccess.rename_absolute(abs_tmp, abs_zip) != OK:
			# 舊包可能被另一個遊戲行程開著：這次不掛（舊包可能是舊演算法），也不寫 manifest，下次開機重建
			DirAccess.remove_absolute(abs_tmp)
			push_warning("[Defilade_zh] 無法更新疊加包（可能被其他行程使用）: " + abs_zip)
			return false
		manifest = {
			"lang": lang,
			"rules_sha256": rules_hash,
			"files": current_hashes,
			"patched": in_zip.size(),
			"excluded": excluded,
		}
		_write_json(manifest_path, manifest)

	if not FileAccess.file_exists(zip_path):
		return true
	# 掛載前已在快取裡的腳本是遊戲先用原版載入的，本來就沒修補，不必驗
	var pending: Array = []
	var cached: Array = []
	for rel in in_zip:
		if rel.ends_with(".gdc"):
			if ResourceLoader.has_cached(_gd_key(rel)):
				cached.append(rel)
			else:
				pending.append(rel)
	if not cached.is_empty():
		push_warning("[Defilade_zh] 已先載入略過 %d 檔：%s" % [cached.size(), ", ".join(PackedStringArray(cached))])
	if not ProjectSettings.load_resource_pack(zip_path, true):
		push_warning("[Defilade_zh] 掛載疊加包失敗: " + zip_path)
		return false
	var bad := _verify_mounted(pending)
	if bad.is_empty():
		return true
	# 同一條編譯鏈上引用壞檔的腳本雖然 valid，static 初值都沒跑（引擎不補跑，就地重編實測會當掉）：
	# 這次開機已經壞了，記下排除清單後結束，請玩家重開；下次開機重建時不修補這些檔
	push_warning("[Defilade_zh] 修補後無法編譯，下次開機改用原版: " + ", ".join(PackedStringArray(bad)))
	manifest["excluded"] = excluded + bad
	if not _write_json(manifest_path, manifest):
		push_warning("[Defilade_zh] 無法寫入 " + manifest_path)
		return false
	if DisplayServer.get_name() != "headless":
		OS.alert(RESTART_MSG.get(lang, RESTART_MSG["zh_TW"]) % bad.size(), "Defilade_zh")
	OS.kill(OS.get_process_id())  # 不用 quit()：quit 前主場景的 _ready 還會在壞掉的 static 上跑一次
	return false
