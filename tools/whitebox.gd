extends SceneTree
## Stage 3 · V1 whitebox: builds res://whitebox/City.scn from city.plan.json → masterplan.
## Usage: Godot --headless --path . --script res://tools/whitebox.gd -- [--output=res://whitebox]
## Terrain solids carry all ground collision; road strips are paint on top (no collision seams);
## stairs get one ramp collider per flight; bridges get a trimesh made from their own deck.

const BOTTOM := -7.0
const EYE := 1.6

var mp: Dictionary
var nodes := {}
var zones: Array = []
var city: Node3D
var vc_mat: StandardMaterial3D
var rng := RandomNumberGenerator.new()
var stats := {}

# ---------------- palette: first watercolor colour pass ----------------
var C := {}  # filled from config/art_direction.json → palette
var MOUNTAINS := []  # from art_direction.json → mountains.layers
var ART := {}
var projection_mode := "on"   # on | off (strength 0, materials only) | ids (object-ID colours, unlit)
var id_legend := {}

func idc(id: String):
	## Object-ID colour for diagnosis renders (null when not in ids mode).
	if projection_mode != "ids": return null
	if not id_legend.has(id):
		var h := hash(id)
		var col := Color.from_hsv(float(h % 1009) / 1009.0, 0.55 + float((h >> 10) % 40) / 100.0, 0.55 + float((h >> 16) % 45) / 100.0)
		id_legend[id] = col.to_html(false)
	return Color(id_legend[id])

func _initialize() -> void:
	call_deferred("run")

func fail(msg: String) -> void:
	push_error(msg)
	printerr("WHITEBOX FAILED: " + msg)
	quit(1)

func run() -> void:
	var output := "res://whitebox"
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--output="): output = arg.trim_prefix("--output=").trim_suffix("/")
		elif arg.begins_with("--projection="): projection_mode = arg.trim_prefix("--projection=")
		elif arg == "--ids": projection_mode = "ids"
	var plan = JSON.parse_string(FileAccess.get_file_as_string("res://city.plan.json"))
	if not plan is Dictionary or not plan.has("masterplan"):
		return fail("city.plan.json has no masterplan block: run .\\city.ps1 plan")
	mp = plan.masterplan
	var src_hash := FileAccess.get_sha256("res://config/masterplan.json")
	if str(mp.get("source_sha256", "")) != src_hash:
		return fail("city.plan.json masterplan is stale (source %s ≠ compiled %s)" % [src_hash.substr(0, 12), str(mp.get("source_sha256", "")).substr(0, 12)])
	if not mp.get("compiled_ok", false):
		return fail("masterplan compiled with errors")
	print("whitebox: masterplan %s sha256 %s" % [mp.version, src_hash.substr(0, 12)])
	ART = JSON.parse_string(FileAccess.get_file_as_string("res://config/art_direction.json"))
	if not ART is Dictionary: return fail("config/art_direction.json is not valid JSON")
	for k in ART.palette: C[k] = Color(ART.palette[k])
	for layer in ART.mountains.layers:
		MOUNTAINS.append([float(layer.distance), Color(layer.color), float(layer.peak), layer.get("snow", false)])
	var art_hash := FileAccess.get_sha256("res://config/art_direction.json")
	stats["art_version"] = ART.version
	stats["art_sha256"] = art_hash
	print("whitebox: art direction %s sha256 %s" % [ART.version, art_hash.substr(0, 12)])
	for n in mp.nodes: nodes[n.id] = n
	zones = mp.terrain
	rng.seed = 20261126
	vc_mat = StandardMaterial3D.new()
	vc_mat.vertex_color_use_as_albedo = true
	vc_mat.roughness = 1.0
	vc_mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	city = Node3D.new()
	city.name = "City"
	city.set_meta("masterplan_version", mp.version)
	city.set_meta("masterplan_sha256", src_hash)
	city.set_meta("art_sha256", FileAccess.get_sha256("res://config/art_direction.json"))
	city.set_meta("generator_sha256", FileAccess.get_sha256("res://tools/whitebox.gd"))
	stats["generator_sha256"] = FileAccess.get_sha256("res://tools/whitebox.gd")
	build_terrain()
	build_water()
	build_shore_rocks()
	build_quay_furniture()
	build_roads()
	build_stairs()
	build_bridges()
	build_landmarks()
	build_lots()
	build_trees()
	build_background()
	build_views()
	build_scale_refs()
	if projection_mode == "ids":
		apply_id_material()
	elif projection_mode in ["clay", "depth"]:
		apply_debug_material("res://art/debug_%s.gdshader" % projection_mode)
	elif ART.has("projection") and ART.projection.enabled:
		await apply_projection()
	stats["projection_mode"] = projection_mode
	for child in city.get_children(): own(child)
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(output))
	var packed := PackedScene.new()
	var err := packed.pack(city)
	if err != OK: return fail("pack failed %d" % err)
	err = ResourceSaver.save(packed, output + "/City.scn")
	if err != OK: return fail("save failed %d" % err)
	stats["masterplan"] = mp.version
	stats["masterplan_sha256"] = src_hash
	if projection_mode == "ids":
		var lf := FileAccess.open(output + "/ids_legend.json", FileAccess.WRITE)
		lf.store_string(JSON.stringify(id_legend, "  "))
		lf.close()
	var f := FileAccess.open(output + "/build.json", FileAccess.WRITE)
	f.store_string(JSON.stringify(stats, "  "))
	f.close()
	print("whitebox: wrote %s/City.scn %s" % [output, JSON.stringify(stats)])
	city.free()
	quit(0)

# ---------------- painting projection (stage 5 technique pulled forward as a style slice) ----------------
func apply_projection() -> void:
	var pj: Dictionary = ART.projection
	var v: Dictionary = mp.views.painting
	var eye := Vector3(v.eye[0], v.eye[1], v.eye[2])
	var target := Vector3(v.target[0], v.target[1], v.target[2])
	var cam_xf := Transform3D(Basis.looking_at(target - eye, Vector3.UP), eye)
	var fov := float(v.fov)
	var aspect := 1.5
	build_matte(cam_xf, fov, aspect, float(pj.matte_distance))
	# occlusion: distance from the painting eye to the first solid surface, per pixel (ray cast on the real colliders)
	get_root().add_child(city)
	for i in 4: await physics_frame
	var space := get_root().get_world_3d().direct_space_state
	var w := int(pj.depth_resolution[0])
	var h := int(pj.depth_resolution[1])
	var img := Image.create(w, h, false, Image.FORMAT_RF)
	var t := tan(deg_to_rad(fov) * 0.5)
	var hits := 0
	for j in h:
		for i in w:
			var u := (i + 0.5) / w
			var vv := (j + 0.5) / h
			var dir := (cam_xf.basis * Vector3((u - 0.5) * 2.0 * t * aspect, (0.5 - vv) * 2.0 * t, -1.0)).normalized()
			var hit := space.intersect_ray(PhysicsRayQueryParameters3D.create(eye, eye + dir * 4000.0))
			var d := 1.0e6
			if not hit.is_empty():
				d = (hit.position as Vector3).distance_to(eye)
				hits += 1
			img.set_pixel(i, j, Color(d, 0, 0))
	get_root().remove_child(city)
	var mat := ShaderMaterial.new()
	mat.shader = load("res://art/projection.gdshader")
	mat.set_shader_parameter("painting", load(str(pj.image)))
	mat.set_shader_parameter("depth_map", ImageTexture.create_from_image(img))
	mat.set_shader_parameter("paint_view", Projection(cam_xf.affine_inverse()))
	mat.set_shader_parameter("paint_proj", Projection.create_perspective(fov, aspect, 0.5, 6000.0))
	mat.set_shader_parameter("paint_eye", eye)
	mat.set_shader_parameter("region_mask", load(str(pj.get("region_mask", "res://art/projection/01-harbor_mask.png"))))
	for k in ["strength", "facing_min", "facing_soft", "depth_bias", "near_start", "near_end", "far_min_dist", "view_cos_full", "view_cos_zero"]:
		mat.set_shader_parameter(k, float(pj[k]))
	if projection_mode == "off": mat.set_shader_parameter("strength", 0.0)
	# art agent's material uniforms (art_direction.json → materials)
	var mats: Dictionary = ART.get("materials", {})
	for k in mats.get("textures", {}): mat.set_shader_parameter(k, load(str(mats.textures[k])))
	for k in mats.get("params", {}): mat.set_shader_parameter(k, mats.params[k])
	var applied := 0
	for mi in city.find_children("*", "MeshInstance3D", true, false):
		if mi.name == "ScaleReferences" or str(mi.name).begins_with("Facade_"): continue
		mi.material_override = mat
		applied += 1
	stats["projection"] = {"depth_px": [w, h], "depth_hits": hits, "meshes": applied, "image": pj.image}
	print("whitebox: projected painting onto %d meshes (depth %dx%d, %d hits)" % [applied, w, h, hits])

func apply_id_material() -> void:
	var mat := ShaderMaterial.new()
	mat.shader = load("res://art/debug_ids.gdshader")
	for mi in city.find_children("*", "MeshInstance3D", true, false):
		mi.material_override = mat
		mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF

func apply_debug_material(shader_path: String) -> void:
	var mat := ShaderMaterial.new()
	mat.shader = load(shader_path)
	for mi in city.find_children("*", "MeshInstance3D", true, false):
		if mi.name == "ScaleReferences" or mi.name == "MatteCard":
			mi.visible = false
			continue
		mi.material_override = mat

func build_matte(cam_xf: Transform3D, fov: float, aspect: float, dist: float) -> void:
	## Matte card far behind everything, square to the painting camera: receives the painting's sky, snow peaks and sails.
	var b := Batch.new()
	var c := cam_xf.origin - cam_xf.basis.z * dist
	var hh := tan(deg_to_rad(fov) * 0.5) * dist * 1.15
	var hw := hh * aspect
	var x := cam_xf.basis.x
	var y := cam_xf.basis.y
	var sky: Color = Color(ART.atmosphere.sky)
	b.id_color = idc("matte")
	b.quad(c - x * hw - y * hh, c + x * hw - y * hh, c + x * hw + y * hh, c - x * hw + y * hh, sky)
	var mi := mesh_node(city.get_node("Background"), "MatteCard", b, false)
	mi.set_meta("role", "matte")
	mi.set_meta("note", "绘景卡：原画机位的天空、雪山、帆船来自原画投影")

func own(n: Node) -> void:
	n.owner = city
	for c in n.get_children(): own(c)

func count(key: String, by := 1) -> void:
	stats[key] = stats.get(key, 0) + by

# ---------------- terrain sampling (mirror of tools/masterplan.py) ----------------
func v2(p) -> Vector2: return Vector2(float(p[0]), float(p[1]))

func poly2(points) -> PackedVector2Array:
	var out := PackedVector2Array()
	for p in points: out.append(v2(p))
	return out

func zone_y(zone: Dictionary, p: Vector2) -> float:
	if zone.kind == "flat": return float(zone.y)
	var a := v2(zone.from.at)
	var b := v2(zone.to.at)
	var ab := b - a
	var t := clampf((p - a).dot(ab) / ab.dot(ab), 0.0, 1.0)
	return lerpf(float(zone.from.y), float(zone.to.y), t)

