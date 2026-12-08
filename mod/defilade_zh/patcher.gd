extends RefCounted
## 本機 .gdc 常數表精準改寫與 zip 疊加包快取（只改自繪腳本的 TYPE_STRING 常數）。
## 不散布改過的遊戲腳本；每次開機比對原檔雜湊，遊戲更新時自動重建，絕不掛載舊版。

const VARIANT_NIL := 0
const VARIANT_BOOL := 1
const VARIANT_INT := 2
const VARIANT_FLOAT := 3
const VARIANT_STRING := 4
const VARIANT_STRING_NAME := 21
const HEADER_FLAG_64 := 1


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


## 精準解析 Godot 4.x GDScriptTokenizerBuffer (GDSC) 常數表並只替換 TYPE_STRING 項目。
## 回傳 PackedByteArray（空陣列表示無需變更或格式不支援而安全跳過）。
static func patch_gdc_bytes(raw: PackedByteArray, replacements: Dictionary) -> PackedByteArray:
	if raw.size() < 12 or replacements.is_empty():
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
	var pos := 16
	# 略過 identifiers（每筆為 uint32 長度 + len * uint32 char32）
	for _i in id_cnt:
		if pos + 4 > body.size():
			return PackedByteArray()
		var id_len := body.decode_u32(pos)
		pos += 4 + id_len * 4
		if pos > body.size():
			return PackedByteArray()

	var new_consts := PackedByteArray()
	var const_start := pos
	var changed := false

	for _c in const_cnt:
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
		else:
			# 遇到未知常數型別時安全跳過此腳本，絕不損壞位元組碼
			push_warning("[Defilade_zh] 略過含未支援常數型別 %d 的腳本" % vtype)
			return PackedByteArray()

	if not changed:
		return PackedByteArray()

	var new_body := PackedByteArray()
	new_body.append_array(body.slice(0, const_start))
	new_body.append_array(new_consts)
	new_body.append_array(body.slice(pos))

	var out := PackedByteArray()
	out.resize(12)
	out[0] = 0x47; out[1] = 0x44; out[2] = 0x53; out[3] = 0x43  # GDSC
	out.encode_u32(4, ver)
	out.encode_u32(8, new_body.size())
	out.append_array(new_body.compress(FileAccess.COMPRESSION_ZSTD))
	return out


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
	var scripts_map: Variant = parsed.get("scripts", {})
	if not (scripts_map is Dictionary) or scripts_map.is_empty():
		return true

	var cache_dir := "user://defilade_zh"
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(cache_dir))
	var zip_path := "%s/overlay_%s.zip" % [cache_dir, lang]
	var manifest_path := "%s/overlay_%s.json" % [cache_dir, lang]
	var msg_hash := _sha256_bytes(msg_bytes)

	var current_hashes: Dictionary = {}
	for rel in scripts_map:
		var res_path := "res://" + String(rel)
		if FileAccess.file_exists(res_path):
			current_hashes[String(rel)] = _sha256_bytes(FileAccess.get_file_as_bytes(res_path))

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
		for rel in current_hashes:
			var repls: Variant = scripts_map[rel]
			if not (repls is Dictionary) or repls.is_empty():
				continue
			var orig := FileAccess.get_file_as_bytes("res://" + String(rel))
			var patched := patch_gdc_bytes(orig, repls)
			if not patched.is_empty():
				zp.start_file(String(rel))
				zp.write_file(patched)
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
