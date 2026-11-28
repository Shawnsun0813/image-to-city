extends Node3D
## Cold-start city runtime: builds a walkable painterly whitebox from <city>/build/layout.json (painting-agnostic).
## Args (after --):
##   --city=res://coldstart/gardanne
##   --walktest=<abs json>
##   --capture=<abs dir>
##   --bench=<abs json>
##   --export=<abs glb>
##   --roundtrip=<abs glb>
##   --hide=trees
## Keys: 1 painting camera  2 top  3 walk (WASD + mouse)  Esc release mouse  Q quit

const Walker = preload("res://runtime/walker.gd")
const PainterlyShader = preload("res://coldstart/tools/painterly.gdshader")
const WALL_BASE := -3.0

var options := {}
var city_path := "res://coldstart/gardanne"
var L: Dictionary
var player: CharacterBody3D
var cam := Camera3D.new()
var static_body := StaticBody3D.new()
var geo := Node3D.new()          # all visible geometry (exported to GLB)
var world_env: WorldEnvironment
var block := Rect2()             # --block=x0,x1,z0,z1 limits geometry to one city block
var has_block := false
var painterly_mat: ShaderMaterial
var tree_spheres: Array = []     # [{c: Vector3, r: float}] for camera clearance guard
var walk_cam_spots: Array = []   # cached clear walk viewpoints for bench

func inb(x: float, z: float) -> bool:
	return (not has_block) or block.has_point(Vector2(x, z))

func _ready() -> void:
	for arg in OS.get_cmdline_user_args():
		var parts := arg.trim_prefix("--").split("=", true, 1)
		options[parts[0]] = parts[1] if parts.size() == 2 else true
	if options.has("roundtrip"):
		_roundtrip_glb.call_deferred(str(options.roundtrip))
		return
	city_path = str(options.get("city", "res://coldstart/gardanne"))
	var txt := FileAccess.get_file_as_string(city_path + "/build/layout.json")
	if txt == "":
		push_error("missing layout.json: run compile_city.py first")
		get_tree().quit(2)
		return
	L = JSON.parse_string(txt)
	if options.has("block"):
		var v := str(options.block).split(",")
		block = Rect2(float(v[0]), float(v[2]), float(v[1]) - float(v[0]), float(v[3]) - float(v[2]))
		has_block = true
	geo.name = "City"
	add_child(geo)
	if options.has("capture") or options.has("bench"):
		get_tree().root.content_scale_mode = Window.CONTENT_SCALE_MODE_DISABLED

	_init_material()
	_environment()
	_build_sky()
	add_child(static_body)
	_build_terraces()
	_build_water()
	_build_ridges()
	_build_hill()
	_build_streets()
	_build_buildings()
	_build_landmarks()
	if str(options.get("hide", "")) != "trees":
		_build_trees()

	if options.has("export"):
		_export_glb.call_deferred(str(options.export))
		return

	add_child(cam)
	player = Walker.new()
	add_child(player)
	var wps: Array = L.walk.get("waypoints", [])
	if wps.size() > 0:
		player.global_position = Vector3(wps[0].x, float(wps[0].y) + 0.3, wps[0].z)
	if options.has("walktest"):
		player.driven = true
		_walk_test.call_deferred()
	elif options.has("capture"):
		_capture.call_deferred()
	elif options.has("bench"):
		_bench.call_deferred()
	else:
		painting_view()

# ---------------- look & materials ----------------
func col(key: String, fallback: String, fallback_key := "") -> Color:
	var p: Dictionary = L.get("palette", {})
	if p.has(key):
		return Color(str(p[key]))
	if fallback_key != "" and p.has(fallback_key):
		return Color(str(p[fallback_key]))
	return Color(fallback)

func vcol(c: Color, kind: int) -> Color:
	var lc := c.srgb_to_linear()
	lc.a = clampf(float(kind) / 10.0, 0.0, 1.0)
	return lc

func _init_material() -> void:
	painterly_mat = ShaderMaterial.new()
	painterly_mat.shader = PainterlyShader
	var st_col := col("shadow_tint", "#68788E")
	painterly_mat.set_shader_parameter("shadow_tint", st_col)

func _environment() -> void:
	var pal: Dictionary = L.get("palette", {})
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = col("sky_horizon", "#e8e0c8", "sky")
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.93, 0.90, 0.85)
	env.ambient_light_energy = 0.30
	env.fog_enabled = true
	env.fog_light_color = col("sky_horizon", "#e8e0c8", "sky")
	env.fog_density = 0.00012
	env.fog_aerial_perspective = 0.14
	env.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	env.tonemap_exposure = 0.84
	env.tonemap_white = 2.4
	world_env = WorldEnvironment.new()
	world_env.environment = env
	add_child(world_env)

	var sun_az_deg := float(pal.get("sun_azimuth_deg", -140.0))
	var sun_alt_deg := float(pal.get("sun_altitude_deg", 44.0))
	var az := deg_to_rad(sun_az_deg)
	var alt := deg_to_rad(sun_alt_deg)
	var sun_pos := Vector3(cos(alt) * sin(az), sin(alt), -cos(alt) * cos(az)) * 100.0
	var sun := DirectionalLight3D.new()
	sun.light_color = Color(1.0, 0.975, 0.93)
	sun.light_energy = 0.72
	sun.shadow_bias = 0.08
	sun.shadow_normal_bias = 1.5
	sun.shadow_enabled = true
	sun.directional_shadow_max_distance = 280.0
	add_child(sun)
	sun.look_at_from_position(sun_pos, Vector3.ZERO, Vector3.UP)

func _build_sky() -> void:
	var sky_shader := Shader.new()
	sky_shader.code = """
shader_type spatial;
render_mode unshaded, cull_front, depth_draw_never, fog_disabled;
uniform vec3 c_horizon : source_color = vec3(0.91, 0.88, 0.78);
uniform vec3 c_mid : source_color = vec3(0.84, 0.81, 0.72);
uniform vec3 c_zenith : source_color = vec3(0.76, 0.74, 0.66);
varying vec3 dir_v;
void vertex() {
	dir_v = normalize(VERTEX);
}
void fragment() {
	float h = clamp(dir_v.y, 0.0, 1.0);
	float mid_m = smoothstep(0.0, 0.34, pow(h, 0.70));
	float zen_m = smoothstep(0.26, 0.88, pow(h, 0.88));
	vec3 s = mix(c_horizon, c_mid, mid_m);
	s = mix(s, c_zenith, zen_m);
	ALBEDO = s;
}
"""
	var smat := ShaderMaterial.new()
	smat.shader = sky_shader
	smat.set_shader_parameter("c_horizon", col("sky_horizon", "#e8e0c8", "sky"))
	smat.set_shader_parameter("c_mid", col("sky_mid", "#dcd3b8", "sky"))
	smat.set_shader_parameter("c_zenith", col("sky_zenith", "#d2c8ac", "sky"))
	var sph := SphereMesh.new()
	sph.radius = 1400.0
	sph.height = 2800.0
	sph.radial_segments = 24
	sph.rings = 14
	var mi := MeshInstance3D.new()
	mi.name = "SkyDome"
	mi.mesh = sph
	mi.material_override = smat
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(mi)

func commit(st: SurfaceTool, collide: bool, tag := "terrain", node_name := "", auto_normals := true) -> MeshInstance3D:
	if auto_normals:
		st.generate_normals()
	var mesh := st.commit()
	var mi := MeshInstance3D.new()
	if node_name != "":
		mi.name = node_name
	mi.mesh = mesh
	mi.material_override = painterly_mat
	geo.add_child(mi)
	if collide and mesh.get_faces().size() > 0:
		var cs := CollisionShape3D.new()
		var shape := mesh.create_trimesh_shape()
		shape.backface_collision = true
		cs.shape = shape
		cs.set_meta("tag", tag)
		static_body.add_child(cs)
	return mi

func tri(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, color: Color) -> void:
	st.set_color(color); st.add_vertex(a)
	st.set_color(color); st.add_vertex(b)
	st.set_color(color); st.add_vertex(c)

func quad(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, d: Vector3, color: Color) -> void:
	tri(st, a, b, c, color)
	tri(st, a, c, d, color)

func jitter(c: Color, amount := 0.04) -> Color:
	return Color(clampf(c.r + randf_range(-amount, amount), 0, 1), clampf(c.g + randf_range(-amount, amount), 0, 1), clampf(c.b + randf_range(-amount, amount), 0, 1))

# ---------------- terrain / natural hillside skirts / water / ridges ----------------
func _dist_to_poly_2d(pt: Vector2, poly: PackedVector2Array) -> float:
	if Geometry2D.is_point_in_polygon(pt, poly):
		return 0.0
	var best := INF
	var n := poly.size()
	for i in n:
		var cp := Geometry2D.get_closest_point_to_segment(pt, poly[i], poly[(i + 1) % n])
		var d := pt.distance_to(cp)
		if d < best:
			best = d
	return best

func _in_any_poly(pt: Vector2, polys: Array) -> bool:
	for pl in polys:
		if Geometry2D.is_point_in_polygon(pt, pl):
			return true
	return false

func _outer_skirt_y(pt: Vector2, t_polys: Array, t_ys: Array, w_polys: Array, base_y: float) -> float:
	if _in_any_poly(pt, w_polys):
		return WALL_BASE
	var d_min := INF
	var w_sum := 0.0
	var wy_sum := 0.0
	for ti in t_polys.size():
		var d := _dist_to_poly_2d(pt, t_polys[ti])
		d_min = minf(d_min, d)
		var wt := 1.0 / pow(maxf(d, 0.35), 2.3)
		w_sum += wt
		wy_sum += wt * float(t_ys[ti])
	var h_blend := wy_sum / maxf(w_sum, 0.0001)
	var span := 46.0
	var falloff := pow(clampf(1.0 - d_min / span, 0.0, 1.0), 1.55)
	var und := 0.45 * sin(pt.x * 0.052 + 0.6) * cos(pt.y * 0.047 - 0.3) * clampf(d_min / 10.0, 0.0, 1.0) * clampf(1.0 - d_min / (span * 1.25), 0.0, 1.0)
	return h_blend * falloff + base_y * (1.0 - falloff) + und