func ground(p: Vector2) -> Array:
	var hit = null
	for z in zones:
		if Geometry2D.is_point_in_polygon(p, poly2(z.polygon)): hit = z
	if hit == null: return [float(mp.water.level), null]
	return [zone_y(hit, p), hit]

func gy(p: Vector2) -> float: return ground(p)[0]

# ---------------- mesh helpers ----------------
class Batch:
	var st := SurfaceTool.new()
	var faces := PackedVector3Array()
	var used := false
	var kind := 0.0      # surface class → vertex alpha (kind/15); see art/watercolor_surface.gdshaderinc
	var id_color = null  # diagnosis mode: flat colour per object ID
	func _init() -> void: st.begin(Mesh.PRIMITIVE_TRIANGLES)
	func tri(a: Vector3, b: Vector3, c: Vector3, col: Color, collide := false) -> void:
		var n := (b - a).cross(c - a)
		if n.length_squared() < 1e-12: return
		n = n.normalized()
		var cc: Color = col if id_color == null else id_color
		cc.a = kind / 15.0
		for v in [a, b, c]:
			st.set_color(cc)
			st.set_normal(n)
			st.add_vertex(v)
		used = true
		if collide: faces.append_array([a, b, c])
	func quad(a: Vector3, b: Vector3, c: Vector3, d: Vector3, col: Color, collide := false) -> void:
		tri(a, b, c, col, collide)
		tri(a, c, d, col, collide)
	## Oriented box. xf maps the unit cube [-0.5,0.5]^3 scaled by size. Faces wind so normals point outwards.
	func box(xf: Transform3D, size: Vector3, side: Color, top = null, bottom = null, collide := false) -> void:
		var h := size * 0.5
		var p := func(x, y, z): return xf * Vector3(x * h.x, y * h.y, z * h.z)
		var t: Color = side if top == null else top
		var btm: Color = side if bottom == null else bottom
		quad(p.call(-1, 1, -1), p.call(-1, 1, 1), p.call(1, 1, 1), p.call(1, 1, -1), t, collide)      # +y
		quad(p.call(-1, -1, -1), p.call(1, -1, -1), p.call(1, -1, 1), p.call(-1, -1, 1), btm, collide) # -y
		quad(p.call(-1, -1, 1), p.call(1, -1, 1), p.call(1, 1, 1), p.call(-1, 1, 1), side, collide)    # +z
		quad(p.call(1, -1, -1), p.call(-1, -1, -1), p.call(-1, 1, -1), p.call(1, 1, -1), side, collide) # -z
		quad(p.call(1, -1, 1), p.call(1, -1, -1), p.call(1, 1, -1), p.call(1, 1, 1), side, collide)    # +x
		quad(p.call(-1, -1, -1), p.call(-1, -1, 1), p.call(-1, 1, 1), p.call(-1, 1, -1), side, collide) # -x
	func mesh() -> ArrayMesh: return st.commit()

func mesh_node(parent: Node, title: String, batch: Batch, shadows := true) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.name = title
	mi.mesh = batch.mesh()
	mi.material_override = vc_mat
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_ON if shadows else GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	parent.add_child(mi)
	count("draw_meshes")
	return mi

func group(parent: Node, title: String) -> Node3D:
	var g := Node3D.new()
	g.name = title
	parent.add_child(g)
	return g

func static_body(parent: Node, title: String, meta := {}) -> StaticBody3D:
	var b := StaticBody3D.new()
	b.name = title
	for k in meta: b.set_meta(k, meta[k])
	parent.add_child(b)
	return b

func add_box_shape(body: StaticBody3D, xf: Transform3D, size: Vector3) -> void:
	var cs := CollisionShape3D.new()
	var s := BoxShape3D.new()
	s.size = size
	cs.shape = s
	cs.transform = xf
	body.add_child(cs)
	count("colliders")

func add_trimesh(body: StaticBody3D, faces: PackedVector3Array) -> void:
	if faces.is_empty(): return
	var cs := CollisionShape3D.new()
	var s := ConcavePolygonShape3D.new()
	s.backface_collision = true
	s.set_faces(faces)
	cs.shape = s
	body.add_child(cs)
	count("colliders")

func yaw_xf(center: Vector3, yaw_deg: float) -> Transform3D:
	return Transform3D(Basis(Vector3.UP, deg_to_rad(yaw_deg)), center)

func tint(c: Color, amount := 0.04) -> Color:
	return Color(clampf(c.r + rng.randf_range(-amount, amount), 0, 1), clampf(c.g + rng.randf_range(-amount, amount), 0, 1), clampf(c.b + rng.randf_range(-amount, amount), 0, 1))

# ---------------- terrain ----------------
func zone_colour(z: Dictionary) -> Color:
	match z.district:
		"A": return C.paving if z.id == "A.lowtown" else C.terrace
		"B": return C.paving
		"L": return C.cape
		"C", "D": return C.valley
		"H": return C.woods if not z.walkable else (C.terrace if z.id == "H.temple" else C.hill)
	return C.paving

func build_terrain() -> void:
	var g := group(city, "Terrain")
	var body := static_body(g, "TerrainCollision", {"role": "terrain"})
	for z in zones:
		var pts := poly2(z.polygon)
		var idx := Geometry2D.triangulate_polygon(pts)
		if idx.is_empty():
			push_warning("cannot triangulate " + z.id)
			continue
		var b := Batch.new()
		b.id_color = idc(z.id)
		b.kind = 7.0 if (z.district == "BG" or not z.walkable or z.district in ["C", "D"]) else 5.0
		var top := zone_colour(z)
		var tris := []
		for i in range(0, idx.size(), 3):
			tris.append([pts[idx[i]], pts[idx[i + 1]], pts[idx[i + 2]]])
		if z.kind == "ramp": tris = subdivide(tris, 8.0 if z.district == "BG" else 2.0)
		for t in tris:
			var vs := []
			for p in t: vs.append(Vector3(p.x, zone_y(z, p), p.y))
			# make every top triangle face up
			if (vs[1] - vs[0]).cross(vs[2] - vs[0]).y < 0: vs.reverse()
			var col := top
			if z.district == "BG":
				# hinterland: forest green near town, cooler and paler as it climbs away (aerial perspective)
				var hy: float = (vs[0].y + vs[1].y + vs[2].y) / 3.0
				col = C.hinterland_near.lerp(C.hinterland_far, clampf((hy - 4.0) / 42.0, 0.0, 1.0))
				col = col.lerp(C.valley, 0.25 * float(hash(Vector2(vs[0].x, vs[0].z)) % 3) / 2.0)
			b.tri(vs[0], vs[1], vs[2], col, true)
		var ccw := 0.0
		for i in pts.size(): ccw += pts[i].x * pts[(i + 1) % pts.size()].y - pts[(i + 1) % pts.size()].x * pts[i].y
		b.kind = 4.0
		var wall: Color = C.quay_wall if z.id in ["A.lowtown", "B.bank", "L.cape", "C.valley", "D.valley"] else C.wall_stone
		if z.district == "BG": wall = C.rock.darkened(0.15).lerp(C.hinterland_near, 0.45)  # vegetated rock, not raw render
		elif z.district == "H": wall = C.wall_stone.lerp(C.hinterland_near, 0.3)
		for i in pts.size():
			var a := pts[i]
			var c := pts[(i + 1) % pts.size()]
			var ta := Vector3(a.x, zone_y(z, a), a.y)
			var tc := Vector3(c.x, zone_y(z, c), c.y)
			var ba := Vector3(a.x, BOTTOM, a.y)
			var bc := Vector3(c.x, BOTTOM, c.y)
			# outward normal = edge rotated away from the interior
			var e := c - a
			var outward := Vector3(e.y, 0, -e.x) if ccw > 0 else Vector3(-e.y, 0, e.x)
			var q := [ba, bc, tc, ta]
			if (bc - ba).cross(ta - ba).dot(outward) < 0: q = [bc, ba, ta, tc]
			b.quad(q[0], q[1], q[2], q[3], wall, true)
		var mi := mesh_node(g, z.id, b)
		mi.set_meta("role", "terrain")
		mi.set_meta("district", z.district)
		mi.set_meta("provenance", z.provenance)
		add_trimesh(body, b.faces)
		count("terrain_zones")
	# sea floor so a fall never goes on forever (runtime respawns below the water line)
	add_box_shape(body, Transform3D(Basis(), Vector3(0, BOTTOM - 0.5, -20)), Vector3(600, 1, 600))

func subdivide(tris: Array, max_edge: float) -> Array:
	## Split the longest edge until every edge is short, so a clamped ramp is sampled densely.
	var out := []
	var stack := tris.duplicate()
	while not stack.is_empty():
		var t: Array = stack.pop_back()
		var l := [t[0].distance_to(t[1]), t[1].distance_to(t[2]), t[2].distance_to(t[0])]
		var k := 0
		if l[1] > l[k]: k = 1
		if l[2] > l[k]: k = 2
		if l[k] <= max_edge:
			out.append(t)
			continue
		var a: Vector2 = t[k]
		var b: Vector2 = t[(k + 1) % 3]
		var c: Vector2 = t[(k + 2) % 3]
		var m := (a + b) * 0.5
		stack.append([a, m, c])
		stack.append([m, b, c])
	return out

func build_shore_rocks() -> void:
	var b := Batch.new()
	b.kind = 4.0
	b.id_color = idc("shore.rocks")
	rng.seed = 99
	for z in zones:
		if not z.district in ["L", "B", "C"]: continue
		var pts := poly2(z.polygon)
		for i in pts.size():
			var a := pts[i]
			var c := pts[(i + 1) % pts.size()]
			var n2 := (c - a).normalized().orthogonal()
			if ground(a.lerp(c, 0.5) + n2 * 1.5)[1] != null: n2 = -n2
			if ground(a.lerp(c, 0.5) + n2 * 1.5)[1] != null: continue  # not a water edge
			var length := a.distance_to(c)
			var k := 0.0
			while k < length:
				# rubble apron: a wide low boulder in the water, a smaller one against the bank above it
				var edge := a.lerp(c, k / length)
				var wl := float(mp.water.level)
				var land_y := gy(edge)
				var q := edge + n2 * rng.randf_range(1.0, 3.5)
				var r := rng.randf_range(1.6, 3.0)
				prism(b, Vector3(q.x, wl - 1.0, q.y), r, rng.randf_range(1.2, 2.2), 6, C.rock.darkened(0.08), C.rock.lightened(0.05))
				var q2 := edge + n2 * rng.randf_range(0.0, 1.2)
				prism(b, Vector3(q2.x, wl - 0.5, q2.y), r * 0.7, land_y - wl + rng.randf_range(-0.8, 0.2), 5, C.rock, C.rock.lightened(0.12))
				k += rng.randf_range(1.6, 3.2)
	for z in zones:
		if z.district != "L": continue
		var lp := poly2(z.polygon)
		var placed := 0
		var tries := 0
		while placed < 6 and tries < 200:
			tries += 1
			var bb := Rect2(lp[0], Vector2.ZERO)
			for p in lp: bb = bb.expand(p)
			var q := Vector2(rng.randf_range(bb.position.x, bb.end.x), rng.randf_range(bb.position.y, bb.end.y))
			if not Geometry2D.is_point_in_polygon(q, lp): continue
			var clear := true
			for e in mp.edges:
				if not str(e.id).begins_with("L.") and e.id != "BL.path": continue
				var a2 := v2(nodes[e.from].at)
				var c2 := v2(nodes[e.to].at)
				if Geometry2D.get_closest_point_to_segment(q, a2, c2).distance_to(q) < 3.5: clear = false
			if q.distance_to(Vector2(-10, 40)) < 6.0: clear = false
			if not clear: continue
			var y0 := gy(q)
			prism(b, Vector3(q.x, y0 - 0.5, q.y), rng.randf_range(1.4, 2.6), rng.randf_range(2.0, 4.0), 5, C.rock, C.rock.lightened(0.1))
			placed += 1
	mesh_node(city, "ShoreRocks", b).set_meta("role", "shore")

