extends Node

const TICKET := "city.station.ticket"
const SLIP := "city.market.slip"
const GATE := "city.court.gate"

var world
var checks: Array[Dictionary] = []
var broken := false
var travelled := 0.0
var starting_inventory: Dictionary
var capture_files: Array[String] = []
var bay_frames := PackedFloat64Array()
var stationary_frames := PackedFloat64Array()

func run(host, capture: bool) -> void:
	world = host
	starting_inventory = world.store.inventory.duplicate(true)
	for i in 4:
		await get_tree().physics_frame
	if capture:
		await take_pictures()
	else:
		match str(world.options.get("test")):
			"market": await market_sample()
			"outbound": await outbound()
			"return", "regenerated": await inbound()
			"expansion": await expansion()
			"expansion-resume": await expansion_resume()
			_: check(false, "Unknown test scenario")
	finish()

func check(ok: bool, label: String) -> bool:
	checks.append({"check":label, "pass":ok})
	if not ok:
		broken = true
		push_error(label)
	return ok

func walk(target: Vector3, label: String) -> bool:
	if broken: return false
	var ticks := 0
	var previous: Vector3 = world.player.global_position
	var last_distance := INF
	var progress_tick := 0
	while true:
		var current: Vector3 = world.player.global_position
		travelled += Vector2(current.x, current.z).distance_to(Vector2(previous.x, previous.z))
		previous = current
		var direction := Vector3(target.x - current.x, 0, target.z - current.z)
		var distance := direction.length()
		if distance <= 0.13:
			world.player.walking = Vector3.ZERO
			return check(absf(current.y - target.y) < 1.0, "Reached " + label)
		if distance < last_distance - 0.1:
			last_distance = distance
			progress_tick = ticks
		if ticks - progress_tick > 108 or ticks > 2700:
			world.player.walking = Vector3.ZERO
			return check(false, "Unreachable " + label + " from " + str(current) + " toward " + str(target))
		world.player.walking = direction.normalized()
		world.player.look_at_target(current + direction.normalized() * 4.0 + Vector3.UP * 1.52)
		await get_tree().physics_frame
		ticks += 1
	return false

func marker(path: String) -> Vector3:
	var point := world.common.get_node_or_null(path) as Node3D
	if point == null:
		check(false, "Missing marker " + path)
		return Vector3.ZERO
	return point.global_position

func walk_path(path: String, reverse := false) -> bool:
	var parent := world.common.get_node_or_null(path) as Node3D
	if parent == null:
		return check(false, "Missing walk path " + path)
	var points := parent.get_children()
	if reverse: points.reverse()
	for point in points:
		if not await walk(point.global_position, path + "/" + str(point.name)): return false
	return true

func operating_position(id: String) -> Vector3:
	return world.objects[id].get_meta("operating_position")

func aim(id: String) -> void:
	world.player.look_at_target(world.objects[id].get_node("Aim").global_position)

func collect(id: String) -> bool:
	if not check(world.objects.has(id), "Loaded " + id): return false
	if not await walk(operating_position(id), "operation position " + id): return false
	aim(id)
	await get_tree().physics_frame
	if not check(world.target() == world.objects[id], "Reachable prompt " + id): return false
	if not check(world.interact(), "First press grants " + id): return false
	return check(not world.interact(), "Repeated press blocked " + id)

func market_sample() -> void:
	var pose=preload("res://art/market_view.gd")
	if not check(world.player.global_position.distance_to(pose.point(pose.EYE)-Vector3.UP*1.6)<.25,"Started under the auction eaves"): return
	var start:int=world.frames_ms.size()
	for i in 120: await get_tree().physics_frame
	for item in [[Vector3(2.30,.07,-.21),"top of the stone stair"],[Vector3(2.53,-2.54,5.42),"lower timber landing"]]:
		if not await walk(pose.point(item[0]),item[1]): return
	world.player.look_at_target(pose.point(Vector3(0,1.8,-1.65)))
	for i in 120: await get_tree().physics_frame
	if not await walk(pose.point(Vector3(2.30,0,-.32)),"climbed back to the stall"): return
	bay_frames=world.frames_ms.slice(start)
	for pos in [Vector3(5.0,.05,-.32), Vector3(5.9,.05,-1.6)]:
		if not await walk(pose.point(pos),"clear end of market counter"): return
	for id in ["10","11","12","13"]:
		if not await walk(marker("MarketLoop/"+id),"station approach "+id): return
	if not await collect(TICKET): return
	check(world.save_now(),"Station ticket saved after returning from the fish landing")