func _build_terraces() -> void:
	seed(11)
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var ground := col("ground", "#959862")
	var wall := col("retaining_wall", "#a3916b")
	var e: Array = L.extent_m
	var big := maxf(float(e[0]), float(e[1])) * 2.8
	var waters: Array = L.get("water", [])
	var base_plane_y := -0.04
	if not waters.is_empty():
		var min_wy := 0.0
		for w in waters:
			min_wy = minf(min_wy, float(w.get("level_m", -0.5)))
		base_plane_y = minf(-0.04, min_wy - 0.8)

	var r := Rect2(-big, -big, 2.0 * big, 2.0 * big) if not has_block else block
	quad(st, Vector3(r.position.x, base_plane_y, r.position.y), Vector3(r.end.x, base_plane_y, r.position.y),
		Vector3(r.end.x, base_plane_y, r.end.y), Vector3(r.position.x, base_plane_y, r.end.y), vcol(ground.darkened(0.05), 0))

	var t_polys: Array = []
	var t_ys: Array = []
	for t in L.terraces:
		var pl := PackedVector2Array()
		for p in t.poly: pl.append(Vector2(p[0], p[1]))
		if Geometry2D.is_polygon_clockwise(pl): pl.reverse()
		t_polys.append(pl)
		t_ys.append(float(t.y))

	var w_polys: Array = []
	for w in waters:
		var wp := PackedVector2Array()
		for p in w.poly: wp.append(Vector2(p[0], p[1]))
		w_polys.append(wp)

	for ti in L.terraces.size():
		var t: Dictionary = L.terraces[ti]
		var y := float(t.y)
		var poly: PackedVector2Array = t_polys[ti]
		var pieces := [poly]
		if has_block:
			var rp := PackedVector2Array([block.position, Vector2(block.end.x, block.position.y), block.end, Vector2(block.position.x, block.end.y)])
			pieces = Geometry2D.intersect_polygons(poly, rp)
		var top_c := vcol(jitter(ground.lightened(0.025 * y / 10.0), 0.018), 0)
		var is_slope := str(t.edge) != "retaining_wall"
		var side_c := vcol(wall if not is_slope else ground.darkened(0.11), 0)

		for piece in pieces:
			var pc: PackedVector2Array = piece
			var n := pc.size()
			if n < 3: continue
			if Geometry2D.is_polygon_clockwise(pc): pc.reverse()
			var idx := Geometry2D.triangulate_polygon(pc)
			for i in range(0, idx.size(), 3):
				tri(st, Vector3(pc[idx[i]].x, y, pc[idx[i]].y), Vector3(pc[idx[i + 1]].x, y, pc[idx[i + 1]].y), Vector3(pc[idx[i + 2]].x, y, pc[idx[i + 2]].y), top_c)

			var edge_n: Array = []
			for i in n:
				var a := pc[i]
				var b := pc[(i + 1) % n]
				var d2 := (b - a).normalized()
				var cand := Vector2(-d2.y, d2.x)
				var mid := (a + b) * 0.5
				if Geometry2D.is_point_in_polygon(mid + cand * 0.25, pc):
					cand = -cand
				edge_n.append(cand)

			var vert_out: Array = []
			for i in n:
				var np_prev: Vector2 = edge_n[(i - 1 + n) % n]
				var np_cur: Vector2 = edge_n[i]
				var bis := np_prev + np_cur
				if bis.length() < 0.05:
					bis = np_cur
				else:
					bis = bis.normalized()
				var miter := clampf(1.0 / maxf(bis.dot(np_cur), 0.68), 1.0, 1.42)
				vert_out.append(bis * miter)

			for i in n:
				var a := pc[i]
				var b := pc[(i + 1) % n]
				if _on_block_edge(a, b): continue
				var out_e: Vector2 = edge_n[i]
				var mid := (a + b) * 0.5
				var probe := mid + out_e * 2.4
				var touches_water := _in_any_poly(probe, w_polys)
				var touches_other_ter := false
				for oj in t_polys.size():
					if oj == ti: continue
					if Geometry2D.is_point_in_polygon(probe, t_polys[oj]):
						touches_other_ter = true
						break

				if has_block or touches_water or touches_other_ter:
					var flare := 2.8 if (is_slope and not touches_water and not has_block) else 0.0
					var ba := a + out_e * flare
					var bb := b + out_e * flare
					quad(st, Vector3(ba.x, WALL_BASE, ba.y), Vector3(bb.x, WALL_BASE, bb.y), Vector3(b.x, y, b.y), Vector3(a.x, y, a.y), side_c)
				else:
					# Hidden inner seal + natural 46m multi-ring hillside apron around outer perimeter
					quad(st, Vector3(a.x, WALL_BASE, a.y), Vector3(b.x, WALL_BASE, b.y), Vector3(b.x, y - 0.05, b.y), Vector3(a.x, y - 0.05, a.y), side_c)
					var seg_len := a.distance_to(b)
					var sub_n := maxi(2, int(seg_len / 5.5))
					var va: Vector2 = vert_out[i]
					var vb: Vector2 = vert_out[(i + 1) % n]
					var rings := [0.0, 11.0, 26.0, 46.0]
					for si in sub_n:
						var s0 := float(si) / float(sub_n)
						var s1 := float(si + 1) / float(sub_n)
						var p0 := a.lerp(b, s0)
						var p1 := a.lerp(b, s1)
						var d0 := va.lerp(vb, s0)
						var d1 := va.lerp(vb, s1)
						for ri in rings.size() - 1:
							var r0: float = rings[ri]
							var r1: float = rings[ri + 1]
							var q00 := p0 + d0 * r0
							var q10 := p1 + d1 * r0
							var q11 := p1 + d1 * r1
							var q01 := p0 + d0 * r1
							var y00 := y if ri == 0 else _outer_skirt_y(q00, t_polys, t_ys, w_polys, base_plane_y)
							var y10 := y if ri == 0 else _outer_skirt_y(q10, t_polys, t_ys, w_polys, base_plane_y)
							var y11 := _outer_skirt_y(q11, t_polys, t_ys, w_polys, base_plane_y)
							var y01 := _outer_skirt_y(q01, t_polys, t_ys, w_polys, base_plane_y)
							var sk_col := vcol(jitter(ground.darkened(0.02 + 0.022 * float(ri)), 0.015), 0)
							quad(st, Vector3(q01.x, y01, q01.y), Vector3(q11.x, y11, q11.y), Vector3(q10.x, y10, q10.y), Vector3(q00.x, y00, q00.y), sk_col)
	commit(st, true, "terrain", "Terrain")

func _on_block_edge(a: Vector2, b: Vector2) -> bool:
	if not has_block: return false
	for xv in [block.position.x, block.end.x]:
		if absf(a.x - xv) < 0.02 and absf(b.x - xv) < 0.02: return true
	for zv in [block.position.y, block.end.y]:
		if absf(a.y - zv) < 0.02 and absf(b.y - zv) < 0.02: return true
	return false

func _build_water() -> void:
	var waters: Array = L.get("water", [])
	if waters.is_empty() or has_block: return
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var boat_st := SurfaceTool.new()
	boat_st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var has_boats := false

	for w in waters:
		var y := float(w.get("level_m", -0.5))
		var deep_c := Color(str(w.get("color", "#4f7c8a")))
		var sh_str := str(w.get("shallow_color", ""))
		var shallow_c := Color(sh_str) if sh_str != "" else deep_c.lightened(0.15)
		var poly := PackedVector2Array()
		for p in w.poly: poly.append(Vector2(p[0], p[1]))
		if Geometry2D.is_polygon_clockwise(poly): poly.reverse()

		# Base shallow water across full polygon + deeper channel inset for shoreline transition
		var idx := Geometry2D.triangulate_polygon(poly)
		for i in range(0, idx.size(), 3):
			tri(st, Vector3(poly[idx[i]].x, y, poly[idx[i]].y), Vector3(poly[idx[i + 1]].x, y, poly[idx[i + 1]].y), Vector3(poly[idx[i + 2]].x, y, poly[idx[i + 2]].y), vcol(shallow_c, 4))

		var inners := Geometry2D.offset_polygon(poly, -2.6)
		for in_poly in inners:
			var ip: PackedVector2Array = in_poly
			if ip.size() < 3: continue
			if Geometry2D.is_polygon_clockwise(ip): ip.reverse()
			var idx2 := Geometry2D.triangulate_polygon(ip)
			for i in range(0, idx2.size(), 3):
				tri(st, Vector3(ip[idx2[i]].x, y + 0.012, ip[idx2[i]].y), Vector3(ip[idx2[i + 1]].x, y + 0.012, ip[idx2[i + 1]].y), Vector3(ip[idx2[i + 2]].x, y + 0.012, ip[idx2[i + 2]].y), vcol(deep_c, 4))

		for b in w.get("boats", []):
			has_boats = true
			_emit_boat(boat_st, b, y)

		for mp in w.get("mooring_poles", []):
			has_boats = true
			var pc := Vector3(mp.c[0], 0, mp.c[1])
			var ph := float(mp.get("h", 3.2))
			var pcol := vcol(Color(str(mp.get("color", "#5a4632"))), 1)
			var P_mp := func(lx: float, ly: float, lz: float) -> Vector3: return pc + Vector3(lx, ly, lz)
			_emit_prism(boat_st, P_mp, 0.0, 0.0, 0.11, 0.11, y - 0.6, y + ph, pcol)

	commit(st, true, "water", "Water")
	if has_boats:
		commit(boat_st, false, "boats", "Boats")

func _emit_boat(st: SurfaceTool, b: Dictionary, wy: float) -> void:
	var c := Vector3(b.c[0], 0.0, b.c[1])
	var yaw := float(b.get("yaw", 0.0))
	var hl := float(b.get("length_m", 8.0)) * 0.5
	var hw := float(b.get("width_m", 1.6)) * 0.5
	var style := str(b.get("style", "skiff"))
	var hull_col := Color(str(b.get("color", "#2b2a29")))
	var basis := Basis(Vector3.UP, -yaw)
	var P := func(lx: float, ly: float, lz: float) -> Vector3: return c + basis * Vector3(lx, 0.0, lz) + Vector3(0.0, ly, 0.0)

	var y_keel := wy - 0.12
	var y_gun := wy + 0.36
	var bow_rise := 0.58 if style == "gondola" else 0.24
	var stations := [-1.0, -0.62, 0.0, 0.62, 1.0]
	var widths := [0.06, 0.78, 1.0, 0.78, 0.06]
	var shears := [bow_rise * 0.75, 0.08, 0.0, 0.08, bow_rise]

	for si in stations.size() - 1:
		var x0: float = stations[si] * hl
		var x1: float = stations[si + 1] * hl
		var z0: float = widths[si] * hw
		var z1: float = widths[si + 1] * hw
		var yg0: float = y_gun + shears[si]
		var yg1: float = y_gun + shears[si + 1]
		var hc := vcol(hull_col, 1)
		var dc := vcol(hull_col.lightened(0.18), 1)
		# Starboard & port hull planks + deck
		quad(st, P.call(x0, y_keel, z0 * 0.65), P.call(x1, y_keel, z1 * 0.65), P.call(x1, yg1, z1), P.call(x0, yg0, z0), hc)
		quad(st, P.call(x1, y_keel, -z1 * 0.65), P.call(x0, y_keel, -z0 * 0.65), P.call(x0, yg0, -z0), P.call(x1, yg1, -z1), hc)
		quad(st, P.call(x0, yg0 - 0.06, -z0), P.call(x1, yg1 - 0.06, -z1), P.call(x1, yg1 - 0.06, z1), P.call(x0, yg0 - 0.06, z0), dc)

	if bool(b.get("cabin", false)):
		_emit_prism(st, P, -hl * 0.08, 0.0, hl * 0.24, hw * 0.72, y_gun - 0.04, y_gun + 0.78, vcol(hull_col.darkened(0.18), 1))