func build_water() -> void:
	var b := Batch.new()
	b.kind = 6.0
	b.id_color = idc("water")
	var y := float(mp.water.level)
	var rows := [-1000.0, -150.0, -60.0, 0.0, 40.0, 400.0]
	for i in rows.size() - 1:
		var z0: float = rows[i]
		var z1: float = rows[i + 1]
		var c0: Color = C.sea_far.lerp(C.sea_near, clampf((z0 + 150.0) / 190.0, 0.0, 1.0))
		var c1: Color = C.sea_far.lerp(C.sea_near, clampf((z1 + 150.0) / 190.0, 0.0, 1.0))
		b.quad(Vector3(-1000, y, z0), Vector3(-1000, y, z1), Vector3(1000, y, z1), Vector3(1000, y, z0), c0.lerp(c1, 0.5))
	var mi := mesh_node(city, "Water", b, false)
	mi.set_meta("role", "water")

# ---------------- roads: paint strips over the terrain ----------------
func edge_points(e: Dictionary) -> Array:
	var src = null
	for raw in mp_edges_raw():
		if raw.id == e.id: src = raw
	var pts := [v2(nodes[e.from].at)]
	if src != null and src.has("via"):
		for v in src.via: pts.append(v2(v))
	pts.append(v2(nodes[e.to].at))
	return pts

var _raw_edges = null
func mp_edges_raw() -> Array:
	# compiled edges drop "via"; read it back from the source file (same hash was verified).
	if _raw_edges == null:
		_raw_edges = JSON.parse_string(FileAccess.get_file_as_string("res://config/masterplan.json")).edges
	return _raw_edges

func build_roads() -> void:
	var b := Batch.new()
	b.kind = 5.0
	for e in mp.edges:
		if not e.kind in ["street", "path"]: continue
		var pts := edge_points(e)
		b.id_color = idc("road." + str(e.id))
		var w := float(e.width)
		# valley lanes: paint 1.5 m of stone paving each side so streets do not read as grass
		var dn = nodes[e.from].get("district")
		if dn in ["C", "D"] or nodes[e.to].get("district") in ["C", "D"]: w += 3.0
		var col: Color = C.paving_hi if e.kind == "street" else C.stone
		for i in pts.size() - 1:
			var a: Vector2 = pts[i]
			var c: Vector2 = pts[i + 1]
			var n := int(ceil(a.distance_to(c) / 1.5))
			var side := (c - a).normalized().orthogonal() * w * 0.5
			for k in n:
				var p0 := a.lerp(c, float(k) / n)
				var p1 := a.lerp(c, float(k + 1) / n)
				var y0 := gy(p0) + 0.03
				var y1 := gy(p1) + 0.03
				b.quad(Vector3(p0.x - side.x, y0, p0.y - side.y), Vector3(p1.x - side.x, y1, p1.y - side.y),
					Vector3(p1.x + side.x, y1, p1.y + side.y), Vector3(p0.x + side.x, y0, p0.y + side.y), col)
		# joint discs at both ends hide gaps where strips meet at an angle (shared cross-section idea)
		for p in [pts[0], pts[-1]]:
			disc(b, Vector3(p.x, gy(p) + 0.031, p.y), w * 0.5, col)
		count("road_edges")
	mesh_node(city, "Roads", b, false).set_meta("role", "road")

func disc(b: Batch, c: Vector3, r: float, col: Color) -> void:
	var seg := 10
	for i in seg:
		var a0 := TAU * i / seg
		var a1 := TAU * (i + 1) / seg
		b.tri(c, c + Vector3(cos(a1) * r, 0, sin(a1) * r), c + Vector3(cos(a0) * r, 0, sin(a0) * r), col)

# ---------------- stairs: stepped visual + one ramp collider per flight ----------------
func build_stairs() -> void:
	var g := group(city, "Stairs")
	var b := Batch.new()
	b.kind = 4.0
	for e in mp.edges:
		if e.kind != "stair": continue
		var f: Dictionary = e.flight
		b.id_color = idc("stair." + str(e.id))
		var lo := Vector3(f.lower[0], f.lower[1], f.lower[2])
		var hi := Vector3(f.upper[0], f.upper[1], f.upper[2])
		var flat := Vector3(hi.x - lo.x, 0, hi.z - lo.z)
		var run := flat.length()
		var dir := flat / run
		var rise := hi.y - lo.y
		var steps := maxi(1, int(ceil(rise / 0.17)))
		var w := float(e.width)
		var basis := Basis(Vector3.UP, atan2(dir.x, dir.z))
		var low_floor := lo.y - 0.25 if not nodes[e.from].structure and not nodes[e.to].structure else float(mp.water.level) - 0.6
		for i in steps:
			var y_top := lo.y + rise * (i + 1) / steps
			var c0 := lo + dir * (run * i / steps)
			var c1 := lo + dir * (run * (i + 1) / steps)
			var center := (c0 + c1) * 0.5
			center.y = (y_top + low_floor) * 0.5
			b.box(Transform3D(basis, center), Vector3(w, y_top - low_floor, run / steps + 0.01), C.wall_stone, tint(C.stone, 0.02))
		# low cheek walls make the flight read from far away
		for s in [-1, 1]:
			var cheek_c: Vector3 = (lo + hi) * 0.5 + basis.x * (w * 0.5 + 0.12) * s
			var cheek_len := Vector3(run, rise, 0).length()
			var cheek_xf := Transform3D(basis * Basis(Vector3.RIGHT, -atan2(rise, run)), cheek_c + Vector3.UP * 0.35)
			b.box(cheek_xf, Vector3(0.24, 0.5, cheek_len), C.quay_wall)
		var body := static_body(g, e.id, {"role": "stair", "edge": e.id, "provenance": e.provenance})
		# ramp: top surface on the line lo→hi, extended 0.5 m below the foot so there is no lip
		var slope := (hi - lo).normalized()
		var length := (hi - lo).length() + 0.5
		var normal := slope.cross(basis.x).normalized()
		if normal.y < 0: normal = -normal
		var mid := (lo - slope * 0.5 + hi) * 0.5 - normal * 0.2
		var ramp_basis := Basis(basis.x, normal, basis.x.cross(normal).normalized())
		add_box_shape(body, Transform3D(ramp_basis, mid), Vector3(w, 0.4, length))
		if nodes[e.from].structure or nodes[e.to].structure:
			var landing_id: String = e.from if nodes[e.from].structure else e.to
			var land: Dictionary = nodes[landing_id]
			var lc := Vector3(land.at[0], float(land.y) - 0.15, land.at[1])
			b.kind = 3.0
			b.box(Transform3D(basis, lc), Vector3(w + 1.2, 0.3, 3.0), C.timber)
			add_box_shape(body, Transform3D(basis, lc), Vector3(w + 1.2, 0.3, 3.0))
			for s in [-1, 1]:
				b.box(Transform3D(basis, lc + basis.x * (w * 0.5 + 0.5) * s + Vector3.DOWN * 1.8), Vector3(0.25, 3.6, 0.25), C.timber)
		b.kind = 4.0
		count("stairs")
	mesh_node(g, "StairSteps", b)

# ---------------- bridges ----------------
func build_bridges() -> void:
	var g := group(city, "Bridges")
	for lm in mp.landmarks:
		if lm.kind != "bridge": continue
		var ids := [lm.from]
		if lm.get("crown"): ids.append(lm.crown)
		ids.append(lm.to)
		var a := Vector3(nodes[lm.from].at[0], nodes[lm.from].y, nodes[lm.from].at[1])
		var c := Vector3(nodes[lm.to].at[0], nodes[lm.to].y, nodes[lm.to].at[1])
		var span := Vector2(c.x - a.x, c.z - a.z).length()
		var dir := Vector3(c.x - a.x, 0, c.z - a.z) / span
		var side := Vector3(-dir.z, 0, dir.x)
		var w := float(lm.width)
		var crown_y := float(nodes[lm.crown].y) if lm.get("crown") else maxf(a.y, c.y)
		var water := float(mp.water.level)
		var b := Batch.new()
		b.kind = 4.0
		b.id_color = idc(lm.id)
		var body := static_body(g, lm.id, {"role": "bridge", "object_id": lm.id, "provenance": lm.provenance})
		var n := 24
		var ext := 0.8   # run deck 0.8 m onto each bank
		var deck := func(s: float) -> float:
			var t := clampf(s / span, 0.0, 1.0)
			var base := lerpf(a.y, c.y, t)
			return base + (crown_y - maxf(a.y, c.y)) * 4.0 * t * (1.0 - t) if lm.get("crown") else base
		var soffit_crown := crown_y - float(lm.soffit_below_deck)
		var arch := func(s: float) -> float:
			var t := clampf(s / span, 0.0, 1.0)
			return water + (soffit_crown - water) * pow(sin(PI * t), 0.55)
		var stone: Color = C.stone
		for i in n:
			var s0 := -ext + (span + 2 * ext) * i / n
			var s1 := -ext + (span + 2 * ext) * (i + 1) / n
			var p0 := a + dir * s0
			var p1 := a + dir * s1
			var y0: float = deck.call(s0)
			var y1: float = deck.call(s1)
			var u0: float = minf(arch.call(s0), y0 - 0.3) if s0 > 0 and s0 < span else y0 - 0.3
			var u1: float = minf(arch.call(s1), y1 - 0.3) if s1 > 0 and s1 < span else y1 - 0.3
			var l0 := p0 - side * w * 0.5
			var r0 := p0 + side * w * 0.5
			var l1 := p1 - side * w * 0.5
			var r1 := p1 + side * w * 0.5
			var top: Color = C.paving_hi
			b.quad(Vector3(l0.x, y0, l0.z), Vector3(r0.x, y0, r0.z), Vector3(r1.x, y1, r1.z), Vector3(l1.x, y1, l1.z), top, true)
			b.quad(Vector3(l0.x, u0, l0.z), Vector3(l1.x, u1, l1.z), Vector3(r1.x, u1, r1.z), Vector3(r0.x, u0, r0.z), C.quay_wall)
			for e2 in [[l0, l1], [r0, r1]]:
				var q0: Vector3 = e2[0]
				var q1: Vector3 = e2[1]
				b.quad(Vector3(q0.x, u0, q0.z), Vector3(q1.x, u1, q1.z), Vector3(q1.x, y1, q1.z), Vector3(q0.x, y0, q0.z), stone)
				# parapet over the water only, so walkers can turn onto the bridge at the bank
				if s0 >= 0.0 and s1 <= span + 0.01:
					b.quad(Vector3(q0.x, y0, q0.z), Vector3(q1.x, y1, q1.z), Vector3(q1.x, y1 + 1.0, q1.z), Vector3(q0.x, y0 + 1.0, q0.z), stone, true)
		add_trimesh(body, b.faces)
		var mi := mesh_node(g, lm.id + ".mesh", b)
		mi.set_meta("object_id", lm.id)
		count("bridges")

