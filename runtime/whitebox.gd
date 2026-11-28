extends Node3D
## V1 whitebox runtime.
## Keys: 1 原画机位  2 原画机位(旧)  3 全城俯视  4–9 街口步行 (A B L H C D)  R 比例参照  Esc 释放鼠标  Q 退出
## Args (after --): --view=painting|painting_legacy|top|street:A  --capture=<dir>  --walktest=<file.json>

const Walker = preload("res://runtime/walker.gd")
const STREET_KEYS := ["A", "B", "L", "H", "C", "D"]

var options := {}
var city: Node3D
var player: CharacterBody3D
var plan: Dictionary
var nodes := {}
var adjacency := {}
var vias := {}
var hud := Label.new()
var mode := ""
var last_safe := Vector3.ZERO
var frame_ms := PackedFloat64Array()
var env: Environment

func _ready() -> void:
	for arg in OS.get_cmdline_user_args():
		var parts := arg.trim_prefix("--").split("=", true, 1)
		options[parts[0]] = parts[1] if parts.size() == 2 else true
	if options.has("capture") or options.has("shot"):
		# render at the exact window size (e.g. 1536x1024 = the painting's 3:2), not the 16:9 project stretch
		get_tree().root.content_scale_mode = Window.CONTENT_SCALE_MODE_DISABLED
	var scene_path := str(options.get("scene", "res://whitebox/City.scn"))
	if not ResourceLoader.exists(scene_path):
		push_error("Missing %s: run .\\city.ps1 whitebox" % scene_path)
		get_tree().quit(2)
		return
	city = load(scene_path).instantiate()
	add_child(city)
	plan = JSON.parse_string(FileAccess.get_file_as_string("res://city.plan.json")).masterplan
	for n in plan.nodes: nodes[n.id] = n
	var raw = JSON.parse_string(FileAccess.get_file_as_string("res://config/masterplan.json"))
	for e in raw.edges:
		if e.has("via"): vias[e.id] = e.via
	for e in plan.edges:
		adjacency.get_or_add(e.from, []).append([e.to, e.id])
		adjacency.get_or_add(e.to, []).append([e.from, e.id])
	_environment()
	player = Walker.new()
	add_child(player)
	var layer := CanvasLayer.new()
	add_child(layer)
	hud.position = Vector2(14, 10)
	hud.add_theme_color_override("font_color", Color(0.15, 0.13, 0.12))
	hud.add_theme_color_override("font_outline_color", Color(1, 1, 1, 0.85))
	hud.add_theme_constant_override("outline_size", 5)
	layer.add_child(hud)
	if options.has("walktest"):
		player.driven = true
		_walk_test.call_deferred()
		return
	if options.has("capture"):
		_capture.call_deferred()
		return
	if options.has("bench"):
		_bench.call_deferred()
		return
	if options.has("shot"):
		_free_shot.call_deferred()
		return
	if options.has("path"):
		_path_frames.call_deferred()
		return
	var view := str(options.get("view", "painting"))
	if view.begins_with("street:"): street(view.trim_prefix("street:"))
	else: static_view(view)

func _environment() -> void:
	var art = JSON.parse_string(FileAccess.get_file_as_string("res://config/art_direction.json"))
	var at: Dictionary = art.atmosphere
	env = Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(at.sky)
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(at.ambient)
	env.ambient_light_energy = float(at.ambient_energy)
	env.fog_enabled = true
	env.fog_light_color = Color(at.fog)
	env.fog_density = float(at.fog_density)
	env.fog_aerial_perspective = 0.0
	env.tonemap_mode = Environment.TONE_MAPPER_LINEAR if str(at.get("tonemap", "filmic")) == "linear" else Environment.TONE_MAPPER_FILMIC
	var we := WorldEnvironment.new()
	we.environment = env
	add_child(we)
	var sun := DirectionalLight3D.new()
	sun.light_color = Color(at.sun)
	sun.light_energy = float(at.sun_energy)
	sun.shadow_enabled = true
	sun.directional_shadow_max_distance = 160.0
	sun.shadow_bias = 0.15
	sun.shadow_normal_bias = 5.0
	sun.rotation_degrees = Vector3(at.sun_rotation[0], at.sun_rotation[1], at.sun_rotation[2])
	add_child(sun)