func _build_ridges() -> void:
	var ridges: Array = L.get("ridges", [])
	if ridges.is_empty() or has_block: return
	var sky_hor := col("sky_horizon", "#e8e0c8", "sky")
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	for rg in ridges:
		var pts_raw: Array = rg.pts
		if pts_raw.size() < 2: continue
		var pts := PackedVector2Array()
		for p in pts_raw: pts.append(Vector2(p[0], p[1]))
		var peak_y := float(rg.get("peak_y", 35.0))
		var wm := float(rg.get("width_m", 55.0))
		var end_r := float(rg.get("end_ratio", 0.38))
		var base_col := Color(str(rg.get("color", "#6b7854")))
		var crest_str := str(rg.get("crest_color", ""))
		var has_crest_col := crest_str != ""
		var crest_col := Color(crest_str) if has_crest_col else base_col
		var segs := 32
		var rows := 14
		var spine: Array = []
		var norms: Array = []
		var total_len := 0.0
		var seg_lens: Array = [0.0]
		for i in pts.size() - 1:
			total_len += pts[i].distance_to(pts[i + 1])
			seg_lens.append(total_len)
		for si in segs + 1:
			var target_s := (float(si) / segs) * total_len
			var idx := 0
			while idx < pts.size() - 2 and seg_lens[idx + 1] < target_s:
				idx += 1
			var span := maxf(seg_lens[idx + 1] - seg_lens[idx], 0.001)
			var t := clampf((target_s - seg_lens[idx]) / span, 0.0, 1.0)
			var pos := pts[idx].lerp(pts[idx + 1], t)
			var dir := (pts[idx + 1] - pts[idx]).normalized()
			spine.append(pos)
			norms.append(Vector2(-dir.y, dir.x))
		var grid := []
		var gcol_grid := []
		for si in segs + 1:
			var u_along := float(si) / segs
			var along_env := sin(PI * u_along)
			var crest := peak_y * (end_r + (1.0 - end_r) * along_env) + 1.2 * sin(u_along * 8.0) * along_env
			var row := []
			var crow := []
			for ri in rows + 1:
				var v := (float(ri) / rows - 0.5) * 2.0
				var xz: Vector2 = spine[si] + norms[si] * (v * wm)
				var y := crest * exp(-2.5 * v * v) - 1.5
				row.append(Vector3(xz.x, y, xz.y))
				var k := clampf(y / maxf(peak_y, 1.0), 0.0, 1.0)
				var c_use := base_col.lerp(sky_hor, 0.08 + 0.12 * (1.0 - k))
				if has_crest_col:
					var crest_w := exp(-24.0 * v * v) * clampf((k - 0.55) * 2.2, 0.0, 1.0)
					c_use = c_use.lerp(crest_col, crest_w * 0.85)
				crow.append(vcol(c_use, 0))
			grid.append(row)
			gcol_grid.append(crow)
		for si in segs:
			for ri in rows:
				var p00: Vector3 = grid[si][ri]
				var p10: Vector3 = grid[si + 1][ri]
				var p11: Vector3 = grid[si + 1][ri + 1]
				var p01: Vector3 = grid[si][ri + 1]
				var c00: Color = gcol_grid[si][ri]
				var c10: Color = gcol_grid[si + 1][ri]
				var c11: Color = gcol_grid[si + 1][ri + 1]
				var c01: Color = gcol_grid[si][ri + 1]
				st.set_color(c00); st.add_vertex(p00)
				st.set_color(c10); st.add_vertex(p10)
				st.set_color(c11); st.add_vertex(p11)
				st.set_color(c00); st.add_vertex(p00)
				st.set_color(c11); st.add_vertex(p11)
				st.set_color(c01); st.add_vertex(p01)
	commit(st, false, "ridges", "Ridges")

func _build_hill() -> void:
	if L.get("hill") == null or has_block or not L.get("ridges", []).is_empty(): return
	var h: Dictionary = L.hill
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var c := Vector2(h.c[0], h.c[1])
	var r := float(h.r)
	var top := float(h.y)
	var n := 48
	var green := col("hill", "#9aa66a")
	var grid := []
	for i in n + 1:
		var row := []
		for j in n + 1:
			var x := c.x + (float(i) / n - 0.5) * 2.0 * r
			var z := c.y + (float(j) / n - 0.5) * 2.0 * r
			var d := Vector2(x, z).distance_to(c) / r
			var y := top * exp(-3.0 * d * d) - 1.5
			if z > c.y: y = minf(y, top * exp(-3.0 * d * d) - (z - c.y) * 0.6)
			row.append(Vector3(x, y, z))
		grid.append(row)
	for i in n:
		for j in n:
			var k := clampf(grid[i][j].y / maxf(top, 1.0), 0, 1)
			quad(st, grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1], vcol(jitter(green.lerp(Color(0.62, 0.66, 0.72), k * 0.5), 0.02), 0))
	commit(st, false, "hill", "Hill")

# ---------------- streets, flush stone lanes & parabolic bridges ----------------
func _build_streets() -> void:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var walk := SurfaceTool.new()
	walk.begin(Mesh.PRIMITIVE_TRIANGLES)
	var rail_col_st := SurfaceTool.new()
	rail_col_st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var has_rails := false

	var paving := col("street", "#b7a882")
	var stair := col("stair", "#a89874")
	var rw_col := col("retaining_wall", "#9e8d68")

	var water_y := -1.2
	var waters: Array = L.get("water", [])
	if not waters.is_empty():
		water_y = float(waters[0].get("level_m", -0.5))

	for s in L.streets:
		var pts: Array = s.pts
		var ys: Array = s.y
		var gnds: Array = s.get("ground", ys)
		var kind := str(s.kind)
		var hw := float(s.width) * 0.5
		var is_stair := kind == "stair"
		var is_bridge := kind == "bridge"

		if is_bridge:
			var b_style := str(s.get("bridge_style", "stone_arch"))
			var deck_str := str(s.get("deck_color", ""))
			var rail_str := str(s.get("railing_color", ""))
			var deck_c := Color(deck_str) if deck_str != "" else (Color("#b89b72") if b_style == "timber_trestle" else paving)
			var rail_c := Color(rail_str) if rail_str != "" else (Color("#9f8058") if b_style == "timber_trestle" else rw_col.lightened(0.08))
			var slab_t := 0.35
			var rail_h := 0.90
			var cum_l := 0.0
			var next_post := 0.2
			var next_pier := 4.5
			var total_b_len := 0.0
			for i in pts.size() - 1:
				total_b_len += Vector2(pts[i][0], pts[i][1]).distance_to(Vector2(pts[i + 1][0], pts[i + 1][1]))

			for i in pts.size() - 1:
				var a := Vector2(pts[i][0], pts[i][1])
				var b := Vector2(pts[i + 1][0], pts[i + 1][1])
				var seg_d := a.distance_to(b)
				var dir := (b - a).normalized()
				if dir == Vector2.ZERO: continue
				if not inb((a.x + b.x) * 0.5, (a.y + b.y) * 0.5): continue
				var nrm := Vector2(-dir.y, dir.x) * hw
				var ya := float(ys[i]) + 0.04
				var yb := float(ys[i + 1]) + 0.04
				var la := Vector3(a.x + nrm.x, ya, a.y + nrm.y)
				var ra := Vector3(a.x - nrm.x, ya, a.y - nrm.y)
				var lb := Vector3(b.x + nrm.x, yb, b.y + nrm.y)
				var rb := Vector3(b.x - nrm.x, yb, b.y - nrm.y)

				# Walkable bridge deck + open-underneath 0.35m structural slab
				quad(walk, la, lb, rb, ra, Color.WHITE)
				var dc_v := vcol(jitter(deck_c, 0.015), 0)
				var side_v := vcol(deck_c.darkened(0.18), 1)
				quad(st, la, lb, rb, ra, dc_v)
				quad(st, ra - Vector3(0, slab_t, 0), rb - Vector3(0, slab_t, 0), lb - Vector3(0, slab_t, 0), la - Vector3(0, slab_t, 0), side_v)
				quad(st, la, lb, lb - Vector3(0, slab_t, 0), la - Vector3(0, slab_t, 0), side_v)
				quad(st, rb, ra, ra - Vector3(0, slab_t, 0), rb - Vector3(0, slab_t, 0), side_v)

				# Side-only guardrails (0.90m high, open at both bridgeheads)
				has_rails = true
				quad(rail_col_st, la, lb, lb + Vector3(0, rail_h, 0), la + Vector3(0, rail_h, 0), Color.WHITE)
				quad(rail_col_st, rb, ra, ra + Vector3(0, rail_h, 0), rb + Vector3(0, rail_h, 0), Color.WHITE)

				var rc_v := vcol(rail_c, 1)
				var rc_dark := vcol(rail_c.darkened(0.14), 1)
				if b_style == "timber_trestle":
					for band_y in [0.46, rail_h]:
						var bh := 0.07
						for s_pair in [[la, lb], [ra, rb]]:
							var p0: Vector3 = s_pair[0] + Vector3(0, band_y - bh, 0)
							var p1: Vector3 = s_pair[1] + Vector3(0, band_y - bh, 0)
							quad(st, p0, p1, p1 + Vector3(0, bh, 0), p0 + Vector3(0, bh, 0), rc_v)
							quad(st, p1, p0, p0 + Vector3(0, bh, 0), p1 + Vector3(0, bh, 0), rc_dark)
				else:
					for s_pair in [[la, lb], [ra, rb]]:
						var p0: Vector3 = s_pair[0]
						var p1: Vector3 = s_pair[1]
						quad(st, p0, p1, p1 + Vector3(0, rail_h, 0), p0 + Vector3(0, rail_h, 0), rc_v)
						quad(st, p1, p0, p0 + Vector3(0, rail_h, 0), p1 + Vector3(0, rail_h, 0), rc_dark)

				var yaw_b := atan2(dir.y, dir.x)
				var basis_b := Basis(Vector3.UP, -yaw_b)
				var mid_pt := (a + b) * 0.5
				var ym := (ya + yb) * 0.5
				var P_b := func(lx: float, ly: float, lz: float) -> Vector3:
					return Vector3(mid_pt.x, 0.0, mid_pt.y) + basis_b * Vector3(lx, 0.0, lz) + Vector3(0.0, ly, 0.0)

				if cum_l >= next_post:
					next_post = cum_l + 2.1
					for sz in [-hw + 0.05, hw - 0.05]:
						_emit_prism(st, P_b, 0.0, sz, 0.06, 0.06, ym - slab_t, ym + rail_h + 0.08, rc_dark)

				if cum_l >= next_pier and cum_l <= total_b_len - 3.5 and (ym - slab_t - water_y) > 0.65:
					next_pier = cum_l + 5.4
					var y_bed := minf(WALL_BASE, water_y - 1.6)
					var y_cap := ym - slab_t
					if b_style == "timber_trestle":
						# Crossbeam cap + horizontal brace + 3 battered timber trestle piles
						_emit_prism(st, P_b, 0.0, 0.0, 0.16, hw + 0.28, y_cap - 0.20, y_cap, rc_dark)
						if y_cap - water_y > 1.0:
							_emit_prism(st, P_b, 0.0, 0.0, 0.10, hw + 0.45, water_y + 0.35, water_y + 0.48, rc_v)
						for sz_f in [-0.85, 0.0, 0.85]:
							var top_z: float = float(sz_f) * hw
							var bot_z: float = float(sz_f) * (hw + 0.55)
							var pt_t: Vector3 = P_b.call(0.0, y_cap - 0.15, top_z)
							var pt_b: Vector3 = P_b.call(0.0, y_bed, bot_z)
							var r_pile := 0.11
							quad(st, pt_b + Vector3(-r_pile, 0, 0), pt_b + Vector3(r_pile, 0, 0), pt_t + Vector3(r_pile, 0, 0), pt_t + Vector3(-r_pile, 0, 0), rc_dark)
							quad(st, pt_b + Vector3(0, 0, -r_pile), pt_b + Vector3(0, 0, r_pile), pt_t + Vector3(0, 0, r_pile), pt_t + Vector3(0, 0, -r_pile), rc_v)
					else:
						_emit_prism(st, P_b, 0.0, 0.0, 0.48, hw + 0.22, y_bed, y_cap, vcol(rw_col.darkened(0.10), 0))
				cum_l += seg_d
			continue

		for i in pts.size() - 1:
			var a := Vector2(pts[i][0], pts[i][1])
			var b := Vector2(pts[i + 1][0], pts[i + 1][1])
			var dir := (b - a).normalized()
			if dir == Vector2.ZERO: continue
			if not inb((a.x + b.x) * 0.5, (a.y + b.y) * 0.5): continue
			var g_a := float(gnds[i]) if i < gnds.size() else float(ys[i])
			var g_b := float(gnds[i + 1]) if (i + 1) < gnds.size() else float(ys[i + 1])
			var dh := maxf(float(ys[i]) - g_a, float(ys[i + 1]) - g_b)
			var is_elevated := dh >= 0.45

			var vis_hw := hw if is_elevated else hw * 0.86
			var nrm_w := Vector2(-dir.y, dir.x) * (hw + 0.12)
			var nrm_v := Vector2(-dir.y, dir.x) * vis_hw
			var w_ya := float(ys[i]) + 0.04
			var w_yb := float(ys[i + 1]) + 0.04
			var wla := Vector3(a.x + nrm_w.x, w_ya, a.y + nrm_w.y)
			var wra := Vector3(a.x - nrm_w.x, w_ya, a.y - nrm_w.y)
			var wlb := Vector3(b.x + nrm_w.x, w_yb, b.y + nrm_w.y)
			var wrb := Vector3(b.x - nrm_w.x, w_yb, b.y - nrm_w.y)
			quad(walk, wla, wlb, wrb, wra, Color.WHITE)

			var lift := 0.042 if is_elevated else 0.024
			var ya := float(ys[i]) + lift
			var yb := float(ys[i + 1]) + lift

			var la := Vector3(a.x + nrm_v.x, ya, a.y + nrm_v.y)
			var ra := Vector3(a.x - nrm_v.x, ya, a.y - nrm_v.y)
			var lb := Vector3(b.x + nrm_v.x, yb, b.y + nrm_v.y)
			var rb := Vector3(b.x - nrm_v.x, yb, b.y - nrm_v.y)
			var c := vcol(jitter(stair if is_stair else paving, 0.015), 0)
			if is_stair:
				var qa := snappedf(ya, 0.16)
				var qb := snappedf(yb, 0.16)
				quad(st, Vector3(la.x, qa, la.z), Vector3(lb.x, qa, lb.z), Vector3(rb.x, qa, rb.z), Vector3(ra.x, qa, ra.z), c)
				if absf(qb - qa) > 0.01:
					quad(st, Vector3(lb.x, qa, lb.z), Vector3(lb.x, qb, lb.z), Vector3(rb.x, qb, rb.z), Vector3(rb.x, qa, rb.z), vcol(stair.darkened(0.14), 0))
			else:
				quad(st, la, lb, rb, ra, c)

			# Only cross-terrace climbing ramps/stairs emit stone side embankments
			if is_elevated:
				var ga := minf(g_a, float(ys[i])) - 0.75
				var gb := minf(g_b, float(ys[i + 1])) - 0.75
				var sk := vcol(rw_col.darkened(0.06), 0)
				quad(st, la, lb, Vector3(lb.x, gb, lb.z), Vector3(la.x, ga, la.z), sk)
				quad(st, rb, ra, Vector3(ra.x, ga, ra.z), Vector3(rb.x, gb, rb.z), sk)

	commit(st, false, "streets", "Streets")
	walk.generate_normals()
	var wmesh := walk.commit()
	if wmesh.get_faces().size() > 0:
		var cs := CollisionShape3D.new()
		var wshape := wmesh.create_trimesh_shape()
		wshape.backface_collision = true
		cs.shape = wshape
		cs.set_meta("tag", "streets")
		static_body.add_child(cs)
	if has_rails:
		rail_col_st.generate_normals()
		var rmesh := rail_col_st.commit()
		if rmesh.get_faces().size() > 0:
			var rcs := CollisionShape3D.new()
			var rshape := rmesh.create_trimesh_shape()
			rshape.backface_collision = true
			rcs.shape = rshape
			rcs.set_meta("tag", "bridge_railing")
			static_body.add_child(rcs)

