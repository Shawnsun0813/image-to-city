extends RefCounted

var path: String
var inventory: Dictionary = {}
var claimed: Dictionary = {}
var gates: Dictionary = {}
var position: Array = []
var error_message := ""

func _init(save_path: String) -> void:
	path = ProjectSettings.globalize_path(save_path)

func load_game() -> bool:
	for candidate in [path, path + ".bak"]:
		if not FileAccess.file_exists(candidate):
			continue
		var data = JSON.parse_string(FileAccess.get_file_as_string(candidate))
		if typeof(data) == TYPE_DICTIONARY and data.get("schema") == 1 and typeof(data.get("inventory")) == TYPE_DICTIONARY and typeof(data.get("claimed")) == TYPE_DICTIONARY and typeof(data.get("gates")) == TYPE_DICTIONARY and typeof(data.get("position")) == TYPE_ARRAY and data.position.size() == 3:
			inventory = data.inventory
			claimed = data.claimed
			gates = data.gates
			position = data.position
			return true
		error_message = "Cannot read saved city at " + candidate
	if not error_message.is_empty():
		return false
	return true

func save(at: Vector3) -> bool:
	var directory := path.get_base_dir()
	if DirAccess.make_dir_recursive_absolute(directory) != OK:
		return false
	var temp := path + ".tmp"
	var output := FileAccess.open(temp, FileAccess.WRITE)
	if output == null:
		return false
	position = [at.x, at.y, at.z]
	output.store_string(JSON.stringify({"schema":1, "position":position, "inventory":inventory, "claimed":claimed, "gates":gates}, "\t"))
	output.flush()
	var written := output.get_error() == OK
	output.close()
	if not written:
		return false
	var backup := path + ".bak"
	if FileAccess.file_exists(path):
		if FileAccess.file_exists(backup) and DirAccess.remove_absolute(backup) != OK:
			return false
		if DirAccess.rename_absolute(path, backup) != OK:
			return false
	if DirAccess.rename_absolute(temp, path) != OK:
		if FileAccess.file_exists(backup):
			DirAccess.rename_absolute(backup, path)
		return false
	return true
