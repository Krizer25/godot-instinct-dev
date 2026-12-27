class_name SaveIO
extends RefCounted
## Atomic, schema-versioned JSON persistence using Godot 4 FileAccess and DirAccess.

const SAVE_PATH: String = "user://save_slot_1.json"
const TMP_PATH: String = "user://save_slot_1.tmp"
const CURRENT_SCHEMA: int = 1


static func save_dict(payload: Dictionary) -> Error:
	var data: Dictionary = payload.duplicate(true)
	data["schema_version"] = CURRENT_SCHEMA
	var file: FileAccess = FileAccess.open(TMP_PATH, FileAccess.WRITE)
	if file == null:
		return FileAccess.get_open_error()
	file.store_string(JSON.stringify(data, "\t"))
	file.flush()
	file.close()
	return DirAccess.rename_absolute(
		ProjectSettings.globalize_path(TMP_PATH),
		ProjectSettings.globalize_path(SAVE_PATH)
	)


static func load_dict(defaults: Dictionary) -> Dictionary:
	if not FileAccess.file_exists(SAVE_PATH):
		return defaults.duplicate(true)
	var raw: String = FileAccess.get_file_as_string(SAVE_PATH)
	var parsed: Variant = JSON.parse_string(raw)
	if typeof(parsed) != TYPE_DICTIONARY:
		return defaults.duplicate(true)
	var data: Dictionary = (parsed as Dictionary).duplicate(true)
	for key: Variant in defaults.keys():
		if not data.has(key):
			data[key] = defaults[key]
	return data
