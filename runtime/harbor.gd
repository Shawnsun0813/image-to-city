extends Node3D

const Walker = preload("res://runtime/walker.gd")
const Archive = preload("res://runtime/archive.gd")
const RouteTest = preload("res://runtime/route_test.gd")
const Silhouette = preload("res://runtime/silhouette.gd")
const REACH := 3.1

var options: Dictionary = {}
var generated := "res://waterfront"
var store: RefCounted
var player := Walker.new()
var common: Node3D
var districts: Dictionary = {}
var objects: Dictionary = {}
var id_sources: Dictionary = {}
var problems := PackedStringArray()
var crossings: Array[Dictionary] = []
var frames_ms := PackedFloat64Array()
var ready_ms := -1
var first_physics_ms := -1
var first_rendered_ms := -1
var measured := false
var last_frame_usec := 0
var status := Label.new()
var prompt := Label.new()
var help := Label.new()
var hud := CanvasLayer.new()
var flash_until := 0
var flash_text := ""
var debug_test: Node
var loaded_ok := false
var peak_engine_bytes := 0
var initial_pose := Vector3.ZERO
var stream_bounds: Dictionary = {}
var shore_proxies: Dictionary = {}
var worst_stream_us := 0
enum View { WALK, PAINTING, MAP }
const REGION_NAMES := {"A":"站前滨水", "B":"桥东住宅巷", "C":"北岸东街", "D":"北岸西街"}
var view := View.WALK
var survey := Camera3D.new()
var entries := {}
var map_labels := {}
var map_bounds := Rect2()
var has_map_bounds := false

func _ready() -> void:
	for arg in OS.get_cmdline_user_args():
		var parts := arg.trim_prefix("--").split("=", true, 1)
		options[parts[0]] = parts[1] if parts.size() == 2 else true
	generated = str(options.get("generated", generated)).trim_suffix("/")
	measured = options.has("test") or options.has("capture")
	player.driven = measured
	_lighting()
	_hud()
	var slot:="user://harbor/save.json" if options.has("city-save") else "user://harbor/market-bay.json"
	store = Archive.new(str(options.get("save",slot)))
	if not store.load_game():
		fail(store.error_message)
		return
	common = _read_scene("common")
	if common == null:
		return
	add_child(common)
	add_child(survey)
	survey.far = 620
	for spec in common.get_meta("shore_proxies", []):
		var silhouette := Silhouette.new().build(spec, common.get_meta("proxy_palette"))
		add_child(silhouette)
		shore_proxies[spec.id] = silhouette
		for p in spec.boundary:
			var point := Vector2(p[0], p[1])
			if has_map_bounds: map_bounds = map_bounds.expand(point)
			else:
				map_bounds = Rect2(point, Vector2.ZERO)
				has_map_bounds = true
		if spec.has("entry"):
			entries[spec.id] = Vector3(spec.entry[0], 0.08, spec.entry[1])
			var label := Label.new()
			label.text = "%d  %s" % [REGION_NAMES.keys().find(spec.id)+1, REGION_NAMES[spec.id]]
			label.add_theme_constant_override("outline_size", 5)
			label.mouse_filter = Control.MOUSE_FILTER_IGNORE
			label.hide()
			hud.add_child(label)
			map_labels[spec.id] = label
	var spawn := common.get_node_or_null("Spawn") as Node3D
	if spawn == null:
		fail("Missing common/Spawn marker")
		return
	initial_pose = spawn.global_position + Vector3.UP * 0.05
	if not store.position.is_empty():
		initial_pose = Vector3(store.position[0], store.position[1], store.position[2])
	var bay_eye:=common.get_node_or_null("MarketEye") as Marker3D
	var start_at_market:bool=bay_eye!=null and (options.has("market-entry") or options.get("test")=="market" or (not measured and store.position.is_empty() and not options.has("city-save")))
	if start_at_market:
		initial_pose=bay_eye.position-Vector3.UP*1.45
	# Load the adjacent shore early enough to allow a continuous walk over the bridge.
	stream_bounds = {"A": [-1e6, 8.0, -1e6, 1e6], "B": [-8.0, 1e6, -1e6, 1e6]}
	var both_northern_scenes := ResourceLoader.exists(generated.path_join("C.tscn")) and ResourceLoader.exists(generated.path_join("D.tscn"))
	if common.get_meta("expanded", both_northern_scenes):
		stream_bounds.A[2] = -32.0
		stream_bounds.B[2] = -32.0
		stream_bounds["C"] = [-8.0, 1e6, -1e6, -18.0]
		stream_bounds["D"] = [-1e6, 8.0, -1e6, -18.0]
	add_child(player)
	player.global_position = initial_pose
	refresh_stream()
	if start_at_market:
		var direction:Vector3=-bay_eye.basis.z
		player.rotation.y=atan2(-direction.x,-direction.z)
		player.pitch=asin(direction.y)
		player.eye.rotation.x=player.pitch
		player.eye.fov=bay_eye.get_meta("fov")
	elif objects.has("city.station.ticket"):
		var machine: Node3D = objects["city.station.ticket"]
		var facing := machine.global_position - player.global_position
		player.rotation.y = atan2(-facing.x, -facing.z)
	loaded_ok = problems.is_empty()
	if loaded_ok and DisplayServer.get_name() != "headless":
		RenderingServer.frame_post_draw.connect(_first_rendered_frame, CONNECT_ONE_SHOT)
	if measured:
		var sample_camera := options.has("capture")
		debug_test = RouteTest.new()
		add_child(debug_test)
		debug_test.call_deferred("run", self, sample_camera)
	elif DisplayServer.get_name() != "headless":
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func _lighting() -> void:
	add_child(preload("res://runtime/harbor_light.gd").new())