# ---------------- entries ----------------
func static_view(key: String) -> void:
	var cam := city.get_node_or_null("Views/View_" + key) as Camera3D
	if cam == null:
		push_warning("no view " + key)
		return
	cam.make_current()
	env.fog_enabled = key != "top"
	player.process_mode = Node.PROCESS_MODE_DISABLED
	player.visible = false
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	mode = str(cam.get_meta("title", key))

func street(district: String) -> void:
	var m := city.get_node_or_null("Views/Street_" + district) as Marker3D
	if m == null: return
	player.process_mode = Node.PROCESS_MODE_INHERIT
	player.visible = true
	player.global_position = m.global_position
	player.velocity = Vector3.ZERO
	var fwd := -m.global_basis.z
	player.rotation.y = atan2(-fwd.x, -fwd.z)
	player.pitch = 0.0
	player.eye.rotation.x = 0.0
	player.eye.make_current()
	env.fog_enabled = true
	last_safe = player.global_position
	if not options.has("capture") and not options.has("walktest"):
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
	mode = "%s 街口：%s" % [district, m.get_meta("title", "")]

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		match event.keycode:
			KEY_1: static_view("painting")
			KEY_2: static_view("painting_legacy")
			KEY_3: static_view("top")
			KEY_4, KEY_5, KEY_6, KEY_7, KEY_8, KEY_9: street(STREET_KEYS[event.keycode - KEY_4])
			KEY_R:
				var refs := city.get_node_or_null("ScaleReferences") as Node3D
				if refs: refs.visible = not refs.visible
			KEY_ESCAPE: Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
			KEY_Q: get_tree().quit()
	if event is InputEventMouseButton and event.pressed and player.visible:
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func _process(delta: float) -> void:
	frame_ms.append(delta * 1000.0)
	if frame_ms.size() > 120: frame_ms.remove_at(0)
	var avg := 0.0
	for f in frame_ms: avg += f
	avg /= maxf(1, frame_ms.size())
	var where := ""
	if player.visible:
		var p := player.global_position
		where = "  (%.1f, %.1f, %.1f)" % [p.x, p.y, p.z]
	hud.text = "V1 白盒 · %s%s   %.0f fps\n1 原画机位  2 旧机位  3 俯视  4–9 街口 A B L H C D  R 比例尺  Q 退出" % [mode, where, 1000.0 / maxf(avg, 0.01)]

func _physics_process(_delta: float) -> void:
	if not player.visible: return
	if player.is_on_floor(): last_safe = player.global_position
	if player.global_position.y < float(plan.water.level) - 0.5:
		player.global_position = last_safe + Vector3.UP * 0.3
		player.velocity = Vector3.ZERO

# ---------------- capture: every entry as PNG ----------------
func _shot(path: String) -> void:
	for i in 6: await get_tree().process_frame
	await RenderingServer.frame_post_draw
	get_viewport().get_texture().get_image().save_png(path)
	print("captured " + path)

