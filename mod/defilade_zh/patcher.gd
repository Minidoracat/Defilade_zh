extends RefCounted
## 本機 .gdc 常數表精準改寫、自繪 CJK 斷行修補與資料 JSON 疊加包快取。
## 不散布任何改過的遊戲腳本或資源；每次開機比對原檔雜湊，遊戲更新時自動重建。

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
const TK_FUNC := 60
const TK_PAREN_OPEN := 77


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


## 精準解析 Godot 4.x GDScriptTokenizerBuffer (GDSC) 常數表並只替換 TYPE_STRING 項目，
## 並可對指定自繪換行函式將 split(" ") 重導向為 split("\u200b") 與 "" 串接。
## 回傳 PackedByteArray（空陣列表示無需變更或格式不支援而安全跳過）。
static func patch_gdc_bytes(
	raw: PackedByteArray,
	replacements: Dictionary,
	wrap_funcs: Array = []
) -> PackedByteArray:
	if raw.size() < 12 or (replacements.is_empty() and wrap_funcs.is_empty()):
		return PackedByteArray()
	if raw.slice(0, 4).get_string_from_ascii() != "GDSC":
		return PackedByteArray()
	var ver := raw.decode_u32(4)
	var dsize := raw.decode_u32(8)
	var body := raw.slice(12).decompress(dsize, FileAccess.COMPRESSION_ZSTD) if dsize > 0 else raw.slice(12)
	if body.size() < 16:
		return PackedByteArray()

	var id_cnt := body.decode_u32(0)
	var const_cnt := body.decode_u32(4)
	var line_cnt := body.decode_u32(8)
	var tok_cnt := body.decode_u32(12)
	var pos := 16

	# 解析 identifiers（僅當需要 wrap_funcs 時才還原字元，否則快速略過）
	var need_ids := not wrap_funcs.is_empty() and ver == 101
	var split_id := -1
	var target_fn_ids: Dictionary = {}
	var wanted_fn_set: Dictionary = {}
	if need_ids:
		for fn in wrap_funcs:
			wanted_fn_set[String(fn)] = true

	for idx in id_cnt:
		if pos + 4 > body.size():
			return PackedByteArray()
		var id_len := body.decode_u32(pos)
		pos += 4
		var end_pos := pos + id_len * 4
		if end_pos > body.size():
			return PackedByteArray()
		if need_ids and id_len <= 32:
			var buf := PackedByteArray()
			buf.resize(id_len)
			var ascii_ok := true
			for k in id_len:
				var ch := body.decode_u32(pos + k * 4) ^ 0xB6B6B6B6
				if ch > 0x7F:
					ascii_ok = false
					break
				buf[k] = ch
			if ascii_ok:
				var name := buf.get_string_from_ascii()
				if name == "split":
					split_id = idx
				if wanted_fn_set.has(name):
					target_fn_ids[idx] = true
		pos = end_pos

	var new_consts := PackedByteArray()
	var const_start := pos
	var changed := false
	var space_idxs: Dictionary = {}
	var empty_idx := -1

	for cidx in const_cnt:
		if pos + 4 > body.size():
			return PackedByteArray()
		var item_start := pos
		var header := body.decode_u32(pos)
		pos += 4
		var vtype := header & 0xFFFF
		var flags := header >> 16

		if vtype == VARIANT_NIL:
			new_consts.append_array(body.slice(item_start, pos))
		elif vtype == VARIANT_BOOL:
			pos += 4
			new_consts.append_array(body.slice(item_start, pos))
		elif vtype == VARIANT_INT or vtype == VARIANT_FLOAT:
			pos += 8 if (flags & HEADER_FLAG_64) != 0 else 4
			new_consts.append_array(body.slice(item_start, pos))
		elif vtype == VARIANT_STRING or vtype == VARIANT_STRING_NAME:
			if pos + 4 > body.size():
				return PackedByteArray()
			var slen := body.decode_u32(pos)
			pos += 4
			var pad := (4 - (slen % 4)) % 4
			if pos + slen + pad > body.size():
				return PackedByteArray()
			if vtype == VARIANT_STRING:
				var text := body.slice(pos, pos + slen).get_string_from_utf8()
				if text == " ":
					space_idxs[cidx] = true
				elif text == "" and empty_idx == -1:
					empty_idx = cidx
				if replacements.has(text):
					var dst := String(replacements[text])
					if dst != "" and dst != text:
						new_consts.append_array(_encode_string_variant(dst))
						changed = true
					else:
						new_consts.append_array(body.slice(item_start, pos + slen + pad))
				else:
					new_consts.append_array(body.slice(item_start, pos + slen + pad))
			else:
				# STRING_NAME（如 &"mode_row"）絕不改寫
				new_consts.append_array(body.slice(item_start, pos + slen + pad))
			pos += slen + pad
		elif vtype == VARIANT_NODE_PATH:
			var np_end := _skip_node_path(body, pos)
			if np_end < 0:
				return PackedByteArray()
			new_consts.append_array(body.slice(item_start, np_end))
			pos = np_end
		else:
			# 遇到未知常數型別時安全跳過此腳本，絕不損壞位元組碼
			push_warning("[Defilade_zh] 略過含未支援常數型別 %d 的腳本" % vtype)
			return PackedByteArray()

	var tail := body.slice(pos)
	var new_const_cnt := const_cnt

	# 選擇性修補自繪換行函式（僅限 v101 且 token 區段精準為 8 bytes/token）
	if need_ids and split_id >= 0 and not target_fn_ids.is_empty() and not space_idxs.is_empty():
		var expected_tail := line_cnt * 16 + tok_cnt * 8
		if tail.size() == expected_tail:
			var tok_base := line_cnt * 16
			var split_toks: Array[int] = []
			var join_toks: Array[int] = []
			var in_target := false
			for i in tok_cnt:
				var a := tail.decode_u32(tok_base + i * 8)
				var ttype := a & 0x7F
				var tdata := a >> 8
				if ttype == TK_FUNC:
					in_target = false
					if i + 1 < tok_cnt:
						var na := tail.decode_u32(tok_base + (i + 1) * 8)
						if (na & 0x7F) == TK_IDENTIFIER and target_fn_ids.has(na >> 8):
							in_target = true
					continue
				if not in_target:
					continue
				if ttype == TK_CONSTANT and space_idxs.has(tdata):
					var is_split_arg := false
					if i >= 2:
						var a1 := tail.decode_u32(tok_base + (i - 1) * 8)
						var a2 := tail.decode_u32(tok_base + (i - 2) * 8)
						if (a1 & 0x7F) == TK_PAREN_OPEN and (a2 & 0x7F) == TK_IDENTIFIER and (a2 >> 8) == split_id:
							is_split_arg = true
					if is_split_arg:
						split_toks.append(i)
					else:
						join_toks.append(i)

			if not split_toks.is_empty():
				var zws_idx := new_const_cnt
				new_consts.append_array(_encode_string_variant("\u200b"))
				new_const_cnt += 1
				if empty_idx == -1:
					empty_idx = new_const_cnt
					new_consts.append_array(_encode_string_variant(""))
					new_const_cnt += 1
				for ti in split_toks:
					var off := tok_base + ti * 8
					var orig_a := tail.decode_u32(off)
					tail.encode_u32(off, (orig_a & 0xFF) | (zws_idx << 8))
					changed = true
				for ti in join_toks:
					var off := tok_base + ti * 8
					var orig_a := tail.decode_u32(off)
					tail.encode_u32(off, (orig_a & 0xFF) | (empty_idx << 8))
					changed = true

	if not changed:
		return PackedByteArray()

	var prefix := body.slice(0, const_start)
	prefix.encode_u32(4, new_const_cnt)
	var new_body := PackedByteArray()
	new_body.append_array(prefix)
	new_body.append_array(new_consts)
	new_body.append_array(tail)

	var out := PackedByteArray()
	out.resize(12)
	out[0] = 0x47; out[1] = 0x44; out[2] = 0x53; out[3] = 0x43  # GDSC
	out.encode_u32(4, ver)
	out.encode_u32(8, new_body.size())
	out.append_array(new_body.compress(FileAccess.COMPRESSION_ZSTD))
	return out


