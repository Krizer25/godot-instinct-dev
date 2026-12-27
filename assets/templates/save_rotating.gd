class_name RotatingSave
extends RefCounted
## Atomic, rotating JSON save: write a temp file, parse it back, keep three
## backups, and recover from the newest good one with the damaged file kept aside.
##
## A save that is written in place can be truncated by a crash and take the run
## with it. This writes nothing over the live slot until the temp copy has been
## read back and parsed, and it never deletes a damaged file: it renames it to
## `<slot>.corrupt-<unix>` so the failure can be inspected afterwards.

const SLOT: String = "user://save_slot_1.json"
const TMP: String = "user://save_slot_1.json.tmp"
const BACKUPS: int = 3
const CURRENT_SCHEMA: int = 1

static var _last_note: String = ""


static func slot_path(index: int) -> String:
	if index <= 0:
		return SLOT
	return "%s.bak%d" % [SLOT, index]


static func last_note() -> String:
	return _last_note


## Write the payload: temp file, parse it back, rotate, then swap it in.
static func save(payload: Dictionary) -> Error:
	var data: Dictionary = payload.duplicate(true)
	data["schema_version"] = CURRENT_SCHEMA
	var text: String = JSON.stringify(data, "\t")

	var file: FileAccess = FileAccess.open(TMP, FileAccess.WRITE)
	if file == null:
		_last_note = "could not open the temp file: %s" % error_string(FileAccess.get_open_error())
		return FileAccess.get_open_error()
	file.store_string(text)
	file.flush()
	file.close()

	var verified: Error = _verify_temp(data)
	if verified != OK:
		DirAccess.remove_absolute(ProjectSettings.globalize_path(TMP))
		_last_note = "temp file failed the read-back parse; the live slot was not touched"
		return verified

	_rotate()
	var moved: Error = DirAccess.rename_absolute(
		ProjectSettings.globalize_path(TMP),
		ProjectSettings.globalize_path(SLOT)
	)
	if moved != OK:
		_last_note = "could not swap the temp file into the slot: %s" % error_string(moved)
		return moved
	_last_note = "saved and verified"
	return OK


## Read the slot; on damage, move it aside and fall back to the newest good backup.
static func load_dict(defaults: Dictionary) -> Dictionary:
	var direct: Dictionary = _read_dict(SLOT)
	if not direct.is_empty():
		_last_note = "loaded the live slot"
		return _with_defaults(direct, defaults)

	if FileAccess.file_exists(SLOT):
		var aside: String = "%s.corrupt-%d" % [SLOT, int(Time.get_unix_time_from_system())]
		DirAccess.rename_absolute(ProjectSettings.globalize_path(SLOT), ProjectSettings.globalize_path(aside))
		_last_note = "the live slot did not parse; kept it as %s" % aside

	for index in range(1, BACKUPS + 1):
		var backup: Dictionary = _read_dict(slot_path(index))
		if not backup.is_empty():
			_last_note = "recovered backup %d" % index
			return _with_defaults(backup, defaults)

	_last_note = "no readable save; started from defaults"
	return defaults.duplicate(true)


## Temp file, read back, parsed, and every key present with the schema version.
static func _verify_temp(expected: Dictionary) -> Error:
	var raw: String = FileAccess.get_file_as_string(TMP)
	if raw.is_empty():
		return ERR_FILE_CANT_READ
	var json: JSON = JSON.new()
	if json.parse(raw) != OK:
		return ERR_PARSE_ERROR
	if typeof(json.data) != TYPE_DICTIONARY:
		return ERR_PARSE_ERROR
	var check: Dictionary = json.data as Dictionary
	if int(check.get("schema_version", 0)) != CURRENT_SCHEMA:
		return ERR_FILE_UNRECOGNIZED
	for key: Variant in expected.keys():
		if not check.has(key):
			return ERR_INVALID_DATA
	return OK


## bak3 <- bak2 <- bak1 <- live slot. The oldest falls off the end.
static func _rotate() -> void:
	if not FileAccess.file_exists(SLOT):
		return
	for index in range(BACKUPS, 1, -1):
		var older: String = slot_path(index - 1)
		if FileAccess.file_exists(older):
			DirAccess.copy_absolute(
				ProjectSettings.globalize_path(older),
				ProjectSettings.globalize_path(slot_path(index))
			)
	DirAccess.copy_absolute(
		ProjectSettings.globalize_path(SLOT),
		ProjectSettings.globalize_path(slot_path(1))
	)


static func _read_dict(path: String) -> Dictionary:
	if not FileAccess.file_exists(path):
		return {}
	var raw: String = FileAccess.get_file_as_string(path)
	if raw.is_empty():
		return {}
	var json: JSON = JSON.new()
	if json.parse(raw) != OK:
		return {}
	if typeof(json.data) != TYPE_DICTIONARY:
		return {}
	return json.data as Dictionary


static func _with_defaults(data: Dictionary, defaults: Dictionary) -> Dictionary:
	var merged: Dictionary = defaults.duplicate(true)
	for key: Variant in data.keys():
		merged[key] = data[key]
	return merged