func _capture() -> void:
	var dir := str(options.capture)
	DirAccess.make_dir_recursive_absolute(dir)
	hud.visible = false
	var refs := city.get_node_or_null("ScaleReferences") as Node3D
	if refs: refs.visible = false
	var manifest := {"masterplan_sha256": city.get_meta("masterplan_sha256", ""), "art_sha256": FileAccess.get_sha256("res://config/art_direction.json"), "scene_art_sha256": city.get_meta("art_sha256", ""), "scene_generator_sha256": city.get_meta("generator_sha256", ""), "runtime_sha256": FileAccess.get_sha256("res://runtime/whitebox.gd"), "masterplan_version": city.get_meta("masterplan_version", ""),
		"captured_at": Time.get_datetime_string_from_system(), "resolution": [get_viewport().size.x, get_viewport().size.y], "shots": []}
	for key in ["painting", "painting_legacy", "top"]:
		static_view(key)
		await _shot(dir.path_join(key + ".png"))
		var cam := get_viewport().get_camera_3d()
		manifest.shots.append({"file": key + ".png", "kind": "view", "view": key, "eye": _v(cam.global_position), "target": _v(cam.global_position - cam.global_basis.z * 50.0)})
	# style-slice cameras (painting look must hold away from the painting camera)
	var slice_cam := Camera3D.new()
	slice_cam.far = 1600.0
	add_child(slice_cam)
	for sl in plan.views.get("slices", []):
		slice_cam.fov = float(sl.fov)
		slice_cam.look_at_from_position(Vector3(sl.eye[0], sl.eye[1], sl.eye[2]), Vector3(sl.target[0], sl.target[1], sl.target[2]), Vector3.UP)
		slice_cam.make_current()
		player.visible = false
		env.fog_enabled = true
		await _shot(dir.path_join(str(sl.id) + ".png"))
		manifest.shots.append({"file": str(sl.id) + ".png", "kind": "slice", "title": sl.title, "eye": sl.eye, "target": sl.target})
	for d in STREET_KEYS:
		street(d)
		await _shot(dir.path_join("street_" + d + ".png"))
		manifest.shots.append({"file": "street_" + d + ".png", "kind": "street", "district": d, "eye": _v(player.eye.global_position), "target": _v(player.eye.global_position - player.eye.global_basis.z * 20.0)})
	# one pedestrian-eye shot per landmark / bridge, from the nearest street node outside it
	var free_cam := Camera3D.new()
	free_cam.fov = 62.0
	free_cam.far = 1600.0
	add_child(free_cam)
	player.visible = false
	for lm in plan.landmarks:
		var focus := _landmark_focus(lm)
		# stand 12–40 m away (prefer ~22 m) with a clear line of sight to the object
		var candidates := []
		for n in plan.nodes:
			if n.structure: continue
			var dd := Vector2(n.at[0], n.at[1]).distance_to(Vector2(focus.x, focus.z))
			if dd > 12.0 and dd < 40.0: candidates.append([absf(dd - 22.0), n])
		candidates.sort_custom(func(x, y): return x[0] < y[0])
		await get_tree().physics_frame
		var space := get_world_3d().direct_space_state
		var best = null
		for cand in candidates:
			var n: Dictionary = cand[1]
			var from := Vector3(n.at[0], float(n.y) + 1.6, n.at[1])
			var q := PhysicsRayQueryParameters3D.create(from, focus)
			q.exclude = [player.get_rid()]
			var hit := space.intersect_ray(q)
			if hit.is_empty() or hit.position.distance_to(focus) < 4.0 or _owned_by(hit.collider, str(lm.id)):
				best = n
				break
		if best == null and not candidates.is_empty(): best = candidates[0][1]
		if best == null: continue
		var eye := Vector3(best.at[0], float(best.y) + 1.6, best.at[1])
		free_cam.look_at_from_position(eye, focus, Vector3.UP)
		free_cam.make_current()
		env.fog_enabled = true
		var file := "obj_" + str(lm.id).replace(".", "_") + ".png"
		await _shot(dir.path_join(file))
		manifest.shots.append({"file": file, "kind": "object", "object_id": lm.id, "from_node": best.id, "eye": _v(eye), "target": _v(focus)})
	var f := FileAccess.open(dir.path_join("capture.json"), FileAccess.WRITE)
	f.store_string(JSON.stringify(manifest, "  "))
	f.close()
	get_tree().quit(0)

func _owned_by(collider: Object, object_id: String) -> bool:
	var n := collider as Node
	while n != null:
		if str(n.get_meta("object_id", "")) == object_id or str(n.name) == object_id: return true
		n = n.get_parent()
	return false

func _v(p: Vector3) -> Array: return [snappedf(p.x, 0.01), snappedf(p.y, 0.01), snappedf(p.z, 0.01)]

func _landmark_focus(lm: Dictionary) -> Vector3:
	match lm.kind:
		"box": return Vector3(lm.at[0], float(lm.base) + float(lm.size[1]) * 0.5, lm.at[1])
		"cylinder": return Vector3(lm.at[0], float(lm.base) + float(lm.height) * 0.5, lm.at[1])
		"bridge":
			var a: Dictionary = nodes[lm.from]
			var b: Dictionary = nodes[lm.to]
			return Vector3((a.at[0] + b.at[0]) * 0.5, float(lm.deck_top), (a.at[1] + b.at[1]) * 0.5)
		"line":
			var p: Array = lm.path[lm.path.size() / 2]
			return Vector3(p[0], float(lm.y), p[1])
	return Vector3.ZERO