static func _patch_campaign_json(orig_text: String, name_map: Dictionary) -> String:
	var parsed: Variant = JSON.parse_string(orig_text)
	if not (parsed is Dictionary):
		return ""
	var defs: Variant = parsed.get("defs", null)
	if not (defs is Array):
		return ""
	var changed := false
	for item in defs:
		if item is Dictionary and item.has("name"):
			var en := String(item["name"])
			if name_map.has(en):
				var tr := String(name_map[en])
				if tr != "" and tr != en:
					item["name"] = tr
					changed = true
	if not changed:
		return ""
	return JSON.stringify(parsed)


static func _split_cjk_chunks(text: String, max_chunk: int = 3) -> Array[String]:
	var chunks: Array[String] = []
	var buf := ""
	var punc := "，。、？！；：」』）》】.,?!:;"
	for i in text.length():
		var ch := text.substr(i, 1)
		if ch == " ":
			if buf != "":
				chunks.append(buf)
				buf = ""
			continue
		buf += ch
		if punc.contains(ch) or buf.length() >= max_chunk:
			chunks.append(buf)
			buf = ""
	if buf != "":
		chunks.append(buf)
	return chunks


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
		var tr := String(clip_map[fname]).strip_edges()
		if tr == "":
			continue
		var orig_words: Variant = clip.get("words", [])
		if not (orig_words is Array) or orig_words.is_empty():
			continue
		var t_start := float(orig_words[0].get("t", 0.0))
		var last_w: Dictionary = orig_words[orig_words.size() - 1]
		var t_end := float(last_w.get("t", t_start)) + maxf(float(last_w.get("d", 0.3)), 0.1)
		var total_d := maxf(t_end - t_start, 0.5)
		var chunks := _split_cjk_chunks(tr, 3)
		if chunks.is_empty():
			continue
		var total_len := 0
		for c in chunks:
			total_len += maxi(c.length(), 1)
		var new_words: Array = []
		var cur_t := t_start
		for c in chunks:
			var dur := total_d * float(maxi(c.length(), 1)) / float(total_len)
			new_words.append({"w": c, "t": snappedf(cur_t, 0.01), "d": snappedf(maxf(dur, 0.08), 0.01)})
			cur_t += dur
		clip["words"] = new_words
		changed = true
	if not changed:
		return ""
	return JSON.stringify(parsed)