# ---------------- buildings & landmarks ----------------
func _build_buildings() -> void:
	seed(23)
	for i in L.buildings.size():
		var b: Dictionary = L.buildings[i]
		if not inb(b.c[0], b.c[1]): continue
		var bid := str(b.get("id", "B_%03d" % i))
		var st := SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		_house(st, b, false, bid)
		commit(st, false, bid, bid)

func _build_landmarks() -> void:
	for l in L.landmarks:
		if not inb(l.c[0], l.c[1]): continue
		var lid := "LM_" + str(l.id)
		var st := SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		if l.has("parts") and l.parts.size() > 0:
			for p in l.parts:
				_build_part(st, p, str(l.id))
		else:
			_house(st, l, true, str(l.id))
			if l.has("tower"):
				var t: Dictionary = l.tower
				var tb := {"c": t.c, "yaw": l.yaw, "w": t.w, "d": t.w, "base": l.base, "foot": float(l.base) - 1.5,
					"h": t.h, "roof": "pyramid", "pitch": 50.0, "ridge_along_w": true, "wall": l.wall, "roof_color": l.roof_color}
				_house(st, tb, true, str(l.id) + ".tower")
		commit(st, false, str(l.id), lid)

func _build_part(st: SurfaceTool, p: Dictionary, lm_id: String) -> void:
	var shape := str(p.get("shape", "box"))
	var c := Vector3(p.c[0], 0, p.c[1])
	var yaw := float(p.yaw)
	var w := float(p.w) * 0.5
	var d := float(p.d) * 0.5
	var y_base := float(p.base)
	var y1 := y_base + float(p.h)
	var basis := Basis(Vector3.UP, -yaw)
	var P := func(x: float, y: float, z: float) -> Vector3: return c + basis * Vector3(x, 0, z) + Vector3(0, y, 0)
	var wall_col := Color(str(p.wall))
	var roof_col := Color(str(p.roof_color))
	var plinth_col := Color(str(p.get("plinth_color", col("retaining_wall", "#9e8d68").to_html(false))))

	if shape == "cylinder":
		var n := 12
		var r := minf(w, d)
		for k in n:
			var a0 := TAU * k / n
			var a1 := TAU * (k + 1) / n
			var p0: Vector3 = P.call(cos(a0) * r, y_base, sin(a0) * r)
			var p1: Vector3 = P.call(cos(a1) * r, y_base, sin(a1) * r)
			quad(st, p0, p1, p1 + Vector3(0, float(p.h), 0), p0 + Vector3(0, float(p.h), 0), vcol(wall_col, 1))
			if str(p.roof) != "flat":
				var apex: Vector3 = P.call(0, y1 + r * tan(deg_to_rad(float(p.pitch))), 0)
				tri(st, p0 + Vector3(0, float(p.h), 0), p1 + Vector3(0, float(p.h), 0), apex, vcol(roof_col, 2))
		_add_box_collider(c, basis, float(p.w), float(p.h), float(p.d), y_base, lm_id)
		return

	if shape == "chimney":
		_emit_prism(st, P, 0.0, 0.0, w, d, y_base, y1, vcol(wall_col, 1))
		_emit_prism(st, P, 0.0, 0.0, w * 1.22, d * 1.22, y1, y1 + 0.25, vcol(roof_col, 2))
		return

	if shape == "open_belfry":
		var pw := w * 0.26
		var pd := d * 0.26
		var y_open_top := y1 - float(p.h) * 0.20
		for sx in [-1.0, 1.0]:
			for sz in [-1.0, 1.0]:
				var px: float = float(sx) * (w - pw)
				var pz: float = float(sz) * (d - pd)
				_emit_prism(st, P, px, pz, pw, pd, y_base, y_open_top, vcol(wall_col, 1))
		_emit_prism(st, P, 0.0, 0.0, w * 0.34, d * 0.34, y_base + float(p.h) * 0.14, y_open_top - 0.18, vcol(wall_col.darkened(0.62), 1))
		_emit_prism(st, P, 0.0, 0.0, w * 1.08, d * 1.08, y_open_top, y1, vcol(wall_col.darkened(0.08), 1))
		var cap_h := w * 1.25
		if str(p.roof) == "lantern":
			_emit_prism(st, P, 0.0, 0.0, w * 0.44, d * 0.44, y1, y1 + cap_h * 0.42, vcol(wall_col.lightened(0.04), 1))
			var apex: Vector3 = P.call(0, y1 + cap_h, 0)
			var lc := [P.call(-w * 0.58, y1 + cap_h * 0.42, -d * 0.58), P.call(w * 0.58, y1 + cap_h * 0.42, -d * 0.58),
				P.call(w * 0.58, y1 + cap_h * 0.42, d * 0.58), P.call(-w * 0.58, y1 + cap_h * 0.42, d * 0.58)]
			for i in 4:
				tri(st, lc[i], lc[(i + 1) % 4], apex, vcol(roof_col.darkened(0.08 * (i % 2)), 2))
		else:
			var apex: Vector3 = P.call(0, y1 + cap_h, 0)
			var lc := [P.call(-w * 1.10, y1, -d * 1.10), P.call(w * 1.10, y1, -d * 1.10), P.call(w * 1.10, y1, d * 1.10), P.call(-w * 1.10, y1, d * 1.10)]
			for i in 4:
				tri(st, lc[i], lc[(i + 1) % 4], apex, vcol(roof_col, 2))
		_add_box_collider(c, basis, float(p.w), float(p.h), float(p.d), y_base, lm_id)
		return

	if shape == "arcade":
		_emit_prism(st, P, 0.0, -d * 0.25, w, d * 0.72, y_base, y1, vcol(wall_col.darkened(0.45), 1))
		var bays := maxi(3, int(float(p.w) / 3.2))
		var pier_w := 0.35
		for bi in bays + 1:
			var px := -w + pier_w + (2.0 * (w - pier_w)) * (float(bi) / bays)
			_emit_prism(st, P, px, d - 0.35, pier_w, 0.35, y_base, y1 - 0.8, vcol(wall_col, 1))
		_emit_prism(st, P, 0.0, d - 0.35, w, 0.38, y1 - 0.8, y1, vcol(wall_col, 1))
		_add_box_collider(c, basis, float(p.w), float(p.h), float(p.d), y_base, lm_id)
		return

	var part_dict := p.duplicate()
	if not part_dict.has("plinth_color"):
		part_dict["plinth_color"] = plinth_col.to_html(false)
	_house(st, part_dict, true, lm_id)

	# Optional tectonic buttresses & tall shadow bays along south (+z) face
	var n_but := int(p.get("buttresses", 0))
	if n_but > 0:
		for bi in n_but + 1:
			var bx := -w + 0.4 + (2.0 * w - 0.8) * (float(bi) / float(n_but))
			_emit_prism(st, P, bx, d + 0.26, 0.38, 0.30, y_base, y1 - 0.2, vcol(wall_col.lightened(0.04), 1))
			if bi < n_but:
				var nx0 := bx + 0.65
				var nx1 := -w + 0.4 + (2.0 * w - 0.8) * (float(bi + 1) / float(n_but)) - 0.65
				if nx1 > nx0:
					var wy0 := y_base + float(p.h) * 0.36
					var wy1 := y1 - 0.85
					quad(st, P.call(nx1, wy0, d + 0.04), P.call(nx0, wy0, d + 0.04), P.call(nx0, wy1, d + 0.04), P.call(nx1, wy1, d + 0.04), vcol(wall_col.darkened(0.36), 1))

	if bool(p.get("arch_door", false)):
		var dw := minf(1.1, w * 0.28)
		var dh := minf(2.9, float(p.h) * 0.38)
		var dx := -w * 0.35
		quad(st, P.call(dx + dw, y_base, d + 0.04), P.call(dx - dw, y_base, d + 0.04), P.call(dx - dw, y_base + dh, d + 0.04), P.call(dx + dw, y_base + dh, d + 0.04), vcol(wall_col.darkened(0.42), 1))

	var n_win := int(p.get("windows", 0))
	if n_win > 0:
		for wi in n_win:
			var wx := -w + (2.0 * w) * ((float(wi) + 0.5) / float(n_win))
			var wy0 := y_base + float(p.h) * 0.54
			quad(st, P.call(wx + 0.42, wy0, d + 0.04), P.call(wx - 0.42, wy0, d + 0.04), P.call(wx - 0.42, wy0 + 1.25, d + 0.04), P.call(wx + 0.42, wy0 + 1.25, d + 0.04), vcol(wall_col.darkened(0.38), 1))