## --path="ex,ey,ez,tx,ty,tz;ex,ey,ez,tx,ty,tz;..." --frames=N --out=dir [--fov=62]
## Renders N frames along the keyframes (linear in eye and look-at target): lateral moves, turns, fly-throughs.
func _path_frames() -> void:
	var keys := []
	for k in str(options.path).split(";"):
		var v := k.split(",")
		keys.append([Vector3(float(v[0]), float(v[1]), float(v[2])), Vector3(float(v[3]), float(v[4]), float(v[5]))])
	var frames := int(options.get("frames", 90))
	var out := str(options.get("out", "user://path"))
	DirAccess.make_dir_recursive_absolute(out)
	var cam := Camera3D.new()
	cam.fov = float(options.get("fov", 62.0))
	cam.far = 1600.0
	add_child(cam)
	cam.make_current()
	player.visible = false
	hud.visible = false
	var poses := []
	for i in frames:
		var t: float = float(i) / maxf(1.0, frames - 1.0) * (keys.size() - 1)
		var seg := mini(int(t), keys.size() - 2)
		var u: float = t - seg
		var eye: Vector3 = keys[seg][0].lerp(keys[seg + 1][0], u)
		var tgt: Vector3 = keys[seg][1].lerp(keys[seg + 1][1], u)
		cam.look_at_from_position(eye, tgt, Vector3.UP)
		for j in 2: await get_tree().process_frame
		await RenderingServer.frame_post_draw
		get_viewport().get_texture().get_image().save_png(out.path_join("frame_%04d.png" % i))
		poses.append({"eye": _v(eye), "target": _v(tgt)})
	var f := FileAccess.open(out.path_join("poses.json"), FileAccess.WRITE)
	f.store_string(JSON.stringify(poses))
	f.close()
	get_tree().quit(0)

## --shot=ex,ey,ez,tx,ty,tz[,fov] --out=file.png : render any camera the review desk proposes.
func _free_shot() -> void:
	var v := str(options.shot).split(",")
	var cam := Camera3D.new()
	cam.fov = float(v[6]) if v.size() > 6 else 62.0
	cam.far = 1600.0
	add_child(cam)
	cam.look_at_from_position(Vector3(float(v[0]), float(v[1]), float(v[2])), Vector3(float(v[3]), float(v[4]), float(v[5])), Vector3.UP)
	cam.make_current()
	player.visible = false
	hud.visible = false
	var out := str(options.get("out", "user://shot.png"))
	DirAccess.make_dir_recursive_absolute(out.get_base_dir())
	await _shot(out)
	get_tree().quit(0)

# ---------------- walk test: a real capsule walks the network ----------------
func route(from: String, to: String) -> Array:
	## BFS on the street graph → list of [x, y?, z] waypoints including via points.
	var prev := {from: null}
	var queue := [from]
	while not queue.is_empty():
		var u: String = queue.pop_front()
		if u == to: break
		for pair in adjacency.get(u, []):
			if not prev.has(pair[0]):
				prev[pair[0]] = [u, pair[1]]
				queue.append(pair[0])
	if not prev.has(to): return []
	var chain := []
	var cur := to
	while prev[cur] != null:
		chain.push_front([prev[cur][0], cur, prev[cur][1]])
		cur = prev[cur][0]
	var pts := []
	for step in chain:
		var via: Array = vias.get(step[2], [])
		var a: Dictionary = nodes[step[0]]
		if via.size() > 0 and a.id != step[0]: via = via.duplicate()
		var forward := true
		for e in plan.edges:
			if e.id == step[2]: forward = e.from == step[0]
		var vs := via.duplicate()
		if not forward: vs.reverse()
		for v in vs: pts.append({"at": Vector2(v[0], v[1]), "y": null, "id": step[2] + ".via", "edge": step[2]})
		var n: Dictionary = nodes[step[1]]
		pts.append({"at": Vector2(n.at[0], n.at[1]), "y": float(n.y), "id": step[1], "edge": step[2]})
	return pts