func outbound() -> void:
	if not check(world.store.claimed.is_empty(), "Fresh isolated save"): return
	if not await walk_path("MarketLoop"): return
	var op := operating_position(TICKET)
	if not await walk(op + Vector3(0, 0, 3.0), "beyond ticket range"): return
	aim(TICKET)
	if not check(not world.interact() and world.store.claimed.is_empty(), "Out-of-range press blocked"): return
	if not await walk(op, "A machine operation position"): return
	aim(TICKET)
	var wall := StaticBody3D.new()
	var shape := BoxShape3D.new()
	shape.size = Vector3(1.5, 2.4, 0.12)
	var collision := CollisionShape3D.new()
	collision.shape = shape
	wall.add_child(collision)
	world.add_child(wall)
	var aim_point: Vector3 = world.objects[TICKET].get_node("Aim").global_position
	wall.global_position = world.player.eye.global_position.lerp(aim_point, 0.55)
	for i in 3: await get_tree().physics_frame
	if not check(not world.interact() and world.store.claimed.is_empty(), "Solid wall blocks grant at valid operating distance"): return
	wall.queue_free()
	for i in 3: await get_tree().physics_frame
	if not await collect(TICKET): return
	if not await walk(Vector3(op.x, 0, 0), "station street"): return
	if not await walk(marker("BridgeA"), "west abutment"): return
	world.player.look_at_target(marker("BridgeB") + Vector3.UP * 1.55)
	var index: int = world.frames_ms.size()
	for i in 120: await get_tree().physics_frame
	stationary_frames = world.frames_ms.slice(index + 1)
	stationary_frames.sort()
	if not await walk(marker("BridgeB"), "east abutment"): return
	if not check(world.objects.has(SLIP), "B streamed in"): return
	var slip_op := operating_position(SLIP)
	if not await walk(Vector3(slip_op.x, 0, 0), "market street"): return
	if not await collect(SLIP): return
	if not check(not world.districts.has("A") and not world.objects.has(TICKET), "A scene and A machine unloaded"): return
	if not await walk_path("GateRoute"): return
	if not check(world.objects.has(GATE), "Courtyard gate exists"): return
	if not await walk(operating_position(GATE), "gate operation position"): return
	aim(GATE)
	await get_tree().physics_frame
	if not check(world.target() == world.objects[GATE], "Closed gate blocks interaction ray"): return
	var entry := operating_position(GATE)
	world.player.walking = Vector3.BACK
	for i in 27: await get_tree().physics_frame
	world.player.walking = Vector3.ZERO
	if not check(world.player.global_position.z < entry.z + 1.3, "Closed gate stops the walking capsule"): return
	if not await walk(entry, "return to gate latch"): return
	aim(GATE)
	if not check(world.interact(), "Gate opens"): return
	var beyond := entry + Vector3(0, 0, 3.0)
	for i in 3: await get_tree().physics_frame
	if not await walk(beyond, "through open gate into court"): return
	if not await walk(entry, "out of court"): return
	aim(GATE)
	await get_tree().physics_frame
	if not check(world.interact() and not world.store.gates[GATE], "Open gate can close from its latch"): return
	aim(GATE)
	for i in 2: await get_tree().physics_frame
	if not check(world.interact() and world.store.gates[GATE], "Gate can reopen and persist"): return
	if not await walk_path("GateRoute", true): return
	if not await walk(slip_op, "saved position at B"): return
	check(world.save_now() and has_both(), "Saved two distinct items at B")

func has_both() -> bool:
	return world.store.inventory.get("ticket") == 1 and world.store.inventory.get("market_slip") == 1 and world.store.claimed.get(TICKET) == "ticket" and world.store.claimed.get(SLIP) == "market_slip"