func _emit_prism(st: SurfaceTool, P: Callable, cx: float, cz: float, hw: float, hd: float, y0: float, y1: float, col_v: Color) -> void:
	var cs := [P.call(cx - hw, 0, cz - hd), P.call(cx + hw, 0, cz - hd), P.call(cx + hw, 0, cz + hd), P.call(cx - hw, 0, cz + hd)]
	for i in 4:
		var a: Vector3 = cs[i]
		var e: Vector3 = cs[(i + 1) % 4]
		quad(st, Vector3(a.x, y0, a.z), Vector3(e.x, y0, e.z), Vector3(e.x, y1, e.z), Vector3(a.x, y1, a.z), col_v)
	quad(st, Vector3(cs[0].x, y1, cs[0].z), Vector3(cs[1].x, y1, cs[1].z), Vector3(cs[2].x, y1, cs[2].z), Vector3(cs[3].x, y1, cs[3].z), col_v)

func _add_box_collider(c: Vector3, basis: Basis, w: float, h: float, d: float, y_base: float, tag: String) -> void:
	var cs := CollisionShape3D.new()
	var box := BoxShape3D.new()
	box.size = Vector3(w, h, d)
	cs.shape = box
	cs.transform = Transform3D(basis, Vector3(c.x, y_base + h * 0.5, c.z))
	cs.set_meta("tag", tag)
	static_body.add_child(cs)

func _house(st: SurfaceTool, b: Dictionary, landmark: bool, tag: String) -> void:
	var c := Vector3(b.c[0], 0, b.c[1])
	var yaw := float(b.yaw)
	var w := float(b.w) * 0.5
	var d := float(b.d) * 0.5
	var y0 := float(b.foot)
	var y_base := float(b.base)
	var y1 := y_base + float(b.h)
	var basis := Basis(Vector3.UP, -yaw)
	var P := func(x: float, y: float, z: float) -> Vector3: return c + basis * Vector3(x, 0, z) + Vector3(0, y, 0)
	var wall := jitter(Color(str(b.wall)), 0.03 if not landmark else 0.0)
	var roofc := jitter(Color(str(b.roof_color)), 0.03 if not landmark else 0.0)
	var plinth_c := Color(str(b.get("plinth_color", col("retaining_wall", "#9e8d68").to_html(false))))
	var front_face := int(b.get("front_face", 0))
	var g_iface := str(b.get("ground_interface", "wall"))
	var has_plinth := (y_base - y0) > 0.4
	var wall_bot := y_base if has_plinth else y0
	var corners := [P.call(-w, 0, -d), P.call(w, 0, -d), P.call(w, 0, d), P.call(-w, 0, d)]
	for i in 4:
		var a: Vector3 = corners[i]
		var e: Vector3 = corners[(i + 1) % 4]
		var shade := wall.darkened(0.06 * (i % 2))
		if has_plinth:
			var pc := vcol(plinth_c.darkened(0.05 * (i % 2)), 0)
			quad(st, Vector3(a.x, y0, a.z), Vector3(e.x, y0, e.z), Vector3(e.x, y_base, e.z), Vector3(a.x, y_base, a.z), pc)
		quad(st, Vector3(a.x, wall_bot, a.z), Vector3(e.x, wall_bot, e.z), Vector3(e.x, y1, e.z), Vector3(a.x, y1, a.z), vcol(shade, 1))
		if not landmark and float(b.h) >= 4.2:
			var length := Vector3(e.x - a.x, 0, e.z - a.z).length()
			var nwin := maxi(1, int(length / 2.7))
			var out_n := (Vector3(e.x - a.x, 0, e.z - a.z).normalized()).cross(Vector3.UP) * -1.0
			var out := out_n * 0.035
			var win_col := vcol(wall.darkened(0.35), 1)
			if i == front_face:
				if g_iface == "arcade":
					var na := maxi(2, int(length / 2.6))
					for ai in na:
						var at0 := (float(ai) + 0.16) / float(na)
						var at1 := (float(ai) + 0.84) / float(na)
						var ap0 := a.lerp(e, at0) + out
						var ap1 := a.lerp(e, at1) + out
						quad(st, Vector3(ap0.x, y_base, ap0.z), Vector3(ap1.x, y_base, ap1.z), Vector3(ap1.x, y_base + 2.5, ap1.z), Vector3(ap0.x, y_base + 2.5, ap0.z), vcol(wall.darkened(0.44), 1))
				else:
					var dp0 := a.lerp(e, 0.5 - 0.55 / maxf(length, 1.5)) + out
					var dp1 := a.lerp(e, 0.5 + 0.55 / maxf(length, 1.5)) + out
					quad(st, Vector3(dp0.x, y_base, dp0.z), Vector3(dp1.x, y_base, dp1.z), Vector3(dp1.x, y_base + 2.1, dp1.z), Vector3(dp0.x, y_base + 2.1, dp0.z), vcol(wall.darkened(0.42), 1))
					if g_iface == "eave":
						var ev0 := a + out_n * 0.95
						var ev1 := e + out_n * 0.95
						quad(st, Vector3(a.x, y_base + 2.65, a.z), Vector3(e.x, y_base + 2.65, e.z), Vector3(ev1.x, y_base + 2.25, ev1.z), Vector3(ev0.x, y_base + 2.25, ev0.z), vcol(roofc.darkened(0.06), 2))
			for k in nwin:
				var t0 := (k + 0.35) / float(nwin)
				var t1 := (k + 0.65) / float(nwin)
				var p0 := a.lerp(e, t0) + out
				var p1 := a.lerp(e, t1) + out
				var fl := y_base + (3.5 if i == front_face else 1.5)
				while fl + 1.15 < y1 - 0.35:
					quad(st, Vector3(p0.x, fl, p0.z), Vector3(p1.x, fl, p1.z), Vector3(p1.x, fl + 1.10, p1.z), Vector3(p0.x, fl + 1.10, p0.z), win_col)
					fl += 2.9
	_add_box_collider(c, basis, float(b.w), y1 - y0, float(b.d), y0, tag)

	var pitch := deg_to_rad(float(b.pitch))
	var roof := str(b.roof)
	if roof == "flat":
		quad(st, corners[0] + Vector3(0, y1, 0), corners[1] + Vector3(0, y1, 0), corners[2] + Vector3(0, y1, 0), corners[3] + Vector3(0, y1, 0), vcol(roofc, 2))
		return
	var ov := float(b.get("eave_m", 0.45))
	if roof == "pyramid":
		var apex: Vector3 = P.call(0, y1 + w * tan(pitch), 0)
		for i in 4:
			var a: Vector3 = corners[i] + Vector3(0, y1, 0)
			var e: Vector3 = corners[(i + 1) % 4] + Vector3(0, y1, 0)
			tri(st, a, e, apex, vcol(roofc.darkened(0.08 * (i % 2)), 2))
		return
	var along_w := bool(b.ridge_along_w)
	var half_span := d if along_w else w
	var rise := half_span * tan(pitch)

	if not landmark and bool(b.get("chimney", false)):
		_emit_prism(st, P, w * 0.42, -d * 0.22, 0.28, 0.28, y1, y1 + rise + 0.85, vcol(wall.darkened(0.06), 1))

	if roof == "mono":
		var hi := y1 + rise * 2.0
		var m_ov := maxf(ov, 0.48)
		if along_w:
			quad(st, P.call(-w - m_ov, y1 - 0.15, d + m_ov), P.call(w + m_ov, y1 - 0.15, d + m_ov), P.call(w + m_ov, hi, -d - m_ov), P.call(-w - m_ov, hi, -d - m_ov), vcol(roofc, 2))
			tri(st, P.call(-w, y1, d), P.call(-w, y1, -d), P.call(-w, hi, -d), vcol(wall, 1))
			tri(st, P.call(w, y1, -d), P.call(w, y1, d), P.call(w, hi, -d), vcol(wall, 1))
			quad(st, P.call(-w, y1, -d), P.call(w, y1, -d), P.call(w, hi, -d), P.call(-w, hi, -d), vcol(wall.darkened(0.08), 1))
		else:
			quad(st, P.call(-w - m_ov, y1 - 0.15, -d - m_ov), P.call(-w - m_ov, y1 - 0.15, d + m_ov), P.call(w + m_ov, hi, d + m_ov), P.call(w + m_ov, hi, -d - m_ov), vcol(roofc, 2))
			tri(st, P.call(-w, y1, -d), P.call(w, y1, -d), P.call(w, hi, -d), vcol(wall, 1))
			tri(st, P.call(w, y1, d), P.call(-w, y1, d), P.call(w, hi, d), vcol(wall, 1))
			quad(st, P.call(w, y1, -d), P.call(w, y1, d), P.call(w, hi, d), P.call(w, hi, -d), vcol(wall.darkened(0.08), 1))
		return
	var hip := 0.0 if roof == "gable" else half_span
	if along_w:
		var r0: Vector3 = P.call(-w + hip, y1 + rise, 0)
		var r1: Vector3 = P.call(w - hip, y1 + rise, 0)
		quad(st, P.call(-w - ov, y1 - 0.2, -d - ov), P.call(w + ov, y1 - 0.2, -d - ov), r1, r0, vcol(roofc.darkened(0.06), 2))
		quad(st, P.call(w + ov, y1 - 0.2, d + ov), P.call(-w - ov, y1 - 0.2, d + ov), r0, r1, vcol(roofc, 2))
		var gcol := vcol(roofc.darkened(0.05) if hip > 0 else wall, 2 if hip > 0 else 1)
		tri(st, P.call(-w - ov, y1 - 0.2, d + ov), P.call(-w - ov, y1 - 0.2, -d - ov), r0, gcol)
		tri(st, P.call(w + ov, y1 - 0.2, -d - ov), P.call(w + ov, y1 - 0.2, d + ov), r1, gcol)
	else:
		var r0: Vector3 = P.call(0, y1 + rise, -d + hip)
		var r1: Vector3 = P.call(0, y1 + rise, d - hip)
		quad(st, P.call(-w - ov, y1 - 0.2, d + ov), P.call(-w - ov, y1 - 0.2, -d - ov), r0, r1, vcol(roofc, 2))
		quad(st, P.call(w + ov, y1 - 0.2, -d - ov), P.call(w + ov, y1 - 0.2, d + ov), r1, r0, vcol(roofc.darkened(0.08), 2))
		var gcol := vcol(roofc.darkened(0.05) if hip > 0 else wall, 2 if hip > 0 else 1)
		tri(st, P.call(-w - ov, y1 - 0.2, -d - ov), P.call(w + ov, y1 - 0.2, -d - ov), r0, gcol)
		tri(st, P.call(w + ov, y1 - 0.2, d + ov), P.call(-w - ov, y1 - 0.2, d + ov), r1, gcol)

# ---------------- painterly spherical-normal trees ----------------
func _add_sph_clump(st: SurfaceTool, center: Vector3, rx: float, ry: float, rz: float, base_col: Color) -> void:
	var segs := 8
	var rings := 5
	for i in rings:
		var phi0 := PI * float(i) / rings - PI * 0.5
		var phi1 := PI * float(i + 1) / rings - PI * 0.5
		for j in segs:
			var th0 := TAU * float(j) / segs
			var th1 := TAU * float(j + 1) / segs
			var pts := [
				Vector3(cos(phi0) * cos(th0), sin(phi0), cos(phi0) * sin(th0)),
				Vector3(cos(phi0) * cos(th1), sin(phi0), cos(phi0) * sin(th1)),
				Vector3(cos(phi1) * cos(th1), sin(phi1), cos(phi1) * sin(th1)),
				Vector3(cos(phi1) * cos(th0), sin(phi1), cos(phi1) * sin(th0)),
			]
			var v := []
			var n := []
			var c := []
			for u in pts:
				var wp := center + Vector3(u.x * rx, u.y * ry, u.z * rz)
				v.append(wp)
				n.append((wp - center).normalized())
				var k := clampf(u.y * 0.5 + 0.5, 0.0, 1.0)
				c.append(vcol(base_col.darkened(0.07 * (1.0 - k)).lightened(0.11 * k), 3))
			st.set_normal(n[0]); st.set_color(c[0]); st.add_vertex(v[0])
			st.set_normal(n[1]); st.set_color(c[1]); st.add_vertex(v[1])
			st.set_normal(n[2]); st.set_color(c[2]); st.add_vertex(v[2])
			st.set_normal(n[0]); st.set_color(c[0]); st.add_vertex(v[0])
			st.set_normal(n[2]); st.set_color(c[2]); st.add_vertex(v[2])
			st.set_normal(n[3]); st.set_color(c[3]); st.add_vertex(v[3])