func _hud() -> void:
	add_child(hud)
	for label in [status, prompt, help]:
		hud.add_child(label)
		label.mouse_filter = Control.MOUSE_FILTER_IGNORE
		label.add_theme_color_override("font_color", Color("#fff5df"))
		label.add_theme_color_override("font_shadow_color", Color("#302d2c"))
		label.add_theme_constant_override("shadow_offset_x", 2)
		label.add_theme_constant_override("shadow_offset_y", 2)
		label.add_theme_constant_override("outline_size", 3)
	status.position = Vector2(22, 16)
	status.add_theme_font_size_override("font_size", 19)
	help.set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_WIDE)
	help.offset_left = 22
	help.offset_top = -66
	help.offset_bottom = -8
	help.text = "F1 原画总览    F2 俯视总图    F3 返回行人    数字 1–4 从街口出发\nWASD 行走    鼠标 环顾    E 操作    F5 保存    Esc 释放鼠标    Q 保存退出"
	prompt.set_anchors_and_offsets_preset(Control.PRESET_CENTER)
	prompt.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	prompt.offset_left = -230
	prompt.offset_right = 230
	prompt.offset_top = -14
	prompt.offset_bottom = 52

func _read_scene(region: String) -> Node3D:
	var path := generated.path_join(region + ".tscn")
	var packed := ResourceLoader.load(path, "PackedScene") as PackedScene
	if packed == null:
		fail("Cannot load generated scene: " + path)
		return null
	return packed.instantiate() as Node3D

func fail(message: String) -> void:
	if not problems.has(message):
		problems.append(message)
		push_error(message)
	help.text = message
	if measured and not loaded_ok:
		write_report({"status":"failed", "errors":Array(problems)})
		get_tree().quit(1)

func refresh_stream() -> void:
	for region: String in stream_bounds:
		var limits: Array = stream_bounds[region]
		var x := player.global_position.x
		var z := player.global_position.z
		if view != View.WALK or (x >= limits[0] and x <= limits[1] and z >= limits[2] and z <= limits[3]):
			if not districts.has(region):
				load_district(region)
		elif districts.has(region):
			unload_district(region)

func load_district(region: String) -> void:
	if districts.has(region):
		return
	var start := Time.get_ticks_usec()
	var district := _read_scene(region)
	if district == null:
		return
	add_child(district)
	districts[region] = district
	if shore_proxies.has(region): shore_proxies[region].visible = false
	for node in district.find_children("*", "StaticBody3D", true, false):
		if not node.has_meta("object_id"):
			continue
		var id := str(node.get_meta("object_id"))
		var source := region + "/" + str(district.get_path_to(node))
		if id.is_empty() or (id_sources.has(id) and id_sources[id] != source):
			fail("Duplicate/empty object_id '%s' at %s, prior %s" % [id, source, id_sources.get(id, "")])
			continue
		if not node.has_node("Operate") or not node.has_node("Aim"):
			fail("Missing Operate or Aim marker for " + id)
			continue
		id_sources[id] = source
		objects[id] = node
		node.set_meta("operating_position", node.get_node("Operate").global_position)
		if str(node.get_meta("action", "")) == "gate":
			node.set_meta("closed_y", node.rotation.y)
			_apply_gate(node, bool(store.gates.get(id, false)))
	record_crossing(region, "load", start)