# ---------------- landmarks ----------------
func roof(b: Batch, xf: Transform3D, w: float, d: float, rise: float, over: float, col: Color, under: Color, front_over := -1.0) -> void:
	## Gable roof, ridge along local x, eaves at local y = 0. front_over (>=0) sets a different overhang on the +z side.
	var saved_kind := b.kind
	b.kind = 1.0
	var fo := over if front_over < 0.0 else front_over
	var hw := w * 0.5 + over
	var hd := d * 0.5 + over
	var hf := d * 0.5 + fo
	var p := func(x, y, z): return xf * Vector3(x, y, z)
	var drop := over * rise / (d * 0.5)
	var fdrop := fo * rise / (d * 0.5)
	b.quad(p.call(-hw, -fdrop, hf), p.call(hw, -fdrop, hf), p.call(hw, rise, 0), p.call(-hw, rise, 0), col)
	b.quad(p.call(hw, -drop, -hd), p.call(-hw, -drop, -hd), p.call(-hw, rise, 0), p.call(hw, rise, 0), col)
	b.quad(p.call(-hw, -fdrop - 0.06, hf), p.call(-hw, -drop - 0.06, -hd), p.call(hw, -drop - 0.06, -hd), p.call(hw, -fdrop - 0.06, hf), under)
	b.tri(p.call(-w * 0.5, 0, d * 0.5), p.call(-w * 0.5, rise, 0), p.call(-w * 0.5, 0, -d * 0.5), col.lightened(0.05))
	b.tri(p.call(w * 0.5, 0, -d * 0.5), p.call(w * 0.5, rise, 0), p.call(w * 0.5, 0, d * 0.5), col.lightened(0.05))
	b.kind = saved_kind

func face_quad(b: Batch, xf: Transform3D, x0: float, y0: float, x1: float, y1: float, z: float, col: Color) -> void:
	var saved_kind := b.kind
	b.kind = 3.0
	b.quad(xf * Vector3(x0, y0, z), xf * Vector3(x1, y0, z), xf * Vector3(x1, y1, z), xf * Vector3(x0, y1, z), col)
	b.kind = saved_kind

func prism(b: Batch, center: Vector3, r: float, h: float, sides: int, col: Color, top = null) -> void:
	for i in sides:
		var a0 := TAU * i / sides
		var a1 := TAU * (i + 1) / sides
		var p0 := center + Vector3(cos(a0) * r, 0, sin(a0) * r)
		var p1 := center + Vector3(cos(a1) * r, 0, sin(a1) * r)
		b.quad(p1, p0, p0 + Vector3.UP * h, p1 + Vector3.UP * h, col)
		b.tri(center + Vector3.UP * h, p1 + Vector3.UP * h, p0 + Vector3.UP * h, col if top == null else top)

func cone(b: Batch, base: Vector3, r: float, h: float, sides: int, col: Color) -> void:
	for i in sides:
		var a0 := TAU * i / sides
		var a1 := TAU * (i + 1) / sides
		b.tri(base + Vector3(cos(a1) * r, 0, sin(a1) * r), base + Vector3(cos(a0) * r, 0, sin(a0) * r), base + Vector3.UP * h, col)

func build_landmarks() -> void:
	var g := group(city, "Landmarks")
	for lm in mp.landmarks:
		match lm.kind:
			"box": landmark_box(g, lm)
			"cylinder": lighthouse(g, lm)
			"line":
				if lm.id == "rail.line": railway(g, lm)
				else: arcade(g, lm)

func landmark_box(g: Node3D, lm: Dictionary) -> void:
	var b := Batch.new()
	b.kind = 2.0
	b.id_color = idc(lm.id)
	var body := static_body(g, lm.id, {"role": "landmark", "object_id": lm.id, "provenance": lm.provenance})
	var w: float = lm.size[0]
	var h: float = lm.size[1]
	var d: float = lm.size[2]
	var base := float(lm.base)
	var xf := yaw_xf(Vector3(lm.at[0], base, lm.at[1]), float(lm.get("yaw", 0)))
	match lm.id:
		"building.station":
			var pas: Dictionary = lm.get("passage", {})
			if pas.is_empty():
				b.box(xf * Transform3D(Basis(), Vector3(0, h * 0.5 - 0.3, 0)), Vector3(w, h + 0.6, d), C.brick, C.brick)
				add_box_shape(body, xf * Transform3D(Basis(), Vector3(0, h * 0.5, 0)), Vector3(w, h, d))
			else:
				# pass-through bay (过街楼): solid west part, east pier, and the floor above the opening
				var x0: float = -w * 0.5 + float(pas.x[0])
				var x1: float = -w * 0.5 + float(pas.x[1])
				var ch := float(pas.clear_height)
				for seg in [[-w * 0.5, x0, 0.0, h], [x1, w * 0.5, 0.0, h], [x0, x1, ch, h]]:
					var sx: float = (seg[0] + seg[1]) * 0.5
					var sw: float = seg[1] - seg[0]
					var sy: float = (seg[2] + seg[3]) * 0.5
					var sh: float = seg[3] - seg[2]
					b.box(xf * Transform3D(Basis(), Vector3(sx, sy - (0.3 if seg[2] == 0.0 else 0.0), 0)), Vector3(sw, sh + (0.6 if seg[2] == 0.0 else 0.0), d), C.brick, C.brick, C.eave_dark)
					add_box_shape(body, xf * Transform3D(Basis(), Vector3(sx, sy, 0)), Vector3(sw, sh, d))
				# arch heads on both faces so the opening reads as a gate
				for zf in [d * 0.5 + 0.02, -d * 0.5 - 0.02]:
					face_quad(b, xf, x0 - 0.25, ch - 0.05, x1 + 0.25, ch + 0.45, zf, C.brick_light)
			roof(b, xf * Transform3D(Basis(), Vector3(0, h, 0)), w, d, 2.2, 0.6, C.tile, C.eave_dark)
			# great arched window and ground-floor arcade on the plaza side (+z)
			face_quad(b, xf, -5.5, 1.2, 1.5, 5.4, d * 0.5 + 0.02, C.glass)
			for i in 7:
				face_quad(b, xf, -13.0 + i * 3.8, 0.0, -11.4 + i * 3.8, 2.6, d * 0.5 + 0.02, C.door)
			for part in lm.get("parts", []):
				var pc := Vector3(part.at[0], base, part.at[1])
				var ps := Vector3(part.size[0], part.size[1], part.size[2])
				b.box(Transform3D(Basis(), pc + Vector3.UP * ps.y * 0.5), ps, C.brick_light)
				add_box_shape(body, Transform3D(Basis(), pc + Vector3.UP * ps.y * 0.5), ps)
				cone(b, pc + Vector3.UP * ps.y, ps.x * 0.8, 2.6, 4, C.tile)
				var clock := Transform3D(Basis(), pc + Vector3(0, ps.y - 2.4, ps.z * 0.5 + 0.03))
				disc_vertical(b, clock, 1.1, C.white)
		"building.market", "building.market.west":
			# open hall: posts + deep roof whose underside reads as one continuous dark band
			var bays := 5 if lm.id == "building.market" else 4
			for row in [-1, 1]:
				for i in bays + 1:
					var px := -w * 0.5 + w * i / bays
					var pxf := xf * Transform3D(Basis(), Vector3(px, h * 0.5, row * d * 0.5))
					b.kind = 3.0
					b.box(pxf, Vector3(0.35, h, 0.35), C.timber)
					b.kind = 2.0
					add_box_shape(body, pxf, Vector3(0.35, h, 0.35))
			b.box(xf * Transform3D(Basis(), Vector3(0, h - 0.25, 0)), Vector3(w + 0.4, 0.5, d + 0.4), C.timber, C.timber, C.eave_dark)
			roof(b, xf * Transform3D(Basis(), Vector3(0, h, 0)), w, d, 2.2, 2.0, C.tile_dark, C.eave_dark, 1.2)
			var under := xf * Transform3D(Basis(), Vector3(0, 0.035, 0))
			b.quad(under * Vector3(-w * 0.5 - 1.5, 0, d * 0.5 + 1.8), under * Vector3(w * 0.5 + 1.5, 0, d * 0.5 + 1.8), under * Vector3(w * 0.5 + 1.5, 0, -d * 0.5), under * Vector3(-w * 0.5 - 1.5, 0, -d * 0.5), C.market_floor_shade)
			# back wall and stall counters along the land side (-z), leaving the quay side open
			b.box(xf * Transform3D(Basis(), Vector3(0, h * 0.5, -d * 0.5 + 0.15)), Vector3(w, h, 0.3), C.plaster_warm)
			add_box_shape(body, xf * Transform3D(Basis(), Vector3(0, h * 0.5, -d * 0.5 + 0.15)), Vector3(w, h, 0.3))
			for i in bays:
				var sx := -w * 0.5 + w * (i + 0.5) / bays
				var cxf := xf * Transform3D(Basis(), Vector3(sx, 0.45, -d * 0.5 + 1.2))
				b.box(cxf, Vector3(w / bays - 0.9, 0.9, 1.1), C.timber, C.canvas)
				add_box_shape(body, cxf, Vector3(w / bays - 0.9, 0.9, 1.1))
		"building.platform":
			for i in 5:
				for row in [-1, 1]:
					var pxf := xf * Transform3D(Basis(), Vector3(-w * 0.5 + w * i / 4.0, h * 0.5, row * (d * 0.5 - 0.3)))
					b.kind = 3.0
					b.box(pxf, Vector3(0.25, h, 0.25), C.timber)
					b.kind = 2.0
					add_box_shape(body, pxf, Vector3(0.25, h, 0.25))
			roof(b, xf * Transform3D(Basis(), Vector3(0, h, 0)), w, d, 1.0, 0.5, C.tile_dark, C.eave_dark)
		"skyline.pavilion":
			b.box(xf * Transform3D(Basis(), Vector3(0, h * 0.5, 0)), Vector3(w, h, d), C.temple_wall)
			add_box_shape(body, xf * Transform3D(Basis(), Vector3(0, h * 0.5, 0)), Vector3(w, h, d))
			roof(b, xf * Transform3D(Basis(), Vector3(0, h, 0)), w, d, 2.6, 1.4, C.tile_dark, C.eave_dark)
			roof(b, xf * Transform3D(Basis(), Vector3(0, h + 2.2, 0)), w * 0.6, d * 0.6, 1.8, 0.9, C.tile, C.eave_dark)
			face_quad(b, xf, -1.5, 0, 1.5, 3.2, d * 0.5 + 0.02, C.door)
			# yellow forecourt walls (the painting's temple wall), with the gate gap on the stair axis
			var gate: Dictionary = nodes["H.temple.gate"]
			var court := Vector3(gate.at[0], base, gate.at[1] + 0.2)
			for s in [-1, 1]:
				var wxf := Transform3D(Basis(), court + Vector3(s * 7.0, 1.0, 0))
				b.box(wxf, Vector3(10, 2.0, 0.6), C.temple_yellow, C.tile)
				add_box_shape(body, wxf, Vector3(10, 2.0, 0.6))
		_:
			b.box(xf * Transform3D(Basis(), Vector3(0, h * 0.5, 0)), Vector3(w, h, d), C.plaster)
			add_box_shape(body, xf * Transform3D(Basis(), Vector3(0, h * 0.5, 0)), Vector3(w, h, d))
	var mi := mesh_node(body, "Mesh", b)
	mi.set_meta("object_id", lm.id)
	count("landmarks")