func _build_trees() -> void:
	seed(31)
	tree_spheres.clear()
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	for t in L.trees:
		if not inb(t.c[0], t.c[1]): continue
		var base := Vector3(t.c[0], float(t.y), t.c[1])
		var h := float(t.h)
		var c := jitter(Color(str(t.color)), 0.04)
		var cypress := str(t.type) == "cypress"
		if cypress:
			var r := h * 0.12
			var y0 := h * 0.07
			var segs := 8
			var rings := 5
			var center_c := base + Vector3(0, h * 0.52, 0)
			for i in rings:
				var t0 := float(i) / rings
				var t1 := float(i + 1) / rings
				var yy0 := lerpf(y0, h, t0)
				var yy1 := lerpf(y0, h, t1)
				var r0 := r * sin(PI * (0.12 + 0.88 * (1.0 - t0))) * (1.0 - 0.15 * t0)
				var r1 := r * sin(PI * (0.12 + 0.88 * (1.0 - t1))) * (1.0 - 0.15 * t1)
				if i == rings - 1: r1 = 0.08
				for j in segs:
					var a0 := TAU * j / segs
					var a1 := TAU * (j + 1) / segs
					var v0 := base + Vector3(cos(a0) * r0, yy0, sin(a0) * r0)
					var v1 := base + Vector3(cos(a1) * r0, yy0, sin(a1) * r0)
					var v2 := base + Vector3(cos(a1) * r1, yy1, sin(a1) * r1)
					var v3 := base + Vector3(cos(a0) * r1, yy1, sin(a0) * r1)
					var n0 := Vector3(cos(a0), 0.22 + 0.45 * t0, sin(a0)).normalized()
					var n1 := Vector3(cos(a1), 0.22 + 0.45 * t0, sin(a1)).normalized()
					var n2 := Vector3(cos(a1), 0.22 + 0.45 * t1, sin(a1)).normalized()
					var n3 := Vector3(cos(a0), 0.22 + 0.45 * t1, sin(a0)).normalized()
					var col_bot := vcol(c.darkened(0.04 * (1.0 - t0)), 3)
					var col_top := vcol(c.lightened(0.08 * t1), 3)
					st.set_normal(n0); st.set_color(col_bot); st.add_vertex(v0)
					st.set_normal(n1); st.set_color(col_bot); st.add_vertex(v1)
					st.set_normal(n2); st.set_color(col_top); st.add_vertex(v2)
					st.set_normal(n0); st.set_color(col_bot); st.add_vertex(v0)
					st.set_normal(n2); st.set_color(col_top); st.add_vertex(v2)
					st.set_normal(n3); st.set_color(col_top); st.add_vertex(v3)
			tree_spheres.append({"c": base + Vector3(0, h * 0.30, 0), "r": r * 1.35 + 0.25})
			tree_spheres.append({"c": base + Vector3(0, h * 0.66, 0), "r": r * 1.25 + 0.20})
		else:
			var cr := h * 0.255
			var cy := h * 0.58
			var center_main := base + Vector3(0, cy, 0)
			_add_sph_clump(st, center_main, cr * 1.16, cr * 0.84, cr * 1.12, c)
			_add_sph_clump(st, center_main + Vector3(cr * 0.48, -cr * 0.10, cr * 0.22), cr * 0.74, cr * 0.64, cr * 0.74, c.darkened(0.03))
			_add_sph_clump(st, center_main + Vector3(-cr * 0.46, -cr * 0.06, -cr * 0.22), cr * 0.76, cr * 0.66, cr * 0.72, c.lightened(0.05))
			_add_sph_clump(st, center_main + Vector3(0.0, cr * 0.38, -cr * 0.08), cr * 0.70, cr * 0.56, cr * 0.68, c.lightened(0.09))
			var tc := vcol(Color(0.36, 0.29, 0.21), 0)
			var th := cy
			for ang in [0.0, PI * 0.5]:
				var dx := cos(ang) * 0.18
				var dz := sin(ang) * 0.18
				var nrm := Vector3(-sin(ang), 0.0, cos(ang))
				for pt_arr in [
					[base + Vector3(-dx, 0, -dz), base + Vector3(dx, 0, dz), base + Vector3(dx * 0.6, th, dz * 0.6)],
					[base + Vector3(-dx, 0, -dz), base + Vector3(dx * 0.6, th, dz * 0.6), base + Vector3(-dx * 0.6, th, -dz * 0.6)],
				]:
					for vp in pt_arr:
						st.set_normal(nrm); st.set_color(tc); st.add_vertex(vp)
			tree_spheres.append({"c": center_main, "r": cr * 1.32})
	commit(st, false, "trees", "Trees", false)

# ---------------- cameras ----------------
func painting_view() -> void:
	var k: Dictionary = L.camera
	var eye := Vector3(k.eye[0], k.eye[1], k.eye[2])
	var yaw := float(k.yaw)
	var pitch := float(k.pitch)
	var fwd := Vector3(cos(pitch) * sin(yaw), sin(pitch), -cos(pitch) * cos(yaw))
	var fov := float(k.fov)
	var cy_off := float(k.get("cy_offset", 0.0))
	cam.keep_aspect = Camera3D.KEEP_HEIGHT
	if absf(cy_off) > 0.0005:
		var h_near := 2.0 * 0.1 * tan(deg_to_rad(fov) * 0.5)
		cam.set_frustum(h_near, Vector2(0.0, cy_off * h_near), 0.1, 2000.0)
	else:
		cam.set_perspective(fov, 0.1, 2000.0)
	cam.global_position = eye
	cam.look_at(eye + fwd, Vector3.UP)
	cam.make_current()

func top_view() -> void:
	var e: Array = L.extent_m
	cam.projection = Camera3D.PROJECTION_ORTHOGONAL
	cam.size = maxf(e[0], e[1]) * 1.28
	cam.far = 2000.0
	cam.global_position = Vector3(0, 300, 0)
	cam.look_at(Vector3(0, 0, 0.001), Vector3(0, 0, -1))
	cam.make_current()

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed:
		match event.keycode:
			KEY_1: painting_view()
			KEY_2: top_view()
			KEY_3:
				player.eye.make_current(); Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
			KEY_ESCAPE: Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
			KEY_Q: get_tree().quit()
	if event is InputEventMouseButton and event.pressed and player.eye.current:
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

# ---------------- deterministic tests & guards ----------------
func _walk_test() -> void:
	Engine.physics_ticks_per_second = 240
	Engine.max_physics_steps_per_frame = 16
	Engine.time_scale = 4.0
	var wps: Array = L.walk.get("waypoints", [])
	var report := {"ok": true, "problems": [], "walked_m": 0.0, "reached": 0, "total": wps.size()}
	for i in 20: await get_tree().physics_frame
	for i in range(1, wps.size()):
		var wp: Dictionary = wps[i]
		var res: Dictionary = await _walk_to(Vector2(wp.x, wp.z), float(wp.y))
		report.walked_m += res.walked
		if res.ok:
			report.reached += 1
		else:
			report.ok = false
			report.problems.append({"at": [wp.x, wp.y, wp.z], "street": wp.street, "why": res.why})
			player.global_position = Vector3(wp.x, float(wp.y) + 0.4, wp.z)
			player.velocity = Vector3.ZERO
			for k in 10: await get_tree().physics_frame
	var f := FileAccess.open(str(options.walktest), FileAccess.WRITE)
	f.store_string(JSON.stringify(report, "  "))
	f.close()
	print("walktest %s: reached %d/%d, %.0f m, %d problems" % ["PASS" if report.ok else "FAIL", report.reached, report.total - 1, report.walked_m, report.problems.size()])
	get_tree().quit(0 if report.ok else 1)

func _walk_to(target: Vector2, ty: float) -> Dictionary:
	var best := INF
	var since := 0
	var walked := 0.0
	var last := player.global_position
	for tick in 240 * 20:
		var p := player.global_position
		var flat := Vector2(p.x, p.z)
		var dist := flat.distance_to(target)
		if dist < 0.5:
			player.walking = Vector3.ZERO
			if absf(p.y - ty) > 0.65:
				return {"ok": false, "why": "到达平面位置但高度 %.2f ≠ %.2f" % [p.y, ty], "walked": walked}
			return {"ok": true, "walked": walked}
		var dir := (target - flat).normalized()
		player.walking = Vector3(dir.x, 0, dir.y)
		await get_tree().physics_frame
		walked += Vector2(player.global_position.x - last.x, player.global_position.z - last.z).length()
		last = player.global_position
		if player.global_position.y < -10.0:
			return {"ok": false, "why": "掉出地面", "walked": walked}
		if dist < best - 0.2:
			best = dist
			since = 0
		else:
			since += 1
			if since > 240 * 3:
				player.walking = Vector3.ZERO
				var hit := ""
				for ci in player.get_slide_collision_count():
					var k := player.get_slide_collision(ci)
					var sh = k.get_collider_shape()
					hit += "；碰到 %s @ (%.1f, %.1f, %.1f) 法线 (%.2f, %.2f, %.2f)" % [str(sh.get_meta("tag", sh.name)) if sh else "?", k.get_position().x, k.get_position().y, k.get_position().z, k.get_normal().x, k.get_normal().y, k.get_normal().z]
				return {"ok": false, "why": "卡住（3 秒没有前进），离目标 %.1f m，当前高 %.2f%s" % [dist, p.y, hit], "walked": walked}
	return {"ok": false, "why": "超时", "walked": walked}

func _median_luma(img: Image) -> float:
	var vals: Array = []
	var sx := maxi(1, img.get_width() / 48)
	var sy := maxi(1, img.get_height() / 48)
	for y in range(0, img.get_height(), sy):
		for x in range(0, img.get_width(), sx):
			var c := img.get_pixel(x, y)
			vals.append(0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b)
	vals.sort()
	return float(vals[vals.size() / 2]) if vals.size() > 0 else 0.5

func _ray_fan_blocked(eye: Vector3, look_tgt: Vector3) -> float:
	for ts in tree_spheres:
		if eye.distance_to(ts.c) < float(ts.r) + 1.8:
			return 0.95
	var space := get_world_3d().direct_space_state
	if space == null:
		return 0.0
	var fwd := (look_tgt - eye).normalized()
	var right := fwd.cross(Vector3.UP).normalized()
	if right == Vector3.ZERO: right = Vector3.RIGHT
	var up := right.cross(fwd).normalized()
	var hits := 0
	var total := 0
	for ydeg in [-48.0, -26.0, 0.0, 26.0, 48.0]:
		for pdeg in [-11.0, 0.0, 11.0]:
			total += 1
			var d := (fwd.rotated(up, deg_to_rad(ydeg))).rotated(right, deg_to_rad(pdeg)).normalized()
			var q := PhysicsRayQueryParameters3D.create(eye, eye + d * 3.2)
			q.hit_from_inside = true
			q.hit_back_faces = true
			var res := space.intersect_ray(q)
			var hit_geo := not res.is_empty()
			if not hit_geo:
				for ts in tree_spheres:
					var to_c: Vector3 = ts.c - eye
					var proj := to_c.dot(d)
					var tr := float(ts.r)
					if proj > -tr and (proj - tr) < 4.8:
						var perp := (to_c - d * proj).length()
						if perp < tr + 0.45:
							hit_geo = true
							break
			if hit_geo:
				hits += 1
	return float(hits) / float(total)