static func _sha256_bytes(b: PackedByteArray) -> String:
	var h := HashingContext.new()
	h.start(HashingContext.HASH_SHA256)
	h.update(b)
	return h.finish().hex_encode()


static func ensure_and_mount(lang: String, messages_path: String) -> bool:
	if not FileAccess.file_exists(messages_path):
		return false
	var msg_bytes := FileAccess.get_file_as_bytes(messages_path)
	var parsed: Variant = JSON.parse_string(msg_bytes.get_string_from_utf8())
	if not (parsed is Dictionary):
		return false
	var scripts_map: Dictionary = parsed.get("scripts", {}) if parsed.get("scripts", {}) is Dictionary else {}
	var wrap_map: Dictionary = parsed.get("wrap_funcs", {}) if parsed.get("wrap_funcs", {}) is Dictionary else {}
	var json_names: Dictionary = parsed.get("json_names", {}) if parsed.get("json_names", {}) is Dictionary else {}
	var tut_clips: Dictionary = parsed.get("tutorial_clips", {}) if parsed.get("tutorial_clips", {}) is Dictionary else {}

	if scripts_map.is_empty() and wrap_map.is_empty() and json_names.is_empty() and tut_clips.is_empty():
		return true

	var cache_dir := "user://defilade_zh"
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(cache_dir))
	var zip_path := "%s/overlay_%s.zip" % [cache_dir, lang]
	var manifest_path := "%s/overlay_%s.json" % [cache_dir, lang]
	var msg_hash := _sha256_bytes(msg_bytes)

	var target_gdcs: Dictionary = {}
	for rel in scripts_map:
		target_gdcs[String(rel)] = true
	for rel in wrap_map:
		target_gdcs[String(rel)] = true

	var current_hashes: Dictionary = {}
	for rel in target_gdcs:
		var res_path := "res://" + String(rel)
		if FileAccess.file_exists(res_path):
			current_hashes[String(rel)] = _sha256_bytes(FileAccess.get_file_as_bytes(res_path))
	for rel in json_names:
		var res_path := "res://" + String(rel)
		if FileAccess.file_exists(res_path):
			current_hashes[String(rel)] = _sha256_bytes(FileAccess.get_file_as_bytes(res_path))
	var tut_rel := "Assets/Audio/tutorial/tutorial.json"
	if not tut_clips.is_empty() and FileAccess.file_exists("res://" + tut_rel):
		current_hashes[tut_rel] = _sha256_bytes(FileAccess.get_file_as_bytes("res://" + tut_rel))

	var need_rebuild := true
	if FileAccess.file_exists(zip_path) and FileAccess.file_exists(manifest_path):
		var old_m: Variant = JSON.parse_string(FileAccess.get_file_as_string(manifest_path))
		if old_m is Dictionary and old_m.get("msg_sha256", "") == msg_hash and old_m.get("files", {}) == current_hashes:
			var zr := ZIPReader.new()
			if zr.open(zip_path) == OK:
				need_rebuild = zr.get_files().is_empty()
				zr.close()

	if need_rebuild:
		var tmp_zip := "%s.%d.tmp" % [zip_path, OS.get_process_id()]
		var zp := ZIPPacker.new()
		if zp.open(tmp_zip) != OK:
			push_warning("[Defilade_zh] 無法建立疊加包: " + tmp_zip)
			return false
		var patched_count := 0
		for rel in target_gdcs:
			if not current_hashes.has(rel):
				continue
			var repls: Dictionary = scripts_map.get(rel, {}) if scripts_map.get(rel, {}) is Dictionary else {}
			var wfns: Array = wrap_map.get(rel, []) if wrap_map.get(rel, []) is Array else []
			var orig := FileAccess.get_file_as_bytes("res://" + String(rel))
			var patched := patch_gdc_bytes(orig, repls, wfns)
			if not patched.is_empty():
				zp.start_file(String(rel))
				zp.write_file(patched)
				zp.close_file()
				patched_count += 1

		for rel in json_names:
			if not current_hashes.has(rel):
				continue
			var nmap: Variant = json_names[rel]
			if not (nmap is Dictionary) or nmap.is_empty():
				continue
			var orig_txt := FileAccess.get_file_as_string("res://" + String(rel))
			var out_txt := _patch_campaign_json(orig_txt, nmap)
			if out_txt != "":
				zp.start_file(String(rel))
				zp.write_file(out_txt.to_utf8_buffer())
				zp.close_file()
				patched_count += 1

		if not tut_clips.is_empty() and current_hashes.has(tut_rel):
			var orig_tut := FileAccess.get_file_as_string("res://" + tut_rel)
			var out_tut := _patch_tutorial_json(orig_tut, tut_clips)
			if out_tut != "":
				zp.start_file(tut_rel)
				zp.write_file(out_tut.to_utf8_buffer())
				zp.close_file()
				patched_count += 1

		zp.close()

		if patched_count == 0:
			DirAccess.remove_absolute(ProjectSettings.globalize_path(tmp_zip))
			return true

		var abs_tmp := ProjectSettings.globalize_path(tmp_zip)
		var abs_zip := ProjectSettings.globalize_path(zip_path)
		if DirAccess.rename_absolute(abs_tmp, abs_zip) != OK:
			DirAccess.remove_absolute(abs_tmp)
		var mf := FileAccess.open(manifest_path, FileAccess.WRITE)
		if mf != null:
			mf.store_string(JSON.stringify({
				"lang": lang,
				"msg_sha256": msg_hash,
				"files": current_hashes,
				"patched": patched_count,
			}))
			mf.close()

	if not FileAccess.file_exists(zip_path):
		return true
	var ok := ProjectSettings.load_resource_pack(zip_path, true)
	if not ok:
		push_warning("[Defilade_zh] 掛載疊加包失敗: " + zip_path)
	return ok