func disc_vertical(b: Batch, xf: Transform3D, r: float, col: Color) -> void:
	for i in 12:
		var a0 := TAU * i / 12
		var a1 := TAU * (i + 1) / 12
		b.tri(xf * Vector3.ZERO, xf * Vector3(cos(a0) * r, sin(a0) * r, 0), xf * Vector3(cos(a1) * r, sin(a1) * r, 0), col)

func lighthouse(g: Node3D, lm: Dictionary) -> void:
	var b := Batch.new()
	b.kind = 2.0
	b.id_color = idc(lm.id)
	var body := static_body(g, lm.id, {"role": "landmark", "object_id": lm.id, "provenance": lm.provenance})
	var base := Vector3(lm.at[0], float(lm.base), lm.at[1])
	var r := float(lm.radius)
	var h := float(lm.height)
	var bands := 5
	for i in bands:
		var rr := lerpf(r, r * 0.75, float(i) / bands)
		prism(b, base + Vector3.UP * (h * 0.78 * i / bands), rr, h * 0.78 / bands, 14, C.red if i % 2 == 0 else C.white)
	prism(b, base + Vector3.UP * h * 0.78, r * 0.9, h * 0.12, 10, C.glass)
	cone(b, base + Vector3.UP * h * 0.9, r * 1.0, h * 0.1, 10, C.red)
	add_box_shape(body, Transform3D(Basis(), base + Vector3.UP * h * 0.5), Vector3(r * 1.6, h, r * 1.6))
	mesh_node(body, "Mesh", b).set_meta("object_id", lm.id)
	count("landmarks")

func railway(g: Node3D, lm: Dictionary) -> void:
	var b := Batch.new()
	b.id_color = idc(lm.id)
	var body := static_body(g, lm.id, {"role": "landmark", "object_id": lm.id, "provenance": lm.provenance})
	var y := float(lm.y)
	var path: Array = lm.path
	for i in path.size() - 1:
		var a := Vector3(path[i][0], y + 0.04, path[i][1])
		var c := Vector3(path[i + 1][0], y + 0.04, path[i + 1][1])
		var dir := (c - a).normalized()
		var side := Vector3(-dir.z, 0, dir.x)
		b.quad(a - side * 1.3, c - side * 1.3, c + side * 1.3, a + side * 1.3, C.rail)
	# a three-car train parked at the platform, nose at the buffer stop
	var last := Vector3(path[-1][0], y, path[-1][1])
	var prev := Vector3(path[-2][0], y, path[-2][1])
	var back := (prev - last).normalized()
	for k in 2:
		var center := last + back * (6.0 + k * 10.4) + Vector3.UP * 1.95
		var xf := Transform3D(Basis(Vector3.UP, atan2(back.x, back.z)), center)
		b.box(xf, Vector3(2.8, 3.1, 10.0), C.train, C.tile_dark)
		add_box_shape(body, xf, Vector3(2.8, 3.1, 10.0))
		for wdw in 6:
			for s in [-1, 1]:
				var wq := xf * Transform3D(Basis(), Vector3(s * 1.41, 0.5, -4.0 + wdw * 1.6))
				b.box(wq, Vector3(0.02, 0.8, 0.9), C.canvas)
	mesh_node(body, "Mesh", b).set_meta("object_id", lm.id)
	count("landmarks")

func arcade(g: Node3D, lm: Dictionary) -> void:
	## Dark arch openings on the face of the retaining wall that lifts the rail terrace (painting: arches under the train).
	var b := Batch.new()
	b.kind = 4.0
	b.id_color = idc(lm.id)
	var path: Array = lm.path
	for i in path.size() - 1:
		var a := v2(path[i])
		var c := v2(path[i + 1])
		var dir := (c - a).normalized()
		var n2 := dir.orthogonal()
		if gy(a.lerp(c, 0.5) + n2 * 1.5) > gy(a.lerp(c, 0.5) - n2 * 1.5): n2 = -n2
		var length := a.distance_to(c)
		var count_ := int(length / 4.0)
		for k in count_:
			var m := a + dir * (length * (k + 0.5) / count_) + n2 * 0.04
			var base := gy(m + n2 * 0.6)
			var xf := Transform3D(Basis(Vector3.UP, atan2(n2.x, n2.y)), Vector3(m.x, base, m.y))
			face_quad(b, xf, -1.4, 0.0, 1.4, 2.4, 0.0, C.eave_dark)
			for j in 8:
				var a0 := PI * j / 8
				var a1 := PI * (j + 1) / 8
				b.tri(xf * Vector3(0, 2.4, 0), xf * Vector3(cos(a0) * 1.4, 2.4 + sin(a0) * 1.3, 0), xf * Vector3(cos(a1) * 1.4, 2.4 + sin(a1) * 1.3, 0), C.eave_dark)
	var mi := mesh_node(g, lm.id, b, false)
	mi.set_meta("object_id", lm.id)

# ---------------- lots: batched per district, one collider each ----------------
func build_lots() -> void:
	var g := group(city, "Buildings")
	var batches := {}
	var bodies := {}
	for lot in mp.lots:
		var did: String = lot.district
		if not batches.has(did):
			batches[did] = Batch.new()
			bodies[did] = static_body(g, "Lots_" + did, {"role": "lots", "district": did})
		var b: Batch = batches[did]
		b.id_color = idc(lot.id)
		b.kind = 2.0
		var w: float = lot.size[0]
		var h: float = lot.size[1]
		var d: float = lot.size[2]
		var base := float(lot.base)
		var xf := yaw_xf(Vector3(lot.at[0], base, lot.at[1]), float(lot.yaw))
		rng.seed = hash(lot.id)
		var hv: Dictionary = ART.houses
		var wall := tint(C.plaster, float(hv.wall_jitter))
		if did == "A" and lot.row == 0 and rng.randf() < float(hv.warm_wall_share_A_front): wall = tint(C.plaster_warm, float(hv.wall_jitter))
		if did in ["C", "D"]: wall = tint(C.plaster_warm, 0.04)
		# shophouse when the house front actually meets a street (frontage rows and infill houses alike)
		var shop := did == "A" and h >= 4.2 and w >= 3.6 and front_on_street(xf, d)
		if shop:
			shophouse(b, bodies[did], xf, w, h, d, wall)
		else:
			b.box(xf * Transform3D(Basis(), Vector3(0, (h - 0.4) * 0.5, 0)), Vector3(w, h + 0.4, d), wall)
		var rcol := tint(C.tile, 0.025)
		if did == "B" and rng.randf() < float(ART.houses.terracotta_roof_share_B): rcol = Color("#9a5a44")
		var rise := minf(d * 0.38, 2.2)
		roof(b, xf * Transform3D(Basis(), Vector3(0, h, 0)), w, d, rise, 0.35, rcol, C.eave_dark)
		if did in ART.houses.horse_head_districts and rng.randf() < float(ART.houses.horse_head_gable_share):
			for gx in [-w * 0.5, w * 0.5]:
				var steps := 2 if d < 5.0 else 3
				for k in steps:
					var span := d * (1.0 - float(k) / steps)
					# each step sits ~0.55 m above the roof surface at the outer edge of its span (follows the slope)
					var top_y := h + rise * float(k) / steps + 0.55
					var gxf := xf * Transform3D(Basis(), Vector3(gx, (h + top_y) * 0.5, 0))
					b.box(gxf, Vector3(0.28, top_y - h, span), wall)
					b.box(xf * Transform3D(Basis(), Vector3(gx, top_y + 0.06, 0)), Vector3(0.42, 0.14, span + 0.2), C.tile_dark)
		if not shop:
			var faced := facade_paste(bodies[did], lot, xf, w, h, d)
			if not faced.is_empty(): facade_dressing(b, xf, w, h, d, faced, lot)
		if shop:
			count("shophouses")
			continue
		# door and windows on the street face (+z local)
		face_quad(b, xf, -0.5, 0.0, 0.5, 2.1, d * 0.5 + 0.02, C.door)
		if w > 4.6:
			face_quad(b, xf, -w * 0.5 + 0.7, 1.4, -w * 0.5 + 1.5, 2.3, d * 0.5 + 0.02, C.glass)
			face_quad(b, xf, w * 0.5 - 1.5, 1.4, w * 0.5 - 0.7, 2.3, d * 0.5 + 0.02, C.glass)
		if h > 4.6:
			face_quad(b, xf, -0.6, h - 1.6, 0.6, h - 0.7, d * 0.5 + 0.02, C.glass)
		add_box_shape(bodies[did], xf * Transform3D(Basis(), Vector3(0, h * 0.5, 0)), Vector3(w, h, d))
		count("lots")
	for did in batches:
		var mi := mesh_node(bodies[did], "Mesh", batches[did])
		mi.set_meta("district", did)
		mi.set_meta("lot_ids", ", ".join(mp.lots.filter(func(l): return l.district == did).map(func(l): return l.id)))