func _min_wall_dist(eye: Vector3) -> float:
	var space := get_world_3d().direct_space_state
	if space == null:
		return 10.0
	# Immediate rejection if eye is inside any solid building/landmark collider
	var inside_q := PhysicsRayQueryParameters3D.create(eye, eye + Vector3(0.05, 0.0, 0.0))
	inside_q.hit_from_inside = true
	var inside_res := space.intersect_ray(inside_q)
	if not inside_res.is_empty() and eye.distance_to(inside_res.position) < 0.02:
		return 0.0
	var min_d := 6.0
	for k in 8:
		var ang := TAU * float(k) / 8.0
		var d := Vector3(cos(ang), 0.0, sin(ang))
		var q := PhysicsRayQueryParameters3D.create(eye, eye + d * 4.5)
		q.hit_from_inside = true
		q.hit_back_faces = true
		var res := space.intersect_ray(q)
		if not res.is_empty():
			var dist := eye.distance_to(res.position)
			if dist < 0.05:
				return 0.0
			var nrm: Vector3 = res.normal
			if absf(nrm.y) < 0.45:
				min_d = minf(min_d, dist)
	return min_d

func _has_solid_floor(eye: Vector3) -> bool:
	var space := get_world_3d().direct_space_state
	if space == null:
		return true
	var q := PhysicsRayQueryParameters3D.create(eye, eye + Vector3(0.0, -2.8, 0.0))
	q.hit_from_inside = true
	var res := space.intersect_ray(q)
	if res.is_empty():
		return false
	if eye.distance_to(res.position) < 0.5:
		return false
	var sh = res.collider.shape_owner_get_owner(res.collider.shape_find_owner(res.shape)) if res.has("collider") else null
	var tag := str(sh.get_meta("tag", "")) if sh else ""
	if tag == "water" or tag.begins_with("B_") or tag.begins_with("LM_"):
		return false
	return true

func _primary_landmark_target() -> Vector3:
	var lms: Array = L.get("landmarks", [])
	if lms.is_empty(): return Vector3(0, 20, 0)
	var lm: Dictionary = lms[0]
	var max_y := float(lm.get("apex_y", float(lm.base) + float(lm.h)))
	var cx := float(lm.c[0])
	var cz := float(lm.c[1])
	if lm.has("parts"):
		for p in lm.parts:
			var pt := float(p.get("apex_y", float(p.base) + float(p.h)))
			if pt >= max_y - 0.05:
				max_y = pt
				cx = float(p.c[0])
				cz = float(p.c[1])
	return Vector3(cx, float(lm.base) + (max_y - float(lm.base)) * 0.88, cz)

func _landmark_visible(eye: Vector3, lm_pt: Vector3) -> bool:
	var lms: Array = L.get("landmarks", [])
	if lms.is_empty():
		return false
	var lm_id := str(lms[0].id)
	var dist := eye.distance_to(lm_pt)
	if dist < 4.0:
		return false
	var dir := (lm_pt - eye) / dist
	var space := get_world_3d().direct_space_state
	if space != null:
		var q_lm := PhysicsRayQueryParameters3D.create(eye, lm_pt)
		q_lm.hit_from_inside = true
		q_lm.hit_back_faces = true
		var res := space.intersect_ray(q_lm)
		if not res.is_empty():
			var sh = res.collider.shape_owner_get_owner(res.collider.shape_find_owner(res.shape)) if res.has("collider") else null
			var tag := str(sh.get_meta("tag", "")) if sh else ""
			if tag != lm_id and res.position.distance_to(lm_pt) > 7.5:
				return false
	for ts in tree_spheres:
		var to_c: Vector3 = ts.c - eye
		var proj := to_c.dot(dir)
		var tr := float(ts.r)
		if proj > -tr and proj < dist - 2.0:
			if (to_c - dir * proj).length() < tr + 0.15:
				return false
	return true

func _in_frame_well(eye: Vector3, look_tgt: Vector3, world_pt: Vector3) -> bool:
	var fwd := (look_tgt - eye).normalized()
	var right := fwd.cross(Vector3.UP).normalized()
	if right == Vector3.ZERO: right = Vector3.RIGHT
	var up := right.cross(fwd).normalized()
	var rel := world_pt - eye
	var zc := rel.dot(fwd)
	if zc <= 3.0:
		return false
	var tan_half_v := tan(deg_to_rad(62.0 * 0.5))
	var tan_half_h := tan_half_v * (1280.0 / 720.0)
	var xn := (rel.dot(right) / zc) / tan_half_h
	var yn := (rel.dot(up) / zc) / tan_half_v
	return absf(xn) <= 0.68 and yn >= -0.65 and yn <= 0.80

func _pick_clear_walk_cam(wps: Array, base_idx: int, look_ahead_steps: int, pitch_deg: float) -> Dictionary:
	var best := {"eye": Vector3.ZERO, "tgt": Vector3.FORWARD, "blocked": 1.0, "score": 999.0, "lm_vis": false, "idx": base_idx}
	var lm_pt := _primary_landmark_target()
	for di in [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7]:
		var idx := clampi(base_idx + di, 0, wps.size() - 2)
		var a: Dictionary = wps[idx]
		var b_idx := clampi(idx + look_ahead_steps, 0, wps.size() - 1)
		var b: Dictionary = wps[b_idx]
		var dir2 := Vector2(b.x - a.x, b.z - a.z)
		if dir2.length() < 0.2: continue
		dir2 = dir2.normalized()
		var lat := Vector2(-dir2.y, dir2.x)
		for loff in [0.0, 0.75, -0.75, 1.35, -1.35]:
			var eye := Vector3(a.x + lat.x * loff, float(a.y) + 1.62, a.z + lat.y * loff)
			if not _has_solid_floor(eye):
				continue
			var wall_d := _min_wall_dist(eye)
			if wall_d < 1.35:
				continue
			var flat_d := maxf(Vector2(b.x - eye.x, b.z - eye.z).length(), 8.0)
			var dy := tan(deg_to_rad(pitch_deg)) * flat_d
			var street_tgt := Vector3(b.x, maxf(float(b.y) + 1.6, eye.y + dy), b.z)
			var cand_tgts := [street_tgt]
			var to_lm_dir := (lm_pt - eye).normalized()
			var street_dir := (street_tgt - eye).normalized()
			if Vector2(street_dir.x, street_dir.z).normalized().dot(Vector2(to_lm_dir.x, to_lm_dir.z).normalized()) > -0.15:
				var framed_dir := street_dir.lerp(to_lm_dir, 0.68).normalized()
				# Ensure pitch stays comfortable (-8..+24 deg) while framing landmark crown cleanly
				var horiz_l := maxf(Vector2(framed_dir.x, framed_dir.z).length(), 0.2)
				var p_ang := clampf(rad_to_deg(atan2(framed_dir.y, horiz_l)), 4.0, 23.0)
				var h_unit := Vector2(framed_dir.x, framed_dir.z).normalized()
				var nice_dir := Vector3(h_unit.x * cos(deg_to_rad(p_ang)), sin(deg_to_rad(p_ang)), h_unit.y * cos(deg_to_rad(p_ang)))
				cand_tgts.append(eye + nice_dir * 20.0)
				var direct_h := Vector2(to_lm_dir.x, to_lm_dir.z).normalized()
				var lm_p_ang := clampf(rad_to_deg(atan2(to_lm_dir.y, maxf(Vector2(to_lm_dir.x, to_lm_dir.z).length(), 0.2))) - 4.0, 4.0, 24.0)
				var direct_dir := Vector3(direct_h.x * cos(deg_to_rad(lm_p_ang)), sin(deg_to_rad(lm_p_ang)), direct_h.y * cos(deg_to_rad(lm_p_ang)))
				cand_tgts.append(eye + direct_dir * 20.0)

			for tgt_v in cand_tgts:
				var tgt: Vector3 = tgt_v
				var blk := _ray_fan_blocked(eye, tgt)
				var lm_horiz_d := Vector2(lm_pt.x - eye.x, lm_pt.z - eye.z).length()
				var lm_vis := (lm_horiz_d >= 16.0) and _landmark_visible(eye, lm_pt) and _in_frame_well(eye, tgt, lm_pt)
				var wall_bonus := -0.45 if wall_d >= 2.8 else (0.55 * (2.8 - wall_d))
				var lm_bonus := -0.65 if lm_vis else (0.25 if lm_horiz_d < 12.0 else 0.0)
				var dist_pen := float(absi(di)) * 0.022
				var score := blk * 8.0 + wall_bonus + lm_bonus + dist_pen
				if score < best.score:
					best = {"eye": eye, "tgt": tgt, "blocked": blk, "score": score, "lm_vis": lm_vis, "idx": idx}
	if best.eye == Vector3.ZERO and wps.size() > 0:
		var w0: Dictionary = wps[base_idx]
		best.eye = Vector3(w0.x, float(w0.y) + 1.62, w0.z)
		best.tgt = best.eye + Vector3(0, 0, -10)
		best.blocked = 0.0
	return best

func _count_downhill_roof_hits(eye: Vector3, look_tgt: Vector3) -> int:
	var space := get_world_3d().direct_space_state
	if space == null:
		return 0
	var fwd := (look_tgt - eye).normalized()
	var right := fwd.cross(Vector3.UP).normalized()
	if right == Vector3.ZERO: right = Vector3.RIGHT
	var up := right.cross(fwd).normalized()
	var seen := {}
	for ydeg in [-32.0, -16.0, 0.0, 16.0, 32.0]:
		for pdeg in [-14.0, -5.0, 3.0]:
			var d := (fwd.rotated(up, deg_to_rad(ydeg))).rotated(right, deg_to_rad(pdeg)).normalized()
			var res := space.intersect_ray(PhysicsRayQueryParameters3D.create(eye, eye + d * 165.0))
			if not res.is_empty():
				var dist := eye.distance_to(res.position)
				if dist < 7.5:
					continue
				var sh = res.collider.shape_owner_get_owner(res.collider.shape_find_owner(res.shape)) if res.has("collider") else null
				var tag := str(sh.get_meta("tag", "")) if sh else ""
				if tag.begins_with("B_"):
					seen[tag] = true
	return seen.size()