func inbound() -> void:
	if not check(has_both(), "Fresh process loaded both items and stable identities"): return
	if not check(world.store.gates.get(GATE) == true, "Saved gate state loaded"): return
	var mode := str(world.options.get("test"))
	if mode == "return":
		if not check(world.player.global_position.x > 8.0 and not world.districts.has("A"), "Resumed at B with A unloaded"): return
		var gate: StaticBody3D = world.objects[GATE]
		if not check(absf(gate.rotation.y - float(gate.get_meta("closed_y"))) > 1.0, "Saved rotation applied to physical gate"): return
		var slip_op := operating_position(SLIP)
		aim(SLIP)
		if not check(world.target() == world.objects[SLIP] and not world.interact(), "Saved B grant remains claimed"): return
		if not await walk(Vector3(slip_op.x, 0, 0), "east market street"): return
		if not await walk(marker("BridgeB"), "back to east abutment"): return
		if not await walk(marker("BridgeA"), "back to station shore"): return
	elif not await walk_path("MarketLoop"): return
	if not check(world.objects.has(TICKET), "A machine loaded again"): return
	var op := operating_position(TICKET)
	if not await walk(Vector3(op.x, 0, 0), "station entrance"): return
	if not await walk(op, "original machine operating position"): return
	aim(TICKET)
	await get_tree().physics_frame
	check(world.target() == world.objects[TICKET] and not world.interact() and has_both(), "Same A machine reachable and still claimed once")
	if mode == "regenerated":
		if not await walk(Vector3(op.x, 0, 0), "station road after regeneration"): return
		if not await walk(marker("BridgeA"), "regenerated A approach"): return
		if not await walk(marker("BridgeB"), "regenerated B approach"): return
		if not await walk_path("LaneRoute"): return
		if not await walk_path("LaneRoute", true): return
		var slip_op := operating_position(SLIP)
		if not await walk(Vector3(slip_op.x, 0, 0), "regenerated market entrance"): return
		if not await walk(slip_op, "same B machine after road change"): return
		aim(SLIP)
		await get_tree().physics_frame
		if not check(world.target() == world.objects[SLIP] and not world.interact() and has_both(), "Same B machine reachable and still claimed once"): return
	check(world.save_now(), "Saved return to A")

func expansion() -> void:
	if not check(world.stream_bounds.has("C") and world.stream_bounds.has("D"), "Expanded regions available"): return
	if not check(has_both(), "Expansion preserves A/B save"): return
	var start: Vector3 = world.player.global_position
	if not await walk(Vector3(start.x, 0, 0), "expanded city street"): return
	if not await walk(Vector3(42, 0, 0), "B approach to northern districts"): return
	for point in [Vector3(42,0,-15), Vector3(40,0,-23), Vector3(40,0,-27), Vector3(44,0,-36), Vector3(44,0,-49), Vector3(22,0,-49)]:
		if not await walk(point, "east expansion street " + str(point)): return
	if not await collect("city.C.slip"): return
	if not await walk(Vector3(22,0,-49), "east northern bridgehead"): return
	if not await walk(Vector3(-22,0,-49), "west northern bridgehead"): return
	if not await collect("city.D.slip"): return
	check(world.save_now(), "Saved all four grants in D")

func expansion_resume() -> void:
	if not check(has_both() and world.store.inventory.get("slip_C") == 1 and world.store.inventory.get("slip_D") == 1, "Fresh process preserved all four items"): return
	if not check(world.objects.has("city.D.slip"), "D machine reloaded at saved position"): return
	aim("city.D.slip")
	if not check(world.target() == world.objects["city.D.slip"] and not world.interact(), "D grant still claimed after restart"): return
	if not await walk(Vector3(-22,0,-49), "D main street"): return
	for point in [Vector3(-44,0,-49), Vector3(-44,0,-36), Vector3(-40,0,-27), Vector3(-40,0,-23), Vector3(-44,0,-15), Vector3(-44,0,0), Vector3(-24,0,0)]:
		if not await walk(point, "west expansion return " + str(point)): return
	if not await walk(operating_position(TICKET), "return to original A ticket machine"): return
	aim(TICKET)
	check(world.target() == world.objects[TICKET] and not world.interact() and has_both(), "Completed four-district circuit, original A ticket remains claimed")
	check(world.save_now(), "Saved complete circuit")