var _facades = null
var _facade_reg = null
func facade_specs(lot: Dictionary, w: float, h: float, d: float) -> Array:
	## Which facade textures go on which faces of this lot. Explicit entries win; otherwise the street-type library:
	## variant cycles along the street (neighbours differ), mirror and ±5 % tone from the lot hash, aspect must match.
	if _facade_reg == null:
		_facade_reg = {}
		if FileAccess.file_exists("res://config/facades.json"):
			_facade_reg = JSON.parse_string(FileAccess.get_file_as_string("res://config/facades.json"))
	var specs := []
	for f in _facade_reg.get("facades", []):
		if f.get("lot") == lot.id: specs.append({"face": f.face, "texture": f.texture, "mirror": false, "tone": 0.0, "source": "lot"})
	if not specs.is_empty(): return specs
	var lib: Dictionary = _facade_reg.get("library", {})
	if lot.district != "A" or h > 4.6: return specs
	var hsh: int = hash(lot.id)
	var m := RegEx.create_from_string("\\.([LR])(\\d+)b?$").search(str(lot.id))
	var idx: int = (int(m.get_string(2)) + (1 if m.get_string(1) == "R" else 0)) if m else (hsh >> 3)
	var tone := (float(hsh % 101) / 100.0 - 0.5) * 0.10
	for face in ["front", "left", "right"]:
		var key := "A_single:" + ("front" if face == "front" else "left")
		if not lib.has(key): continue
		var cls: Dictionary = lib[key]
		var vars: Array = cls.variants
		if vars.is_empty(): continue
		var width := w if face == "front" else d
		var ratio := (width / h) / float(cls.aspect)
		if ratio < 0.72 or ratio > 1.38: continue
		var v: Dictionary = vars[idx % vars.size()] if face == "front" else vars[hsh % vars.size()]
		var mirror := ((hsh >> 1) & 1) == 1
		if face == "right": mirror = not mirror
		specs.append({"face": face, "texture": v.texture, "mirror": mirror, "tone": tone, "source": "%s v%d" % [key, int(v.variant)]})
	return specs

func facade_paste(parent: Node, lot: Dictionary, xf: Transform3D, w: float, h: float, d: float) -> Array:
	## Single-wall watercolor facades pasted straight onto the wall's UV (WORKFLOW v1.4; registry config/facades.json).
	var faced := []
	for f in facade_specs(lot, w, h, d):
		var face: String = f.face
		var half := w * 0.5 if face in ["front", "back"] else d * 0.5
		var off := (d * 0.5 if face in ["front", "back"] else w * 0.5) + 0.03
		var basis := Basis(Vector3.UP, {"front": 0.0, "right": PI * 0.5, "back": PI, "left": -PI * 0.5}[face])
		var fx := xf * Transform3D(basis, Vector3.ZERO)
		var st := SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		var u0 := 1.0 if f.mirror else 0.0
		var u1 := 1.0 - u0
		var corners := [[-half, 0.0, u0, 1.0], [half, 0.0, u1, 1.0], [half, h, u1, 0.0], [-half, h, u0, 0.0]]
		for idx in [0, 1, 2, 0, 2, 3]:
			var c: Array = corners[idx]
			st.set_normal((fx.basis * Vector3(0, 0, 1)).normalized())
			st.set_uv(Vector2(c[2], c[3]))
			st.add_vertex(fx * Vector3(c[0], c[1], off))
		var mat := StandardMaterial3D.new()
		mat.albedo_texture = load(str(f.texture))
		var t: float = f.tone
		mat.albedo_color = Color(1.0 + t, 1.0 + t * 0.85, 1.0 + t * 0.6)
		mat.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC
		mat.roughness = 1.0
		mat.specular_mode = BaseMaterial3D.SPECULAR_DISABLED
		mat.cull_mode = BaseMaterial3D.CULL_DISABLED   # quad winding is counter-clockwise; Godot culls those by default
		var mi := MeshInstance3D.new()
		mi.name = "Facade_%s_%s" % [str(lot.id).replace(".", "_"), face]
		mi.mesh = st.commit()
		mi.material_override = mat
		mi.set_meta("role", "facade")
		mi.set_meta("object_id", lot.id)
		mi.set_meta("facade_source", f.source)
		parent.add_child(mi)
		faced.append(face)
		count("facades")
	return faced

func facade_dressing(b: Batch, xf: Transform3D, w: float, h: float, d: float, faced: Array, lot: Dictionary) -> void:
	## What the painted facade must NOT carry (review 2026-11-26 r2): real plinth, corner stones, and 3D props with contact shadow.
	var saved := b.kind
	b.kind = 4.0
	for face in faced:
		var along := w if face == "front" else d
		var nz := d * 0.5 if face == "front" else w * 0.5
		var basis := Basis(Vector3.UP, {"front": 0.0, "right": PI * 0.5, "left": -PI * 0.5}[face])
		var fx := xf * Transform3D(basis, Vector3.ZERO)
		b.box(fx * Transform3D(Basis(), Vector3(0, 0.1, nz + 0.06)), Vector3(along + 0.2, 0.2, 0.16), C.stone.darkened(0.12), C.stone.darkened(0.02))
	for sx in [-1, 1]:
		for sz in [-1, 1]:
			b.box(xf * Transform3D(Basis(), Vector3(sx * (w * 0.5 + 0.02), h * 0.5, sz * (d * 0.5 + 0.02))), Vector3(0.18, h, 0.18), C.stone.darkened(0.08))
	if "front" in faced:
		rng.seed = hash(str(lot.id) + "props")
		var spots := [-w * 0.5 + 0.55, -w * 0.5 + 1.15, w * 0.5 - 0.55, w * 0.5 - 1.15]
		for k in spots.size():
			if rng.randf() > 0.55: continue
			var px: float = spots[k]
			var pz := d * 0.5 + rng.randf_range(0.3, 0.6)
			var base := xf * Vector3(px, 0.0, pz)
			b.kind = 5.0
			disc(b, base + Vector3.UP * 0.035, 0.42, C.eave_dark.lerp(C.paving, 0.55))   # contact shadow
			b.kind = 3.0
			if rng.randf() < 0.5:
				prism(b, base, 0.27, 0.68, 10, C.timber.lightened(0.06), C.timber.darkened(0.08))
				for ring in [0.12, 0.56]:
					prism(b, base + Vector3.UP * ring, 0.285, 0.05, 10, C.eave_dark.lightened(0.15))
			else:
				prism(b, base, 0.3, 0.36, 10, Color("#b89a62"), Color("#8d7448"))
	b.kind = saved

func front_on_street(xf: Transform3D, d: float) -> bool:
	var front := xf * Vector3(0, 0, d * 0.5)
	var p := Vector2(front.x, front.z)
	for e in mp.edges:
		if not e.kind in ["street", "path"]: continue
		var ep := edge_points(e)
		for t in ep.size() - 1:
			if Geometry2D.get_closest_point_to_segment(p, ep[t], ep[t + 1]).distance_to(p) < float(e.width) * 0.5 + 2.0:
				return true
	return false

const SHOP_DEPTH := 1.4   # arcade depth: front posts → back wall (concept A_quay G1)
const SHOP_H := 3.0       # ground-floor height

func shophouse(b: Batch, body: StaticBody3D, xf: Transform3D, w: float, h: float, d: float, wall: Color) -> void:
	## Waterfront shophouse (concept A_quay #0, rules G1–G5): open timber shopfront under an arcade,
	## counter behind the posts, shelves on the back wall, canvas awning, lattice windows upstairs, sign, lanterns, barrels.
	var fz := d * 0.5                 # street face
	var bz := fz - SHOP_DEPTH         # back wall of the shop
	var timber: Color = C.timber
	# ground-floor body behind the arcade, upper floor over the full depth with a 0.3 m jetty
	b.box(xf * Transform3D(Basis(), Vector3(0, (SHOP_H - 0.4) * 0.5, (bz - fz + d * 0.5 - d * 0.5) * 0.0 + (bz + -d * 0.5) * 0.5)), Vector3(w, SHOP_H + 0.4, bz + d * 0.5), wall)
	add_box_shape(body, xf * Transform3D(Basis(), Vector3(0, SHOP_H * 0.5, (bz - d * 0.5) * 0.5)), Vector3(w, SHOP_H, bz + d * 0.5))
	var up_h := h - SHOP_H
	b.box(xf * Transform3D(Basis(), Vector3(0, SHOP_H + up_h * 0.5, 0.15)), Vector3(w, up_h, d + 0.3), wall, null, C.eave_dark)
	add_box_shape(body, xf * Transform3D(Basis(), Vector3(0, SHOP_H + up_h * 0.5, 0.15)), Vector3(w, up_h, d + 0.3))
	# interior shade on the back wall so the arcade reads as a dark layer (G1)
	face_quad(b, xf, -w * 0.5, 0.0, w * 0.5, SHOP_H, bz + 0.012, wall.darkened(0.42))
	# floor beam ends under the jetty
	b.kind = 3.0
	b.box(xf * Transform3D(Basis(), Vector3(0, SHOP_H - 0.1, fz + 0.2)), Vector3(w + 0.1, 0.2, 0.2), timber.darkened(0.15))
	# posts every 1.6–2.0 m (G1)
	var bays := maxi(2, int(round(w / 1.8)))
	for i in bays + 1:
		var px := -w * 0.5 + 0.13 + (w - 0.26) * i / bays
		var pxf := xf * Transform3D(Basis(), Vector3(px, SHOP_H * 0.5, fz - 0.13))
		b.box(pxf, Vector3(0.22, SHOP_H, 0.22), timber)
		add_box_shape(body, pxf, Vector3(0.22, SHOP_H, 0.22))
	# counter 0.5 m behind the posts, broken at the door (G1)
	var door := 1.3
	for side in [-1, 1]:
		var cw := (w - 0.6 - door) * 0.5
		var cx: float = side * (door * 0.5 + cw * 0.5)
		var cxf := xf * Transform3D(Basis(), Vector3(cx, 0.45, fz - 0.75))
		b.box(cxf, Vector3(cw, 0.9, 0.55), timber.darkened(0.1), timber.lightened(0.12))
		add_box_shape(body, cxf, Vector3(cw, 0.9, 0.55))
		# goods on the counter: fish trays / baskets
		for k in 3:
			var gx := cx + (k - 1) * cw * 0.3
			b.kind = 0.0
			b.box(xf * Transform3D(Basis(), Vector3(gx, 0.98, fz - 0.75)), Vector3(cw * 0.22, 0.16, 0.38), Color("#b9a27a").lerp(Color("#8fa3ad"), float((k + int(side)) % 2) * 0.6))
			b.kind = 3.0
	# shelves on the back wall with jars and boxes
	for sy in [1.25, 1.95]:
		b.box(xf * Transform3D(Basis(), Vector3(0, sy, bz + 0.17)), Vector3(w - 0.5, 0.05, 0.3), timber)
		for k in int(w / 0.7):
			b.kind = 0.0
			var jx := -w * 0.5 + 0.45 + k * 0.7
			b.box(xf * Transform3D(Basis(), Vector3(jx, sy + 0.16, bz + 0.17)), Vector3(0.3, 0.28, 0.24), [Color("#7d8a86"), Color("#a26a45"), Color("#c9b48a")][k % 3])
			b.kind = 3.0
	# canvas awning sloping out 1.1 m from the post heads (G2) + valance — kind 8 = cloth (art R7)
	b.kind = 8.0
	var aw := xf * Transform3D(Basis(), Vector3.ZERO)
	var y0 := SHOP_H - 0.25
	var y1 := y0 - 0.35
	b.quad(aw * Vector3(-w * 0.5 + 0.15, y0, fz), aw * Vector3(w * 0.5 - 0.15, y0, fz), aw * Vector3(w * 0.5 - 0.15, y1, fz + 1.1), aw * Vector3(-w * 0.5 + 0.15, y1, fz + 1.1), C.canvas)
	b.quad(aw * Vector3(-w * 0.5 + 0.15, y1, fz + 1.1), aw * Vector3(w * 0.5 - 0.15, y1, fz + 1.1), aw * Vector3(w * 0.5 - 0.15, y1 - 0.22, fz + 1.1), aw * Vector3(-w * 0.5 + 0.15, y1 - 0.22, fz + 1.1), C.canvas.darkened(0.08))
	# upper floor lattice windows (G3)
	b.kind = 3.0
	if up_h >= 1.5:
		var nwin := 2 if w < 5.0 else 3
		var wy0 := SHOP_H + 0.45
		var wy1 := minf(SHOP_H + 1.55, h - 0.3)
		for i in nwin:
			var wx := -w * 0.5 + w * (i + 0.5) / nwin
			var wz := fz + 0.3 + 0.02
			face_quad(b, xf, wx - 0.55, wy0, wx + 0.55, wy1, wz, C.eave_dark)
			for k in 4:
				var lx := wx - 0.55 + 1.1 * (k + 0.5) / 4.0
				b.box(xf * Transform3D(Basis(), Vector3(lx, (wy0 + wy1) * 0.5, wz + 0.03)), Vector3(0.05, wy1 - wy0, 0.04), timber)
			for k in 3:
				var ly := wy0 + (wy1 - wy0) * (k + 0.5) / 3.0
				b.box(xf * Transform3D(Basis(), Vector3(wx, ly, wz + 0.03)), Vector3(1.1, 0.05, 0.04), timber)
			b.box(xf * Transform3D(Basis(), Vector3(wx, wy0 - 0.05, wz + 0.06)), Vector3(1.3, 0.08, 0.14), timber.darkened(0.1))
	# signboard + lanterns on alternate shops (G4)
	if rng.randf() < 0.6:
		b.box(xf * Transform3D(Basis(), Vector3(0, SHOP_H + 0.22, fz + 0.36)), Vector3(1.4, 0.42, 0.07), C.eave_dark.lightened(0.1))
		b.box(xf * Transform3D(Basis(), Vector3(0, SHOP_H + 0.22, fz + 0.40)), Vector3(1.2, 0.3, 0.02), timber.lightened(0.25))
	if rng.randf() < 0.55:
		b.kind = 0.0
		for side in [-1, 1]:
			var lp := Vector3(side * (w * 0.5 - 0.15), SHOP_H - 0.75, fz + 0.05)
			b.box(xf * Transform3D(Basis(), lp + Vector3.UP * 0.32), Vector3(0.02, 0.3, 0.02), C.eave_dark)
			prism(b, xf * lp - Vector3.UP * 0.0, 0.17, 0.34, 8, C.red, C.red.darkened(0.2))
	# barrels and baskets at the wall base, no collision (G5)
	b.kind = 3.0
	for side in [-1, 1]:
		if rng.randf() < 0.7:
			var bp := xf * Vector3(side * (w * 0.5 - 0.35), 0.0, fz + 0.45)
			prism(b, bp, 0.28, 0.7, 8, timber.lightened(0.08), timber.darkened(0.05))
		if rng.randf() < 0.6:
			var kp := xf * Vector3(side * (w * 0.5 - 0.95), 0.0, fz + 0.5)
			prism(b, kp, 0.3, 0.38, 8, Color("#b89a62"), Color("#9c8050"))
	b.kind = 2.0