func _walk_test() -> void:
	Engine.physics_ticks_per_second = 240
	Engine.max_physics_steps_per_frame = 16
	Engine.time_scale = 4.0
	var targets := ["A.landing", "A.platform", "B.cross.mid", "A.spawn", "H.temple.court", "D.3", "C.3", "D.3", "C.3", "L.lighthouse", "A.spawn"]
	var start: Dictionary = nodes["A.spawn"]
	player.global_position = Vector3(start.at[0], float(start.y) + 0.1, start.at[1])
	player.eye.make_current()
	for i in 20: await get_tree().physics_frame
	var report := {"legs": [], "problems": [], "distance": 0.0, "districts": {}}
	var here := "A.spawn"
	for target in targets:
		var leg := {"from": here, "to": target, "ok": true, "edges": []}
		for wp in route(here, target):
			var res: Dictionary = await _walk_to(wp)
			report.distance += res.walked
			leg.edges.append(wp.edge)
			if not res.ok:
				leg.ok = false
				report.problems.append("%s → %s：%s" % [here, wp.id, res.why])
				player.global_position = Vector3(wp.at.x, (wp.y if wp.y != null else player.global_position.y) + 0.3, wp.at.y)
				player.velocity = Vector3.ZERO
				for k in 10: await get_tree().physics_frame
			var d := str(nodes[wp.id].get("district", "")) if nodes.has(wp.id) else ""
			if d != "" and d != "<null>": report.districts[d] = true
		report.legs.append(leg)
		print("leg %s → %s %s" % [here, target, "OK" if leg.ok else "FAIL"])
		here = target
	report["districts"] = report.districts.keys()
	report["ok"] = report.problems.is_empty()
	report["masterplan_sha256"] = city.get_meta("masterplan_sha256", "")
	var out := str(options.walktest)
	var f := FileAccess.open(out, FileAccess.WRITE)
	f.store_string(JSON.stringify(report, "  "))
	f.close()
	print("walktest %s: %d problems, %.0f m, districts %s" % ["PASS" if report.ok else "FAIL", report.problems.size(), report.distance, report.districts])
	get_tree().quit(0 if report.ok else 1)

func _walk_to(wp: Dictionary) -> Dictionary:
	var target: Vector2 = wp.at
	var best := INF
	var since := 0
	var walked := 0.0
	var last := player.global_position
	for tick in 240 * 30:
		var p := player.global_position
		var flat := Vector2(p.x, p.z)
		var dist := flat.distance_to(target)
		if dist < 0.45:
			player.walking = Vector3.ZERO
			if wp.y != null and absf(p.y - float(wp.y)) > 0.45:
				return {"ok": false, "why": "到达平面位置但高度 %.2f ≠ 节点 %.2f（卡在台阶或掉落）" % [p.y, wp.y], "walked": walked}
			return {"ok": true, "walked": walked}
		var dir := (target - flat).normalized()
		player.walking = Vector3(dir.x, 0, dir.y)
		await get_tree().physics_frame
		walked += Vector2(player.global_position.x - last.x, player.global_position.z - last.z).length()
		last = player.global_position
		if player.global_position.y < float(plan.water.level):
			return {"ok": false, "why": "掉进水里 (%.1f, %.1f)" % [p.x, p.z], "walked": walked}
		if dist < best - 0.25:
			best = dist
			since = 0
		else:
			since += 1
			if since > 240 * 2:
				return {"ok": false, "why": "卡住 (%.1f, %.1f, %.1f)，距目标 %.1f m" % [p.x, p.y, p.z, dist], "walked": walked}
	return {"ok": false, "why": "超时", "walked": walked}

# ---------------- bench: frame times per entry at the window resolution ----------------
func _bench() -> void:
	hud.visible = false
	var out := {"resolution": [get_viewport().size.x, get_viewport().size.y], "adapter": RenderingServer.get_video_adapter_name(),
		"driver": RenderingServer.get_video_adapter_api_version(), "views": {}}
	for key in ["painting", "top", "street:A", "street:H", "street:B"]:
		if key.begins_with("street:"): street(key.trim_prefix("street:"))
		else: static_view(key)
		for i in 60: await get_tree().process_frame
		var times := PackedFloat64Array()
		var t0 := Time.get_ticks_usec()
		while Time.get_ticks_usec() - t0 < 4_000_000:
			var a := Time.get_ticks_usec()
			await get_tree().process_frame
			times.append((Time.get_ticks_usec() - a) / 1000.0)
		var sorted := times.duplicate()
		sorted.sort()
		var total := 0.0
		for t in times: total += t
		out.views[key] = {"avg_fps": snappedf(1000.0 * times.size() / total, 0.1), "p95_ms": snappedf(sorted[int(sorted.size() * 0.95)], 0.1),
			"draw_calls": RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_DRAW_CALLS_IN_FRAME)}
		print("bench %s %s" % [key, JSON.stringify(out.views[key])])
	var f := FileAccess.open(str(options.bench), FileAccess.WRITE)
	f.store_string(JSON.stringify(out, "  "))
	f.close()
	get_tree().quit(0)
