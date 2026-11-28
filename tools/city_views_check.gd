extends SceneTree
## Exercise the same input events as the interactive main scene and capture its viewport.
var world
var output: String
var checks: Array[String] = []

func _initialize():
	call_deferred("run")

func press(code: Key):
	var event := InputEventKey.new()
	event.physical_keycode = code
	event.pressed = true
	Input.parse_input_event(event)
	await process_frame
	event = event.duplicate()
	event.pressed = false
	Input.parse_input_event(event)
	await process_frame

func check(value: bool, label: String) -> bool:
	if value:
		checks.append(label)
		return true
	push_error(label)
	quit(1)
	return false

func photo(label: String) -> bool:
	await RenderingServer.frame_post_draw
	return check(root.get_texture().get_image().save_png(output.path_join(label + ".png")) == OK, label + " screenshot")

func run():
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--review-dir="): output = ProjectSettings.globalize_path(arg.trim_prefix("--review-dir="))
	if not check(not output.is_empty() and DisplayServer.get_name() != "headless", "Visible renderer and review directory"): return
	DirAccess.make_dir_recursive_absolute(output)
	root.content_scale_mode = Window.CONTENT_SCALE_MODE_DISABLED
	root.size = Vector2i(1080,720)
	change_scene_to_file("res://main.tscn")
	await scene_changed
	world = current_scene
	await physics_frame
	if not check(world.loaded_ok and world.player.eye.current, "Walking camera at startup"): return
	if not check(world.initial_pose.distance_to(world.common.get_node("MarketEye").position - Vector3.UP * 1.45) < .001, "Fresh market spawn"): return
	await press(KEY_F1)
	if not check(world.survey.current and world.districts.size() == 4 and world.view == world.View.PAINTING, "F1 includes four full districts"): return
	var position_before: Vector3 = world.player.position
	world.hud.hide()
	if not await photo("Overview"): return
	world.hud.show()
	await press(KEY_F2)
	if not check(world.survey.projection == Camera3D.PROJECTION_ORTHOGONAL and world.map_labels.size() == 4, "F2 orthographic district map"): return
	if not await photo("Map"): return
	await press(KEY_F3)
	if not check(world.player.eye.current and world.player.position.distance_to(position_before) < .12, "F3 restores pedestrian at original location"): return
	for i in 4:
		await press(KEY_1 + i)
		var id: String = ["A","B","C","D"][i]
		for tick in 12: await physics_frame
		if not check(world.player.eye.current and world.districts.has(id) and world.player.is_on_floor() and world.player.position.distance_to(world.entries[id]) < .18, "Grounded street entry " + id): return
		world.player.driven = true
		world.player.walking = -world.player.global_basis.z
		for tick in 32: await physics_frame
		world.player.walking = Vector3.ZERO
		world.player.driven = false
		if not check(world.player.is_on_floor() and world.player.position.distance_to(world.entries[id]) > 2., "Walked from " + id): return
		if i == 0 and not await photo("Street"): return
	if not check(world.problems.is_empty(), "No scene or persistent ID errors"): return
	var report := FileAccess.open(output.path_join("views.json"), FileAccess.WRITE)
	report.store_string(JSON.stringify({"status":"passed", "checks":checks}, "  "))
	quit()