func blob(b: Batch, c: Vector3, r: Vector3, col: Color) -> void:
	## Low-poly ellipsoid (8 × 5) for tree canopy clusters.
	var lat := 5
	var lon := 8
	for i in lat:
		var t0 := PI * i / lat
		var t1 := PI * (i + 1) / lat
		for j in lon:
			var p0 := TAU * j / lon
			var p1 := TAU * (j + 1) / lon
			var v := func(t, ph): return c + Vector3(sin(t) * cos(ph) * r.x, cos(t) * r.y, sin(t) * sin(ph) * r.z)
			var shade := col.darkened(0.12 * float(i) / lat)
			b.quad(v.call(t0, p0), v.call(t0, p1), v.call(t1, p1), v.call(t1, p0), shade)

func canopy(b: Batch, base: Vector3, height: float, spread: float, cols: Array, blobs: int) -> void:
	## Tree crown as separated blobs with sky gaps between them (concept A_quay G6), plus 1–2 visible limbs.
	for k in 2:
		var ang := rng.randf() * TAU
		var tip := base + Vector3(cos(ang) * spread * 0.55, height * 0.85, sin(ang) * spread * 0.55)
		var mid := (base + Vector3.UP * height * 0.55 + tip) * 0.5
		var limb := (tip - (base + Vector3.UP * height * 0.55))
		b.box(Transform3D(Basis.looking_at(limb.normalized(), Vector3.RIGHT if absf(limb.normalized().y) > 0.9 else Vector3.UP), mid), Vector3(0.13, 0.13, limb.length()), C.timber.darkened(0.1))
	var parts := []
	for k in blobs:
		var ang := TAU * k / blobs + rng.randf_range(-0.3, 0.3)
		var rad := spread * rng.randf_range(0.35, 0.8)
		var c := base + Vector3(cos(ang) * rad, height * rng.randf_range(0.78, 1.05), sin(ang) * rad)
		parts.append([c, rng.randf_range(1.1, 2.0)])
	parts.append([base + Vector3(0, height * 1.12, 0), 1.4])
	# colour by position, not at random (art R8): cols = [mid, light, dark]; top ≈30 % light, lowest ≈30 % dark
	parts.sort_custom(func(x, y): return x[0].y > y[0].y)
	for i in parts.size():
		var f := float(i) / parts.size()
		var col: Color = cols[0]
		if cols.size() >= 3:
			col = cols[1] if f < 0.3 else (cols[2] if f >= 0.7 else cols[0])
		var rr: float = parts[i][1]
		blob(b, parts[i][0], Vector3(rr, rr * 0.75, rr), col)

# ---------------- quay: parapet, mooring posts and moored boats (concept A_quay G7, G8) ----------------
func build_quay_furniture() -> void:
	var g := group(city, "Quay")
	var b := Batch.new()
	b.kind = 4.0
	b.id_color = idc("quay.parapet")
	var body := static_body(g, "QuayParapet", {"role": "quay", "object_id": "quay.parapet"})
	var keep_clear := []   # stair flights and bridge heads: the parapet must open there
	for e in mp.edges:
		if e.kind == "stair" and e.has("flight"):
			keep_clear.append(Vector2(e.flight.upper[0], e.flight.upper[2]))
			keep_clear.append(Vector2(e.flight.lower[0], e.flight.lower[2]))
		if e.kind == "bridge":
			keep_clear.append(v2(nodes[e.from].at))
			keep_clear.append(v2(nodes[e.to].at))
	var boats := []
	for z in zones:
		if z.id != "A.lowtown": continue
		var pts := poly2(z.polygon)
		var post_acc := 0.0
		var gap_acc := 0.0
		for i in pts.size():
			var a := pts[i]
			var c := pts[(i + 1) % pts.size()]
			var dir := (c - a).normalized()
			var n2 := dir.orthogonal()
			if ground(a.lerp(c, 0.5) + n2 * 1.5)[1] != null: n2 = -n2
			if ground(a.lerp(c, 0.5) + n2 * 1.5)[1] != null: continue   # land on both sides: not a quay edge
			var length := a.distance_to(c)
			var step := 1.0
			var k := 0.0
			while k < length:
				var p0 := a + dir * k
				var p1 := a + dir * minf(k + step, length)
				var mid := (p0 + p1) * 0.5
				var blocked := false
				for q in keep_clear:
					if mid.distance_to(q) < 3.2: blocked = true
				# never narrow a walkable route: keep the parapet clear of every street/path corridor
				for e in mp.edges:
					if blocked or e.kind in ["stair", "bridge"]: continue
					var ep := edge_points(e)
					for t in ep.size() - 1:
						var cp := Geometry2D.get_closest_point_to_segment(mid, ep[t], ep[t + 1])
						if cp.distance_to(mid) < float(e.width) * 0.5 + 0.9:
							blocked = true
							break
				gap_acc += step
				var opening := gap_acc >= 10.0
				if opening and gap_acc >= 12.4:
					gap_acc = 0.0
				if opening:
					blocked = true
					if gap_acc < step + 0.01 or (gap_acc >= 10.0 and gap_acc < 10.0 + step):
						b.kind = 3.0
						var gp := mid + n2 * 0.15
						prism(b, Vector3(gp.x, gy(mid - n2 * 0.3) - 0.3, gp.y), 0.14, 1.25, 8, C.timber.darkened(0.15), C.timber)
						b.kind = 4.0
						if boats.size() < 8 and rng.randf() < 0.6:
							boats.append([mid + n2 * rng.randf_range(3.0, 4.2), dir])
				if not blocked:
					var inner := mid - n2 * 0.25
					var y := gy(inner)
					var pxf := Transform3D(Basis(Vector3.UP, atan2(dir.x, dir.y)), Vector3(inner.x, y + 0.275, inner.y))
					b.box(pxf, Vector3(0.35, 0.55, p0.distance_to(p1) + 0.02), C.stone.darkened(0.05), C.stone.lightened(0.05))
					add_box_shape(body, pxf, Vector3(0.35, 0.55, p0.distance_to(p1) + 0.02))
				post_acc += step
				if post_acc >= 6.0:
					post_acc = 0.0
					b.kind = 3.0
					var post := mid + n2 * 0.15
					prism(b, Vector3(post.x, gy(mid - n2 * 0.3) - 0.3, post.y), 0.14, 1.25, 8, C.timber.darkened(0.15), C.timber)
					b.kind = 4.0
					if boats.size() < 4 and length > 6.0 and rng.randf() < 0.35:
						boats.append([mid + n2 * rng.randf_range(3.2, 4.8), dir])
				k += step
	mesh_node(g, "ParapetAndPosts", b)
	var bb := Batch.new()
	bb.id_color = idc("quay.boats")
	var wl := float(mp.water.level)
	for bt in boats:
		var p: Vector2 = bt[0]
		var dir: Vector2 = bt[1]
		var xf := Transform3D(Basis(Vector3.UP, atan2(dir.x, dir.y)), Vector3(p.x, wl + 0.05, p.y))
		bb.kind = 3.0
		# hull: tapered box (bow and stern narrower), 6 m long
		var hl := 3.0
		var hw := 0.9
		var top := 0.75
		var ring := [Vector3(-hw, top, -hl * 0.8), Vector3(hw, top, -hl * 0.8), Vector3(hw * 0.7, top, hl), Vector3(-hw * 0.7, top, hl)]
		var keel := [Vector3(-hw * 0.5, -0.1, -hl * 0.6), Vector3(hw * 0.5, -0.1, -hl * 0.6), Vector3(hw * 0.3, -0.1, hl * 0.8), Vector3(-hw * 0.3, -0.1, hl * 0.8)]
		for i in 4:
			bb.quad(xf * keel[i], xf * keel[(i + 1) % 4], xf * ring[(i + 1) % 4], xf * ring[i], C.timber.darkened(0.05))
		bb.quad(xf * ring[0], xf * ring[1], xf * ring[2], xf * ring[3], C.timber.lightened(0.1))
		bb.box(xf * Transform3D(Basis(), Vector3(0, top + 0.04, 0)), Vector3(hw * 2.05, 0.08, hl * 1.7), C.red.darkened(0.25))
		# arched bamboo canopy over the middle
		bb.kind = 0.0
		for j in 6:
			var a0 := PI * j / 6.0
			var a1 := PI * (j + 1) / 6.0
			var r := hw * 0.85
			var z0 := -0.9
			var z1 := 1.0
			var q0 := Vector3(cos(a0) * r, top + 0.1 + sin(a0) * 0.9, 0)
			var q1 := Vector3(cos(a1) * r, top + 0.1 + sin(a1) * 0.9, 0)
			bb.quad(xf * (q0 + Vector3(0, 0, z0)), xf * (q1 + Vector3(0, 0, z0)), xf * (q1 + Vector3(0, 0, z1)), xf * (q0 + Vector3(0, 0, z1)), Color("#b39a6a"))
		count("boats")
	mesh_node(g, "Boats", bb, false)