func _pick_lookback_cam(wps: Array) -> Dictionary:
	var max_ty := 0.0
	for t in L.terraces:
		max_ty = maxf(max_ty, float(t.y))
	var b_cent := Vector3.ZERO
	var b_cnt := 0
	for b in L.buildings:
		if float(b.base) <= max_ty * 0.68 + 2.0:
			b_cent += Vector3(b.c[0], float(b.base) + float(b.h), b.c[1])
			b_cnt += 1
	if b_cnt > 0:
		b_cent /= float(b_cnt)
	elif wps.size() > 0:
		b_cent = Vector3(wps[0].x, float(wps[0].y), wps[0].z)

	var cand_eyes: Array = []
	# 1. Upper walk waypoints + plaza offsets
	var lb_start := clampi(int(wps.size() * 0.96), 1, wps.size() - 1)
	var lb_end := clampi(int(wps.size() * 0.55), 1, lb_start)
	for idx in range(lb_start, lb_end - 1, -1):
		var wp: Dictionary = wps[idx]
		var to_b := Vector2(b_cent.x - wp.x, b_cent.z - wp.z).normalized()
		var lat := Vector2(-to_b.y, to_b.x)
		for f_off in [0.0, 2.2, 4.2]:
			for l_off in [0.0, -2.2, 2.2]:
				cand_eyes.append(Vector3(wp.x + to_b.x * f_off + lat.x * l_off, float(wp.y) + 2.0, wp.z + to_b.y * f_off + lat.y * l_off))

	# 2. High terrace southern/front rim viewpoints overlooking lower roofs
	for t in L.terraces:
		var ty := float(t.y)
		if ty < max_ty * 0.55 - 0.5:
			continue
		var poly := PackedVector2Array()
		for p in t.poly: poly.append(Vector2(p[0], p[1]))
		var n := poly.size()
		for i in n:
			var a := poly[i]
			var b := poly[(i + 1) % n]
			var seg_l := a.distance_to(b)
			if seg_l < 3.0: continue
			var d2 := (b - a).normalized()
			var in_n := Vector2(d2.y, -d2.x)
			var mid := (a + b) * 0.5
			if not Geometry2D.is_point_in_polygon(mid + in_n * 0.5, poly):
				in_n = -in_n
			# Rim facing toward lower town
			if (-in_n).dot(Vector2(b_cent.x - mid.x, b_cent.z - mid.y).normalized()) > 0.25:
				for frac in [0.25, 0.5, 0.75]:
					var rp := a.lerp(b, frac) + in_n * 1.8
					cand_eyes.append(Vector3(rp.x, ty + 1.95, rp.y))

	var best_lb := {"eye": Vector3.ZERO, "tgt": Vector3.FORWARD, "score": -999.0, "blocked": 1.0, "roofs": 0}
	var space := get_world_3d().direct_space_state
	for e2_v in cand_eyes:
		var e2: Vector3 = e2_v
		if not _has_solid_floor(e2):
			continue
		var wall_d := _min_wall_dist(e2)
		if wall_d < 2.2:
			continue
		var base_flat := Vector2(b_cent.x - e2.x, b_cent.z - e2.z)
		if base_flat.length() < 8.0:
			continue
		var base_yaw := atan2(base_flat.y, base_flat.x)
		for y_off_deg in [0.0, -15.0, 15.0, -28.0, 28.0]:
			var yaw_c := base_yaw + deg_to_rad(float(y_off_deg))
			var h_dir := Vector2(cos(yaw_c), sin(yaw_c))
			for p_deg in [-14.0, -16.5, -19.0]:
				var tgt: Vector3 = e2 + Vector3(h_dir.x * 40.0, tan(deg_to_rad(float(p_deg))) * 40.0, h_dir.y * 40.0)
				var blk := _ray_fan_blocked(e2, tgt)
				if blk > 0.08:
					continue
				# Reject if near-center ray hits bare ground or immediate roof within 17 m
				var center_dir: Vector3 = (tgt - e2).normalized()
				var c_q := PhysicsRayQueryParameters3D.create(e2, e2 + center_dir * 17.5)
				c_q.hit_from_inside = true
				c_q.hit_back_faces = true
				if space != null and not space.intersect_ray(c_q).is_empty():
					continue
				# Also ensure no tree sphere sits within 6.5 m in front 80-deg cone
				var near_tree := false
				for ts in tree_spheres:
					var tc_v: Vector3 = ts.c - e2
					var prj := tc_v.dot(center_dir)
					var tr := float(ts.r)
					if prj > -tr and (prj - tr) < 6.5 and (tc_v - center_dir * prj).length() < tr + 1.2:
						near_tree = true
						break
				if near_tree:
					continue
				var roofs := _count_downhill_roof_hits(e2, tgt)
				var score: float = float(roofs) * 2.2 + e2.y * 0.12 + minf(wall_d, 5.0) * 0.25 - blk * 15.0
				if score > best_lb.score:
					best_lb = {"eye": e2, "tgt": tgt, "score": score, "blocked": blk, "roofs": roofs}

	if best_lb.eye == Vector3.ZERO and wps.size() > 2:
		var top_wp: Dictionary = wps[wps.size() - 1]
		best_lb.eye = Vector3(top_wp.x, float(top_wp.y) + 2.2, top_wp.z)
		best_lb.tgt = Vector3(b_cent.x, best_lb.eye.y - 8.0, b_cent.z)
		best_lb.blocked = _ray_fan_blocked(best_lb.eye, best_lb.tgt)
	return best_lb

func _capture() -> void:
	var dir := str(options.capture)
	DirAccess.make_dir_recursive_absolute(dir)
	var size: Array = L.camera.get("size_px", [768, 960])
	var scale := 960.0 / float(size[1])
	get_window().size = Vector2i(int(size[0] * scale), 960)
	await _frames(8)
	painting_view()
	var p_shot := dir + "/painting.png"
	await _shot(p_shot)

	# Luminance guard against original painting
	var med_ref := 0.5
	var med_ren := 0.5
	var ref_img := Image.new()
	var spec_txt := FileAccess.get_file_as_string(city_path + "/spec.json")
	var paint_rel := "painting.jpg"
	if spec_txt != "":
		var sp: Dictionary = JSON.parse_string(spec_txt)
		paint_rel = str(sp.get("painting", {}).get("file", "painting.jpg"))
	if ref_img.load(ProjectSettings.globalize_path(city_path + "/" + paint_rel)) == OK:
		med_ref = _median_luma(ref_img)
		var ren_img := Image.new()
		if ren_img.load(p_shot) == OK:
			med_ren = _median_luma(ren_img)
			if absf(med_ren - med_ref) > 0.08:
				var cur_exp := world_env.environment.tonemap_exposure
				world_env.environment.tonemap_exposure = clampf(cur_exp * pow(med_ref / maxf(med_ren, 0.05), 0.65), 0.68, 1.06)
				await _frames(6)
				await _shot(p_shot)
				if ren_img.load(p_shot) == OK:
					med_ren = _median_luma(ren_img)

	get_window().size = Vector2i(1280, 720)
	await _frames(4)
	var wps: Array = L.walk.get("waypoints", [])
	player.set_physics_process(false)
	var shot_reports := []
	var stops := [0.08, 0.34, 0.60, 0.80]
	cam.projection = Camera3D.PROJECTION_PERSPECTIVE
	cam.fov = 62.0
	for k in stops.size():
		if wps.size() < 3: break
		var base_idx := clampi(int(stops[k] * (wps.size() - 1)), 0, wps.size() - 2)
		var pick := _pick_clear_walk_cam(wps, base_idx, 3, 6.0)
		cam.global_position = pick.eye
		cam.look_at(pick.tgt, Vector3.UP)
		cam.make_current()
		var sname := "walk_%d.png" % k
		await _shot(dir + "/" + sname)
		shot_reports.append({
			"shot": sname,
			"blocked_ratio": snappedf(pick.blocked, 0.01),
			"landmark_visible": bool(pick.get("lm_vis", false)),
			"clear": pick.blocked <= 0.15,
		})
	if wps.size() > 4:
		var best_lb := _pick_lookback_cam(wps)
		cam.global_position = best_lb.eye
		cam.look_at(best_lb.tgt, Vector3.UP)
		cam.make_current()
		await _shot(dir + "/lookback.png")
		shot_reports.append({
			"shot": "lookback.png",
			"blocked_ratio": snappedf(best_lb.blocked, 0.01),
			"downhill_roofs": int(best_lb.get("roofs", 0)),
			"clear": best_lb.blocked <= 0.15,
		})
	top_view()
	await _shot(dir + "/top.png")

	var cap_rep := {
		"luminance_ref": snappedf(med_ref, 0.001),
		"luminance_render": snappedf(med_ren, 0.001),
		"luminance_delta": snappedf(med_ren - med_ref, 0.001),
		"exposure_used": snappedf(world_env.environment.tonemap_exposure, 0.001),
		"shots": shot_reports,
		"blocked_shots": shot_reports.filter(func(s): return not s.clear).size(),
	}
	var rf := FileAccess.open(dir + "/capture_report.json", FileAccess.WRITE)
	rf.store_string(JSON.stringify(cap_rep, "  "))
	rf.close()
	print("captured -> ", dir, " ", JSON.stringify(cap_rep))
	get_tree().quit(0)

func _bench() -> void:
	get_window().size = Vector2i(1280, 720)
	player.set_physics_process(false)
	var wps: Array = L.walk.get("waypoints", [])
	var views := []
	views.append({"name": "painting", "fn": func(): painting_view()})
	views.append({"name": "top", "fn": func(): top_view()})
	if wps.size() >= 4:
		var w0 := _pick_clear_walk_cam(wps, int(0.1 * (wps.size() - 1)), 3, 6.0)
		var w2 := _pick_clear_walk_cam(wps, int(0.65 * (wps.size() - 1)), 3, 6.0)
		views.append({"name": "walk_0", "fn": func(): cam.set_perspective(62.0, 0.1, 2000.0); cam.global_position = w0.eye; cam.look_at(w0.tgt, Vector3.UP); cam.make_current()})
		views.append({"name": "walk_2", "fn": func(): cam.set_perspective(62.0, 0.1, 2000.0); cam.global_position = w2.eye; cam.look_at(w2.tgt, Vector3.UP); cam.make_current()})
	var out_views := {}
	var min_fps := 9999.0
	var total_fps := 0.0
	for v in views:
		v.fn.call()
		await _frames(8)
		var t0 := Time.get_ticks_usec()
		var dcalls := 0
		var nframes := 40
		for i in nframes:
			await get_tree().process_frame
			dcalls += RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_DRAW_CALLS_IN_FRAME)
		var dt := float(Time.get_ticks_usec() - t0) / 1000000.0
		var fps := float(nframes) / maxf(dt, 0.001)
		min_fps = minf(min_fps, fps)
		total_fps += fps
		out_views[v.name] = {"avg_fps": snappedf(fps, 0.1), "avg_draw_calls": int(dcalls / nframes)}
	var rep := {"resolution": "1280x720", "views": out_views, "min_fps": snappedf(min_fps, 0.1), "avg_fps": snappedf(total_fps / views.size(), 0.1), "ok": min_fps >= 30.0}
	var bf := FileAccess.open(str(options.bench), FileAccess.WRITE)
	bf.store_string(JSON.stringify(rep, "  "))
	bf.close()
	print("bench 720p: ", JSON.stringify(rep))
	get_tree().quit(0)

func _frames(n: int) -> void:
	for i in n: await get_tree().process_frame

func _shot(path: String) -> void:
	await _frames(6)
	await RenderingServer.frame_post_draw
	get_viewport().get_texture().get_image().save_png(path)

func _export_glb(path: String) -> void:
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_scene(geo, state)
	if err == OK: err = doc.write_to_filesystem(state, path)
	print("export %s -> %s" % ["OK" if err == OK else "FAILED %d" % err, path])
	get_tree().quit(0 if err == OK else 1)

func _roundtrip_glb(path: String) -> void:
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_file(path, state)
	if err != OK:
		print("roundtrip FAILED load ", err)
		get_tree().quit(1)
		return
	var root := doc.generate_scene(state)
	var counts := {"node_count": 0, "building_nodes": 0, "landmark_nodes": 0, "names_sample": []}
	var stack := [root]
	while not stack.is_empty():
		var cur: Node = stack.pop_back()
		if cur is MeshInstance3D:
			counts.node_count += 1
			var nm := str(cur.name)
			if nm.begins_with("B_"):
				counts.building_nodes += 1
			elif nm.begins_with("LM_"):
				counts.landmark_nodes += 1
			if counts.names_sample.size() < 8:
				counts.names_sample.append(nm)
		for ch in cur.get_children():
			stack.append(ch)
	root.free()
	print("roundtrip: ", JSON.stringify(counts))
	get_tree().quit(0 if counts.building_nodes > 0 else 1)