func take_pictures() -> void:
	get_tree().root.content_scale_mode=Window.CONTENT_SCALE_MODE_DISABLED
	get_tree().root.size=Vector2i(1080,720)
	if not check(DisplayServer.get_name() != "headless", "Visible renderer available for capture"): return
	set_process(false)
	world.set_physics_process(false)
	world.player.set_physics_process(false)
	world.hud.visible = false
	for region in world.stream_bounds:
		world.load_district(region)
	var cam := Camera3D.new()
	cam.far = 550
	cam.near = 0.05
	world.add_child(cam)
	cam.make_current()
	var dir := ProjectSettings.globalize_path(str(world.options.get("report-dir", "user://reports")))
	DirAccess.make_dir_recursive_absolute(dir.path_join("corner"))
	for name in ["Overview", "BridgeView", "CornerView", "HoldoutView"]:
		var point := world.common.get_node_or_null(name) as Node3D
		if point == null and name == "HoldoutView": continue
		if not check(point != null, "Camera marker " + name): return
		cam.global_transform = point.global_transform
		cam.fov = float(point.get_meta("fov", 64.0))
		if not await photograph(dir.path_join(name + ".png")): return
	var start := world.common.get_node_or_null("CornerView") as Node3D
	var mid := world.common.get_node_or_null("CornerMid") as Node3D
	var end := world.common.get_node_or_null("CornerEnd") as Node3D
	if not check(start != null and mid != null and end != null, "Three authored viewpoints along corner"): return
	cam.fov = float(start.get_meta("fov", 64.0))
	for i in 31:
		var t := i / 15.0
		cam.global_transform = start.global_transform.interpolate_with(mid.global_transform, t) if i <= 15 else mid.global_transform.interpolate_with(end.global_transform, t - 1.0)
		if not await photograph(dir.path_join("corner/frame_%02d.png" % i)): return
	check(true, "31 ordered near-wall frames across a five-second orbit at 6 fps")

func photograph(path: String) -> bool:
	await RenderingServer.frame_post_draw
	var image: Image = get_viewport().get_texture().get_image()
	if image == null or image.is_empty() or image.save_png(path) != OK:
		return check(false, "Cannot capture " + path)
	capture_files.append(path.get_file())
	return true

func quantile(sorted: PackedFloat64Array, percentile: float) -> float:
	if sorted.is_empty(): return 0.0
	return sorted[clampi(ceili(sorted.size() * percentile) - 1, 0, sorted.size()-1)]

func finish() -> void:
	var sorted: PackedFloat64Array = world.frames_ms.duplicate()
	sorted.sort()
	var worst_transition := 0.0
	for event in world.crossings:
		if event.at_ms > world.ready_ms:
			worst_transition = maxf(worst_transition, event.frame_ms)
	var passed: bool = not broken and world.problems.is_empty()
	world.write_report({
		"status":"passed" if passed else "failed", "checks":checks, "errors":Array(world.problems),
		"walked_m":travelled, "initial_inventory":starting_inventory, "final_inventory":world.store.inventory,
		"claimed":world.store.claimed, "gate_states":world.store.gates, "stream_events":world.crossings,
		"captures":capture_files,
		"performance":{"renderer":RenderingServer.get_current_rendering_method(), "driver":DisplayServer.get_name(),
		"adapter":RenderingServer.get_video_adapter_name(), "viewport":str(get_viewport().get_visible_rect().size),
		"first_operable_engine_ms":world.ready_ms, "frames":sorted.size(),
		"first_physics_engine_ms":world.first_physics_ms, "first_rendered_engine_ms":world.first_rendered_ms,
		"mean_fps":mean_fps(sorted),
		"bay":bay_statistics(),
		"p95_ms":quantile(sorted, 0.95), "p99_ms":quantile(sorted, 0.99),
		"stationary_bridge_frames":stationary_frames.size(), "stationary_bridge_p95_ms":quantile(stationary_frames, 0.95),
		"stationary_bridge_p99_ms":quantile(stationary_frames, 0.99),
		"worst_transition_frame_ms":worst_transition, "max_stream_work_ms":world.worst_stream_us / 1000.0,
		"peak_engine_static_bytes":world.peak_engine_bytes}
	})
	get_tree().quit(0 if passed else 1)

func mean_fps(samples:PackedFloat64Array) -> float:
	var total:=0.
	for t in samples: total+=t
	return 1000.*samples.size()/total if total>0 else 0.

func bay_statistics() -> Dictionary:
	if bay_frames.is_empty(): return {}
	bay_frames.sort()
	return {"frames":bay_frames.size(),"mean_fps":mean_fps(bay_frames),"p95_ms":quantile(bay_frames,.95),"p99_ms":quantile(bay_frames,.99)}