# ---------------- trees: willows on the quay, cherries, pines on the hill ----------------
func build_trees() -> void:
	var b := Batch.new()
	b.kind = 7.0
	b.id_color = idc("trees")
	rng.seed = 7
	var spots := []
	for e in mp.edges:
		if e.id.begins_with("A.quay") and e.kind == "street":
			var a := v2(nodes[e.from].at)
			var c := v2(nodes[e.to].at)
			var n2 := (c - a).normalized().orthogonal()
			for k in range(1, int(a.distance_to(c) / 7.0)):
				var p := a.lerp(c, k * 7.0 / a.distance_to(c))
				for s in [1, -1]:
					var q: Vector2 = p + n2 * s * 2.2
					var gq = ground(q)
					if gq[1] != null and gq[1].id == "A.lowtown" and ground(q + n2 * s * 2.0)[1] == null:
						spots.append([q, "willow"])
	for z in zones:
		if z.district == "H" and z.walkable == false:
			var pts := poly2(z.polygon)
			var bb := Rect2(pts[0], Vector2.ZERO)
			for p in pts: bb = bb.expand(p)
			for i in 70:
				var q := Vector2(rng.randf_range(bb.position.x, bb.end.x), rng.randf_range(bb.position.y, bb.end.y))
				if Geometry2D.is_point_in_polygon(q, pts) and ground(q)[1].id == z.id: spots.append([q, "pine"])
	for z in zones:
		if z.district != "BG": continue
		var bpts := poly2(z.polygon)
		var bbox := Rect2(bpts[0], Vector2.ZERO)
		for p in bpts: bbox = bbox.expand(p)
		for i in 90:
			var q := Vector2(rng.randf_range(maxf(bbox.position.x, -120), minf(bbox.end.x, 100)), rng.randf_range(maxf(bbox.position.y, -140), minf(bbox.end.y, 90)))
			var gq = ground(q)
			if gq[1] != null and gq[1].id == z.id: spots.append([q, "pine"])
	for p in [[-36, 14], [-52, 14], [-24, -21], [-56, -38], [-34, -47], [-63, -31], [22, 18], [6, 22], [30, -40], [-12, -60]]:
		spots.append([v2(p), "cherry"])
	for s in spots:
		var q: Vector2 = s[0]
		var y := gy(q)
		var kind: String = s[1]
		var trunk_h := 3.4 if kind == "willow" else (3.0 if kind == "pine" else 2.8)
		b.box(Transform3D(Basis(), Vector3(q.x, y + trunk_h * 0.5, q.y)), Vector3(0.25, trunk_h, 0.25), C.timber)
		match kind:
			"willow":
				var wl: Color = C.get("willow_light", C.willow.lightened(0.12))
				var wd: Color = C.get("willow_dark", C.willow.darkened(0.25))
				canopy(b, Vector3(q.x, y, q.y), 4.2, 2.6, [tint(C.willow, 0.03), wl, wd, C.willow], 6)
			"cherry":
				canopy(b, Vector3(q.x, y, q.y), 3.6, 2.0, [tint(C.cherry, 0.03), C.cherry.lightened(0.1), C.cherry.darkened(0.12)], 5)
			_:
				cone(b, Vector3(q.x, y + 1.6, q.y), 1.6, 4.2, 6, tint(C.pine, 0.04))
		count("trees")
	mesh_node(city, "Trees", b).set_meta("role", "trees")

# ---------------- background: distant ridges get cooler and paler with distance ----------------
func build_background() -> void:
	var g := group(city, "Background")
	var b := Batch.new()
	b.kind = 7.0
	b.id_color = idc("background")
	rng.seed = 11
	for layer in MOUNTAINS:
		var dist: float = layer[0]
		var col: Color = layer[1]
		var peak: float = layer[2]
		var x := -900.0
		var prev_h := peak * 0.6
		while x < 900.0:
			var nx := x + rng.randf_range(22, 46)
			var nh := peak * rng.randf_range(0.55, 1.0)
			var z0 := -dist
			var foot := 90.0
			b.quad(Vector3(x, -4, z0 + foot), Vector3(nx, -4, z0 + foot), Vector3(nx, nh, z0), Vector3(x, prev_h, z0), col)
			b.quad(Vector3(x, prev_h, z0), Vector3(nx, nh, z0), Vector3(nx, -4, z0 - foot), Vector3(x, -4, z0 - foot), col.darkened(0.06))
			if layer[3] and nh > peak * 0.8:
				b.tri(Vector3(nx - 8, nh - 12, z0 + 10), Vector3(nx + 8, nh - 12, z0 + 10), Vector3(nx, nh + 0.5, z0 + 0.2), C.snow)
			x = nx
			prev_h = nh
	# green headland behind the river valley and under the dome
	b.quad(Vector3(-20, -3, -78), Vector3(90, -3, -78), Vector3(90, 9, -100), Vector3(-20, 13, -105), C.valley.darkened(0.12))
	b.quad(Vector3(-80, 14, -75), Vector3(-20, 14, -75), Vector3(-20, 24, -120), Vector3(-80, 28, -120), C.woods.darkened(0.08))
	var fall := Vector3(1.0, float(mp.water.level), -108.5)
	var cliff: Color = C.rock.darkened(0.1).lerp(C.hinterland_near, 0.35)
	# wedge: face leans back ~15°, top runs into the hill slope behind
	b.quad(fall + Vector3(-16, 0, -1), fall + Vector3(16, 0, -1), fall + Vector3(14, 28, -9), fall + Vector3(-14, 28, -9), cliff)
	b.quad(fall + Vector3(-14, 28, -9), fall + Vector3(14, 28, -9), fall + Vector3(16, 34, -40), fall + Vector3(-16, 34, -40), C.hinterland_near)
	for s_ in [-1, 1]:
		b.tri(fall + Vector3(16 * s_, 0, -1), fall + Vector3(14 * s_, 28, -9), fall + Vector3(16 * s_, 0, -30), cliff.darkened(0.08))
	# upper fall 18 m, ledge, lower fall 10 m
	b.quad(fall + Vector3(-4.5, 10, -3.6), fall + Vector3(4.5, 10, -3.6), fall + Vector3(3.8, 28, -8.6), fall + Vector3(-3.8, 28, -8.6), C.snow)
	b.box(Transform3D(Basis(), fall + Vector3(0, 10, -2.6)), Vector3(12, 0.8, 2.6), cliff, C.hinterland_near)
	b.quad(fall + Vector3(-4.5, 0.05, -1.0), fall + Vector3(4.5, 0.05, -1.0), fall + Vector3(4.5, 10, -1.6), fall + Vector3(-4.5, 10, -1.6), C.snow)
	b.quad(fall + Vector3(-6, 0.05, -0.5), fall + Vector3(6, 0.05, -0.5), fall + Vector3(6, 0.05, 8), fall + Vector3(-6, 0.05, 8), Color("#dbe9ee"))
	for bg in mp.background:
		if not bg.has("at"): continue
		var p := Vector3(bg.at[0], float(bg.y), bg.at[1])
		if bg.id == "skyline.dome":
			b.box(Transform3D(Basis(), p + Vector3.UP * 2.0), Vector3(7, 4, 6), C.white)
			prism(b, p + Vector3.UP * 4.0, 2.6, 2.0, 12, C.white)
			cone(b, p + Vector3.UP * 6.0, 2.7, 2.4, 12, C.white.darkened(0.05))
			b.quad(Vector3(p.x - 30, -3, p.z + 12), Vector3(p.x + 30, -3, p.z + 12), Vector3(p.x + 25, p.y, p.z), Vector3(p.x - 25, p.y, p.z), C.valley)
		elif bg.id == "background.waterfall":
			pass  # built as the river-head cliff above
	var mi := mesh_node(g, "Ridges", b, false)
	mi.set_meta("role", "background")

# ---------------- views and scale references ----------------
func build_views() -> void:
	var g := group(city, "Views")
	var v: Dictionary = mp.views
	for key in ["painting", "painting_legacy"]:
		var spec: Dictionary = v[key]
		var cam := Camera3D.new()
		cam.name = "View_" + key
		cam.fov = float(spec.fov)
		cam.far = 1600.0
		g.add_child(cam)
		cam.look_at_from_position(Vector3(spec.eye[0], spec.eye[1], spec.eye[2]), Vector3(spec.target[0], spec.target[1], spec.target[2]), Vector3.UP)
		cam.set_meta("title", spec.title)
	var top := Camera3D.new()
	top.name = "View_top"
	top.projection = Camera3D.PROJECTION_ORTHOGONAL
	top.size = float(v.top.size)
	top.far = 600.0
	g.add_child(top)
	top.look_at_from_position(Vector3(v.top.center[0], 250, v.top.center[2]), Vector3(v.top.center[0], 0, v.top.center[2]), Vector3.FORWARD)
	top.set_meta("title", v.top.title)
	for s in v.streets:
		var m := Marker3D.new()
		m.name = "Street_" + s.district
		var n: Dictionary = nodes[s.node]
		var t: Dictionary = nodes[s.toward]
		g.add_child(m)
		m.look_at_from_position(Vector3(n.at[0], float(n.y) + 0.1, n.at[1]), Vector3(t.at[0], float(n.y) + 0.1, t.at[1]), Vector3.UP)
		m.set_meta("title", s.title)
		m.set_meta("district", s.district)
		m.set_meta("node", s.node)

func build_scale_refs() -> void:
	## 1.8 m figures at each street entry: the blockout's built-in ruler.
	var b := Batch.new()
	b.id_color = idc("scale.refs")
	for s in mp.views.streets:
		var n: Dictionary = nodes[s.node]
		var p := Vector3(n.at[0] + 1.6, float(n.y), n.at[1] + 1.0)
		b.box(Transform3D(Basis(), p + Vector3.UP * 0.9), Vector3(0.45, 1.8, 0.3), C.red)
	var mi := mesh_node(city, "ScaleReferences", b, false)
	mi.set_meta("role", "scale_reference")