func unload_district(region: String) -> void:
	var start := Time.get_ticks_usec()
	var district: Node3D = districts[region]
	for id in objects.keys():
		if district.is_ancestor_of(objects[id]):
			objects.erase(id)
	remove_child(district)
	district.free()
	districts.erase(region)
	if shore_proxies.has(region): shore_proxies[region].visible = true
	record_crossing(region, "unload", start)

func record_crossing(region: String, action: String, start: int) -> void:
	var elapsed := Time.get_ticks_usec() - start
	crossings.append({"region":region, "action":action, "at_ms":Time.get_ticks_msec(), "work_ms":elapsed / 1000.0, "frame_ms":0.0})
	if loaded_ok:
		worst_stream_us = maxi(elapsed, worst_stream_us)

func _physics_process(_delta: float) -> void:
	if loaded_ok:
		refresh_stream()
		if first_physics_ms < 0:
			first_physics_ms = Time.get_ticks_msec()
			_mark_ready()
		if player.position.y < -4:
			player.position = common.get_node("Spawn").global_position + Vector3.UP * 0.10
			player.velocity = Vector3.ZERO

func _first_rendered_frame() -> void:
	first_rendered_ms = Time.get_ticks_msec()
	_mark_ready()

func _mark_ready() -> void:
	if ready_ms >= 0 or first_physics_ms < 0:
		return
	if DisplayServer.get_name() != "headless" and first_rendered_ms < 0:
		return
	ready_ms = Time.get_ticks_msec()
	print("HARBOR_READY_UNIX_MS=", roundi(Time.get_unix_time_from_system() * 1000.0))

func _process(_delta: float) -> void:
	if not loaded_ok:
		return
	if view != View.WALK:
		if view == View.MAP:
			frame_map()
		status.text = "全城俯视" if view == View.MAP else "原画总览"
		return
	var now := Time.get_ticks_usec()
	if last_frame_usec > 0:
		var elapsed := (now - last_frame_usec) / 1000.0
		if measured:
			frames_ms.append(elapsed)
			for i in range(crossings.size() - 1, -1, -1):
				if crossings[i].at_ms < ready_ms or crossings[i].frame_ms > 0:
					break
				crossings[i].frame_ms = elapsed
	last_frame_usec = now
	if measured:
		peak_engine_bytes = maxi(peak_engine_bytes, int(Performance.get_monitor(Performance.MEMORY_STATIC)))
	var nearby := target()
	var line := "·"
	if nearby:
		var id := str(nearby.get_meta("object_id"))
		if str(nearby.get_meta("action", "")) == "gate":
			line = "E  关闭院门" if store.gates.get(id, false) else "E  打开院门"
		elif store.claimed.has(id):
			line = "已领取"
		else:
			line = "E  领取车票" if str(nearby.get_meta("item_id")) == "ticket" else "E  领取市场凭条"
	prompt.text = flash_text if Time.get_ticks_msec() < flash_until else line
	var neighborhood := "石桥"
	if absf(player.position.x) > 8.0:
		var north := stream_bounds.has("C") and player.position.z < -25.0
		if player.position.x < 0: neighborhood = "北岸西街" if north else "站前滨水"
		else: neighborhood = "北岸东街" if north else "桥东住宅巷"
	status.text = "%s   ·   车票 %d   市场凭条 %d" % [neighborhood, int(store.inventory.get("ticket", 0)), int(store.inventory.get("market_slip", 0))]
	if store.inventory.has("slip_C") or store.inventory.has("slip_D"):
		status.text += "   北岸凭条 %d" % (int(store.inventory.get("slip_C", 0)) + int(store.inventory.get("slip_D", 0)))

func target() -> StaticBody3D:
	if not player.is_inside_tree():
		return null
	var start := player.eye.global_position
	var end := start - player.eye.global_basis.z * REACH
	var query := PhysicsRayQueryParameters3D.create(start, end)
	query.exclude = [player.get_rid()]
	var hit := get_world_3d().direct_space_state.intersect_ray(query)
	var body = hit.get("collider")
	if not body is StaticBody3D or not body.has_meta("object_id") or not body.has_meta("operating_position"):
		return null
	var position_on_floor: Vector3 = body.get_meta("operating_position")
	if player.global_position.distance_to(position_on_floor) > 1.05:
		return null
	return body

func interact() -> bool:
	var body := target()
	if body == null:
		return false
	var id := str(body.get_meta("object_id"))
	var was_open := bool(store.gates.get(id, false))
	if str(body.get_meta("action", "")) == "gate":
		store.gates[id] = not was_open
		_apply_gate(body, not was_open)
		if not save_now():
			store.gates[id] = was_open
			_apply_gate(body, was_open)
			return false
		return true
	if str(body.get_meta("action", "")) != "grant" or store.claimed.has(id):
		return false
	var item := str(body.get_meta("item_id"))
	var count := int(store.inventory.get(item, 0))
	store.claimed[id] = item
	store.inventory[item] = count + 1
	if not save_now():
		store.claimed.erase(id)
		store.inventory[item] = count
		return false
	message("已领取车票" if item == "ticket" else "已领取市场凭条")
	return true

func _apply_gate(body: StaticBody3D, opened: bool) -> void:
	body.rotation.y = float(body.get_meta("closed_y")) + (-PI * 0.5 if opened else 0.0)

func save_now() -> bool:
	if not store.save(player.global_position):
		fail("Cannot write save: " + str(store.path))
		return false
	return true

func message(value: String) -> void:
	flash_text = value
	flash_until = Time.get_ticks_msec() + 1200

func frame_map() -> void:
	var viewport_size := get_viewport().get_visible_rect().size
	survey.size = maxf(map_bounds.size.y, map_bounds.size.x * viewport_size.y / viewport_size.x) * 1.24
	for id in map_labels:
		map_labels[id].position = survey.unproject_position(entries[id]) - map_labels[id].size * 0.5

func switch_view(next: View) -> void:
	view = next
	player.set_physics_process(view == View.WALK)
	player.set_process_unhandled_input(view == View.WALK)
	prompt.visible = view == View.WALK
	for label in map_labels.values(): label.visible = view == View.MAP
	refresh_stream()
	if view == View.WALK:
		player.eye.make_current()
	elif view == View.PAINTING:
		var marker: Marker3D = common.get_node("Overview")
		survey.projection = Camera3D.PROJECTION_PERSPECTIVE
		survey.global_transform = marker.global_transform
		survey.fov = marker.get_meta("fov")
		survey.make_current()
	else:
		var center := map_bounds.get_center()
		survey.projection = Camera3D.PROJECTION_ORTHOGONAL
		survey.position = Vector3(center.x, 145, center.y)
		survey.basis = Basis.looking_at(Vector3.DOWN, Vector3.FORWARD)
		survey.make_current()
		frame_map()
	if DisplayServer.get_name() != "headless":
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED if view == View.WALK else Input.MOUSE_MODE_VISIBLE

func enter_region(id: String) -> void:
	if not entries.has(id): return
	player.position = entries[id]
	player.velocity = Vector3.ZERO
	player.rotation.y = PI * .5 * signf(player.position.x)
	player.pitch = 0
	player.eye.rotation = Vector3.ZERO
	player.eye.fov = 68
	switch_view(View.WALK)

func _unhandled_input(event: InputEvent) -> void:
	if measured or not loaded_ok:
		return
	if view == View.WALK and event is InputEventMouseButton and event.pressed:
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
	if event is InputEventKey and event.pressed and not event.echo:
		match event.physical_keycode:
			KEY_F1: switch_view(View.PAINTING)
			KEY_F2: switch_view(View.MAP)
			KEY_F3: switch_view(View.WALK)
			KEY_1, KEY_2, KEY_3, KEY_4: enter_region(REGION_NAMES.keys()[event.physical_keycode - KEY_1])
			KEY_E:
				if view == View.WALK: interact()
			KEY_F5:
				if save_now(): message("城市已保存")
			KEY_ESCAPE: Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
			KEY_Q:
				if save_now(): get_tree().quit()

func _notification(what: int) -> void:
	if what == NOTIFICATION_WM_CLOSE_REQUEST and loaded_ok and not measured:
		save_now()

func write_report(payload: Dictionary) -> void:
	var directory := ProjectSettings.globalize_path(str(options.get("report-dir", "user://reports")))
	DirAccess.make_dir_recursive_absolute(directory)
	var name := str(options.get("test", "capture")) + ".json"
	var output := FileAccess.open(directory.path_join(name), FileAccess.WRITE)
	if output:
		output.store_string(JSON.stringify(payload, "\t"))
		output.close()
	else:
		push_error("Cannot write route report to %s (%s); full JSON follows in console" % [directory.path_join(name), error_string(FileAccess.get_open_error())])
	print(JSON.stringify(payload))
