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
const OutlineShader = preload("res://coldstart/tools/ink_outline.gdshader")
const WALL_BASE := -3.0

var options := {}
var city_path := "res://coldstart/gardanne"
var L: Dictionary
var player: CharacterBody3D
var cam := Camera3D.new()
var static_body := StaticBody3D.new()
var view_body := StaticBody3D.new()   # camera-ray-only colliders (layer 2): ridges / hill / hillside skin, capture mode only
var geo := Node3D.new()          # all visible geometry (exported to GLB)
var world_env: WorldEnvironment
var block := Rect2()             # --block=x0,x1,z0,z1 limits geometry to one city block
var has_block := false
var painterly_mat: ShaderMaterial
var outline_mat: ShaderMaterial = null   # screen-width ink silhouette pass (style.ink_outline_strength > 0)
var tree_spheres: Array = []     # [{c: Vector3, r: float}] for camera clearance guard
var tree_trunks: Array = []      # [Vector3 base] for near-field walk-camera guard
var walk_cam_spots: Array = []   # cached clear walk viewpoints for bench
var export_cols: Array = []      # [{name, mesh} | {name, box: [c, basis, w, h, d, y_base]}] collision geometry for the .glb bundle
var veg_nodes := {}              # vegetation group id -> true (node names of tree / hedge meshes)
# painterly leaf-card foliage: tree / hedge crowns are clusters of alpha-clipped brush cards (own mesh "<group>_leaves")
var _leaf_mode := false          # true while trees / hedges are emitted: _facet_blob / _add_sph_clump emit cards
var _leaf_gid := ""
var _crown_c := Vector3.ZERO     # current crown centre: card normals are radial from it (soft volume, no creases)
var _cards_per_blob := 3
var leaf_sts := {}
var leaf_mat: StandardMaterial3D = null
const LEAF_TEX := "res://coldstart/tools/leaf_card.png"   # tools/m2_skin/leaf_card.py
var depth_lut := PackedFloat32Array()   # measured output byte -> written code value (depth decoding)

func inb(x: float, z: float) -> bool:
	return (not has_block) or block.has_point(Vector2(x, z))

func _ready() -> void:
	for arg in OS.get_cmdline_user_args():
		var parts := arg.trim_prefix("--").split("=", true, 1)
		options[parts[0]] = parts[1] if parts.size() == 2 else true
	if options.has("roundtrip"):
		_roundtrip_glb.call_deferred(str(options.roundtrip))
		return
	if options.has("glbview"):
		get_tree().root.content_scale_mode = Window.CONTENT_SCALE_MODE_DISABLED
		_glb_view.call_deferred(str(options.glbview), str(options.get("cams", "")), str(options.get("out", "")))
		return
	if options.has("video_frames"):
		# smooth camera-path PNG sequence of a .glb (job json written by tools/video/make_paths.py)
		get_tree().root.content_scale_mode = Window.CONTENT_SCALE_MODE_DISABLED
		_video_frames.call_deferred(str(options.video_frames))
		return
	if options.has("showcase"):
		# curated tour of an M2 bundle: <bundle>/skin/showcase_cams.json (written by tools/m2_skin/showcase.py)
		get_tree().root.content_scale_mode = Window.CONTENT_SCALE_MODE_DISABLED
		var bd := str(options.showcase)
		_glb_view.call_deferred(bd + "/skin/whitebox_skinned.glb", bd + "/skin/showcase_cams.json", bd + "/skin/showcase")
		return
	if options.has("calib"):
		L = {"palette": {}}
		if options.has("calib_layout"):
			var lt: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(str(options.calib_layout)))
			L = {"palette": {}, "style": lt.get("style", {}), "textures": lt.get("textures", {}),
				"_city_dir": str(options.calib_layout).get_base_dir().get_base_dir()}
		get_tree().root.content_scale_mode = Window.CONTENT_SCALE_MODE_DISABLED
		_init_material()
		_environment()
		_calib.call_deferred(str(options.calib))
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
	if options.has("capture") or options.has("bench") or options.has("bundle"):
		get_tree().root.content_scale_mode = Window.CONTENT_SCALE_MODE_DISABLED

	_init_material()
	_environment()
	_build_sky()
	add_child(static_body)
	view_body.collision_layer = 2
	view_body.collision_mask = 0
	add_child(view_body)
	_build_terrain_base()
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
	elif options.has("bundle"):
		_bundle.call_deferred(str(options.bundle))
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
	var lc := c
	lc.a = clampf(float(kind) / 10.0, 0.0, 1.0)
	return lc

func sty(key: String, fallback: float) -> float:
	# Rendering-layer style block (layout.style = defaults <- visual_inventory estimate <- spec.style)
	var s_d: Dictionary = L.get("style", {})
	return float(s_d.get(key, fallback))

func _init_material() -> void:
	painterly_mat = ShaderMaterial.new()
	painterly_mat.shader = PainterlyShader
	var st_col := col("shadow_tint", "#768092")
	painterly_mat.set_shader_parameter("shadow_tint", st_col)
	painterly_mat.set_shader_parameter("paper_col", col("sky_horizon", "#e8e0c8", "sky"))
	painterly_mat.set_shader_parameter("shadow_value", sty("shadow_value", 0.64))
	painterly_mat.set_shader_parameter("shadow_floor", sty("shadow_floor", 0.30))
	painterly_mat.set_shader_parameter("shadow_cool", sty("shadow_cool", 0.22))
	painterly_mat.set_shader_parameter("shadow_hue_shift_deg", sty("shadow_hue_shift_deg", 0.0))
	painterly_mat.set_shader_parameter("shade_bands", sty("shade_bands", 0.0))
	painterly_mat.set_shader_parameter("brush_facet", sty("brush_facet", 0.0))
	painterly_mat.set_shader_parameter("canvas_tooth", sty("canvas_tooth", 0.0))
	painterly_mat.set_shader_parameter("edge_reserve", sty("edge_reserve", 0.0))
	painterly_mat.set_shader_parameter("wet_ground_reflect", sty("wet_ground_reflect", 0.0))
	painterly_mat.set_shader_parameter("local_warm_glow", sty("local_warm_glow", 0.0))
	painterly_mat.set_shader_parameter("foliage_massing", sty("foliage_massing", 0.0))
	for k in ["roof_saturation", "roof_tone_var", "stone_tint_mix", "foliage_lift", "foliage_floor", "foliage_tex_contrast"]:
		painterly_mat.set_shader_parameter(k, sty(k, 1.0 if k in ["roof_saturation", "foliage_tex_contrast"] else 0.0))
	var s_st: Dictionary = L.get("style", {})
	for k in ["stone_tint", "foliage_mid"]:
		var v := str(s_st.get(k, ""))
		if v.begins_with("#"):
			painterly_mat.set_shader_parameter(k, Color(v))
	_load_texture_pack()
	painterly_mat.set_shader_parameter("sky_col", col("sky_zenith", "#d2c8ac", "sky"))
	var ink := sty("ink_outline_strength", 0.0)
	if ink > 0.01:
		outline_mat = ShaderMaterial.new()
		outline_mat.shader = OutlineShader
		outline_mat.set_shader_parameter("strength", clampf(ink, 0.0, 1.0))
		outline_mat.set_shader_parameter("width_px", clampf(sty("ink_width_px", 1.2), 0.5, 2.5))
		var s_d: Dictionary = L.get("style", {})
		outline_mat.set_shader_parameter("ink_col", Color(str(s_d.get("ink_color", "#2a2622"))))
		outline_mat.set_shader_parameter("paper_col", col("sky_horizon", "#e8e0c8", "sky"))

func _load_texture_pack() -> void:
	# painted texture pack (coldstart/tools/texture_pack.py) -> painting-layer shader; absent pack = untextured
	var tp: Dictionary = L.get("textures", {})
	var root := str(L.get("_city_dir", city_path))
	if tp.is_empty() or sty("texture_strength", 0.0) <= 0.0:
		painterly_mat.set_shader_parameter("texture_strength", 0.0)
		return
	var ok := 0
	for cls in ["wall", "roof", "ground", "foliage"]:
		var info: Dictionary = tp.get("classes", {}).get(cls, {})
		if info.is_empty(): continue
		var img := Image.new()
		if img.load(ProjectSettings.globalize_path(root + "/" + str(info.file))) != OK: continue
		img.generate_mipmaps()
		painterly_mat.set_shader_parameter("tex_" + cls, ImageTexture.create_from_image(img))
		var lm: Array = info.get("lum_mean", [0.6, 0.6, 0.6])
		painterly_mat.set_shader_parameter("lum_" + cls, Vector3(float(lm[0]), float(lm[1]), float(lm[2])))
		ok += 1
	painterly_mat.set_shader_parameter("texture_strength", sty("texture_strength", 0.0) if ok == 4 else 0.0)
	painterly_mat.set_shader_parameter("texture_hue", sty("texture_hue", 0.35))
	painterly_mat.set_shader_parameter("foliage_ragged", sty("foliage_ragged", 0.0))

func _environment() -> void:
	var pal: Dictionary = L.get("palette", {})
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = col("sky_horizon", "#e8e0c8", "sky")
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.94, 0.92, 0.88)
	env.ambient_light_energy = 0.0
	env.fog_enabled = true
	env.fog_light_color = col("sky_horizon", "#e8e0c8", "sky")
	env.fog_density = 0.00010
	env.fog_aerial_perspective = 0.12
	env.tonemap_mode = Environment.TONE_MAPPER_LINEAR
	env.tonemap_exposure = 1.0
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
	sun.light_color = Color(1.0, 0.985, 0.955)
	sun.light_energy = 1.0
	sun.shadow_bias = 0.12
	sun.shadow_normal_bias = 2.0
	sun.shadow_blur = 1.6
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
uniform float bokashi_band = 0.0;   // one-directional graded wipe: darker top band fading to the horizon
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
	s = mix(s, c_zenith * 0.80, bokashi_band * smoothstep(0.30, 0.85, h));
	ALBEDO = s;
}
"""
	var smat := ShaderMaterial.new()
	smat.shader = sky_shader
	smat.set_shader_parameter("c_horizon", col("sky_horizon", "#e8e0c8", "sky"))
	smat.set_shader_parameter("c_mid", col("sky_mid", "#dcd3b8", "sky"))
	smat.set_shader_parameter("c_zenith", col("sky_zenith", "#d2c8ac", "sky"))
	smat.set_shader_parameter("bokashi_band", sty("bokashi_band", 0.0))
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

func commit(st: SurfaceTool, collide: bool, tag := "terrain", node_name := "", auto_normals := true, smooth := false, outline := false) -> MeshInstance3D:
	if smooth:
		st.index()   # shared vertices -> averaged normals (no dark crease lines on hills / ridges)
	if auto_normals:
		st.generate_normals()
	var mesh: ArrayMesh
	if auto_normals and not smooth:
		mesh = _flat_normal_mesh(st)
	else:
		mesh = st.commit()
	if tag == "hillside":
		mesh = _smooth_by_position(mesh, 85.0)   # organic slopes: averaged normals; right-angle steps / curbs stay crisp
	elif tag == "streets":
		mesh = _smooth_by_position(mesh, 30.0)   # paving following the grade: no 0.5 m shading stripes; curbs stay crisp
	var far_bg := tag == "ridges" or tag == "hill"
	if outline and outline_mat != null:
		_add_outline(mesh, node_name)
	var mi := MeshInstance3D.new()
	if node_name != "":
		mi.name = node_name
	mi.mesh = mesh
	mi.material_override = painterly_mat
	if far_bg or tag == "streets" or tag == "terrain_base":
		# far terrain: no low-res self-shadow bands; paving / base sit a few cm over their supports and would
		# self-shadow into acne stripes (the surface underneath casts instead)
		mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	geo.add_child(mi)
	if collide and mesh.get_faces().size() > 0:
		if node_name != "":
			export_cols.append({"name": node_name + "_col", "mesh": mesh})
		var cs := CollisionShape3D.new()
		var shape := mesh.create_trimesh_shape()
		shape.backface_collision = true
		cs.shape = shape
		cs.set_meta("tag", tag)
		static_body.add_child(cs)
	elif not collide and options.has("capture") and tag in ["ridges", "hill", "hillside", "streets"] and mesh.get_faces().size() > 0:
		var vcs := CollisionShape3D.new()
		var vshape := mesh.create_trimesh_shape()
		vshape.backface_collision = true
		vcs.shape = vshape
		vcs.set_meta("tag", tag)
		view_body.add_child(vcs)
	return mi

func _smooth_by_position(src: ArrayMesh, max_deg: float) -> ArrayMesh:
	# vertices sharing a position average the face normals within max_deg of their own (vertex colours differ per quad,
	# so SurfaceTool.index() cannot weld them): smooth hillsides without rounding sharp step edges
	if src.get_surface_count() == 0:
		return src
	var arr := src.surface_get_arrays(0)
	var P: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]
	var N: PackedVector3Array = arr[Mesh.ARRAY_NORMAL]
	if N.size() != P.size():
		return src
	var groups := {}
	for i in P.size():
		var k := Vector3i(roundi(P[i].x * 200.0), roundi(P[i].y * 200.0), roundi(P[i].z * 200.0))
		if not groups.has(k):
			groups[k] = []
		groups[k].append(i)
	var cos_t := cos(deg_to_rad(max_deg))
	var out := N.duplicate()
	for k in groups:
		var ids: Array = groups[k]
		if ids.size() < 2:
			continue
		for i in ids:
			var acc := Vector3.ZERO
			for j in ids:
				if N[i].dot(N[j]) >= cos_t:
					acc += N[j]
			if acc.length() > 1e-6:
				out[i] = acc.normalized()
	arr[Mesh.ARRAY_NORMAL] = out
	var m := ArrayMesh.new()
	m.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arr)
	return m

func _flat_normal_mesh(st: SurfaceTool) -> ArrayMesh:
	# crisp architectural volumes: one normal per triangle (sign taken from the smoothed normal)
	st.deindex()
	var arr := st.commit_to_arrays()
	var vs: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]
	var sn: PackedVector3Array = arr[Mesh.ARRAY_NORMAL] if arr[Mesh.ARRAY_NORMAL] != null else PackedVector3Array()
	var ns := PackedVector3Array()
	ns.resize(vs.size())
	for i in range(0, vs.size() - 2, 3):
		var n := (vs[i + 1] - vs[i]).cross(vs[i + 2] - vs[i])
		if n.length() < 1e-9:
			n = sn[i] if sn.size() > i else Vector3.UP
		n = n.normalized()
		if sn.size() > i + 2 and n.dot(sn[i] + sn[i + 1] + sn[i + 2]) < 0.0:
			n = -n
		ns[i] = n
		ns[i + 1] = n
		ns[i + 2] = n
	arr[Mesh.ARRAY_NORMAL] = ns
	arr[Mesh.ARRAY_TANGENT] = null
	var m := ArrayMesh.new()
	if vs.size() > 0:
		m.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arr)
	return m

func _add_outline(mesh: ArrayMesh, node_name: String) -> void:
	# Ink silhouette: positions only, merged + smoothed so the screen-space push has no gaps at hard corners.
	if mesh.get_surface_count() == 0: return
	var arr := mesh.surface_get_arrays(0)
	var verts: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]
	if verts.size() == 0: return
	var ost := SurfaceTool.new()
	ost.begin(Mesh.PRIMITIVE_TRIANGLES)
	for v in verts:
		ost.add_vertex(v)
	ost.index()
	ost.generate_normals()
	var omi := MeshInstance3D.new()
	omi.name = node_name + "_Ink"
	omi.mesh = ost.commit()
	omi.material_override = outline_mat
	omi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	geo.add_child(omi)

func tri(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, color: Color) -> void:
	st.set_color(color); st.add_vertex(a)
	st.set_color(color); st.add_vertex(b)
	st.set_color(color); st.add_vertex(c)

func quad(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, d: Vector3, color: Color) -> void:
	tri(st, a, b, c, color)
	tri(st, a, c, d, color)

func jitter(c: Color, amount := 0.04) -> Color:
	var dv := randf_range(-amount, amount)
	var micro := amount * 0.16
	return Color(
		clampf(c.r + dv + randf_range(-micro, micro), 0.0, 1.0),
		clampf(c.g + dv + randf_range(-micro, micro), 0.0, 1.0),
		clampf(c.b + dv + randf_range(-micro, micro), 0.0, 1.0)
	)

# ---------------- continuous watertight terrain base (layout.terrain_base, compile_city.resolve_terrain_base) ----
func _build_terrain_base() -> void:
	# one closed solid: smooth heightfield top (sits TB_SINK under every walking surface, carved under water, tapered
	# at the margin) + four vertical skirts + a flat bottom. Visual only (walk colliders stay the street / terrace
	# meshes), never coplanar with any terrace, street or stair.
	var tb = L.get("terrain_base")
	if tb == null or has_block: return
	var nx := int(tb.nx)
	var nz := int(tb.nz)
	var x0 := float(tb.x0)
	var z0 := float(tb.z0)
	var stp := float(tb.step)
	var H: Array = tb.h
	var bottom := float(tb.get("edge_y", -2.5)) - 4.0
	var g := col("hill", "#8a8a62").lerp(col("ground", "#b9ab84"), 0.5)
	var c := vcol(g.darkened(0.06), 0)
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var P := func(i: int, j: int) -> Vector3:
		return Vector3(x0 + i * stp, float(H[j * nx + i]), z0 + j * stp)
	for j in nz - 1:
		for i in nx - 1:
			var a: Vector3 = P.call(i, j)
			var b: Vector3 = P.call(i + 1, j)
			var cc: Vector3 = P.call(i + 1, j + 1)
			var d: Vector3 = P.call(i, j + 1)
			st.set_color(c); st.add_vertex(a)
			st.set_color(c); st.add_vertex(d)
			st.set_color(c); st.add_vertex(cc)
			st.set_color(c); st.add_vertex(a)
			st.set_color(c); st.add_vertex(cc)
			st.set_color(c); st.add_vertex(b)
	commit(st, false, "terrain_base", "TerrainBase", true, true)
	# closed skirts + bottom in their own mesh (hard edges at the rim, smooth top above)
	var sk := SurfaceTool.new()
	sk.begin(Mesh.PRIMITIVE_TRIANGLES)
	var cs := vcol(g.darkened(0.14), 0)
	var rim := []
	for i in nx: rim.append(Vector2i(i, 0))
	for j in range(1, nz): rim.append(Vector2i(nx - 1, j))
	for i in range(nx - 2, -1, -1): rim.append(Vector2i(i, nz - 1))
	for j in range(nz - 2, 0, -1): rim.append(Vector2i(0, j))
	for k in rim.size():
		var p0: Vector3 = P.call(rim[k].x, rim[k].y)
		var p1: Vector3 = P.call(rim[(k + 1) % rim.size()].x, rim[(k + 1) % rim.size()].y)
		quad(sk, p0, p1, Vector3(p1.x, bottom, p1.z), Vector3(p0.x, bottom, p0.z), cs)
	var xa := x0
	var xb := x0 + (nx - 1) * stp
	var za := z0
	var zb := z0 + (nz - 1) * stp
	quad(sk, Vector3(xa, bottom, za), Vector3(xb, bottom, za), Vector3(xb, bottom, zb), Vector3(xa, bottom, zb), cs)
	commit(sk, false, "terrain_base", "TerrainBase_skirt")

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

func _street_clear(p: Vector2, pad: float) -> bool:
	for s in L.get("streets", []):
		var pts: Array = s.pts
		var hw := float(s.width) * 0.5 + pad
		for i in pts.size() - 1:
			var a := Vector2(pts[i][0], pts[i][1])
			var b := Vector2(pts[i + 1][0], pts[i + 1][1])
			if Geometry2D.get_closest_point_to_segment(p, a, b).distance_to(p) < hw:
				return false
	return true

func _skin_run(p: Vector2, out_e: Vector2, run: float) -> float:
	# shorten a continuous-hillside slope so it never reaches into a street corridor (keeps walk views clear)
	var r := run
	while r > 0.8 and not _street_clear(p + out_e * r, 0.8):
		r -= 0.6
	return maxf(r, 0.8)

const WALL_MAX_H := 1.5          # taller retaining walls become curb + vegetated slope (unless marked cliff)
const CURB_H := 1.0
const WALL_SLOPE_DEG := 30.0

func _in_building(p: Vector2, pad: float) -> bool:
	# ordinary houses and every landmark part (a stepped / sloped skin must never pass over either)
	for l in L.get("landmarks", []):
		for b in (l.parts if l.has("parts") and l.parts.size() > 0 else [l]):
			var rl := p - Vector2(b.c[0], b.c[1])
			var lpl := rl.rotated(-float(b.yaw))
			if absf(lpl.x) < float(b.w) * 0.5 + pad and absf(lpl.y) < float(b.d) * 0.5 + pad:
				return true
	for b in L.get("buildings", []):
		var rel := p - Vector2(b.c[0], b.c[1])
		var lp := rel.rotated(-float(b.yaw))
		if absf(lp.x) < float(b.w) * 0.5 + pad and absf(lp.y) < float(b.d) * 0.5 + pad:
			return true
	return false

func _slope_run(p: Vector2, out_e: Vector2, run: float) -> float:
	# shorten a wall-replacing slope / stepped skin so it never reaches into a street corridor or over a building:
	# every 0.5 m along the run is checked (an end-point-only test let steps pass over houses standing under the wall)
	var d := 0.6
	while d <= run:
		var q := p + out_e * d
		if not _street_clear(q, 0.6) or _in_building(q, 0.3):
			return maxf(d - 0.6, 0.8)
		d += 0.5
	return maxf(run, 0.8)

func _ty(t: Dictionary, z: float) -> float:
	# continuous hillside: tilted plane from the level below (front edge) up to the terrace level (back edge)
	if not bool(t.get("hillside", false)):
		return float(t.y)
	var span := maxf(float(t.z_front) - float(t.z_back), 0.000001)
	var k := clampf((float(t.z_front) - z) / span, 0.0, 1.0)
	return float(t.y_front) + (float(t.y) - float(t.y_front)) * k

func _build_terraces() -> void:
	seed(11)
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var skin := SurfaceTool.new()      # continuous-hillside slopes: visual only, no collider (walk colliders unchanged)
	skin.begin(Mesh.PRIMITIVE_TRIANGLES)
	var has_skin := false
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
	commit(st, true, "terrain", "Ground")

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
		# one mesh per architect_ir terrace id (stable node names for the .glb bundle)
		st = SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		skin = SurfaceTool.new()
		skin.begin(Mesh.PRIMITIVE_TRIANGLES)
		has_skin = false
		var y := float(t.y)
		var poly: PackedVector2Array = t_polys[ti]
		var pieces := [poly]
		if has_block:
			var rp := PackedVector2Array([block.position, Vector2(block.end.x, block.position.y), block.end, Vector2(block.position.x, block.end.y)])
			pieces = Geometry2D.intersect_polygons(poly, rp)
		var top_c := vcol(jitter(ground.lightened(0.02 * y / 10.0), 0.015), 0)
		var edge_s := str(t.edge)
		var is_slope := edge_s == "slope"     # vegetated_slope / stepped / embankment / cliff keep a vertical collider wall
		var side_c := vcol(wall, 5) if not is_slope else vcol(ground.darkened(0.07), 0)

		for piece in pieces:
			var pc: PackedVector2Array = piece
			var n := pc.size()
			if n < 3: continue
			if Geometry2D.is_polygon_clockwise(pc): pc.reverse()
			var idx := Geometry2D.triangulate_polygon(pc)
			for i in range(0, idx.size(), 3):
				var pa: Vector2 = pc[idx[i]]
				var pb: Vector2 = pc[idx[i + 1]]
				var pcc: Vector2 = pc[idx[i + 2]]
				tri(st, Vector3(pa.x, _ty(t, pa.y), pa.y), Vector3(pb.x, _ty(t, pb.y), pb.y), Vector3(pcc.x, _ty(t, pcc.y), pcc.y), top_c)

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
				y = _ty(t, (a.y + b.y) * 0.5)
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

				if is_slope and touches_other_ter and not touches_water and not has_block:
					# Natural grass-and-rock slope: no vertical cut. The face runs down to the lower terrace over
					# run = drop * slope_run_ratio, subdivided with irregular outward/lateral jitter and a rounded lip.
					var lower_y := y
					for oj in t_polys.size():
						if oj != ti and Geometry2D.is_point_in_polygon(probe, t_polys[oj]):
							lower_y = minf(lower_y, float(t_ys[oj]))
					var drop := maxf(y - lower_y, 0.0)
					if drop < 0.15:
						quad(st, Vector3(a.x, WALL_BASE, a.y), Vector3(b.x, WALL_BASE, b.y), Vector3(b.x, y, b.y), Vector3(a.x, y, a.y), side_c)
						continue
					var skin_mode := bool(t.get("hillside_skin", false))
					var run := clampf(drop * float(t.get("slope_run_ratio", 1.8)), 1.6, float(t.get("slope_max_run_m", 3.6)))
					var tgt: SurfaceTool = st
					if skin_mode:
						# continuous hillside: long gentle slope (about 25 deg) drawn as a non-colliding skin, plus a hidden
						# collider wall at the true edge so walking physics stay exactly as before
						run = clampf(drop * 2.2, 3.0, 11.0)
						quad(st, Vector3(a.x, WALL_BASE, a.y), Vector3(b.x, WALL_BASE, b.y), Vector3(b.x, y - 0.05, b.y), Vector3(a.x, y - 0.05, a.y), side_c)
						tgt = skin
						has_skin = true
					var sub_s := maxi(2, int(a.distance_to(b) / 2.2))
					var prof := [0.0, 0.18, 0.55, 1.0]        # horizontal fraction of run
					var prof_y := [0.0, 0.10, 0.52, 1.0]      # vertical fraction of drop (rounded lip, eased toe)
					for si in sub_s:
						var s0 := float(si) / float(sub_s)
						var s1 := float(si + 1) / float(sub_s)
						var p0 := a.lerp(b, s0)
						var p1 := a.lerp(b, s1)
						for ri in prof.size() - 1:
							var j00 := 1.0 + 0.28 * sin(p0.x * 0.91 + p0.y * 0.53 + float(ri) * 1.7)
							var j10 := 1.0 + 0.28 * sin(p1.x * 0.91 + p1.y * 0.53 + float(ri) * 1.7)
							var j01 := 1.0 + 0.28 * sin(p0.x * 0.91 + p0.y * 0.53 + float(ri + 1) * 1.7)
							var j11 := 1.0 + 0.28 * sin(p1.x * 0.91 + p1.y * 0.53 + float(ri + 1) * 1.7)
							var run0 := _skin_run(p0, out_e, run) if skin_mode else run
							var run1 := _skin_run(p1, out_e, run) if skin_mode else run
							var q00 := p0 + out_e * run0 * float(prof[ri]) * (j00 if ri > 0 else 1.0)
							var q10 := p1 + out_e * run1 * float(prof[ri]) * (j10 if ri > 0 else 1.0)
							var q01 := p0 + out_e * run0 * float(prof[ri + 1]) * j01
							var q11 := p1 + out_e * run1 * float(prof[ri + 1]) * j11
							var y0r := y - drop * float(prof_y[ri])
							var y1r := y - drop * float(prof_y[ri + 1]) - (0.06 if ri + 1 == prof.size() - 1 else 0.0)
							var rock := 0.5 + 0.5 * sin(q00.x * 1.3 - q00.y * 0.7)
							var sc := vcol(jitter(ground.darkened(0.035 + 0.05 * float(ri)).lerp(wall, 0.18 * rock * float(ri)), 0.02), 0)
							quad(tgt, Vector3(q00.x, y0r, q00.y), Vector3(q10.x, y0r, q10.y), Vector3(q11.x, y1r, q11.y), Vector3(q01.x, y1r, q01.y), sc)
				elif not is_slope and touches_other_ter and not touches_water and not has_block \
						and str(t.edge) != "cliff" and not bool(t.get("cliff_rock", false)):
					var lower_w := y
					for oj in t_polys.size():
						if oj != ti and Geometry2D.is_point_in_polygon(probe, t_polys[oj]):
							lower_w = minf(lower_w, float(t_ys[oj]))
					var drop_w := maxf(y - lower_w, 0.0)
					# the true wall stays as the (physics) collider; it is drawn in stone only up to the curb height
					quad(st, Vector3(a.x, WALL_BASE, a.y), Vector3(b.x, WALL_BASE, b.y), Vector3(b.x, y, b.y), Vector3(a.x, y, a.y), side_c)
					if drop_w <= WALL_MAX_H:
						continue
					if edge_s == "stepped":
						_stepped_edge(skin, a, b, out_e, y, drop_w, t, side_c, ground.lerp(col("hill", "#7f8f5c"), 0.42))
						has_skin = true
						continue
					# visual slope skin in front of the wall: grass / scrub at ~30 deg from the edge down to a low stone curb
					var curb_h := minf(CURB_H, drop_w * 0.5)
					var rise := drop_w - curb_h
					var run_w := clampf(rise / tan(deg_to_rad(clampf(float(t.get("slope_deg", WALL_SLOPE_DEG)), 25.0, 35.0))), 1.2, 14.0)
					var veg := ground.lerp(col("hill", "#7f8f5c"), 0.42)
					var sub_w := maxi(2, int(a.distance_to(b) / 2.0))
					var prof_w := [0.0, 0.12, 0.45, 0.82, 1.0]      # horizontal fraction of run (rounded lip, eased toe)
					var prof_wy := [0.0, 0.10, 0.48, 0.86, 1.0]
					for si in sub_w:
						var p0 := a.lerp(b, float(si) / float(sub_w))
						var p1 := a.lerp(b, float(si + 1) / float(sub_w))
						var r0 := _slope_run(p0, out_e, run_w)
						var r1 := _slope_run(p1, out_e, run_w)
						for ri in prof_w.size() - 1:
							var jit0 := 1.0 + (0.16 * sin(p0.x * 0.83 + p0.y * 0.61 + float(ri) * 2.1) if ri > 0 else 0.0)
							var jit1 := 1.0 + (0.16 * sin(p1.x * 0.83 + p1.y * 0.61 + float(ri) * 2.1) if ri > 0 else 0.0)
							var jit0b := 1.0 + 0.16 * sin(p0.x * 0.83 + p0.y * 0.61 + float(ri + 1) * 2.1) if ri + 1 < prof_w.size() - 1 else 1.0
							var jit1b := 1.0 + 0.16 * sin(p1.x * 0.83 + p1.y * 0.61 + float(ri + 1) * 2.1) if ri + 1 < prof_w.size() - 1 else 1.0
							var q00 := p0 + out_e * (0.04 + r0 * float(prof_w[ri]) * jit0)
							var q10 := p1 + out_e * (0.04 + r1 * float(prof_w[ri]) * jit1)
							var q01 := p0 + out_e * (0.04 + r0 * float(prof_w[ri + 1]) * jit0b)
							var q11 := p1 + out_e * (0.04 + r1 * float(prof_w[ri + 1]) * jit1b)
							var ya := y - rise * float(prof_wy[ri])
							var yb := y - rise * float(prof_wy[ri + 1])
							var sc := vcol(jitter(veg.darkened(0.02 + 0.03 * float(ri)), 0.025), 0)
							quad(skin, Vector3(q00.x, ya, q00.y), Vector3(q10.x, ya, q10.y), Vector3(q11.x, yb, q11.y), Vector3(q01.x, yb, q01.y), sc)
						# low stone curb at the toe of the slope
						var c0 := p0 + out_e * (0.04 + r0)
						var c1 := p1 + out_e * (0.04 + r1)
						var c0o := c0 + out_e * 0.35
						var c1o := c1 + out_e * 0.35
						var ytop := lower_w + curb_h
						quad(skin, Vector3(c0o.x, lower_w - 0.3, c0o.y), Vector3(c1o.x, lower_w - 0.3, c1o.y), Vector3(c1o.x, ytop, c1o.y), Vector3(c0o.x, ytop, c0o.y), side_c)
						quad(skin, Vector3(c0.x, ytop, c0.y), Vector3(c1.x, ytop, c1.y), Vector3(c1o.x, ytop, c1o.y), Vector3(c0o.x, ytop, c0o.y), side_c)
					has_skin = true
				elif touches_water and edge_s == "embankment" and not has_block:
					# sloped stone quay: coping lip at the edge, battered face down into the water (collider stays vertical)
					quad(st, Vector3(a.x, WALL_BASE, a.y), Vector3(b.x, WALL_BASE, b.y), Vector3(b.x, y, b.y), Vector3(a.x, y, a.y), side_c)
					var wl := 0.0
					for w in waters:
						wl = minf(wl, float(w.get("level_m", -0.5)))
					var bot := wl - 0.5
					var batter := deg_to_rad(clampf(float(t.get("batter_deg", 62.0)), 45.0, 80.0))
					var run_e := maxf(y - 0.25 - bot, 0.2) / tan(batter)
					var cop := 0.35
					var a1 := a + out_e * cop
					var b1 := b + out_e * cop
					var a2 := a + out_e * (cop + run_e)
					var b2 := b + out_e * (cop + run_e)
					var cop_c := vcol(wall.lightened(0.08), 5)
					quad(skin, Vector3(a.x, y + 0.02, a.y), Vector3(b.x, y + 0.02, b.y), Vector3(b1.x, y + 0.02, b1.y), Vector3(a1.x, y + 0.02, a1.y), cop_c)
					quad(skin, Vector3(a1.x, y - 0.25, a1.y), Vector3(b1.x, y - 0.25, b1.y), Vector3(b1.x, y + 0.02, b1.y), Vector3(a1.x, y + 0.02, a1.y), cop_c)
					quad(skin, Vector3(a2.x, bot, a2.y), Vector3(b2.x, bot, b2.y), Vector3(b1.x, y - 0.25, b1.y), Vector3(a1.x, y - 0.25, a1.y), side_c)
					has_skin = true
				elif has_block or touches_water or touches_other_ter:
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
		commit(st, true, "terrain", str(t.id))
		if has_skin:
			commit(skin, false, "hillside", str(t.id) + "_skin")

func _stepped_edge(skin: SurfaceTool, a: Vector2, b: Vector2, out_e: Vector2, y: float, drop: float, t: Dictionary, stone_c: Color, veg: Color) -> void:
	# stacked low stone curbs (<= step_max_m) with planted treads; runs shrink near streets / houses (never into them)
	var smax := clampf(float(t.get("step_max_m", 1.2)), 0.4, 1.2)
	var srun := clampf(float(t.get("step_run_m", 1.6)), 0.8, 3.0)
	var nst := int(ceil(drop / smax))
	var hs := drop / float(nst)
	var full := srun * float(maxi(nst - 1, 1))
	var sub := maxi(2, int(a.distance_to(b) / 2.0))
	for si in sub:
		var p0 := a.lerp(b, float(si) / float(sub))
		var p1 := a.lerp(b, float(si + 1) / float(sub))
		var sc0 := clampf(_slope_run(p0, out_e, full) / full, 0.0, 1.0)
		var sc1 := clampf(_slope_run(p1, out_e, full) / full, 0.0, 1.0)
		for k in nst:
			var o0 := 0.04 + float(k) * srun * sc0
			var o1 := 0.04 + float(k) * srun * sc1
			var q0 := p0 + out_e * o0
			var q1 := p1 + out_e * o1
			var yt := y - float(k) * hs
			var yb := y - float(k + 1) * hs - (2.0 if k == nst - 1 else 0.0)   # bottom tier embedded 2 m
			quad(skin, Vector3(q0.x, yb, q0.y), Vector3(q1.x, yb, q1.y), Vector3(q1.x, yt, q1.y), Vector3(q0.x, yt, q0.y), vcol(stone_c.darkened(0.03 * float(k % 2)), 5))
			if k < nst - 1:
				var n0 := p0 + out_e * (0.04 + float(k + 1) * srun * sc0)
				var n1 := p1 + out_e * (0.04 + float(k + 1) * srun * sc1)
				var ty := y - float(k + 1) * hs
				quad(skin, Vector3(q0.x, ty, q0.y), Vector3(q1.x, ty, q1.y), Vector3(n1.x, ty, n1.y), Vector3(n0.x, ty, n0.y), vcol(jitter(veg, 0.02), 0))
				if (n0 - q0).length() > 0.7:
					var mid := (q0 + q1 + n0 + n1) * 0.25
					var sgid := _leaf_gid
					_leaf_gid = "terrace_shrubs"
					_crown_c = Vector3(mid.x, ty + 0.1, mid.y)
					_cards_per_blob = 3
					_leaf_cluster(Vector3(mid.x, ty + 0.32, mid.y), minf(0.9, (q1 - q0).length() * 0.45), 0.42, minf(0.55, (n0 - q0).length() * 0.4), veg.darkened(0.12))
					_leaf_gid = sgid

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

		# Multi-band woodblock/watercolor shoreline gradient (near-bank pale wash -> mid shallow -> deep channel)
		var bok := sty("bokashi_band", 0.0)
		var bank_c := shallow_c.lerp(col("sky_horizon", "#e6e2d6", "sky"), 0.36 + 0.40 * bok)
		var idx := Geometry2D.triangulate_polygon(poly)
		for i in range(0, idx.size(), 3):
			tri(st, Vector3(poly[idx[i]].x, y, poly[idx[i]].y), Vector3(poly[idx[i + 1]].x, y, poly[idx[i + 1]].y), Vector3(poly[idx[i + 2]].x, y, poly[idx[i + 2]].y), vcol(bank_c, 4))

		var mid_rings := Geometry2D.offset_polygon(poly, -1.8 * (1.0 + 2.5 * bok))
		for m_poly in mid_rings:
			var mp2: PackedVector2Array = m_poly
			if mp2.size() < 3: continue
			if Geometry2D.is_polygon_clockwise(mp2): mp2.reverse()
			var idx_m := Geometry2D.triangulate_polygon(mp2)
			for i in range(0, idx_m.size(), 3):
				tri(st, Vector3(mp2[idx_m[i]].x, y + 0.008, mp2[idx_m[i]].y), Vector3(mp2[idx_m[i + 1]].x, y + 0.008, mp2[idx_m[i + 1]].y), Vector3(mp2[idx_m[i + 2]].x, y + 0.008, mp2[idx_m[i + 2]].y), vcol(shallow_c, 4))

		var inners := Geometry2D.offset_polygon(poly, -4.6 * (1.0 + 2.5 * bok))
		for in_poly in inners:
			var ip: PackedVector2Array = in_poly
			if ip.size() < 3: continue
			if Geometry2D.is_polygon_clockwise(ip): ip.reverse()
			var idx2 := Geometry2D.triangulate_polygon(ip)
			for i in range(0, idx2.size(), 3):
				tri(st, Vector3(ip[idx2[i]].x, y + 0.016, ip[idx2[i]].y), Vector3(ip[idx2[i + 1]].x, y + 0.016, ip[idx2[i + 1]].y), Vector3(ip[idx2[i + 2]].x, y + 0.016, ip[idx2[i + 2]].y), vcol(deep_c, 4))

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
		commit(boat_st, false, "boats", "Boats", true, false, true)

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
		var crest_noise := float(rg.get("crest_noise_m", 0.0))
		var haze := clampf(float(rg.get("haze", 0.0)), 0.0, 0.9)
		var nseed := float(rg.get("seed", 0.0))
		var spur := float(rg.get("spur_m", 0.0))
		var peak_at := clampf(float(rg.get("peak_at", 0.5)), 0.1, 0.9)
		var segs := 96    # 3x along the crest and 2.6x across the flanks: no visible triangle facets on hillsides
		var rows := 36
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
			# asymmetric silhouette: the summit sits at peak_at instead of always mid-ridge
			var u_sk := (0.5 * u_along / peak_at) if u_along < peak_at else (0.5 + 0.5 * (u_along - peak_at) / (1.0 - peak_at))
			var along_env := sin(PI * u_sk)
			var taper_w := clampf(float(rg.get("end_taper", 0.32)), 0.05, 0.45)
			var taper := smoothstep(0.0, taper_w, u_along) * smoothstep(1.0, 1.0 - taper_w, u_along)
			var crest := (peak_y * (end_r + (1.0 - end_r) * along_env) + 1.2 * sin(u_along * 8.0) * along_env) * taper
			crest += crest_noise * (0.55 * sin(u_along * 23.0 + nseed) + 0.30 * sin(u_along * 47.0 + 2.1 * nseed) + 0.15 * sin(u_along * 91.0 + nseed * 0.7)) * sqrt(maxf(along_env, 0.0))
			var row := []
			var crow := []
			for ri in rows + 1:
				var v := (float(ri) / rows - 0.5) * 2.0
				var xz: Vector2 = spine[si] + norms[si] * (v * wm)
				var y := crest * (exp(-2.5 * v * v) - 0.0821) / 0.9179 - 1.5   # flank meets the ground at v = +-1 (no cut-off step)
				# spurs and gullies running down both flanks: catch the sun on one side, shadow on the other (3D read)
				y += spur * sin(u_along * 31.0 + nseed + absf(v) * 2.2) * exp(-1.4 * v * v) * (0.35 + 0.65 * absf(v)) * sqrt(maxf(along_env, 0.0)) * taper
				row.append(Vector3(xz.x, y, xz.y))
				var k := clampf(y / maxf(peak_y, 1.0), 0.0, 1.0)
				var c_use := base_col.lerp(sky_hor, clampf(0.08 + 0.12 * (1.0 - k) + haze, 0.0, 0.95))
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
	commit(st, false, "ridges", "Ridges", true, true, false)   # no ink hull on ridges: it cut through near terrain as dark stripes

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
	var gcol := []
	for i in n + 1:
		var crow := []
		for j in n + 1:
			var k := clampf(grid[i][j].y / maxf(top, 1.0), 0, 1)
			crow.append(vcol(green.lerp(Color(0.62, 0.66, 0.72), k * 0.5), 0))
		gcol.append(crow)
	for i in n:
		for j in n:
			for vv in [[i, j], [i + 1, j], [i + 1, j + 1], [i, j], [i + 1, j + 1], [i, j + 1]]:
				st.set_color(gcol[vv[0]][vv[1]]); st.add_vertex(grid[vv[0]][vv[1]])
	commit(st, false, "hill", "Hill", true, true)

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

	var cur_id := ""
	for s in L.streets:
		if cur_id != "":
			_commit_street(cur_id, st, walk, rail_col_st, has_rails)
		cur_id = str(s.id)
		st = SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		walk = SurfaceTool.new()
		walk.begin(Mesh.PRIMITIVE_TRIANGLES)
		rail_col_st = SurfaceTool.new()
		rail_col_st.begin(Mesh.PRIMITIVE_TRIANGLES)
		has_rails = false
		var pts: Array = s.pts
		var ys: Array = s.y
		var gnds: Array = s.get("ground", ys)
		var kind := str(s.kind)
		var hw := float(s.width) * 0.5
		var is_stair := kind == "stair"
		var is_bridge := kind == "bridge"

		if is_bridge and str(s.get("bridge_style", "")) in ["arched_timber", "stone_arch", "flat_footbridge"]:
			_bridge_archetype(st, walk, rail_col_st, s, paving, rw_col, water_y)
			has_rails = true
			continue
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
						_emit_prism(st, P_b, 0.0, 0.0, 0.48, hw + 0.22, y_bed, y_cap, vcol(rw_col.darkened(0.06), 5))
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

			var lift := 0.042 if is_elevated else 0.04   # never coplanar with the terrace / terrain surface below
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

			# stairs and cross-terrace ramps: closed stone cheek walls embedded 2 m into the terrain base;
			# every other paved edge: a 0.35 m curb skirt so the surface never floats or z-fights
			if is_elevated or is_stair:
				var ga := minf(g_a, float(ys[i])) - 2.0
				var gb := minf(g_b, float(ys[i + 1])) - 2.0
				var sk := vcol(rw_col.darkened(0.04), 5)
				var ta := Vector3(la.x, snappedf(ya, 0.16) if is_stair else la.y, la.z)
				var tb2 := Vector3(lb.x, snappedf(yb, 0.16) if is_stair else lb.y, lb.z)
				var tra := Vector3(ra.x, ta.y, ra.z)
				var trb := Vector3(rb.x, tb2.y, rb.z)
				quad(st, ta, tb2, Vector3(lb.x, gb, lb.z), Vector3(la.x, ga, la.z), sk)
				quad(st, trb, tra, Vector3(ra.x, ga, ra.z), Vector3(rb.x, gb, rb.z), sk)
			else:
				var skc := vcol((stair if is_stair else paving).darkened(0.10), 0)
				quad(st, la, lb, lb - Vector3(0, 0.35, 0), la - Vector3(0, 0.35, 0), skc)
				quad(st, rb, ra, ra - Vector3(0, 0.35, 0), rb - Vector3(0, 0.35, 0), skc)

	if cur_id != "":
		_commit_street(cur_id, st, walk, rail_col_st, has_rails)

func _commit_street(sid: String, st: SurfaceTool, walk: SurfaceTool, rails: SurfaceTool, has_rails: bool) -> void:
	commit(st, false, "streets", sid)   # no ink outline on street meshes (drew dark stripes in walk views)
	walk.generate_normals()
	var wmesh := walk.commit()
	if wmesh.get_faces().size() > 0:
		var cs := CollisionShape3D.new()
		var wshape := wmesh.create_trimesh_shape()
		wshape.backface_collision = true
		cs.shape = wshape
		cs.set_meta("tag", "streets")
		static_body.add_child(cs)
		export_cols.append({"name": sid + "_col", "mesh": wmesh})
	if has_rails:
		rails.generate_normals()
		var rmesh := rails.commit()
		if rmesh.get_faces().size() > 0:
			var rcs := CollisionShape3D.new()
			var rshape := rmesh.create_trimesh_shape()
			rshape.backface_collision = true
			rcs.shape = rshape
			rcs.set_meta("tag", "bridge_railing")
			static_body.add_child(rcs)
			export_cols.append({"name": sid + "_rail_col", "mesh": rmesh})

func _bridge_archetype(st: SurfaceTool, walk: SurfaceTool, rails: SurfaceTool, s: Dictionary, paving: Color, rw_col: Color, water_y: float) -> void:
	# arched_timber: cambered timber deck on two curved ribs, paired posts with angled struts, posts + two rails
	# stone_arch:    masonry spandrel walls pierced by arch voids, solid parapets with coping
	# flat_footbridge: thin plank / slab deck, light handrail, short paired posts
	var style := str(s.bridge_style)
	var pts: Array = s.pts
	var ys: Array = s.y
	var hw := float(s.width) * 0.5
	var deck_str := str(s.get("deck_color", ""))
	var rail_str := str(s.get("railing_color", ""))
	var timber := style != "stone_arch"
	var deck_c := Color(deck_str) if deck_str != "" else (Color("#b89b72") if timber else paving)
	var rail_c := Color(rail_str) if rail_str != "" else (Color("#9f8058") if timber else rw_col.lightened(0.08))
	var stone_c := rw_col.lightened(0.04)
	var slab_t := 0.5 if style == "stone_arch" else (0.16 if style == "flat_footbridge" else 0.26)
	var rail_h := float(s.get("rail_h_m", 0.9 if style != "stone_arch" else float(s.get("parapet_h_m", 0.9))))
	var n := pts.size()
	if n < 2: return
	var P2 := []
	var Y := []
	var S := [0.0]
	for i in n:
		P2.append(Vector2(pts[i][0], pts[i][1]))
		Y.append(float(ys[i]) + 0.04)
		if i > 0:
			S.append(float(S[i - 1]) + (P2[i] as Vector2).distance_to(P2[i - 1]))
	var total: float = S[n - 1]
	var bed := minf(WALL_BASE, water_y - 1.6)
	# solid abutments: a masonry / timber-crib block under each bridgehead, 2.5 m into the bank, down to the bed
	var abut_c := vcol((rw_col if style == "stone_arch" else rw_col.darkened(0.05)), 5)
	for e in [[0, 1], [n - 1, n - 2]]:
		var pe: Vector2 = P2[e[0]]
		var pin: Vector2 = P2[e[1]]
		var ax := (pe - pin).normalized()
		var ye: float = Y[e[0]] - (0.5 if style == "stone_arch" else 0.26)
		var yaw_e := atan2(ax.y, ax.x)
		var be := Basis(Vector3.UP, -yaw_e)
		var Pe := func(lx: float, ly: float, lz: float) -> Vector3:
			return Vector3(pe.x, 0.0, pe.y) + be * Vector3(lx, 0.0, lz) + Vector3(0.0, ly, 0.0)
		_emit_prism(st, Pe, 0.9, 0.0, 1.6, hw + 0.35, bed, ye, abut_c)
	var dk := vcol(deck_c, 0)
	var rc := vcol(rail_c, 1)
	var rcd := vcol(rail_c.darkened(0.16), 1)
	var sv := vcol(stone_c, 5)
	var svd := vcol(stone_c.darkened(0.12), 5)
	var spring := water_y + 0.25
	var n_arch := maxi(1, int(round(total / clampf(float(s.get("arch_span_m", 7.0)), 3.0, 20.0))))
	var pier_w := 1.3 if n_arch > 1 else 0.0
	var abut := minf(1.6, total * 0.08)
	var intrados := func(sv_: float, deck_y: float) -> float:
		var span_all := total - 2.0 * abut
		var cell := span_all / float(n_arch)
		var local := sv_ - abut
		if local <= 0.0 or local >= span_all:
			return deck_y
		var k := clampi(int(local / cell), 0, n_arch - 1)
		var a0 := float(k) * cell + pier_w * 0.5
		var a1 := float(k + 1) * cell - pier_w * 0.5
		if local < a0 or local > a1:
			return bed
		var half := (a1 - a0) * 0.5
		var u := (local - (a0 + a1) * 0.5) / maxf(half, 0.01)
		var rise := maxf(deck_y - slab_t - 0.35 - spring, 0.3)
		return minf(spring + rise * sqrt(maxf(1.0 - u * u, 0.0)), deck_y - slab_t - 0.3)
	for i in n - 1:
		var a: Vector2 = P2[i]
		var b: Vector2 = P2[i + 1]
		var dir := (b - a).normalized()
		if dir == Vector2.ZERO: continue
		var nr := Vector2(-dir.y, dir.x) * hw
		var ya: float = Y[i]
		var yb: float = Y[i + 1]
		var la := Vector3(a.x + nr.x, ya, a.y + nr.y)
		var ra := Vector3(a.x - nr.x, ya, a.y - nr.y)
		var lb := Vector3(b.x + nr.x, yb, b.y + nr.y)
		var rb := Vector3(b.x - nr.x, yb, b.y - nr.y)
		quad(walk, la, lb, rb, ra, Color.WHITE)
		quad(rails, la, lb, lb + Vector3(0, rail_h, 0), la + Vector3(0, rail_h, 0), Color.WHITE)
		quad(rails, rb, ra, ra + Vector3(0, rail_h, 0), rb + Vector3(0, rail_h, 0), Color.WHITE)
		quad(st, la, lb, rb, ra, vcol(jitter(deck_c, 0.012), 0))
		var dn := Vector3(0, slab_t, 0)
		if style == "stone_arch":
			# spandrel faces down to the arch intrados (or the bed under a pier) + soffit under each arch
			var ia: float = intrados.call(float(S[i]), ya)
			var ib: float = intrados.call(float(S[i + 1]), yb)
			for sd in [1.0, -1.0]:
				var pa := Vector3(a.x + nr.x * float(sd), 0, a.y + nr.y * float(sd))
				var pb := Vector3(b.x + nr.x * float(sd), 0, b.y + nr.y * float(sd))
				var outv := Vector3(nr.x, 0, nr.y).normalized() * float(sd)
				_oquad(st, Vector3(pa.x, ia, pa.z), Vector3(pb.x, ib, pb.z), Vector3(pb.x, yb, pb.z), Vector3(pa.x, ya, pa.z), outv, sv if int(S[i] / 0.9) % 2 == 0 else svd)
			if ia > bed + 0.1 or ib > bed + 0.1:
				_oquad(st, Vector3(la.x, ia, la.z), Vector3(lb.x, ib, lb.z), Vector3(rb.x, ib, rb.z), Vector3(ra.x, ia, ra.z), Vector3.DOWN, svd)
			# solid parapets (outer face flush with the spandrel, 0.35 m thick, coping on top)
			for sd2 in [1.0, -1.0]:
				var o := Vector3(nr.x, 0, nr.y).normalized() * float(sd2)
				var pa2 := Vector3(a.x, ya, a.y) + o * hw
				var pb2 := Vector3(b.x, yb, b.y) + o * hw
				var ia2 := pa2 - o * 0.35
				var ib2 := pb2 - o * 0.35
				var up := Vector3(0, rail_h, 0)
				_oquad(st, pa2, pb2, pb2 + up, pa2 + up, o, sv)
				_oquad(st, ia2, ib2, ib2 + up, ia2 + up, -o, svd)
				_oquad(st, pa2 + up + o * 0.05, pb2 + up + o * 0.05, ib2 + up + Vector3(0, 0.08, 0) - o * 0.05, ia2 + up + Vector3(0, 0.08, 0) - o * 0.05, Vector3.UP, vcol(stone_c.lightened(0.1), 5))
		else:
			# timber deck fascia
			_oquad(st, la - dn, lb - dn, lb, la, Vector3(nr.x, 0, nr.y), rcd)
			_oquad(st, rb - dn, ra - dn, ra, rb, Vector3(-nr.x, 0, -nr.y), rcd)
			_oquad(st, la - dn, lb - dn, rb - dn, ra - dn, Vector3.DOWN, rcd)
			# rails: top rail (+ mid rail on the arched bridge)
			var bands := [rail_h] if style == "flat_footbridge" else [0.48, rail_h]
			for band_y in bands:
				for pr in [[la, lb, 1.0], [ra, rb, -1.0]]:
					var o2 := Vector3(nr.x, 0, nr.y).normalized() * float(pr[2])
					var p0: Vector3 = pr[0] + Vector3(0, float(band_y) - 0.08, 0) - o2 * 0.05
					var p1: Vector3 = pr[1] + Vector3(0, float(band_y) - 0.08, 0) - o2 * 0.05
					_oquad(st, p0, p1, p1 + Vector3(0, 0.08, 0), p0 + Vector3(0, 0.08, 0), o2, rc)
					_oquad(st, p0 - o2 * 0.07, p1 - o2 * 0.07, p1 + Vector3(0, 0.08, 0) - o2 * 0.07, p0 + Vector3(0, 0.08, 0) - o2 * 0.07, -o2, rcd)
					_oquad(st, p0 + Vector3(0, 0.08, 0), p1 + Vector3(0, 0.08, 0), p1 + Vector3(0, 0.08, 0) - o2 * 0.07, p0 + Vector3(0, 0.08, 0) - o2 * 0.07, Vector3.UP, rc)
			if style == "arched_timber":
				# two curved ribs under the deck edges (the arch reads in elevation), 0.35 m deep
				for sd3 in [1.0, -1.0]:
					var o3 := Vector3(nr.x, 0, nr.y).normalized() * float(sd3)
					var ca := Vector3(a.x, ya, a.y) + o3 * (hw - 0.2) - dn
					var cb := Vector3(b.x, yb, b.y) + o3 * (hw - 0.2) - dn
					var rib := Vector3(0, 0.38, 0)
					_oquad(st, ca - rib, cb - rib, cb, ca, o3, rc)
					_oquad(st, ca - rib - o3 * 0.2, cb - rib - o3 * 0.2, cb - o3 * 0.2, ca - o3 * 0.2, -o3, rcd)
					_oquad(st, ca - rib, cb - rib, cb - rib - o3 * 0.2, ca - rib - o3 * 0.2, Vector3.DOWN, rcd)
	if style == "stone_arch":
		return
	# posts along both rails
	var post_step := 1.8 if style == "arched_timber" else 2.4
	var sp := 0.3
	while sp < total - 0.2:
		var pa3 := _bridge_at(P2, S, Y, sp)
		var dir3: Vector2 = pa3[1]
		var nrm3 := Vector2(-dir3.y, dir3.x)
		for sd4 in [1.0, -1.0]:
			var q := Vector2(pa3[0].x, pa3[0].y) + nrm3 * (hw - 0.09) * float(sd4)
			var Pq := func(lx: float, ly: float, lz: float) -> Vector3: return Vector3(q.x + lx, ly, q.y + lz)
			_emit_prism(st, Pq, 0.0, 0.0, 0.07, 0.07, float(pa3[2]) - slab_t, float(pa3[2]) + rail_h + 0.06, rcd)
		sp += post_step
	# piers: paired posts on a cap beam, angled struts up to the ribs (arched) / plain posts (footbridge)
	var spacing := clampf(float(s.get("pier_spacing_m", 4.5 if style == "arched_timber" else 3.0)), 2.0, 9.0)
	var strut := deg_to_rad(clampf(float(s.get("strut_angle_deg", 35.0)), 15.0, 60.0))
	var spos := spacing * 0.7
	while spos < total - spacing * 0.5:
		var pp := _bridge_at(P2, S, Y, spos)
		var cap_y := float(pp[2]) - slab_t - (0.38 if style == "arched_timber" else 0.0)
		if cap_y - water_y > 0.7:
			var dir4: Vector2 = pp[1]
			var nrm4 := Vector2(-dir4.y, dir4.x)
			var c4 := Vector2(pp[0].x, pp[0].y)
			var yaw4 := atan2(dir4.y, dir4.x)
			var basis4 := Basis(Vector3.UP, -yaw4)
			var P4 := func(lx: float, ly: float, lz: float) -> Vector3: return Vector3(c4.x, 0, c4.y) + basis4 * Vector3(lx, 0, lz) + Vector3(0, ly, 0)
			var pr_r := 0.16 if style == "arched_timber" else 0.11
			_emit_prism(st, P4, 0.0, 0.0, pr_r + 0.04, hw + 0.25, cap_y - 0.22, cap_y, rcd)
			for sd5 in [-0.78, 0.78]:
				var lz := float(sd5) * hw
				_emit_prism(st, P4, 0.0, lz, pr_r, pr_r, bed, cap_y - 0.2, rc)
				if style == "arched_timber":
					var foot_y := water_y + 0.35
					var reach := (cap_y - foot_y) * tan(strut)
					for dsg in [-1.0, 1.0]:
						var top_pt: Vector3 = P4.call(float(dsg) * reach, cap_y - 0.05, lz)
						var top_y2 := float(_bridge_at(P2, S, Y, clampf(spos + float(dsg) * reach, 0.0, total))[2]) - slab_t - 0.3
						top_pt.y = minf(top_pt.y + (top_y2 - cap_y), top_y2)
						_emit_limb(st, P4.call(0.0, foot_y, lz), top_pt, 0.11, 0.09, rcd, false)
			if style == "arched_timber" and cap_y - water_y > 1.6:
				_emit_prism(st, P4, 0.0, 0.0, 0.08, hw * 0.8, water_y + 0.6, water_y + 0.74, rc)
		spos += spacing

func _bridge_at(P2: Array, S: Array, Y: Array, sv: float) -> Array:
	# [position Vector2, direction Vector2, deck y] at distance sv along a bridge polyline
	var n := P2.size()
	for i in n - 1:
		if float(S[i + 1]) >= sv or i == n - 2:
			var seg := maxf(float(S[i + 1]) - float(S[i]), 0.001)
			var t := clampf((sv - float(S[i])) / seg, 0.0, 1.0)
			var a: Vector2 = P2[i]
			var b: Vector2 = P2[i + 1]
			return [a.lerp(b, t), (b - a).normalized(), lerpf(float(Y[i]), float(Y[i + 1]), t)]
	return [P2[0], Vector2.RIGHT, float(Y[0])]

# ---------------- buildings & landmarks ----------------
func _build_buildings() -> void:
	seed(23)
	for i in L.buildings.size():
		var b: Dictionary = L.buildings[i]
		if not inb(b.c[0], b.c[1]): continue
		var bid := str(b.get("id", "B_%03d" % i))
		var st := SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		var hull := SurfaceTool.new()
		hull.begin(Mesh.PRIMITIVE_TRIANGLES)
		_house(st, b, false, bid, hull)
		commit(st, false, bid, bid, true, false, false)
		if outline_mat != null:
			# ink silhouette from a crisp box + roof hull: recessed openings never smear the outline and corners stay sharp
			_add_outline(hull.commit(), bid)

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
		commit(st, false, str(l.id), lid, true, false, true)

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
	var op_col := vcol(Color("#4a4138").lerp(wall_col.darkened(0.32), 0.35), 1)

	if shape == "cylinder":
		var n := 16
		var r := minf(w, d)
		for k in n:
			var a0 := TAU * k / n
			var a1 := TAU * (k + 1) / n
			var p0: Vector3 = P.call(cos(a0) * r, y_base, sin(a0) * r)
			var p1: Vector3 = P.call(cos(a1) * r, y_base, sin(a1) * r)
			quad(st, p0, p1, p1 + Vector3(0, float(p.h), 0), p0 + Vector3(0, float(p.h), 0), vcol(wall_col, 1))
			if str(p.roof) == "flat":
				var r_cap := r * 1.16
				var c0: Vector3 = P.call(cos(a0) * r_cap, y1, sin(a0) * r_cap)
				var c1: Vector3 = P.call(cos(a1) * r_cap, y1, sin(a1) * r_cap)
				quad(st, c0, c1, c1 + Vector3(0, 0.22, 0), c0 + Vector3(0, 0.22, 0), vcol(roof_col, 2))
				tri(st, c0 + Vector3(0, 0.22, 0), c1 + Vector3(0, 0.22, 0), P.call(0, y1 + 0.22, 0), vcol(roof_col.darkened(0.08), 2))
			else:
				var apex: Vector3 = P.call(0, y1 + r * tan(deg_to_rad(float(p.pitch))), 0)
				tri(st, p0 + Vector3(0, float(p.h), 0), p1 + Vector3(0, float(p.h), 0), apex, vcol(roof_col, 2))
		_add_box_collider(c, basis, float(p.w), float(p.h), float(p.d), y_base, lm_id)
		return

	if shape == "spire":
		# octagonal drum + tall octagonal spire (slightly flared foot)
		var rs := minf(w, d)
		var drum_h := float(p.h) * 0.12
		var r0 := []
		var r1 := []
		for k in 8:
			var a8 := TAU * float(k) / 8.0 + PI / 8.0
			r0.append(P.call(cos(a8) * rs, y_base, sin(a8) * rs))
			r1.append(P.call(cos(a8) * rs * 1.07, y_base + drum_h, sin(a8) * rs * 1.07))
		var apex_s: Vector3 = P.call(0, y1, 0)
		for k in 8:
			var k1 := (k + 1) % 8
			quad(st, r0[k], r0[k1], r1[k1] - Vector3(0, 0.001, 0), r1[k] - Vector3(0, 0.001, 0), vcol(wall_col.darkened(0.04 * float(k % 2)), 1))
			tri(st, r1[k], r1[k1], apex_s, vcol(roof_col.darkened(0.06 * float(k % 2)), 2))
		_add_box_collider(c, basis, float(p.w) * 0.7, float(p.h), float(p.d) * 0.7, y_base, lm_id)
		return

	if shape == "pagoda":
		# stacked tiers, each a shrinking body under a wide, up-turned hip eave; top tier pyramid + finial
		var nt := clampi(int(p.get("tiers", 3)), 2, 5)
		var th := float(p.h) / float(nt)
		var yb := y_base
		var top_y := y1
		for k in nt:
			var sc := 1.0 - 0.17 * float(k)
			var q := p.duplicate()
			q["w"] = float(p.w) * sc
			q["d"] = float(p.d) * sc
			q["base"] = yb
			q["foot"] = yb - (0.8 if k == 0 else 0.0)
			q["h"] = th * 0.62
			q["roof"] = "pyramid" if k == nt - 1 else "hip"
			q["pitch"] = 24.0
			q["eave_m"] = 0.75 + 0.22 * float(nt - k)
			q["camber"] = -0.2
			q["ridge_along_w"] = true
			if k < nt - 1:
				q["hip_ratio"] = 1.0
			if not q.has("plinth_color"):
				q["plinth_color"] = plinth_col.to_html(false)
			_house(st, q, true, lm_id)
			top_y = yb + th * 0.62 + float(q["w"]) * 0.5 * tan(deg_to_rad(24.0))
			yb += th
		_emit_prism(st, P, 0.0, 0.0, 0.11, 0.11, top_y - 0.2, top_y + 1.0, vcol(roof_col.darkened(0.2), 2))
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
		_emit_prism(st, P, 0.0, 0.0, w * 0.32, d * 0.32, y_base + float(p.h) * 0.16, y_open_top - 0.18, op_col)
		_emit_prism(st, P, 0.0, 0.0, w * 1.08, d * 1.08, y_open_top, y1, vcol(wall_col.darkened(0.06), 1))
		var cap_h := w * 1.25
		if str(p.roof) == "octagon_lantern":
			# open octagonal lantern / iron campanile: 8 slender posts on a ring, a top band, octagonal cap and finial
			var rr := minf(w, d) * 0.62
			var lh := cap_h * 0.55
			var post := maxf(rr * 0.06, 0.06)
			var lcol := vcol(Color(str(p.get("lantern_color", "#4a4440"))), 1)
			_emit_prism(st, P, 0.0, 0.0, rr * 1.08, rr * 1.08, y1, y1 + 0.18, vcol(wall_col.darkened(0.04), 1))
			var ring_lo := []
			var ring_hi := []
			for k in 8:
				var a8 := TAU * float(k) / 8.0 + PI / 8.0
				_emit_prism(st, P, cos(a8) * rr, sin(a8) * rr, post, post, y1 + 0.18, y1 + lh, lcol)
				ring_lo.append(P.call(cos(a8) * rr * 1.04, y1 + lh, sin(a8) * rr * 1.04))
				ring_hi.append(P.call(cos(a8) * rr * 1.04, y1 + lh + 0.22, sin(a8) * rr * 1.04))
			var apex8: Vector3 = P.call(0, y1 + cap_h, 0)
			for k in 8:
				var k1 := (k + 1) % 8
				quad(st, ring_lo[k], ring_lo[k1], ring_hi[k1], ring_hi[k], lcol)
				tri(st, ring_hi[k], ring_hi[k1], apex8, vcol(roof_col.darkened(0.05 * float(k % 2)), 2))
			_emit_prism(st, P, 0.0, 0.0, post * 0.8, post * 0.8, y1 + cap_h, y1 + cap_h + 0.9, lcol)
		elif str(p.roof) == "lantern":
			_emit_prism(st, P, 0.0, 0.0, w * 0.44, d * 0.44, y1, y1 + cap_h * 0.42, vcol(wall_col.lightened(0.04), 1))
			var apex: Vector3 = P.call(0, y1 + cap_h, 0)
			var lc := [P.call(-w * 0.58, y1 + cap_h * 0.42, -d * 0.58), P.call(w * 0.58, y1 + cap_h * 0.42, -d * 0.58),
				P.call(w * 0.58, y1 + cap_h * 0.42, d * 0.58), P.call(-w * 0.58, y1 + cap_h * 0.42, d * 0.58)]
			for i in 4:
				tri(st, lc[i], lc[(i + 1) % 4], apex, vcol(roof_col.darkened(0.06 * (i % 2)), 2))
		else:
			var apex: Vector3 = P.call(0, y1 + cap_h, 0)
			var lc := [P.call(-w * 1.10, y1, -d * 1.10), P.call(w * 1.10, y1, -d * 1.10), P.call(w * 1.10, y1, d * 1.10), P.call(-w * 1.10, y1, d * 1.10)]
			for i in 4:
				tri(st, lc[i], lc[(i + 1) % 4], apex, vcol(roof_col, 2))
		_add_box_collider(c, basis, float(p.w), float(p.h), float(p.d), y_base, lm_id)
		return

	if shape == "stepped_gable":
		# stepped multi-gable main volume: n gabled blocks side by side along the width, each a step taller,
		# gable ends facing front / back (reads as stacked gables instead of one long low box)
		var ns := clampi(int(p.get("steps", 3)), 2, 4)
		var drop := clampf(float(p.get("step_drop", 0.14)), 0.04, 0.3)
		var sdir := 1.0 if float(p.get("step_dir", 1.0)) >= 0.0 else -1.0
		var wseg := float(p.w) / float(ns)
		for k in ns:
			var q := p.duplicate()
			var lx := (-float(p.w) * 0.5 + wseg * (float(k) + 0.5)) * sdir
			var cc := c + basis * Vector3(lx, 0, 0)
			var rank := float(ns - 1 - k)          # 0 = tallest block (at the +w end when step_dir >= 0)
			q["c"] = [cc.x, cc.z]
			q["w"] = wseg * 1.01
			q["h"] = float(p.h) * (1.0 - drop * rank)
			q["d"] = float(p.d) * (1.0 - 0.07 * rank)
			q["roof"] = "gable"
			q["ridge_along_w"] = false
			if not q.has("plinth_color"):
				q["plinth_color"] = plinth_col.to_html(false)
			_house(st, q, true, lm_id)
		return

	if shape == "arcade":
		_emit_prism(st, P, 0.0, -d * 0.25, w, d * 0.72, y_base, y1, op_col)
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
			var bx := -w + 0.38 + (2.0 * w - 0.76) * (float(bi) / float(n_but))
			_emit_prism(st, P, bx, d + 0.32, 0.36, 0.34, y_base - 0.4, y1 - 0.15, vcol(wall_col.lightened(0.03), 1))
			if bi < n_but:
				var mid_x := (bx + (-w + 0.38 + (2.0 * w - 0.76) * (float(bi + 1) / float(n_but)))) * 0.5
				var hw_w := minf(0.42, (w / float(n_but)) * 0.32)
				var wy0 := y_base + float(p.h) * 0.44
				var wy1 := wy0 + minf(1.45, float(p.h) * 0.28)
				if wy1 < y1 - 0.45:
					quad(st, P.call(mid_x + hw_w, wy0, d + 0.04), P.call(mid_x - hw_w, wy0, d + 0.04), P.call(mid_x - hw_w, wy1, d + 0.04), P.call(mid_x + hw_w, wy1, d + 0.04), op_col)

	if bool(p.get("arch_door", false)):
		var dw := minf(1.05, w * 0.26)
		var dh := minf(2.75, float(p.h) * 0.40)
		var dx := -w * 0.28
		quad(st, P.call(dx + dw, y_base, d + 0.04), P.call(dx - dw, y_base, d + 0.04), P.call(dx - dw, y_base + dh, d + 0.04), P.call(dx + dw, y_base + dh, d + 0.04), op_col)

	var n_win := int(p.get("windows", 0))
	if n_win > 0 and n_but == 0:
		for wi in n_win:
			var wx := -w + (2.0 * w) * ((float(wi) + 0.5) / float(n_win))
			var wy0 := y_base + float(p.h) * 0.52
			quad(st, P.call(wx + 0.38, wy0, d + 0.04), P.call(wx - 0.38, wy0, d + 0.04), P.call(wx - 0.38, wy0 + 1.18, d + 0.04), P.call(wx + 0.38, wy0 + 1.18, d + 0.04), op_col)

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
	export_cols.append({"name": tag + "_col", "box": [c, basis, w, h, d, y_base]})

func _oquad(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, d: Vector3, outward: Vector3, color: Color) -> void:
	# quad whose face points along `outward` (same winding convention as the house walls: cross = -outward)
	if (b - a).cross(c - a).dot(outward) > 0.0:
		quad(st, d, c, b, a, color)
	else:
		quad(st, a, b, c, d, color)

func _facade(st: SurfaceTool, a: Vector3, e: Vector3, out_n: Vector3, ybot: float, ytop: float, holes: Array,
		wall_c: Color, stone_c: Color, socle_top: float, depth: float, frame: String, open_c: Color) -> void:
	# One wall face with real openings: the wall is cut around every hole (holes = [t0, t1, y0, y1, is_window] in metres
	# along a->e), each hole gets a dark back face `depth` inside, lit jambs / head / sill reveals, and a frame or a sill.
	var seg := Vector3(e.x - a.x, 0.0, e.z - a.z)
	var L := seg.length()
	if L < 0.05 or ytop - ybot < 0.05:
		return
	var dir := seg / L
	var Pt := func(t: float, y: float) -> Vector3: return Vector3(a.x + dir.x * t, y, a.z + dir.z * t)
	var hs := []
	for h in holes:
		var t0 := clampf(float(h[0]), 0.12, L - 0.12)
		var t1 := clampf(float(h[1]), 0.12, L - 0.12)
		var y0 := clampf(float(h[2]), ybot, ytop - 0.1)
		var y1 := clampf(float(h[3]), ybot, ytop - 0.1)
		if t1 - t0 > 0.15 and y1 - y0 > 0.2:
			hs.append([t0, t1, y0, y1, bool(h[4]) if h.size() > 4 else true])
	hs.sort_custom(func(p, q): return float(p[0]) < float(q[0]))
	var ys := [ybot, ytop]
	if socle_top > ybot + 0.02 and socle_top < ytop - 0.02:
		ys.append(socle_top)
	for h in hs:
		ys.append(float(h[2])); ys.append(float(h[3]))
	ys.sort()
	var yu := []
	for y in ys:
		if yu.is_empty() or float(y) - float(yu[-1]) > 0.004:
			yu.append(float(y))
	var wall_v := vcol(wall_c, 1)
	var stone_v := vcol(stone_c, 5)
	for bi in yu.size() - 1:
		var ya: float = yu[bi]
		var yb: float = yu[bi + 1]
		var cv := stone_v if yb <= socle_top + 0.005 else wall_v
		var t := 0.0
		for h in hs:
			if float(h[2]) <= ya + 0.003 and float(h[3]) >= yb - 0.003:
				if float(h[0]) > t:
					quad(st, Pt.call(t, ya), Pt.call(float(h[0]), ya), Pt.call(float(h[0]), yb), Pt.call(t, yb), cv)
				t = maxf(t, float(h[1]))
		if t < L:
			quad(st, Pt.call(t, ya), Pt.call(L, ya), Pt.call(L, yb), Pt.call(t, yb), cv)
	var inn := -out_n * depth
	var jamb_c := vcol(wall_c.darkened(0.10), 1)
	var head_c := vcol(wall_c.darkened(0.22), 1)
	var sill_c := vcol(wall_c.lightened(0.05), 1)
	var frame_c := vcol(wall_c.lightened(0.12), 1)
	for h in hs:
		var t0: float = h[0]
		var t1: float = h[1]
		var y0: float = h[2]
		var y1: float = h[3]
		var w00: Vector3 = Pt.call(t0, y0)
		var w10: Vector3 = Pt.call(t1, y0)
		var w11: Vector3 = Pt.call(t1, y1)
		var w01: Vector3 = Pt.call(t0, y1)
		if depth < 0.01:
			var o := out_n * 0.035
			quad(st, w00 + o, w10 + o, w11 + o, w01 + o, vcol(open_c, 1))
			continue
		_oquad(st, w00 + inn, w10 + inn, w11 + inn, w01 + inn, out_n, vcol(open_c, 1))
		_oquad(st, w00, w00 + inn, w01 + inn, w01, dir, jamb_c)
		_oquad(st, w10, w10 + inn, w11 + inn, w11, -dir, jamb_c)
		_oquad(st, w01, w11, w11 + inn, w01 + inn, Vector3.DOWN, head_c)
		_oquad(st, w00, w10, w10 + inn, w00 + inn, Vector3.UP, sill_c)
		var pr := out_n * 0.03
		if frame == "frame":
			var fw := 0.09
			for strip in [[w00 - dir * fw, w00, w01, w01 - dir * fw], [w10, w10 + dir * fw, w11 + dir * fw, w11],
					[w01 - dir * fw, w11 + dir * fw, w11 + dir * fw + Vector3(0, fw, 0), w01 - dir * fw + Vector3(0, fw, 0)],
					[w00 - dir * fw - Vector3(0, fw, 0), w10 + dir * fw - Vector3(0, fw, 0), w10 + dir * fw, w00 - dir * fw]]:
				_oquad(st, strip[0] + pr, strip[1] + pr, strip[2] + pr, strip[3] + pr, out_n, frame_c)
		if bool(h[4]) and (frame == "sill" or frame == "frame") and y0 > ybot + 0.3:
			# projecting sill slab: a 6 cm ledge that throws a short shadow line under the window
			var s0 := w00 - dir * 0.08 - Vector3(0, 0.07, 0)
			var s1 := w10 + dir * 0.08 - Vector3(0, 0.07, 0)
			var o2 := out_n * 0.10
			_oquad(st, s0 + Vector3(0, 0.07, 0), s1 + Vector3(0, 0.07, 0), s1 + Vector3(0, 0.07, 0) + o2, s0 + Vector3(0, 0.07, 0) + o2, Vector3.UP, sill_c)
			_oquad(st, s0 + o2, s1 + o2, s1 + o2 + Vector3(0, 0.07, 0), s0 + o2 + Vector3(0, 0.07, 0), out_n, sill_c)
			_oquad(st, s0, s1, s1 + o2, s0 + o2, Vector3.DOWN, head_c)

func _house(st: SurfaceTool, b: Dictionary, landmark: bool, tag: String, hull: SurfaceTool = null) -> void:
	var c := Vector3(b.c[0], 0, b.c[1])
	var yaw := float(b.yaw)
	var w := float(b.w) * 0.5
	var d := float(b.d) * 0.5
	var y0 := float(b.foot)
	var y_base := float(b.base)
	var y1 := y_base + float(b.h)
	var basis := Basis(Vector3.UP, -yaw)
	var P := func(x: float, y: float, z: float) -> Vector3: return c + basis * Vector3(x, 0, z) + Vector3(0, y, 0)
	var wall := jitter(Color(str(b.wall)), 0.024 if not landmark else 0.0)
	var roofc := _roof_jitter(Color(str(b.roof_color)), float(b.get("roof_jitter", 0.06)) if not landmark else 0.0)
	var plinth_c := Color(str(b.get("plinth_color", col("retaining_wall", "#9e8d68").to_html(false))))
	var open_base := Color("#4a4138").lerp(wall.darkened(0.30), 0.32)
	var win_col := vcol(open_base, 1)
	var door_col := vcol(open_base.darkened(0.06), 1)
	var front_face := int(b.get("front_face", 0))
	var g_iface := str(b.get("ground_interface", "wall"))
	var has_plinth := (y_base - y0) > 0.4
	var wall_bot := y_base if has_plinth else y0
	var corners := [P.call(-w, 0, -d), P.call(w, 0, -d), P.call(w, 0, d), P.call(-w, 0, d)]
	var kit := b.has("opening_depth_m") and not landmark
	if kit:
		# building kit: downhill stone plinth (auto) + socle course, recessed openings with reveals and sills / frames
		var socle_top := y_base + (float(b.get("plinth_h_m", 0.4)) if str(b.get("plinth", "auto")) == "auto" else 0.0)
		var depth := clampf(float(b.get("opening_depth_m", 0.18)), 0.0, 0.25)
		var frame := str(b.get("opening_frame", "sill"))
		var stone := plinth_c.lerp(wall, 0.25)
		for i in 4:
			var a: Vector3 = corners[i]
			var e: Vector3 = corners[(i + 1) % 4]
			var shade := wall.darkened(0.045 * (i % 2))
			var seg_v := Vector3(e.x - a.x, 0, e.z - a.z)
			var length := seg_v.length()
			var seg_dir := seg_v / maxf(length, 0.01)
			var out_n := seg_dir.cross(Vector3.UP) * -1.0
			if has_plinth:
				# below the floor line the whole drop to the downhill ground is rough stone (no floating houses)
				var pc := vcol(stone.darkened(0.05 + 0.04 * (i % 2)), 5)
				quad(st, Vector3(a.x, y0, a.z), Vector3(e.x, y0, e.z), Vector3(e.x, y_base, e.z), Vector3(a.x, y_base, a.z), pc)
				var ledge := out_n * 0.07
				_oquad(st, Vector3(a.x, socle_top, a.z) + ledge, Vector3(e.x, socle_top, e.z) + ledge, Vector3(e.x, socle_top, e.z), Vector3(a.x, socle_top, a.z), Vector3.UP, vcol(stone.lightened(0.06), 5))
			var holes := []
			if float(b.h) >= 2.3:
				var nwin := clampi(int(length / 2.9), 1, 4)
				var win_hw := minf(0.36, length * 0.15)
				var win_h := win_hw * 3.0
				if i == front_face:
					if g_iface == "arcade":
						var na := maxi(2, int(length / 2.6))
						var ah := minf(2.5, float(b.h) * 0.84)
						for ai in na:
							holes.append([length * (float(ai) + 0.18) / float(na), length * (float(ai) + 0.82) / float(na), y_base, y_base + ah, false])
					else:
						var dh_d := minf(2.05, float(b.h) * 0.75)
						holes.append([length * 0.5 - 0.48, length * 0.5 + 0.48, y_base, y_base + dh_d, false])
						if g_iface == "eave":
							var eh0 := minf(2.58, float(b.h) * 0.90)
							var ev0 := a + out_n * 0.92
							var ev1 := e + out_n * 0.92
							quad(st, Vector3(a.x, y_base + eh0, a.z), Vector3(e.x, y_base + eh0, e.z), Vector3(ev1.x, y_base + eh0 - 0.34, ev1.z), Vector3(ev0.x, y_base + eh0 - 0.34, ev0.z), vcol(roofc.darkened(0.05), 2))
							if length >= 3.8:
								for s_lat in [-1.0, 1.0]:
									var lc_t := length * (0.5 + float(s_lat) * 0.28)
									holes.append([lc_t - 0.42, lc_t + 0.42, y_base + 0.72, y_base + 1.82, true])
				for k in nwin:
					var tc := length * (float(k) + 0.5) / float(nwin)
					var fl := y_base + (3.35 if i == front_face else 1.55)
					while fl + win_h < y1 - 0.32:
						if i != front_face or fl > y_base + 2.3:
							holes.append([tc - win_hw, tc + win_hw, fl, fl + win_h, true])
						fl += 2.85
			_facade(st, a, e, out_n, wall_bot, y1, holes, shade, stone, socle_top, depth, frame, open_base)
	else:
		for i in 4:
			var a: Vector3 = corners[i]
			var e: Vector3 = corners[(i + 1) % 4]
			var shade := wall.darkened(0.045 * (i % 2))
			if has_plinth:
				var pc := vcol(plinth_c.darkened(0.04 * (i % 2)), 5)
				quad(st, Vector3(a.x, y0, a.z), Vector3(e.x, y0, e.z), Vector3(e.x, y_base, e.z), Vector3(a.x, y_base, a.z), pc)
			quad(st, Vector3(a.x, wall_bot, a.z), Vector3(e.x, wall_bot, e.z), Vector3(e.x, y1, e.z), Vector3(a.x, y1, a.z), vcol(shade, 1))
			if not landmark and float(b.h) >= 2.3:
				var seg_v := Vector3(e.x - a.x, 0, e.z - a.z)
				var length := seg_v.length()
				var seg_dir := seg_v / maxf(length, 0.01)
				var nwin := clampi(int(length / 2.65), 1, 4)
				var out_n := seg_dir.cross(Vector3.UP) * -1.0
				var out := out_n * 0.035
				if i == front_face:
					if g_iface == "arcade":
						var na := maxi(2, int(length / 2.6))
						var ah := minf(2.5, float(b.h) * 0.84)
						for ai in na:
							var at0 := (float(ai) + 0.18) / float(na)
							var at1 := (float(ai) + 0.82) / float(na)
							var ap0 := a.lerp(e, at0) + out
							var ap1 := a.lerp(e, at1) + out
							quad(st, Vector3(ap0.x, y_base, ap0.z), Vector3(ap1.x, y_base, ap1.z), Vector3(ap1.x, y_base + ah, ap1.z), Vector3(ap0.x, y_base + ah, ap0.z), door_col)
					else:
						var mid_d := a.lerp(e, 0.5) + out
						var dp0 := mid_d - seg_dir * 0.48
						var dp1 := mid_d + seg_dir * 0.48
						var dh_d := minf(2.05, float(b.h) * 0.75)
						quad(st, Vector3(dp0.x, y_base, dp0.z), Vector3(dp1.x, y_base, dp1.z), Vector3(dp1.x, y_base + dh_d, dp1.z), Vector3(dp0.x, y_base + dh_d, dp0.z), door_col)
						if g_iface == "eave":
							var eh0 := minf(2.58, float(b.h) * 0.90)
							var ev0 := a + out_n * 0.92
							var ev1 := e + out_n * 0.92
							quad(st, Vector3(a.x, y_base + eh0, a.z), Vector3(e.x, y_base + eh0, e.z), Vector3(ev1.x, y_base + eh0 - 0.34, ev1.z), Vector3(ev0.x, y_base + eh0 - 0.34, ev0.z), vcol(roofc.darkened(0.05), 2))
							if length >= 3.8:
								for s_lat in [-1.0, 1.0]:
									var lc_w := a.lerp(e, 0.5 + float(s_lat) * 0.28) + out
									var lw0 := lc_w - seg_dir * 0.42
									var lw1 := lc_w + seg_dir * 0.42
									quad(st, Vector3(lw0.x, y_base + 0.72, lw0.z), Vector3(lw1.x, y_base + 0.72, lw1.z), Vector3(lw1.x, y_base + 1.82, lw1.z), Vector3(lw0.x, y_base + 1.82, lw0.z), win_col)
				# Vertical 1.5:1 proportion upper windows (0.72m wide x 1.10m tall)
				var win_hw := minf(0.36, length * 0.16)
				var win_h := win_hw * 3.0
				for k in nwin:
					var tc := (float(k) + 0.5) / float(nwin)
					var wc_pt := a.lerp(e, tc) + out
					var p0 := wc_pt - seg_dir * win_hw
					var p1 := wc_pt + seg_dir * win_hw
					var fl := y_base + (3.35 if i == front_face else 1.55)
					while fl + win_h < y1 - 0.32:
						quad(st, Vector3(p0.x, fl, p0.z), Vector3(p1.x, fl, p1.z), Vector3(p1.x, fl + win_h, p1.z), Vector3(p0.x, fl + win_h, p0.z), win_col)
						fl += 2.85
	_add_box_collider(c, basis, float(b.w), y1 - y0, float(b.d), y0, tag)
	if hull != null:
		_house_hull(hull, P, w, d, y0, y1, b)

	var pitch_deg := float(b.pitch)
	var pitch := deg_to_rad(pitch_deg)
	var roof := str(b.roof)
	var roof_thick := clampf(float(b.h) * (0.11 if pitch_deg >= 42.0 else 0.08), 0.18, 0.34)
	if b.has("shell_thickness_m"):
		roof_thick = clampf(float(b.shell_thickness_m), 0.18, 0.55)
	var camber := clampf(float(b.get("camber", 0.0)), -0.35, 0.35)
	var fascia_c := vcol(roofc.darkened(0.11), 2)
	var soffit_c := vcol(roofc.darkened(0.16), 2)
	if roof == "flat":
		quad(st, corners[0] + Vector3(0, y1, 0), corners[1] + Vector3(0, y1, 0), corners[2] + Vector3(0, y1, 0), corners[3] + Vector3(0, y1, 0), vcol(roofc, 2))
		return
	var ov := float(b.get("eave_m", 0.45))
	if roof == "pyramid":
		var apex: Vector3 = P.call(0, y1 + w * tan(pitch) + roof_thick, 0)
		var ec := [P.call(-w - ov, y1, -d - ov), P.call(w + ov, y1, -d - ov), P.call(w + ov, y1, d + ov), P.call(-w - ov, y1, d + ov)]
		for i in 4:
			var a_b: Vector3 = ec[i]
			var e_b: Vector3 = ec[(i + 1) % 4]
			var a_t := a_b + Vector3(0, roof_thick, 0)
			var e_t := e_b + Vector3(0, roof_thick, 0)
			tri(st, a_t, e_t, apex, vcol(roofc.darkened(0.06 * (i % 2)), 2))
			quad(st, a_b, e_b, e_t, a_t, fascia_c)
		quad(st, ec[3], ec[2], ec[1], ec[0], soffit_c)
		return
	var along_w := bool(b.ridge_along_w)
	var half_span := d if along_w else w
	var rise := half_span * tan(pitch)

	if not landmark and bool(b.get("chimney", false)):
		_emit_prism(st, P, w * 0.42, -d * 0.22, 0.28, 0.28, y1, y1 + rise + 0.85, vcol(wall.darkened(0.05), 1))

	if roof == "mono":
		var hi := y1 + rise * 2.0
		var m_ov := maxf(ov, 0.45)
		if along_w:
			var b0: Vector3 = P.call(-w - m_ov, y1 - 0.14, d + m_ov)
			var b1: Vector3 = P.call(w + m_ov, y1 - 0.14, d + m_ov)
			var b2: Vector3 = P.call(w + m_ov, hi, -d - m_ov * 0.35)
			var b3: Vector3 = P.call(-w - m_ov, hi, -d - m_ov * 0.35)
			var up_t := Vector3(0, roof_thick, 0)
			quad(st, b0 + up_t, b1 + up_t, b2 + up_t, b3 + up_t, vcol(roofc, 2))
			quad(st, b3, b2, b1, b0, soffit_c)
			for seg in [[b0, b1], [b1, b2], [b2, b3], [b3, b0]]:
				quad(st, seg[0], seg[1], seg[1] + up_t, seg[0] + up_t, fascia_c)
			tri(st, P.call(-w, y1, d), P.call(-w, y1, -d), P.call(-w, hi, -d), vcol(wall, 1))
			tri(st, P.call(w, y1, -d), P.call(w, y1, d), P.call(w, hi, -d), vcol(wall, 1))
			quad(st, P.call(-w, y1, -d), P.call(w, y1, -d), P.call(w, hi, -d), P.call(-w, hi, -d), vcol(wall.darkened(0.06), 1))
		else:
			var b0: Vector3 = P.call(-w - m_ov, y1 - 0.14, -d - m_ov)
			var b1: Vector3 = P.call(-w - m_ov, y1 - 0.14, d + m_ov)
			var b2: Vector3 = P.call(w + m_ov * 0.35, hi, d + m_ov)
			var b3: Vector3 = P.call(w + m_ov * 0.35, hi, -d - m_ov)
			var up_t := Vector3(0, roof_thick, 0)
			quad(st, b0 + up_t, b1 + up_t, b2 + up_t, b3 + up_t, vcol(roofc, 2))
			quad(st, b3, b2, b1, b0, soffit_c)
			for seg in [[b0, b1], [b1, b2], [b2, b3], [b3, b0]]:
				quad(st, seg[0], seg[1], seg[1] + up_t, seg[0] + up_t, fascia_c)
			tri(st, P.call(-w, y1, -d), P.call(w, y1, -d), P.call(w, hi, -d), vcol(wall, 1))
			tri(st, P.call(w, y1, d), P.call(-w, y1, d), P.call(w, hi, d), vcol(wall, 1))
			quad(st, P.call(w, y1, -d), P.call(w, y1, d), P.call(w, hi, d), P.call(w, hi, -d), vcol(wall.darkened(0.06), 1))
		return

	var hip := 0.0 if roof == "gable" else minf(half_span, (w if along_w else d) * 0.82)
	if b.has("hip_ratio"):
		var hr := clampf(float(b.hip_ratio), 0.0, 1.0)
		roof = "gable" if hr < 0.03 else "hip"
		hip = hr * minf(half_span, (w if along_w else d) * 0.82)
	var cam_h := camber * rise
	var up_rt := Vector3(0, roof_thick, 0)
	var y_eave := y1 - 0.18
	if along_w:
		var r_end := (w + ov * 0.72) if roof == "gable" else maxf(0.25, w - hip)
		var r0_b: Vector3 = P.call(-r_end, y1 + rise, 0)
		var r1_b: Vector3 = P.call(r_end, y1 + rise, 0)
		var e_nw: Vector3 = P.call(-w - ov, y_eave, -d - ov)
		var e_ne: Vector3 = P.call(w + ov, y_eave, -d - ov)
		var e_se: Vector3 = P.call(w + ov, y_eave, d + ov)
		var e_sw: Vector3 = P.call(-w - ov, y_eave, d + ov)
		# Upper pitched roof surfaces + underside soffits + thickened eave/verge fascia
		_roof_quad(st, e_nw + up_rt, e_ne + up_rt, r1_b + up_rt, r0_b + up_rt, vcol(roofc.darkened(0.05), 2), cam_h)
		_roof_quad(st, e_se + up_rt, e_sw + up_rt, r0_b + up_rt, r1_b + up_rt, vcol(roofc, 2), cam_h)
		quad(st, r0_b, r1_b, e_ne, e_nw, soffit_c)
		quad(st, r1_b, r0_b, e_sw, e_se, soffit_c)
		quad(st, e_nw, e_ne, e_ne + up_rt, e_nw + up_rt, fascia_c)
		quad(st, e_se, e_sw, e_sw + up_rt, e_se + up_rt, fascia_c)
		if roof == "gable":
			tri(st, P.call(-w, y_eave, d), P.call(-w, y_eave, -d), P.call(-w, y1 + rise, 0), vcol(wall, 1))
			tri(st, P.call(w, y_eave, -d), P.call(w, y_eave, d), P.call(w, y1 + rise, 0), vcol(wall, 1))
			for seg in [[e_sw, r0_b], [r0_b, e_nw], [e_ne, r1_b], [r1_b, e_se]]:
				quad(st, seg[0], seg[1], seg[1] + up_rt, seg[0] + up_rt, fascia_c)
		else:
			_roof_tri(st, e_sw + up_rt, e_nw + up_rt, r0_b + up_rt, vcol(roofc.darkened(0.04), 2), cam_h)
			_roof_tri(st, e_ne + up_rt, e_se + up_rt, r1_b + up_rt, vcol(roofc.darkened(0.04), 2), cam_h)
			tri(st, r0_b, e_nw, e_sw, soffit_c)
			tri(st, r1_b, e_se, e_ne, soffit_c)
			quad(st, e_sw, e_nw, e_nw + up_rt, e_sw + up_rt, fascia_c)
			quad(st, e_ne, e_se, e_se + up_rt, e_ne + up_rt, fascia_c)
	else:
		var r_end := (d + ov * 0.72) if roof == "gable" else maxf(0.25, d - hip)
		var r0_b: Vector3 = P.call(0, y1 + rise, -r_end)
		var r1_b: Vector3 = P.call(0, y1 + rise, r_end)
		var e_nw: Vector3 = P.call(-w - ov, y_eave, -d - ov)
		var e_ne: Vector3 = P.call(w + ov, y_eave, -d - ov)
		var e_se: Vector3 = P.call(w + ov, y_eave, d + ov)
		var e_sw: Vector3 = P.call(-w - ov, y_eave, d + ov)
		_roof_quad(st, e_sw + up_rt, e_nw + up_rt, r0_b + up_rt, r1_b + up_rt, vcol(roofc, 2), cam_h)
		_roof_quad(st, e_ne + up_rt, e_se + up_rt, r1_b + up_rt, r0_b + up_rt, vcol(roofc.darkened(0.06), 2), cam_h)
		quad(st, r1_b, r0_b, e_nw, e_sw, soffit_c)
		quad(st, r0_b, r1_b, e_se, e_ne, soffit_c)
		quad(st, e_sw, e_nw, e_nw + up_rt, e_sw + up_rt, fascia_c)
		quad(st, e_ne, e_se, e_se + up_rt, e_ne + up_rt, fascia_c)
		if roof == "gable":
			tri(st, P.call(-w, y_eave, -d), P.call(w, y_eave, -d), P.call(0, y1 + rise, -d), vcol(wall, 1))
			tri(st, P.call(w, y_eave, d), P.call(-w, y_eave, d), P.call(0, y1 + rise, d), vcol(wall, 1))
			for seg in [[e_nw, r0_b], [r0_b, e_ne], [e_se, r1_b], [r1_b, e_sw]]:
				quad(st, seg[0], seg[1], seg[1] + up_rt, seg[0] + up_rt, fascia_c)
		else:
			_roof_tri(st, e_nw + up_rt, e_ne + up_rt, r0_b + up_rt, vcol(roofc.darkened(0.04), 2), cam_h)
			_roof_tri(st, e_se + up_rt, e_sw + up_rt, r1_b + up_rt, vcol(roofc.darkened(0.04), 2), cam_h)
			tri(st, r0_b, e_ne, e_nw, soffit_c)
			tri(st, r1_b, e_sw, e_se, soffit_c)
			quad(st, e_nw, e_ne, e_ne + up_rt, e_nw + up_rt, fascia_c)
			quad(st, e_se, e_sw, e_sw + up_rt, e_se + up_rt, fascia_c)

func _house_hull(hull: SurfaceTool, P: Callable, w: float, d: float, y0: float, y1: float, b: Dictionary) -> void:
	# crisp silhouette hull for the ink pass: wall box + roof planes without overhang details
	var white := Color.WHITE
	_emit_prism(hull, P, 0.0, 0.0, w, d, y0, y1, white)
	var roof := str(b.roof)
	if roof == "flat":
		return
	var pitch := deg_to_rad(float(b.pitch))
	var ov := float(b.get("eave_m", 0.45))
	if roof == "pyramid":
		var ap: Vector3 = P.call(0, y1 + w * tan(pitch), 0)
		var ec := [P.call(-w - ov, y1, -d - ov), P.call(w + ov, y1, -d - ov), P.call(w + ov, y1, d + ov), P.call(-w - ov, y1, d + ov)]
		for i in 4:
			tri(hull, ec[i], ec[(i + 1) % 4], ap, white)
		return
	var along_w := bool(b.ridge_along_w)
	var half := d if along_w else w
	var rise := half * tan(pitch) * (2.0 if roof == "mono" else 1.0)
	var hip := 0.0
	if roof == "hip":
		hip = minf(half, (w if along_w else d) * 0.82)
	if b.has("hip_ratio"):
		hip = clampf(float(b.hip_ratio), 0.0, 1.0) * minf(half, (w if along_w else d) * 0.82)
	var e := [P.call(-w - ov, y1, -d - ov), P.call(w + ov, y1, -d - ov), P.call(w + ov, y1, d + ov), P.call(-w - ov, y1, d + ov)]
	if along_w:
		var r_end := maxf(0.25, w + ov - hip)
		var r0: Vector3 = P.call(-r_end, y1 + rise, 0)
		var r1: Vector3 = P.call(r_end, y1 + rise, 0)
		quad(hull, e[0], e[1], r1, r0, white)
		quad(hull, e[2], e[3], r0, r1, white)
		tri(hull, e[3], e[0], r0, white)
		tri(hull, e[1], e[2], r1, white)
	else:
		var r_end2 := maxf(0.25, d + ov - hip)
		var q0: Vector3 = P.call(0, y1 + rise, -r_end2)
		var q1: Vector3 = P.call(0, y1 + rise, r_end2)
		quad(hull, e[3], e[0], q0, q1, white)
		quad(hull, e[1], e[2], q1, q0, white)
		tri(hull, e[0], e[1], q0, white)
		tri(hull, e[2], e[3], q1, white)

func _roof_jitter(c: Color, amt: float) -> Color:
	# per-roof value (+-amt) and slight hue drift so a row of roofs never reads as one plastic sheet
	if amt <= 0.0: return c
	var hh := fposmod(c.h + randf_range(-amt, amt) * 0.12, 1.0)
	return Color.from_hsv(hh, clampf(c.s * (1.0 + randf_range(-amt, amt) * 0.6), 0.0, 1.0), clampf(c.v * (1.0 + randf_range(-amt, amt)), 0.0, 1.0))

func _roof_quad(st: SurfaceTool, ea: Vector3, eb: Vector3, rb: Vector3, ra: Vector3, color: Color, cam_h: float) -> void:
	# eave edge (ea, eb) -> ridge edge (ra, rb); camber > 0 bulges (thick rounded shell), < 0 sags (concave curve)
	if absf(cam_h) < 0.02:
		quad(st, ea, eb, rb, ra, color)
		return
	var n := 4
	for i in n:
		var t0 := float(i) / n
		var t1 := float(i + 1) / n
		var o0 := Vector3(0, cam_h * sin(PI * t0), 0)
		var o1 := Vector3(0, cam_h * sin(PI * t1), 0)
		quad(st, ea.lerp(ra, t0) + o0, eb.lerp(rb, t0) + o0, eb.lerp(rb, t1) + o1, ea.lerp(ra, t1) + o1, color.darkened(0.015 * (n - 1 - i)))

func _roof_tri(st: SurfaceTool, ea: Vector3, eb: Vector3, apex: Vector3, color: Color, cam_h: float) -> void:
	if absf(cam_h) < 0.02:
		tri(st, ea, eb, apex, color)
		return
	var n := 4
	for i in n:
		var t0 := float(i) / n
		var t1 := float(i + 1) / n
		var o0 := Vector3(0, cam_h * sin(PI * t0), 0)
		var o1 := Vector3(0, cam_h * sin(PI * t1), 0)
		var a0 := ea.lerp(apex, t0) + o0
		var b0 := eb.lerp(apex, t0) + o0
		if i == n - 1:
			tri(st, a0, b0, apex, color)
		else:
			quad(st, a0, b0, eb.lerp(apex, t1) + o1, ea.lerp(apex, t1) + o1, color)

# ---------------- generic clustered crown (aspect_wh, droop, trunk_exposure, clump_count) ----------------
func _clustered_crown(st: SurfaceTool, base: Vector3, h: float, c: Color, bark: Color, cr: Dictionary) -> void:
	var aspect := clampf(float(cr.get("aspect_wh", 0.9)), 0.2, 3.0)
	var droop := clampf(float(cr.get("droop", 0.0)), 0.0, 1.0)
	var expo := clampf(float(cr.get("trunk_exposure", 0.35)), 0.05, 0.85)
	var n := clampi(int(cr.get("clump_count", 5)), 3, 9)
	var trunk_h := h * expo
	var ch := h - trunk_h
	var cw := ch * aspect
	var lean := Vector2(randf_range(-0.04, 0.04), randf_range(-0.04, 0.04)) * h
	var top := base + Vector3(lean.x, h, lean.y)
	var fork := base + Vector3(lean.x * 0.7, trunk_h, lean.y * 0.7)
	var r_tr := clampf(h * 0.018, 0.10, 0.34)
	_emit_limb(st, base, base.lerp(fork, 0.55), r_tr, r_tr * 0.82, bark)
	_emit_limb(st, base.lerp(fork, 0.55), fork, r_tr * 0.82, r_tr * 0.62, bark)
	if bool(cr.get("base_tuft", true)):
		# low scrub at the trunk foot: the trunk grows out of ground cover instead of standing as a bare pole
		var tr_r := clampf(h * 0.10, 0.45, 1.0)
		_add_sph_clump(st, base + Vector3(0, tr_r * 0.28, 0), tr_r, tr_r * 0.55, tr_r * 0.9, c.darkened(0.04).lerp(col("hill", "#7f8f5c"), 0.3))
	# clumps: eccentric, overlapping, flattened for wide crowns, elongated for narrow ones
	var rx := cw * (0.30 if n <= 5 else 0.26)
	var ry := clampf(rx / aspect, ch * 0.10, ch * 0.42)
	var rmax := maxf(cw * 0.5 - rx * 0.55, 0.0)
	var phase := randf() * TAU
	for k in n:
		var ang := phase + TAU * float(k) / n + randf_range(-0.35, 0.35)
		var rad := rmax * randf_range(0.35, 1.0)
		var hy := trunk_h + ch * randf_range(0.30, 0.78)
		if k == n - 1:
			rad *= 0.25
			hy = trunk_h + ch * 0.80
		var cc := base + Vector3(lean.x + cos(ang) * rad, hy, lean.y + sin(ang) * rad)
		var mid_b := fork.lerp(cc, 0.55) + Vector3(0, ch * 0.05, 0)
		_emit_limb(st, fork, mid_b, r_tr * 0.45, r_tr * 0.30, bark)
		_emit_limb(st, mid_b, cc - Vector3(0, ry * 0.4, 0), r_tr * 0.30, 0.04, bark)
		var sh := randf_range(-0.05, 0.06)
		var kc := c.lightened(sh) if sh >= 0.0 else c.darkened(-sh)
		_add_sph_clump(st, cc, rx * randf_range(0.85, 1.12), ry * randf_range(0.85, 1.10), rx * randf_range(0.80, 1.05), kc)
	# hanging curtains for drooping crowns (long thin vertical clumps around the rim)
	if droop > 0.12:
		var m := int(round(n * 1.4))
		for k in m:
			var ang := phase + TAU * (float(k) + 0.5) / m + randf_range(-0.2, 0.2)
			var rad := cw * 0.5 * randf_range(0.75, 1.0)
			var len_c := ch * (0.30 + 0.55 * droop)
			var cy := trunk_h + ch * 0.92 - len_c * 0.5
			var cc := base + Vector3(lean.x + cos(ang) * rad, cy, lean.y + sin(ang) * rad)
			_emit_limb(st, top - Vector3(0, ch * 0.12, 0), cc + Vector3(0, len_c * 0.42, 0), r_tr * 0.22, 0.03, bark)
			_add_sph_clump(st, cc, cw * 0.075, len_c * 0.5, cw * 0.075, c.lightened(0.04))
	tree_spheres.append({"c": base + Vector3(lean.x, trunk_h + ch * 0.5, lean.y), "r": maxf(cw * 0.5, ch * 0.5) + 0.3})

# ---------------- painterly spherical-normal trees ----------------
func _add_sph_clump(st: SurfaceTool, center: Vector3, rx: float, ry: float, rz: float, base_col: Color) -> void:
	if _leaf_mode:
		_leaf_cluster(center, rx, ry, rz, base_col)
		return
	# Painterly foliage mass: low-poly irregular blob (radial noise, flattened underside), faceted normals so it
	# shades in broad brush planes instead of a glossy sphere gradient; each facet gets its own small tone shift.
	var segs := 7
	var rings := 4
	var sd := center.x * 1.37 + center.z * 2.11 + center.y * 0.73
	var grid := []
	for i in rings + 1:
		var phi := PI * float(i) / rings - PI * 0.5
		var row := []
		for j in segs:
			var th := TAU * float(j) / segs + (PI / segs if i % 2 == 1 else 0.0)
			var u := Vector3(cos(phi) * cos(th), sin(phi), cos(phi) * sin(th))
			var nz := 1.0
			if i > 0 and i < rings:
				nz = 1.0 + 0.24 * sin(sd + th * 3.0 + phi * 2.3) + 0.12 * sin(sd * 1.7 + th * 5.0 - phi * 3.1)
			var yv := u.y
			if yv < -0.3:
				yv = -0.3 + (yv + 0.3) * 0.35
			row.append(center + Vector3(u.x * rx * nz, yv * ry * nz, u.z * rz * nz))
		grid.append(row)
	for i in rings:
		for j in segs:
			var a: Vector3 = grid[i][j]
			var b: Vector3 = grid[i][(j + 1) % segs]
			var c2: Vector3 = grid[i + 1][(j + 1) % segs]
			var d2: Vector3 = grid[i + 1][j]
			for tri_v in [[a, b, c2], [a, c2, d2]]:
				var v0: Vector3 = tri_v[0]
				var v1: Vector3 = tri_v[1]
				var v2: Vector3 = tri_v[2]
				var fn := (v1 - v0).cross(v2 - v0)
				if fn.length() < 1e-7:
					continue
				fn = fn.normalized()
				var cen := (v0 + v1 + v2) / 3.0
				var radial := (cen - center).normalized()
				if fn.dot(radial) < 0.0:
					fn = -fn
				var nrm := (fn * 0.7 + radial * 0.3).normalized()
				var k := clampf((cen.y - center.y) / maxf(ry, 0.01) * 0.5 + 0.5, 0.0, 1.0)
				var fv := sin(cen.x * 3.1 + cen.z * 2.3 + cen.y * 1.7) * 0.04
				var fc := base_col.darkened(0.06 * (1.0 - k)).lightened(0.07 * k)
				fc = fc.lightened(fv) if fv >= 0.0 else fc.darkened(-fv)
				var vc := vcol(fc, 3)
				for vv in [v0, v1, v2]:
					st.set_normal(nrm); st.set_color(vc); st.add_vertex(vv)

func _emit_limb(st: SurfaceTool, p0: Vector3, p1: Vector3, r0: float, r1: float, bark_col: Color, set_n := true) -> void:
	var axis := (p1 - p0)
	if axis.length() < 0.05:
		return
	var u := axis.normalized()
	var ref := Vector3.FORWARD if absf(u.y) > 0.92 else Vector3.UP
	var s1 := u.cross(ref).normalized()
	var s2 := u.cross(s1).normalized()
	for basis_dir in [[s1, s2], [s2, -s1]]:
		var d_v: Vector3 = basis_dir[0]
		var n_v: Vector3 = basis_dir[1]
		for tri_pts in [
			[p0 - d_v * r0, p0 + d_v * r0, p1 + d_v * r1],
			[p0 - d_v * r0, p1 + d_v * r1, p1 - d_v * r1],
		]:
			for vp in tri_pts:
				if set_n:
					st.set_normal(n_v)
				st.set_color(bark_col); st.add_vertex(vp)

func _build_trees() -> void:
	seed(31)
	tree_spheres.clear()
	tree_trunks.clear()
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var bark_base := Color("#6e6355")
	var gsts := {}
	_leaf_mode = true
	for t in L.trees:
		if not inb(t.c[0], t.c[1]): continue
		var gid := str(t.get("group", "trees"))
		if not gsts.has(gid):
			var nst := SurfaceTool.new()
			nst.begin(Mesh.PRIMITIVE_TRIANGLES)
			gsts[gid] = nst
		st = gsts[gid]
		var base := Vector3(t.c[0], float(t.y), t.c[1])
		var h := float(t.h)
		var c := jitter(Color(str(t.color)), 0.032)
		var bark := vcol(jitter(bark_base, 0.025), 1)
		var ttype := str(t.type)
		tree_trunks.append(base)
		var form := str(t.crown.get("form", "")) if t.has("crown") else ""
		_leaf_gid = gid
		_crown_c = base + Vector3(0, h * 0.62, 0)
		if form == "cloud":
			_cards_per_blob = 4
			_cloud_crown(st, base, h, c, bark, t.crown)
			continue
		elif form == "spire" or (ttype == "cypress" and form == ""):
			_cards_per_blob = 5
			_crown_c = base + Vector3(0, h * 0.55, 0)
			_spire_crown(st, base, h, c, bark, t.get("crown", {}))
			continue
		elif form == "tiers":
			_cards_per_blob = 2
			_crown_c = base + Vector3(0, h * 0.78, 0)
			_pine_tiers(st, base, h, c, bark, t.crown)
			continue
		_cards_per_blob = 6
		if t.has("crown") and ttype != "cypress":
			_clustered_crown(st, base, h, c, bark, t.crown)
		elif ttype == "cypress":
			var r := h * 0.125
			if t.has("crown"):
				r = h * clampf(float(t.crown.get("aspect_wh", 0.25)), 0.12, 0.6) * 0.5
			_emit_limb(st, base, base + Vector3(0.0, h * 0.14, 0.0), 0.16, 0.11, bark)
			# 3 softly overlapping tapered tiers with gentle warm-cool sage shift
			var tiers := [
				{"y0": h * 0.09, "y1": h * 0.50, "rm": 1.02, "dx": 0.0, "dz": 0.0, "col": c.darkened(0.03)},
				{"y0": h * 0.36, "y1": h * 0.76, "rm": 0.86, "dx": randf_range(-0.08, 0.08), "dz": randf_range(-0.08, 0.08), "col": c.lightened(0.02)},
				{"y0": h * 0.62, "y1": h * 1.00, "rm": 0.62, "dx": randf_range(-0.06, 0.06), "dz": randf_range(-0.06, 0.06), "col": c.lightened(0.06)},
			]
			var segs := 9
			var rings := 4
			for ti in tiers.size():
				var tr_d: Dictionary = tiers[ti]
				var ty0: float = tr_d.y0
				var ty1: float = tr_d.y1
				var tc_col: Color = tr_d.col
				var off_xz := Vector3(tr_d.dx, 0.0, tr_d.dz)
				for i in rings:
					var t0 := float(i) / rings
					var t1 := float(i + 1) / rings
					var yy0 := lerpf(ty0, ty1, t0)
					var yy1 := lerpf(ty0, ty1, t1)
					var env0 := sin(PI * (0.16 + 0.78 * (1.0 - t0))) * (1.0 - 0.22 * t0)
					var env1 := sin(PI * (0.16 + 0.78 * (1.0 - t1))) * (1.0 - 0.22 * t1)
					var r0 := r * float(tr_d.rm) * env0
					var r1 := r * float(tr_d.rm) * env1
					if ti == 2 and i == rings - 1:
						r1 = 0.06
					for j in segs:
						var a0 := TAU * j / segs
						var a1 := TAU * (j + 1) / segs
						var v0 := base + off_xz + Vector3(cos(a0) * r0, yy0, sin(a0) * r0)
						var v1 := base + off_xz + Vector3(cos(a1) * r0, yy0, sin(a1) * r0)
						var v2 := base + off_xz + Vector3(cos(a1) * r1, yy1, sin(a1) * r1)
						var v3 := base + off_xz + Vector3(cos(a0) * r1, yy1, sin(a0) * r1)
						var n0 := Vector3(cos(a0), 0.28 + 0.35 * t0, sin(a0)).normalized()
						var n1 := Vector3(cos(a1), 0.28 + 0.35 * t0, sin(a1)).normalized()
						var n2 := Vector3(cos(a1), 0.28 + 0.35 * t1, sin(a1)).normalized()
						var n3 := Vector3(cos(a0), 0.28 + 0.35 * t1, sin(a0)).normalized()
						var col_bot := vcol(tc_col.darkened(0.03 * (1.0 - t0)), 3)
						var col_top := vcol(tc_col.lightened(0.05 * t1), 3)
						st.set_normal(n0); st.set_color(col_bot); st.add_vertex(v0)
						st.set_normal(n1); st.set_color(col_bot); st.add_vertex(v1)
						st.set_normal(n2); st.set_color(col_top); st.add_vertex(v2)
						st.set_normal(n0); st.set_color(col_bot); st.add_vertex(v0)
						st.set_normal(n2); st.set_color(col_top); st.add_vertex(v2)
						st.set_normal(n3); st.set_color(col_top); st.add_vertex(v3)
			tree_spheres.append({"c": base + Vector3(0, h * 0.32, 0), "r": r * 1.25 + 0.20})
			tree_spheres.append({"c": base + Vector3(0, h * 0.68, 0), "r": r * 1.10 + 0.18})
		elif ttype == "tall_deciduous" or ttype == "cedar":
			# Tall exposed warm-bark trunk + spreading boughs + flat cloud-like canopy clusters (width >= 1.35x height)
			var upright := ttype == "cedar"
			var fork_y := h * (0.48 if upright else 0.52)
			var lean := Vector2(randf_range(-0.045, 0.045), randf_range(-0.035, 0.035)) * h
			var mid_pt := base + Vector3(lean.x * 0.45, fork_y * 0.52, lean.y * 0.45)
			var fork_pt := base + Vector3(lean.x, fork_y, lean.y)
			var r_trunk := 0.21 if not upright else 0.18
			_emit_limb(st, base, mid_pt, r_trunk, r_trunk * 0.80, bark)
			_emit_limb(st, mid_pt, fork_pt, r_trunk * 0.80, r_trunk * 0.58, bark)
			var spread := h * (0.20 if upright else 0.27)
			var ry_c := h * (0.095 if upright else 0.088)
			var rx_c := ry_c * (1.42 if upright else 1.56)
			var offsets := [
				Vector3(-spread * 0.76, h * 0.64, spread * 0.20),
				Vector3(spread * 0.74, h * 0.68, -spread * 0.18),
				Vector3(-spread * 0.34, h * 0.79, -spread * 0.28),
				Vector3(spread * 0.38, h * 0.83, spread * 0.24),
				Vector3(0.0, h * 0.91, 0.0),
			]
			var tint_shifts := [-0.045, 0.025, -0.015, 0.045, 0.06]
			for bi in offsets.size():
				var tip: Vector3 = base + Vector3(lean.x, 0.0, lean.y) + offsets[bi]
				_emit_limb(st, fork_pt, tip - Vector3(0, ry_c * 0.35, 0), r_trunk * 0.44, 0.05, bark)
				var d_sh: float = tint_shifts[bi]
				var cl_col := c.lightened(d_sh) if d_sh >= 0.0 else c.darkened(-d_sh)
				_add_sph_clump(st, tip, rx_c * (1.06 - 0.05 * bi), ry_c, rx_c * (0.98 - 0.04 * bi), cl_col)
			tree_spheres.append({"c": base + Vector3(lean.x, h * 0.77, lean.y), "r": spread + rx_c * 0.65})
		else:
			# Olive / broadleaf: warm grey-brown forked trunk + 4 eccentric oblate leaf clusters (±5% sage micro-shift)
			_cards_per_blob = 7
			var cr := h * 0.24
			var fork_h := h * 0.40
			var lean_b := Vector2(randf_range(-0.05, 0.05), randf_range(-0.05, 0.05)) * h
			var fork_b := base + Vector3(lean_b.x, fork_h, lean_b.y)
			_emit_limb(st, base, fork_b, 0.17, 0.11, bark)
			var sub_clusters := [
				{"off": Vector3(-cr * 0.56, h * 0.57, cr * 0.26), "rx": cr * 0.92, "ry": cr * 0.58, "rz": cr * 0.86, "sh": -0.045},
				{"off": Vector3(cr * 0.58, h * 0.60, -cr * 0.24), "rx": cr * 0.88, "ry": cr * 0.56, "rz": cr * 0.84, "sh": 0.035},
				{"off": Vector3(-cr * 0.14, h * 0.68, -cr * 0.48), "rx": cr * 0.84, "ry": cr * 0.54, "rz": cr * 0.80, "sh": -0.015},
				{"off": Vector3(cr * 0.12, h * 0.76, cr * 0.16), "rx": cr * 0.90, "ry": cr * 0.55, "rz": cr * 0.86, "sh": 0.055},
			]
			for sc in sub_clusters:
				var tip_c: Vector3 = base + Vector3(lean_b.x, 0.0, lean_b.y) + sc.off
				_emit_limb(st, fork_b, tip_c - Vector3(0, float(sc.ry) * 0.35, 0), 0.085, 0.045, bark)
				var sh_v: float = sc.sh
				var leaf_c := c.lightened(sh_v) if sh_v >= 0.0 else c.darkened(-sh_v)
				leaf_c = Color(clampf(leaf_c.r + sh_v * 0.18, 0.0, 1.0), clampf(leaf_c.g + sh_v * 0.12, 0.0, 1.0), clampf(leaf_c.b - sh_v * 0.10, 0.0, 1.0))
				_add_sph_clump(st, tip_c, float(sc.rx), float(sc.ry), float(sc.rz), leaf_c)
			tree_spheres.append({"c": base + Vector3(lean_b.x, h * 0.65, lean_b.y), "r": cr * 1.25})
	_build_hedges(gsts)
	_leaf_mode = false
	for gid in gsts:
		commit(gsts[gid], false, "trees", str(gid), false, false, true)
		veg_nodes[str(gid)] = true
	for lgid in leaf_sts:   # leaf cards: own mesh + alpha-clipped matte brush material, smooth radial normals kept
		var lmesh: ArrayMesh = leaf_sts[lgid].commit()
		if lmesh.get_surface_count() == 0: continue
		var lmi := MeshInstance3D.new()
		lmi.name = str(lgid) + "_leaves"
		lmi.mesh = lmesh
		lmi.material_override = _leaf_material()
		lmi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF   # no black inter-card self-shadow
		geo.add_child(lmi)
		veg_nodes[lmi.name] = true

# ---------------- painterly leaf-card clusters ----------------
func _leaf_st() -> SurfaceTool:
	if not leaf_sts.has(_leaf_gid):
		var nst := SurfaceTool.new()
		nst.begin(Mesh.PRIMITIVE_TRIANGLES)
		leaf_sts[_leaf_gid] = nst
	return leaf_sts[_leaf_gid]

func _sun_dir() -> Vector3:
	var pal: Dictionary = L.get("palette", {})
	var az := deg_to_rad(float(pal.get("sun_azimuth_deg", -140.0)))
	var alt := deg_to_rad(float(pal.get("sun_altitude_deg", 44.0)))
	return Vector3(cos(alt) * sin(az), sin(alt), -cos(alt) * cos(az)).normalized()

func _leaf_tones(c: Color) -> Array:
	# three tonal stops from the tree's own palette colour: warm highlight, midtone, cool shadow
	var hi := c.lightened(0.13)
	hi = Color(clampf(hi.r + 0.025, 0, 1), clampf(hi.g + 0.01, 0, 1), clampf(hi.b - 0.02, 0, 1))
	var sh := c.darkened(0.20)
	sh = Color(clampf(sh.r - 0.02, 0, 1), sh.g, clampf(sh.b + 0.035, 0, 1))
	return [hi, c, sh]

func _leaf_cluster(center: Vector3, rx: float, ry: float, rz: float, base_col: Color) -> void:
	# _cards_per_blob alpha-clipped brush cards inside the ellipsoid (rx, ry, rz); card plane by blob shape:
	# tall blobs -> upright cards, flat blobs -> near-horizontal cards, round blobs -> cards facing outward.
	var st := _leaf_st()
	var tones := _leaf_tones(base_col)
	var sun := _sun_dir()
	var rmax := maxf(rx, rz)
	var n := maxi(1, _cards_per_blob)
	for i in n:
		var u := Vector3(randf_range(-1, 1), randf_range(-1, 1), randf_range(-1, 1))
		if u.length() > 1.0: u = u.normalized() * randf()
		var p := center + Vector3(u.x * rx, u.y * ry, u.z * rz) * 0.55
		var nrm: Vector3
		var a_ax: Vector3
		var b_ax: Vector3
		var wa: float
		var wb: float
		var upright := ry > 1.4 * rmax
		if upright:
			var yaw := randf() * TAU
			nrm = Vector3(cos(yaw), 0.15, sin(yaw)).normalized()
			a_ax = Vector3(-sin(yaw), 0, cos(yaw))
			b_ax = Vector3.UP
			wa = rmax * 2.2
			wb = ry * 1.5
		elif ry < 0.5 * rmax:
			var tilt := Vector3(randf_range(-0.35, 0.35), 1.0, randf_range(-0.35, 0.35)).normalized()
			nrm = tilt
			a_ax = tilt.cross(Vector3.FORWARD).normalized()
			b_ax = tilt.cross(a_ax).normalized()
			wa = rx * 1.9
			wb = rz * 1.9
		else:
			var outv := (p - _crown_c)
			if outv.length() < 0.05: outv = Vector3(randf_range(-1, 1), 0.4, randf_range(-1, 1))
			nrm = (outv.normalized() + Vector3(randf_range(-0.6, 0.6), randf_range(-0.3, 0.6), randf_range(-0.6, 0.6))).normalized()
			var refv := Vector3.UP if absf(nrm.y) < 0.9 else Vector3.RIGHT
			a_ax = nrm.cross(refv).normalized()
			b_ax = nrm.cross(a_ax).normalized()
			var sz := (rx + ry + rz) / 3.0 * 2.1
			wa = sz
			wb = sz
		var ra := a_ax
		var rb := b_ax
		if not upright:
			var rot := randf() * TAU   # in-plane rotation so cards never line up
			ra = a_ax * cos(rot) + b_ax * sin(rot)
			rb = -a_ax * sin(rot) + b_ax * cos(rot)
		var corners := [p - ra * wa * 0.5 - rb * wb * 0.5, p + ra * wa * 0.5 - rb * wb * 0.5,
			p + ra * wa * 0.5 + rb * wb * 0.5, p - ra * wa * 0.5 + rb * wb * 0.5]
		var uvs := [Vector2(0, 1), Vector2(1, 1), Vector2(1, 0), Vector2(0, 0)]
		var ns := []
		var cs := []
		var shift := randf_range(-0.03, 0.03)
		for q in corners:
			var vn: Vector3 = ((q - _crown_c).normalized() * 0.8 + (q - center).normalized() * 0.2 + Vector3(0, 0.12, 0)).normalized()
			ns.append(vn)
			var lit := clampf(vn.dot(sun) * 0.5 + 0.5, 0.0, 1.0)
			var cc: Color = tones[2].lerp(tones[1], smoothstep(0.0, 0.55, lit)).lerp(tones[0], smoothstep(0.55, 1.0, lit))
			cc = cc.lightened(shift) if shift >= 0.0 else cc.darkened(-shift)
			cc.a = 1.0
			cs.append(cc)
		for tri in [[0, 1, 2], [0, 2, 3]]:
			for k in tri:
				st.set_normal(ns[k]); st.set_color(cs[k]); st.set_uv(uvs[k]); st.add_vertex(corners[k])

func _curved_trunk(st: SurfaceTool, p0: Vector3, p1: Vector3, r0: float, r1: float, bark: Color) -> void:
	# tapered 3-segment trunk with a gentle bow (never a rigid straight cylinder)
	var bow := Vector3(randf_range(-1, 1), 0, randf_range(-1, 1)).normalized() * p0.distance_to(p1) * 0.06
	var q1 := p0.lerp(p1, 0.34) + bow
	var q2 := p0.lerp(p1, 0.68) + bow * 0.7
	_emit_limb(st, p0, q1, r0, lerpf(r0, r1, 0.34), bark)
	_emit_limb(st, q1, q2, lerpf(r0, r1, 0.34), lerpf(r0, r1, 0.68), bark)
	_emit_limb(st, q2, p1, lerpf(r0, r1, 0.68), r1, bark)

func _leaf_material() -> StandardMaterial3D:
	if leaf_mat != null:
		return leaf_mat
	leaf_mat = StandardMaterial3D.new()
	leaf_mat.resource_name = "foliage_cards"
	var img := Image.new()
	if img.load(ProjectSettings.globalize_path(LEAF_TEX)) == OK:
		img.generate_mipmaps()
		leaf_mat.albedo_texture = ImageTexture.create_from_image(img)
	leaf_mat.vertex_color_use_as_albedo = true
	leaf_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA_SCISSOR
	leaf_mat.alpha_scissor_threshold = 0.5
	leaf_mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	leaf_mat.roughness = 1.0
	leaf_mat.metallic = 0.0
	leaf_mat.metallic_specular = 0.0
	leaf_mat.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
	return leaf_mat

# ---------------- foliage archetypes (faceted, non-spherical masses) ----------------
func _facet_blob(st: SurfaceTool, center: Vector3, rx: float, ry: float, rz: float, base_col: Color, segs := 6, rings := 3, noise := 0.3, set_n := true) -> void:
	if _leaf_mode:
		_leaf_cluster(center, rx, ry, rz, base_col)
		return
	# irregular low-poly mass: radial noise, flattened underside, one normal per facet (broad matte brush planes)
	var sd := center.x * 1.37 + center.z * 2.11 + center.y * 0.73
	var grid := []
	for i in rings + 1:
		var phi := PI * float(i) / rings - PI * 0.5
		var row := []
		for j in segs:
			var th := TAU * float(j) / segs + (PI / segs if i % 2 == 1 else 0.0) + sin(sd + float(i)) * 0.25
			var u := Vector3(cos(phi) * cos(th), sin(phi), cos(phi) * sin(th))
			var nz := 1.0
			if i > 0 and i < rings:
				nz = 1.0 + noise * sin(sd + th * 3.0 + phi * 2.3) + noise * 0.5 * sin(sd * 1.7 + th * 5.0 - phi * 3.1)
			var yv := u.y
			if yv < -0.25:
				yv = -0.25 + (yv + 0.25) * 0.3
			row.append(center + Vector3(u.x * rx * nz, yv * ry * nz, u.z * rz * nz))
		grid.append(row)
	for i in rings:
		for j in segs:
			var a: Vector3 = grid[i][j]
			var b: Vector3 = grid[i][(j + 1) % segs]
			var c2: Vector3 = grid[i + 1][(j + 1) % segs]
			var d2: Vector3 = grid[i + 1][j]
			for tri_v in [[a, b, c2], [a, c2, d2]]:
				var v0: Vector3 = tri_v[0]
				var v1: Vector3 = tri_v[1]
				var v2: Vector3 = tri_v[2]
				var fn := (v1 - v0).cross(v2 - v0)
				if fn.length() < 1e-7:
					continue
				fn = fn.normalized()
				var cen := (v0 + v1 + v2) / 3.0
				if fn.dot(cen - center) < 0.0:
					fn = -fn
				var k := clampf((cen.y - center.y) / maxf(ry, 0.01) * 0.5 + 0.5, 0.0, 1.0)
				var fv := sin(cen.x * 3.1 + cen.z * 2.3 + cen.y * 1.7) * 0.05
				var fc := base_col.darkened(0.10 * (1.0 - k)).lightened(0.06 * k)
				fc = fc.lightened(fv) if fv >= 0.0 else fc.darkened(-fv)
				var vc := vcol(fc, 3)
				if not set_n:
					# winding so that the auto-normal points outward (house convention: cross = -outward)
					if (v1 - v0).cross(v2 - v0).dot(fn) > 0.0:
						var tmp := v1
						v1 = v2
						v2 = tmp
					st.set_color(vc); st.add_vertex(v0)
					st.set_color(vc); st.add_vertex(v1)
					st.set_color(vc); st.add_vertex(v2)
					continue
				for vv in [v0, v1, v2]:
					st.set_normal(fn); st.set_color(vc); st.add_vertex(vv)

func _ground_tuft(st: SurfaceTool, base: Vector3, h: float, c: Color) -> void:
	# trunk foot grows out of low ground foliage (no bare pole standing on paving)
	var tr := clampf(h * 0.10, 0.45, 1.1)
	_facet_blob(st, base + Vector3(0, tr * 0.22, 0), tr, tr * 0.5, tr * 0.85, c.darkened(0.06).lerp(col("hill", "#7f8f5c"), 0.3), 6, 2, 0.3)

func _cloud_crown(st: SurfaceTool, base: Vector3, h: float, c: Color, bark: Color, cr: Dictionary) -> void:
	var aspect := clampf(float(cr.get("aspect_wh", 1.2)), 0.4, 3.0)
	var expo := clampf(float(cr.get("trunk_exposure", 0.3)), 0.05, 0.8)
	var n := clampi(int(cr.get("clump_count", 7)), 3, 11)
	var trunk_h := h * expo
	var ch := h - trunk_h
	var cw := ch * aspect
	var lean := Vector2(randf_range(-0.05, 0.05), randf_range(-0.05, 0.05)) * h
	var fork := base + Vector3(lean.x * 0.7, trunk_h, lean.y * 0.7)
	var r_tr := clampf(h * 0.02, 0.10, 0.34)
	_curved_trunk(st, base, fork, r_tr, r_tr * 0.65, bark)
	_ground_tuft(st, base, h, c)
	var phase := randf() * TAU
	for k in n:
		var ang := phase + TAU * float(k) / n + randf_range(-0.5, 0.5)
		var rad := cw * 0.5 * randf_range(0.15, 0.62)
		var hy := trunk_h + ch * randf_range(0.30, 0.72)
		if k == n - 1:
			rad *= 0.2
			hy = trunk_h + ch * 0.74
		var rx := cw * randf_range(0.22, 0.34)
		var cc := base + Vector3(lean.x + cos(ang) * rad, hy, lean.y + sin(ang) * rad)
		_emit_limb(st, fork, cc - Vector3(0, rx * 0.3, 0), r_tr * 0.45, 0.05, bark)
		var sh := randf_range(-0.07, 0.06)
		_facet_blob(st, cc, rx, rx * randf_range(0.48, 0.66), rx * randf_range(0.8, 1.05), c.lightened(sh) if sh >= 0.0 else c.darkened(-sh), 6, 3, 0.38)
	tree_spheres.append({"c": base + Vector3(lean.x, trunk_h + ch * 0.5, lean.y), "r": maxf(cw * 0.5, ch * 0.5) + 0.3})

func _spire_crown(st: SurfaceTool, base: Vector3, h: float, c: Color, bark: Color, cr: Dictionary) -> void:
	# tall slender column of 5 stacked faceted masses tapering to a soft point (cypress / poplar silhouettes)
	var r := h * clampf(float(cr.get("aspect_wh", 0.2)), 0.1, 0.5) * 0.5
	_curved_trunk(st, base, base + Vector3(0, h * 0.22, 0), clampf(h * 0.016, 0.08, 0.22), 0.07, bark)
	_ground_tuft(st, base, h * 0.6, c)
	var wob := Vector2(randf_range(-0.05, 0.05), randf_range(-0.05, 0.05)) * h
	var k_n := 5
	for i in k_n:
		var t := (float(i) + 0.5) / float(k_n)
		var rr := r * (1.08 - 0.72 * pow(t, 1.15))
		var cc := base + Vector3(wob.x * t + randf_range(-0.06, 0.06) * r, h * (0.08 + 0.80 * t), wob.y * t + randf_range(-0.06, 0.06) * r)
		_facet_blob(st, cc, rr, h * 0.135, rr * randf_range(0.85, 1.0), c.lightened(0.05 * t).darkened(0.04 * (1.0 - t)), 6, 4, 0.16)
	_facet_blob(st, base + Vector3(wob.x, h * 0.95, wob.y), r * 0.22, h * 0.07, r * 0.22, c.lightened(0.06), 5, 3, 0.1)
	tree_spheres.append({"c": base + Vector3(0, h * 0.32, 0), "r": r * 1.2 + 0.2})
	tree_spheres.append({"c": base + Vector3(0, h * 0.70, 0), "r": r * 1.0 + 0.2})

func _pine_tiers(st: SurfaceTool, base: Vector3, h: float, c: Color, bark: Color, cr: Dictionary) -> void:
	# curved leaning trunk with horizontal, staggered umbrella tiers (flat faceted pads on short limbs)
	var curve := clampf(float(cr.get("trunk_curve", 0.18)), 0.0, 0.4)
	var tiers := clampi(int(cr.get("tiers", 4)), 2, 6)
	var aspect := clampf(float(cr.get("aspect_wh", 1.6)), 0.6, 3.0)
	var expo := clampf(float(cr.get("trunk_exposure", 0.45)), 0.2, 0.8)
	var la := randf() * TAU
	var lean := Vector3(cos(la), 0, sin(la))
	for tries in 8:   # a curved trunk never leans its crown over a street (walk / lookback views stay clear)
		var tip := Vector2(base.x, base.z) + Vector2(lean.x, lean.z) * curve * h * 0.85
		if _street_clear(tip, 1.2):
			break
		la += TAU / 8.0
		lean = Vector3(cos(la), 0, sin(la))
	var p0 := base
	var p1 := base + Vector3(0, h * 0.35, 0) + lean * curve * h * 0.15
	var p2 := base + Vector3(0, h * 0.65, 0) + lean * curve * h * 0.85
	var p3 := base + Vector3(0, h * 0.92, 0) + lean * curve * h * 0.7
	var bez := func(t: float) -> Vector3:
		var u := 1.0 - t
		return p0 * (u * u * u) + p1 * (3.0 * u * u * t) + p2 * (3.0 * u * t * t) + p3 * (t * t * t)
	var r0 := clampf(h * 0.022, 0.12, 0.38)
	var segs := 6
	for i in segs:
		var t0 := float(i) / segs
		var t1 := float(i + 1) / segs
		_emit_limb(st, bez.call(t0), bez.call(t1), r0 * (1.0 - 0.6 * t0), r0 * (1.0 - 0.6 * t1), bark)
	_ground_tuft(st, base, h * 0.5, c)
	var cw := h * 0.36 * aspect
	var a0 := randf() * TAU
	for k in tiers:
		var tk := float(k) / float(maxi(tiers - 1, 1))
		var tt := expo + (0.97 - expo) * tk
		var tp: Vector3 = bez.call(tt)
		var tw := cw * (1.0 - 0.45 * tk) * randf_range(0.85, 1.1)
		var ang := a0 + float(k) * 2.3
		var off := Vector3(cos(ang), 0, sin(ang)) * tw * 0.28
		var cen := tp + off + Vector3(0, 0.0, 0)
		_emit_limb(st, tp, cen, r0 * 0.4, r0 * 0.2, bark)
		var pad_c := c.darkened(0.05 * (1.0 - tk)).lightened(0.05 * tk)
		for j in 3:
			var aj := ang + TAU * float(j) / 3.0 + randf_range(-0.4, 0.4)
			var pc := cen + Vector3(cos(aj), 0, sin(aj)) * tw * 0.2 + Vector3(0, randf_range(-0.1, 0.1) * tw * 0.2, 0)
			_facet_blob(st, pc, tw * 0.36, tw * 0.10, tw * 0.32, pad_c, 7, 3, 0.3)
		tree_spheres.append({"c": cen, "r": tw * 0.42})

func _build_hedges(gsts: Dictionary) -> void:
	# continuous low shrub bands (hedgerow_mass): overlapping flattened faceted masses every ~1.1 m along the line
	for hd in L.get("hedges", []):
		var hid := str(hd.get("id", "hedge"))
		if not gsts.has(hid):
			var nst := SurfaceTool.new()
			nst.begin(Mesh.PRIMITIVE_TRIANGLES)
			gsts[hid] = nst
		var st: SurfaceTool = gsts[hid]
		_leaf_gid = hid
		_cards_per_blob = 4
		var pts: Array = hd.pts
		var hh := float(hd.h)
		var bw := float(hd.width)
		var hc := Color(str(hd.color))
		var acc := 0.0
		for i in pts.size():
			var pt := Vector3(pts[i][0], pts[i][1], pts[i][2])
			if i > 0:
				acc += pt.distance_to(Vector3(pts[i - 1][0], pts[i - 1][1], pts[i - 1][2]))
			if i > 0 and i < pts.size() - 1 and acc < 1.1:
				continue
			acc = 0.0
			if not inb(pt.x, pt.z): continue
			var sz := randf_range(0.85, 1.15)
			_crown_c = pt + Vector3(0, hh * 0.25, 0)
			_facet_blob(st, pt + Vector3(0, hh * 0.42, 0), bw * 0.62 * sz, hh * 0.55 * sz, bw * 0.55 * sz, jitter(hc, 0.03), 6, 3, 0.3)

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

# ---- street-centreline walk camera (rule 2026-11-28): eye on the street centreline,
# looking along the street, pitch within ±10°, clear sightline along the street ≥ 6 m ----
const STREET_CAM_MIN_CLEAR_M := 6.0
const STREET_CAM_MAX_PITCH := 10.0

func _path_point_ahead(wps: Array, idx: int, dist_m: float, sgn := 1) -> Vector3:
	# sgn = +1 walks forward along the path, -1 walks backward (looking back down the street)
	var acc := 0.0
	var prev := Vector3(wps[idx].x, float(wps[idx].y), wps[idx].z)
	for j in (range(idx + 1, wps.size()) if sgn >= 0 else range(idx - 1, -1, -1)):
		var cur := Vector3(wps[j].x, float(wps[j].y), wps[j].z)
		var seg := Vector2(cur.x - prev.x, cur.z - prev.z).length()
		if acc + seg >= dist_m and seg > 0.001:
			return prev.lerp(cur, (dist_m - acc) / seg)
		acc += seg
		prev = cur
	return Vector3(INF, INF, INF)

func _segment_clear(space: PhysicsDirectSpaceState3D, a: Vector3, b: Vector3) -> bool:
	var q := PhysicsRayQueryParameters3D.create(a, b)
	q.hit_from_inside = true
	q.hit_back_faces = true
	if not space.intersect_ray(q).is_empty():
		return false
	var d := (b - a)
	var L := d.length()
	if L < 0.001:
		return true
	d /= L
	for ts in tree_spheres:
		var to_c: Vector3 = ts.c - a
		var t := clampf(to_c.dot(d), 0.0, L)
		if (to_c - d * t).length() < float(ts.r) * 0.85:
			return false
	return true

func _forward_clear_m(space: PhysicsDirectSpaceState3D, wps: Array, idx: int, eye: Vector3, max_m := 14.0, sgn := 1) -> float:
	var clear := 0.0
	var d := 1.0
	while d <= max_m + 0.001:
		var p := _path_point_ahead(wps, idx, d, sgn)
		if p.x == INF:
			break
		if not _segment_clear(space, eye, p + Vector3(0, 1.5, 0)):
			break
		clear = d
		d += 1.0
	return clear

func _dist_to_street_centreline(p: Vector3, street_id: String) -> float:
	var best := INF
	for st in L.streets:
		if str(st.id) != street_id:
			continue
		var pts: Array = st.pts
		for i in range(pts.size() - 1):
			var a := Vector2(pts[i][0], pts[i][1])
			var b := Vector2(pts[i + 1][0], pts[i + 1][1])
			var q := Vector2(p.x, p.z)
			var ab := b - a
			var t := clampf((q - a).dot(ab) / maxf(ab.length_squared(), 1e-6), 0.0, 1.0)
			best = minf(best, (a + ab * t).distance_to(q))
	return best

const STREET_CAM_TRUNK_NEAR_M := 6.5
const STREET_CAM_MAX_NEAR_FILL := 0.35

func _near_wall_fill(space: PhysicsDirectSpaceState3D, eye: Vector3, dir: Vector3, reach_m := 6.0) -> float:
	# share of a 7x3 ray grid across the field of view that hits a wall / stair side (not floor) within reach_m (9 m was tried: too strict for narrow streets)
	var right := dir.cross(Vector3.UP).normalized()
	if right == Vector3.ZERO: right = Vector3.RIGHT
	var up := right.cross(dir).normalized()
	var hits := 0
	var total := 0
	for ydeg in [-40.0, -27.0, -13.0, 0.0, 13.0, 27.0, 40.0]:
		for pdeg in [-12.0, 0.0, 14.0]:
			total += 1
			var d := dir.rotated(up, deg_to_rad(ydeg)).rotated(right, deg_to_rad(pdeg)).normalized()
			var q := PhysicsRayQueryParameters3D.create(eye, eye + d * reach_m)
			q.hit_from_inside = true
			q.hit_back_faces = true
			var res := space.intersect_ray(q)
			# walls / stair sides, or any surface above eye level (underside of a stair or ramp rising in front)
			if not res.is_empty() and (absf(Vector3(res.normal).y) < 0.7 or Vector3(res.position).y > eye.y - 0.3):
				hits += 1
	return float(hits) / float(maxi(total, 1))

func _trunk_in_near_view(eye: Vector3, dir: Vector3) -> bool:
	# a tree trunk within 6.5 m inside the horizontal field of view fills the frame with a pole
	var f := Vector2(dir.x, dir.z).normalized()
	for b in tree_trunks:
		var rel := Vector2(b.x - eye.x, b.z - eye.z)
		var dist := rel.length()
		if dist > STREET_CAM_TRUNK_NEAR_M or dist < 0.01:
			continue
		if rel.normalized().dot(f) > cos(deg_to_rad(50.0)):
			return true
	return false

func _pick_street_cam(wps: Array, base_idx: int, min_idx := 0) -> Dictionary:
	var space := get_world_3d().direct_space_state
	var lm_pt := _primary_landmark_target()
	var max_idx := maxi(0, wps.size() - 2)
	var center_idx := clampi(maxi(base_idx, mini(min_idx, max_idx)), 0, max_idx)
	var best := {"eye": Vector3.ZERO, "tgt": Vector3.FORWARD, "score": -INF, "idx": center_idx, "clear_m": 0.0, "pitch": 0.0, "lm_vis": false, "centre_off_m": INF, "ok": false}
	for di in [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7, 8, -8, 9, -9, 10, -10]:
		var idx: int = center_idx + int(di)
		if idx < mini(min_idx, max_idx) or idx > max_idx:
			continue
		var a: Dictionary = wps[idx]
		var eye := Vector3(a.x, float(a.y) + 1.62, a.z)
		var ahead := _path_point_ahead(wps, idx, 8.0)
		if ahead.x == INF:
			ahead = _path_point_ahead(wps, idx, 4.0)
		if ahead.x == INF:
			continue
		var h := Vector2(ahead.x - eye.x, ahead.z - eye.z)
		if h.length() < 0.5:
			continue
		var pitch := clampf(rad_to_deg(atan2(ahead.y + 1.62 - eye.y, h.length())) + 2.0, -STREET_CAM_MAX_PITCH, STREET_CAM_MAX_PITCH)
		var hu := h.normalized()
		var dir := Vector3(hu.x * cos(deg_to_rad(pitch)), sin(deg_to_rad(pitch)), hu.y * cos(deg_to_rad(pitch)))
		var tgt := eye + dir * 20.0
		var clear_m := _forward_clear_m(space, wps, idx, eye) if space != null else 0.0
		var view_clear := space == null or _segment_clear(space, eye, eye + dir * STREET_CAM_MIN_CLEAR_M)
		var centre_off := _dist_to_street_centreline(eye, str(a.get("street", "")))
		var trunk_near := _trunk_in_near_view(eye, dir)
		var near_fill := _near_wall_fill(space, eye, dir) if space != null else 0.0
		var ok := clear_m >= STREET_CAM_MIN_CLEAR_M and view_clear and centre_off <= 0.35 and _has_solid_floor(eye) and not trunk_near and near_fill <= STREET_CAM_MAX_NEAR_FILL
		var lm_vis := _in_frame_well(eye, tgt, lm_pt) and space != null and _segment_clear(space, eye, eye.lerp(lm_pt, 0.85))
		var stair := absf(float(wps[mini(idx + 1, wps.size() - 1)].y) - float(a.y)) > 0.45
		var score := (100.0 if ok else 0.0) + minf(clear_m, 14.0) + (6.0 if lm_vis else 0.0) - (3.0 if stair else 0.0) - 0.4 * absf(float(di)) - 20.0 * near_fill
		if score > float(best.score):
			best = {"eye": eye, "tgt": tgt, "score": score, "idx": idx, "clear_m": clear_m, "pitch": pitch, "lm_vis": lm_vis, "centre_off_m": centre_off, "ok": ok, "near_fill": near_fill}
	return best

# ---- walk shot set (rule 2026-11-29): every shot on a walkable street centreline, no two shots
# from the same spot, and at least one "hero" shot that shows the primary landmark (and water, if the city has any) ----
const WALK_SHOT_MIN_SEP_M := 8.0

func _ray_clear_m(space: PhysicsDirectSpaceState3D, eye: Vector3, dir: Vector3, max_m := 14.0) -> float:
	var clear := 0.0
	var d := 1.0
	while d <= max_m + 0.001:
		if not _segment_clear(space, eye, eye + dir * d):
			break
		clear = d
		d += 1.0
	return clear

func _water_share(eye: Vector3, tgt: Vector3) -> float:
	# share of a 9x5 ray grid across the 62 deg 16:9 frame that lands on water
	var space := get_world_3d().direct_space_state
	if space == null:
		return 0.0
	var fwd := (tgt - eye).normalized()
	var right := fwd.cross(Vector3.UP).normalized()
	if right == Vector3.ZERO: right = Vector3.RIGHT
	var up := right.cross(fwd).normalized()
	var tv := tan(deg_to_rad(31.0))
	var th := tv * (1280.0 / 720.0)
	var hits := 0
	var total := 0
	for xi in 9:
		for yi in 5:
			total += 1
			var xn := (float(xi) / 8.0 * 2.0 - 1.0) * 0.9
			var yn := (float(yi) / 4.0 * 2.0 - 1.0) * 0.9
			var d := (fwd + right * xn * th + up * yn * tv).normalized()
			var from := eye
			for hop in 4:   # thin railings are see-through in the render: step past them
				var res := space.intersect_ray(PhysicsRayQueryParameters3D.create(from, eye + d * 160.0))
				if res.is_empty():
					break
				var sh = res.collider.shape_owner_get_owner(res.collider.shape_find_owner(res.shape)) if res.has("collider") else null
				var tg := str(sh.get_meta("tag", "")) if sh else ""
				if tg == "bridge_railing":
					from = Vector3(res.position) + d * 0.3
					continue
				if tg == "water":
					hits += 1
				break
	return float(hits) / float(maxi(total, 1))

const NATURAL_TAGS := ["", "terrain", "ridges", "hill", "hillside", "water", "walk", "streets", "street", "stairs"]
const WALK_MAX_SKY := 0.35          # walk view: at most 35 % sky
const WALK_MAX_OPEN_SIDE := 0.40    # walk view: at most 40 % of either half-frame without any building / tree / wall
const WALK_PITCH_MIN := 5.0         # walk view pitch +5..+8 deg
const WALK_PITCH_MAX := 8.0
const WALK_EYE_H := 1.6
const WALK_MAX_CLOSE_WALL := 0.50   # walk view: at most half the frame filled by building / landmark faces within 20 m
const WALK_SKY_MARGIN := 0.06       # predicted sky must stay this far under WALK_MAX_SKY (ray grid sees crowns as spheres)
const LOOKBACK_MAX_NEAR_LOWER := 0.15
const WALK_MAX_NEAR_MASS := 0.18
const WALK_MAX_SLOPE_SIDE := 0.30   # walk view: at most 30 % of either half-frame filled by terrain / slope rising above eye level within 30 m    # walk view: at most 18 % of the frame filled by a wall / slope / crown within 5 m at or above eye level

func _ray_tree_dist(o: Vector3, d: Vector3, max_d: float, kr := 0.85) -> float:
	# kr: share of the bounding-sphere radius treated as solid crown (bounding spheres are larger than the leaf mass)
	var best := INF
	for ts in tree_spheres:
		var oc: Vector3 = ts.c - o
		var t := oc.dot(d)
		var tr := float(ts.r) * kr
		if t < -tr or t - tr > max_d:
			continue
		var p2 := oc.length_squared() - t * t
		if p2 < tr * tr:
			best = minf(best, maxf(t - sqrt(tr * tr - p2), 0.0))
	return best

func _frame_stats(eye: Vector3, dir: Vector3, floor_y: float, nx := 16, ny := 9) -> Dictionary:
	# Generic ray-grid read of a candidate frame (62 deg, 16:9):
	#   sky        share of rays that hit nothing (ridges / hills count as land in capture mode)
	#   open_side  max over left / right half of the share of columns with no building, landmark, tree or wall within 60 m
	#   lower_near share of lower-half rays stopped within 15 m by anything at or above (standing floor - 1.5 m)
	var space := get_world_3d().direct_space_state
	var out := {"sky": 0.0, "open_side": 0.0, "lower_near": 0.0, "near_mass": 0.0}
	if space == null:
		return out
	var right := dir.cross(Vector3.UP).normalized()
	if right == Vector3.ZERO: right = Vector3.RIGHT
	var up := right.cross(dir).normalized()
	var tv := tan(deg_to_rad(31.0))
	var th := tv * (1280.0 / 720.0)
	var sky := 0
	var enc := []
	enc.resize(nx)
	enc.fill(false)
	var lower_n := 0
	var lower_b := 0
	var near_m := 0
	var close_w := 0
	var mass_n := {}
	var slope_l := 0
	var slope_r := 0
	for xi in nx:
		for yi in ny:
			var xn := (float(xi) + 0.5) / float(nx) * 2.0 - 1.0
			var yn := 1.0 - (float(yi) + 0.5) / float(ny) * 2.0
			var d := (dir + right * xn * th + up * yn * tv).normalized()
			var hit := space.intersect_ray(PhysicsRayQueryParameters3D.create(eye, eye + d * 600.0))
			var hd := INF
			var tag := ""
			var nrm := Vector3.UP
			if not hit.is_empty():
				hd = eye.distance_to(hit.position)
				var sh = hit.collider.shape_owner_get_owner(hit.collider.shape_find_owner(hit.shape)) if hit.has("collider") else null
				tag = str(sh.get_meta("tag", "")) if sh else ""
				nrm = hit.normal
			var tdist := _ray_tree_dist(eye, d, minf(hd, 300.0), 0.6)
			var is_tree := tdist < hd
			if is_tree:
				hd = tdist
			if hd == INF:
				sky += 1
			elif hd < 60.0 and (is_tree or not (tag in NATURAL_TAGS) or (absf(nrm.y) < 0.6 and tag != "ridges" and tag != "hill" and tag != "hillside")):
				enc[xi] = true
			if hd < 5.0 and (eye + d * hd).y > eye.y - 0.5:
				near_m += 1
			if not is_tree and hd < 20.0 and not (tag in NATURAL_TAGS):
				close_w += 1
			if not is_tree and hd < 35.0 and not (tag in NATURAL_TAGS) and tag != "":
				mass_n[tag] = int(mass_n.get(tag, 0)) + 1
			if not is_tree and hd < 30.0 and tag in NATURAL_TAGS and (eye + d * hd).y > eye.y + 0.5:
				if xi < nx / 2: slope_l += 1
				else: slope_r += 1
			if yn < 0.0:
				lower_n += 1
				if hd < 15.0 and (eye + d * hd).y > floor_y + 0.4:   # terrain / objects rising into view (not the ground plane)
					lower_b += 1
	var half := nx / 2
	var open_l := 0
	var open_r := 0
	for xi in nx:
		if not enc[xi]:
			if xi < half: open_l += 1
			else: open_r += 1
	out.sky = float(sky) / float(nx * ny)
	out.open_side = maxf(float(open_l), float(open_r)) / float(half)
	out.lower_near = float(lower_b) / float(maxi(lower_n, 1))
	out.near_mass = float(near_m) / float(nx * ny)
	out["slope_side"] = float(maxi(slope_l, slope_r)) / float(nx / 2 * ny)
	out["close_wall"] = float(close_w) / float(nx * ny)   # building / landmark faces within 20 m
	var mmax := 0
	for k in mass_n:
		mmax = maxi(mmax, int(mass_n[k]))
	out["close_wall"] = maxf(float(out.close_wall), float(mmax) / float(nx * ny))   # or one single mass within 35 m
	return out

func _crown_cover_lower(frac := 0.4) -> float:
	# share of the lower `frac` of the CURRENT camera frame covered by tree crowns (crown spheres in front of geometry)
	var space := get_world_3d().direct_space_state
	var vp := get_viewport().get_visible_rect().size
	var nx := 40
	var ny := 24
	var hit_n := 0
	for gy in ny:
		for gx in nx:
			var sp := Vector2((gx + 0.5) / nx * vp.x, vp.y * (1.0 - frac) + (gy + 0.5) / ny * vp.y * frac)
			var o := cam.project_ray_origin(sp)
			var dn := cam.project_ray_normal(sp)
			var gd := INF
			if space != null:
				var hit := space.intersect_ray(PhysicsRayQueryParameters3D.create(o, o + dn * 600.0))
				if not hit.is_empty():
					gd = o.distance_to(hit.position)
			if _ray_tree_dist(o, dn, minf(gd, 600.0)) < gd:
				hit_n += 1
	return float(hit_n) / float(nx * ny)

func _side_enclosure(space: PhysicsDirectSpaceState3D, eye: Vector3, dir: Vector3) -> int:
	# 2 = street walls on both sides within 9 m (D/H near 1 for 2-3 storey fronts), 1 = one side, 0 = none
	var hd := Vector3(dir.x, 0.0, dir.z).normalized()
	var n := 0
	for sgn in [-1.0, 1.0]:
		var side := hd.rotated(Vector3.UP, deg_to_rad(80.0 * float(sgn)))
		var hit := space.intersect_ray(PhysicsRayQueryParameters3D.create(eye, eye + side * 9.0))
		if not hit.is_empty():
			var sh = hit.collider.shape_owner_get_owner(hit.collider.shape_find_owner(hit.shape)) if hit.has("collider") else null
			var tg := str(sh.get_meta("tag", "")) if sh else ""
			if not (tg in NATURAL_TAGS) or absf(Vector3(hit.normal).y) < 0.6:
				n += 1
	return n

func _street_kind(street_id: String) -> String:
	for st in L.streets:
		if str(st.id) == street_id:
			return str(st.get("kind", "street"))
	return "street"

func _eval_street_cam(space: PhysicsDirectSpaceState3D, wps: Array, idx: int, mode: String, lm_pt: Vector3) -> Dictionary:
	# mode: "fwd" / "back" look along the street; "lm" looks from the street centreline towards the primary landmark
	var a: Dictionary = wps[idx]
	var eye := Vector3(a.x, float(a.y) + WALK_EYE_H, a.z)
	var none := {"score": -INF}
	var dir: Vector3
	var pitch := 0.0
	var clear_m := 0.0
	if mode.begins_with("lm"):
		# "lm" faces the landmark; "lm_l"/"lm_r" turn 20 deg left/right; "lm_low" tilts 6 deg down (water / bridge below eye level)
		var h := Vector2(lm_pt.x - eye.x, lm_pt.z - eye.z)
		if h.length() < 15.0:
			return none
		var yaw_off := -20.0 if mode == "lm_l" else (20.0 if mode == "lm_r" else 0.0)
		var p_off := -6.0 if mode == "lm_low" else 0.0
		pitch = clampf(rad_to_deg(atan2(lm_pt.y - eye.y, h.length())) - 3.0 + p_off, WALK_PITCH_MIN, WALK_PITCH_MAX)
		var hu := h.normalized().rotated(deg_to_rad(yaw_off))
		dir = Vector3(hu.x * cos(deg_to_rad(pitch)), sin(deg_to_rad(pitch)), hu.y * cos(deg_to_rad(pitch)))
		clear_m = _ray_clear_m(space, eye, Vector3(hu.x, 0.0, hu.y)) if space != null else 0.0
	else:
		var sgn := 1 if mode == "fwd" else -1
		var ahead := _path_point_ahead(wps, idx, 8.0, sgn)
		if ahead.x == INF:
			ahead = _path_point_ahead(wps, idx, 4.0, sgn)
		if ahead.x == INF:
			return none
		var h2 := Vector2(ahead.x - eye.x, ahead.z - eye.z)
		if h2.length() < 0.5:
			return none
		pitch = clampf(rad_to_deg(atan2(ahead.y + WALK_EYE_H - eye.y, h2.length())) + 2.0, WALK_PITCH_MIN, WALK_PITCH_MAX)
		var hu2 := h2.normalized()
		dir = Vector3(hu2.x * cos(deg_to_rad(pitch)), sin(deg_to_rad(pitch)), hu2.y * cos(deg_to_rad(pitch)))
		clear_m = _forward_clear_m(space, wps, idx, eye, 14.0, sgn) if space != null else 0.0
	var tgt := eye + dir * 20.0
	var street := str(a.get("street", ""))
	var view_clear := space == null or _segment_clear(space, eye, eye + dir * STREET_CAM_MIN_CLEAR_M)
	var centre_off := _dist_to_street_centreline(eye, street)
	var near_fill := _near_wall_fill(space, eye, dir) if space != null else 0.0
	var kind := _street_kind(street)
	var base_ok := clear_m >= STREET_CAM_MIN_CLEAR_M and view_clear and centre_off <= 0.35 and _has_solid_floor(eye) \
		and not _trunk_in_near_view(eye, dir) and near_fill <= STREET_CAM_MAX_NEAR_FILL
	var fs := _frame_stats(eye, dir, float(a.y)) if (space != null and base_ok) else {"sky": 1.0, "open_side": 1.0, "lower_near": 0.0, "near_mass": 1.0}
	var ok: bool = base_ok and float(fs.sky) <= WALK_MAX_SKY - WALK_SKY_MARGIN and float(fs.open_side) <= WALK_MAX_OPEN_SIDE and float(fs.near_mass) <= WALK_MAX_NEAR_MASS and float(fs.get("slope_side", 0.0)) <= WALK_MAX_SLOPE_SIDE and float(fs.get("close_wall", 0.0)) <= WALK_MAX_CLOSE_WALL
	var lm_vis := _in_frame_well(eye, tgt, lm_pt) and space != null and _segment_clear(space, eye, eye.lerp(lm_pt, 0.85))
	var lm_focus := false
	if lm_vis:
		var rgt := dir.cross(Vector3.UP).normalized()
		var rel := lm_pt - eye
		var zc := rel.dot(dir)
		lm_focus = zc > 3.0 and absf((rel.dot(rgt) / zc) / (tan(deg_to_rad(31.0)) * 1280.0 / 720.0)) <= 1.0 / 3.0
	var encl := _side_enclosure(space, eye, dir) if space != null else 0
	var water := _water_share(eye, tgt)
	var score := (100.0 if ok else 0.0) + minf(clear_m, 14.0) + (6.0 if lm_vis else 0.0) + (8.0 if lm_focus else 0.0) \
		+ (10.0 if encl == 2 else (3.0 if encl == 1 else 0.0)) - (6.0 if kind == "stair" else 0.0) - 20.0 * near_fill \
		- 25.0 * maxf(float(fs.sky) - 0.2, 0.0) - 20.0 * maxf(float(fs.get("close_wall", 0.0)) - 0.3, 0.0)
	return {"eye": eye, "tgt": tgt, "score": score, "idx": idx, "mode": mode, "clear_m": clear_m, "pitch": pitch,
		"lm_vis": lm_vis, "lm_focus": lm_focus, "water": water, "centre_off_m": centre_off, "ok": ok, "near_fill": near_fill,
		"street": street, "kind": kind, "sky_pred": float(fs.sky), "open_side": float(fs.open_side), "near_mass": float(fs.near_mass), "slope_side": float(fs.get("slope_side", 0.0)), "close_wall": float(fs.get("close_wall", 0.0)), "enclosure": encl}

func _pick_walk_shot_set(wps: Array, stops: Array) -> Array:
	var space := get_world_3d().direct_space_state
	var lm_pt := _primary_landmark_target()
	var has_water: bool = not L.get("water", []).is_empty()
	var cands := []
	for idx in wps.size():
		for mode in (["fwd", "back", "lm", "lm_l", "lm_r", "lm_low"] if has_water else ["fwd", "back", "lm", "lm_l", "lm_r"]):
			var c := _eval_street_cam(space, wps, idx, mode, lm_pt)
			if float(c.score) > -INF:
				cands.append(c)
	if cands.is_empty():
		return []
	# hero: walkable + primary landmark in frame + (water in frame when the city has water)
	var hero: Dictionary = cands[0]
	var hero_val := -INF
	for c in cands:
		var w_ok: bool = (not has_water) or float(c.water) >= 0.04
		var v := (1000.0 if c.ok else 0.0) + (300.0 if c.lm_vis else 0.0) + (200.0 if c.lm_focus else 0.0) + (300.0 if (has_water and w_ok) else 0.0) \
			+ (100.0 * minf(float(c.water), 0.4) if has_water else 0.0) + float(c.score)
		if v > hero_val:
			hero_val = v
			hero = c
	hero["hero"] = true
	var chosen := [hero]
	# second view with the primary landmark on the focal axis (middle third), far from the hero
	var lm2 := {}
	var lm2_v := -INF
	for c in cands:
		if not (c.ok and c.lm_focus) or Vector3(c.eye).distance_to(hero.eye) < WALK_SHOT_MIN_SEP_M:
			continue
		if float(c.score) > lm2_v:
			lm2_v = float(c.score)
			lm2 = c
	if not lm2.is_empty():
		chosen.append(lm2)
	# the remaining stops (drop the stop closest to the hero's place on the path), each far from every chosen shot
	var n1 := float(maxi(wps.size() - 1, 1))
	var rest := stops.duplicate()
	for ch in chosen:
		var drop_k := 0
		for k in rest.size():
			if absf(float(rest[k]) * n1 - float(ch.idx)) < absf(float(rest[drop_k]) * n1 - float(ch.idx)):
				drop_k = k
		if rest.size() > 0:
			rest.remove_at(drop_k)
	for stop in rest:
		var target := float(stop) * n1
		var pick := {}
		for sep in [WALK_SHOT_MIN_SEP_M, WALK_SHOT_MIN_SEP_M * 0.5, 0.01]:
			var best_v := -INF
			for c in cands:
				var far := true
				for o in chosen:
					if Vector3(c.eye).distance_to(o.eye) < sep or (c.idx == o.idx and c.mode == o.mode):
						far = false
						break
				if not far:
					continue
				var v2 := float(c.score) - 0.8 * absf(float(c.idx) - target)
				if v2 > best_v:
					best_v = v2
					pick = c
			if not pick.is_empty():
				break
		if not pick.is_empty():
			chosen.append(pick)
	chosen.sort_custom(func(x, y): return int(x.idx) < int(y.idx) or (int(x.idx) == int(y.idx) and str(x.mode) < str(y.mode)))
	return chosen

func _pick_clear_walk_cam(wps: Array, base_idx: int, look_ahead_steps: int, pitch_deg: float, min_idx := 0, is_final_stop := false) -> Dictionary:
	var max_idx := (wps.size() - 1) if is_final_stop else maxi(0, wps.size() - 2)
	var eff_min := mini(min_idx, max_idx)
	var center_idx := clampi(maxi(base_idx, eff_min), 0, max_idx)
	var best := {"eye": Vector3.ZERO, "tgt": Vector3.FORWARD, "blocked": 1.0, "score": 999.0, "lm_vis": false, "idx": center_idx}
	var lm_pt := _primary_landmark_target()
	var space := get_world_3d().direct_space_state
	var di_list := [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7, 8, -8, 9, -9]
	for di in di_list:
		var raw_idx: int = center_idx + int(di)
		if raw_idx < eff_min or raw_idx > max_idx:
			continue
		var idx: int = raw_idx
		var a: Dictionary = wps[idx]
		var b_idx := clampi(idx + look_ahead_steps, 0, wps.size() - 1)
		if b_idx == idx and idx > 0:
			b_idx = idx - 1
		var b: Dictionary = wps[b_idx]
		var step_next: Dictionary = wps[mini(idx + 1, wps.size() - 1)]
		# Penalize steep stair waypoints so walk shots prefer flat streets, landings, and plazas
		var stair_pen := 0.0
		if absf(float(b.y) - float(a.y)) > 0.7 or absf(float(step_next.y) - float(a.y)) > 0.45:
			stair_pen = 2.5
		var dir2 := Vector2(b.x - a.x, b.z - a.z)
		if idx == max_idx and is_final_stop:
			dir2 = Vector2(lm_pt.x - a.x, lm_pt.z - a.z)
		if dir2.length() < 0.2: continue
		dir2 = dir2.normalized()
		var lat := Vector2(-dir2.y, dir2.x)
		var lat_offs := [0.0, 0.85, -0.85, 1.65, -1.65, 2.8, -2.8] if is_final_stop else [0.0, 0.75, -0.75, 1.45, -1.45]
		for loff in lat_offs:
			var eye := Vector3(a.x + lat.x * float(loff), float(a.y) + 1.62, a.z + lat.y * float(loff))
			if not _has_solid_floor(eye):
				continue
			var wall_d := _min_wall_dist(eye)
			if wall_d < 1.80:
				continue
			var flat_d := maxf(Vector2(b.x - eye.x, b.z - eye.z).length(), 8.0)
			var dy := tan(deg_to_rad(pitch_deg)) * flat_d
			var street_tgt := Vector3(b.x, maxf(float(b.y) + 1.6, eye.y + dy), b.z)
			var cand_tgts := [] if is_final_stop else [street_tgt]
			var to_lm_dir := (lm_pt - eye).normalized()
			var street_dir := (street_tgt - eye).normalized()
			if is_final_stop or Vector2(street_dir.x, street_dir.z).normalized().dot(Vector2(to_lm_dir.x, to_lm_dir.z).normalized()) > -0.15:
				if not is_final_stop:
					var framed_dir := street_dir.lerp(to_lm_dir, 0.68).normalized()
					var horiz_l := maxf(Vector2(framed_dir.x, framed_dir.z).length(), 0.2)
					var p_ang := clampf(rad_to_deg(atan2(framed_dir.y, horiz_l)), 4.0, 23.0)
					var h_unit := Vector2(framed_dir.x, framed_dir.z).normalized()
					var nice_dir := Vector3(h_unit.x * cos(deg_to_rad(p_ang)), sin(deg_to_rad(p_ang)), h_unit.y * cos(deg_to_rad(p_ang)))
					cand_tgts.append(eye + nice_dir * 20.0)
				var direct_h := Vector2(to_lm_dir.x, to_lm_dir.z).normalized()
				var lm_p_ang := clampf(rad_to_deg(atan2(to_lm_dir.y, maxf(Vector2(to_lm_dir.x, to_lm_dir.z).length(), 0.2))) - 3.5, 5.0, 24.0)
				var direct_dir := Vector3(direct_h.x * cos(deg_to_rad(lm_p_ang)), sin(deg_to_rad(lm_p_ang)), direct_h.y * cos(deg_to_rad(lm_p_ang)))
				cand_tgts.append(eye + direct_dir * 20.0)
				if is_final_stop:
					for yaw_nudge in [-10.0, 10.0]:
						var nh := direct_h.rotated(deg_to_rad(float(yaw_nudge)))
						var ndir := Vector3(nh.x * cos(deg_to_rad(lm_p_ang)), sin(deg_to_rad(lm_p_ang)), nh.y * cos(deg_to_rad(lm_p_ang)))
						cand_tgts.append(eye + ndir * 20.0)

			for tgt_v in cand_tgts:
				var tgt: Vector3 = tgt_v
				var blk := _ray_fan_blocked(eye, tgt)
				var side_pen := 0.0
				var front_close_pen := 0.0
				if space != null:
					var fwd_full := (tgt - eye).normalized()
					var fwd_h := Vector3(tgt.x - eye.x, 0.0, tgt.z - eye.z).normalized()
					var right_h := fwd_h.cross(Vector3.UP).normalized()
					if right_h == Vector3.ZERO: right_h = Vector3.RIGHT
					# Check 0° and -6° downward rays within 4.8m ahead + ±35° close blind walls (< 3.2m)
					for f_yaw in [-35.0, -18.0, 0.0, 18.0, 35.0]:
						for f_pit in [-6.0, 0.0]:
							var fd: Vector3 = (fwd_h.rotated(Vector3.UP, deg_to_rad(float(f_yaw)))).rotated(right_h, deg_to_rad(float(f_pit))).normalized()
							var max_r := 4.8 if absf(float(f_yaw)) <= 18.0 else 3.4
							var fq := PhysicsRayQueryParameters3D.create(eye, eye + fd * max_r)
							fq.hit_from_inside = true
							fq.hit_back_faces = true
							var fres: Dictionary = space.intersect_ray(fq)
							if not fres.is_empty():
								var fnrm: Vector3 = fres.normal
								var fdist := eye.distance_to(fres.position)
								var fsh = fres.collider.shape_owner_get_owner(fres.collider.shape_find_owner(fres.shape)) if fres.has("collider") else null
								var ftag := str(fsh.get_meta("tag", "")) if fsh else ""
								# Reject stairs, retaining walls, or blind building walls right in front of camera
								if absf(fnrm.y) < 0.88 or ftag == "streets" and (fres.position.y > eye.y - 1.15):
									if fdist < 3.2:
										front_close_pen += 5.5
									else:
										front_close_pen += (4.8 - fdist) * 1.6
					# Also check if center gaze hits any building/landmark or stands too close (< 13m) on walk_3
					if is_final_stop:
						var cq := PhysicsRayQueryParameters3D.create(eye, eye + fwd_full * 12.5)
						cq.hit_from_inside = true
						var cres: Dictionary = space.intersect_ray(cq)
						if not cres.is_empty():
							front_close_pen += 5.5
						# Check horizontal roof-overhang distance to landmark parts so steep roofs never fill walk_3
						var lms_arr: Array = L.get("landmarks", [])
						if not lms_arr.is_empty():
							var lm0: Dictionary = lms_arr[0]
							var parts_chk: Array = lm0.get("parts", [lm0])
							for pr_c in parts_chk:
								var pc2 := Vector2(pr_c.c[0], pr_c.c[1])
								var pr_rad := maxf(float(pr_c.w), float(pr_c.d)) * 0.5
								var d_edge := Vector2(eye.x, eye.z).distance_to(pc2) - pr_rad
								if d_edge < 8.5:
									front_close_pen += (8.5 - d_edge) * 1.4
							if float(eye.y) < float(lm0.base) - 1.5:
								front_close_pen += 2.2
					for sdeg in [-62.0, -40.0, -22.0, 22.0, 40.0, 62.0]:
						var sd: Vector3 = fwd_h.rotated(Vector3.UP, deg_to_rad(float(sdeg)))
						var sq := PhysicsRayQueryParameters3D.create(eye, eye + sd * 5.2)
						sq.hit_from_inside = true
						sq.hit_back_faces = true
						var sres: Dictionary = space.intersect_ray(sq)
						if not sres.is_empty():
							var snrm: Vector3 = sres.normal
							if absf(snrm.y) < 0.45:
								side_pen += (5.2 - eye.distance_to(sres.position)) * 0.65
				var lm_horiz_d := Vector2(lm_pt.x - eye.x, lm_pt.z - eye.z).length()
				var min_lm_d := 14.5 if is_final_stop else 15.0
				var lm_vis := (lm_horiz_d >= min_lm_d) and _landmark_visible(eye, lm_pt) and _in_frame_well(eye, tgt, lm_pt)
				var wall_bonus := -0.45 if wall_d >= 2.8 else (0.75 * (2.8 - wall_d))
				var lm_bonus := -0.65 if lm_vis else (0.25 if lm_horiz_d < 12.0 else 0.0)
				if is_final_stop:
					lm_bonus = -1.65 if lm_vis else 3.20
				var dist_pen := float(absi(di)) * 0.022
				var score := blk * 8.0 + stair_pen + front_close_pen + wall_bonus + side_pen + lm_bonus + dist_pen
				if score < best.score:
					best = {"eye": eye, "tgt": tgt, "blocked": blk, "score": score, "lm_vis": lm_vis, "idx": idx}
	if best.eye == Vector3.ZERO and wps.size() > 0:
		var w0: Dictionary = wps[center_idx]
		best.eye = Vector3(w0.x, float(w0.y) + 1.62, w0.z)
		best.tgt = best.eye + Vector3(0, 0, -10)
		best.blocked = 0.0
	return best

func _count_downhill_vista(eye: Vector3, look_tgt: Vector3) -> Dictionary:
	var space := get_world_3d().direct_space_state
	if space == null:
		return {"roofs": 0, "water_hits": 0}
	var fwd := (look_tgt - eye).normalized()
	var right := fwd.cross(Vector3.UP).normalized()
	if right == Vector3.ZERO: right = Vector3.RIGHT
	var up := right.cross(fwd).normalized()
	var seen := {}
	var water_hits := 0
	for ydeg in [-32.0, -16.0, 0.0, 16.0, 32.0]:
		for pdeg in [-16.0, -8.0, -1.0]:
			var d := (fwd.rotated(up, deg_to_rad(ydeg))).rotated(right, deg_to_rad(pdeg)).normalized()
			var res := space.intersect_ray(PhysicsRayQueryParameters3D.create(eye, eye + d * 185.0))
			if not res.is_empty():
				var dist := eye.distance_to(res.position)
				if dist < 10.0:
					continue
				var sh = res.collider.shape_owner_get_owner(res.collider.shape_find_owner(res.shape)) if res.has("collider") else null
				var tag := str(sh.get_meta("tag", "")) if sh else ""
				if tag.begins_with("B_"):
					seen[tag] = true
				elif tag == "water" or tag == "bridge_railing":
					water_hits += 1
	return {"roofs": seen.size(), "water_hits": water_hits}

func _center_cone_min_dist(eye: Vector3, look_tgt: Vector3) -> float:
	var space := get_world_3d().direct_space_state
	var fwd := (look_tgt - eye).normalized()
	var right := fwd.cross(Vector3.UP).normalized()
	if right == Vector3.ZERO: right = Vector3.RIGHT
	var up := right.cross(fwd).normalized()
	var min_d := 50.0
	for ydeg in [-18.0, -9.0, 0.0, 9.0, 18.0]:
		for pdeg in [-6.0, 0.0, 6.0]:
			var d := (fwd.rotated(up, deg_to_rad(ydeg))).rotated(right, deg_to_rad(pdeg)).normalized()
			if space != null:
				var q := PhysicsRayQueryParameters3D.create(eye, eye + d * 18.0)
				q.hit_from_inside = true
				q.hit_back_faces = true
				var res := space.intersect_ray(q)
				if not res.is_empty():
					min_d = minf(min_d, eye.distance_to(res.position))
			for ts in tree_spheres:
				var tc_v: Vector3 = ts.c - eye
				var prj := tc_v.dot(d)
				var tr := float(ts.r)
				if prj > -tr and (prj - tr) < min_d:
					if (tc_v - d * prj).length() < tr + 0.55:
						min_d = minf(min_d, maxf(0.0, prj - tr))
	return min_d

func _pick_lookback_cam(wps: Array) -> Dictionary:
	var max_ty := 0.0
	for t in L.terraces:
		max_ty = maxf(max_ty, float(t.y))
	var b_cent := Vector3.ZERO
	var b_cnt := 0
	for b in L.buildings:
		if float(b.base) <= max_ty * 0.72 + 2.0:
			b_cent += Vector3(b.c[0], float(b.base) + float(b.h), b.c[1])
			b_cnt += 1
	if b_cnt > 0:
		b_cent /= float(b_cnt)
	elif wps.size() > 0:
		b_cent = Vector3(wps[0].x, float(wps[0].y), wps[0].z)

	var water_focus := b_cent
	var waters: Array = L.get("water", [])
	if not waters.is_empty() and wps.size() > 0:
		water_focus = Vector3(wps[0].x, float(waters[0].get("level_m", -1.0)), wps[0].z)

	var cand_eyes: Array = []
	# 1. Upper walk waypoints + forward/lateral plaza offsets
	var lb_start := clampi(int(wps.size() * 0.98), 1, wps.size() - 1)
	var lb_end := clampi(int(wps.size() * 0.55), 1, lb_start)
	for idx in range(lb_start, lb_end - 1, -1):
		var wp: Dictionary = wps[idx]
		var to_b := Vector2(b_cent.x - wp.x, b_cent.z - wp.z).normalized()
		var lat := Vector2(-to_b.y, to_b.x)
		for f_off in [0.0, 2.0, 4.0, 6.0]:
			for l_off in [0.0, -2.4, 2.4]:
				cand_eyes.append(Vector3(wp.x + to_b.x * f_off + lat.x * l_off, float(wp.y) + 1.95, wp.z + to_b.y * f_off + lat.y * l_off))

	# 2. High terrace downhill outer rim safe standing points (inset 0.9m..2.0m from front edge)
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
			if (-in_n).dot(Vector2(b_cent.x - mid.x, b_cent.z - mid.y).normalized()) > 0.15:
				for frac in [0.18, 0.38, 0.58, 0.78]:
					for inset in [0.95, 1.85]:
						var rp := a.lerp(b, frac) + in_n * float(inset)
						cand_eyes.append(Vector3(rp.x, ty + 1.92, rp.y))

	var best_lb := {"eye": Vector3.ZERO, "tgt": Vector3.FORWARD, "score": -999.0, "blocked": 1.0, "roofs": 0, "lower_near": 1.0}
	for pass_i in 4:
		var req_clear_m: float = [10.2, 7.5, 10.2, 7.5][pass_i]
		var lower_max: float = LOOKBACK_MAX_NEAR_LOWER if pass_i < 2 else 1.0
		if best_lb.eye != Vector3.ZERO:
			break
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
			var base_yaws := [atan2(base_flat.y, base_flat.x)]
			if not waters.is_empty():
				var wf := Vector2(water_focus.x - e2.x, water_focus.z - e2.z)
				if wf.length() > 8.0:
					base_yaws.append(atan2(wf.y, wf.x))
			var p_degs := [-4.0, -6.5, -9.5] if max_ty < 8.0 else [-13.5, -16.0, -18.5]
			for byaw in base_yaws:
				for y_off_deg in [0.0, -14.0, 14.0, -28.0, 28.0]:
					var yaw_c := float(byaw) + deg_to_rad(float(y_off_deg))
					var h_dir := Vector2(cos(yaw_c), sin(yaw_c))
					for p_deg in p_degs:
						var tgt: Vector3 = e2 + Vector3(h_dir.x * 40.0, tan(deg_to_rad(float(p_deg))) * 40.0, h_dir.y * 40.0)
						var blk := _ray_fan_blocked(e2, tgt)
						if blk > 0.06:
							continue
						# Enforce > 10.0m clear cone across center ±18° fan so no roof back or trunk blocks view
						var min_c_d := _center_cone_min_dist(e2, tgt)
						if min_c_d < float(req_clear_m):
							continue
						if _trunk_in_near_view(e2, (tgt - e2).normalized()):
							continue
						var vista := _count_downhill_vista(e2, tgt)
						var roofs: int = vista.roofs
						var w_hits: int = vista.water_hits
						var score: float = float(roofs) * 2.4 + float(w_hits) * 3.2 + minf(min_c_d, 28.0) * 0.25 + e2.y * 0.14 + minf(wall_d, 5.0) * 0.25 - blk * 15.0
						if score > best_lb.score:
							var lfs := _frame_stats(e2, (tgt - e2).normalized(), e2.y - 1.92, 10, 8)
							if float(lfs.lower_near) > lower_max:
								continue
							best_lb = {"eye": e2, "tgt": tgt, "score": score, "blocked": blk, "roofs": roofs, "lower_near": float(lfs.lower_near)}

	if best_lb.eye == Vector3.ZERO and wps.size() > 2:
		var top_wp: Dictionary = wps[wps.size() - 1]
		best_lb.eye = Vector3(top_wp.x, float(top_wp.y) + 2.2, top_wp.z)
		best_lb.tgt = Vector3(b_cent.x, best_lb.eye.y - 8.0, b_cent.z)
		best_lb.blocked = _ray_fan_blocked(best_lb.eye, best_lb.tgt)
	return best_lb

func _view_depth_stats() -> Dictionary:
	# Generic walk-view measure for the visual gate: cast a 32x18 ray grid through the CURRENT camera.
	# depth_p10_m = 10th-percentile hit distance (how close the nearest tenth of the frame is);
	# sky_share = rays that hit nothing within 600 m. Tree crowns have no collider, so they count as open view.
	var space := get_world_3d().direct_space_state
	var vp := get_viewport().get_visible_rect().size
	var ds: Array = []
	var sky := 0
	var n := 0
	for gy in 18:
		for gx in 32:
			var sp := Vector2((gx + 0.5) / 32.0 * vp.x, (gy + 0.5) / 18.0 * vp.y)
			var o := cam.project_ray_origin(sp)
			var q := PhysicsRayQueryParameters3D.create(o, o + cam.project_ray_normal(sp) * 600.0)
			var hit := space.intersect_ray(q)
			n += 1
			if hit.is_empty():
				sky += 1
			else:
				ds.append(o.distance_to(hit.position))
	ds.sort()
	var p10 := 600.0
	if ds.size() > 0:
		p10 = float(ds[int(floor(0.10 * float(n)))]) if int(floor(0.10 * float(n))) < ds.size() else 600.0
	return {"depth_p10_m": snappedf(p10, 0.1), "sky_share": snappedf(float(sky) / float(n), 0.001)}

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
			if absf(med_ren - med_ref) > 0.06:
				var cur_exp := world_env.environment.tonemap_exposure
				world_env.environment.tonemap_exposure = clampf(cur_exp * pow(med_ref / maxf(med_ren, 0.05), 0.72), 0.78, 1.12)
				await _frames(6)
				await _shot(p_shot)
				if ren_img.load(p_shot) == OK:
					med_ren = _median_luma(ren_img)

	var crown_lower := _crown_cover_lower(0.4)
	get_window().size = Vector2i(1280, 720)
	await _frames(4)
	var wps: Array = L.walk.get("waypoints", [])
	player.set_physics_process(false)
	var shot_reports := []
	var stops := [0.08, 0.30, 0.56, 0.94]
	cam.projection = Camera3D.PROJECTION_PERSPECTIVE
	cam.fov = 62.0
	var shot_set := _pick_walk_shot_set(wps, stops) if wps.size() >= 3 else []
	for k in shot_set.size():
		var pick: Dictionary = shot_set[k]
		cam.global_position = pick.eye
		cam.look_at(pick.tgt, Vector3.UP)
		cam.make_current()
		var sname := "walk_%d.png" % k
		await _shot(dir + "/" + sname)
		var dstat := _view_depth_stats()
		var blk := _ray_fan_blocked(pick.eye, pick.tgt)
		shot_reports.append({
			"shot": sname,
			"street": str(wps[int(pick.idx)].get("street", "")),
			"centre_offset_m": snappedf(float(pick.centre_off_m), 0.01) if is_finite(float(pick.centre_off_m)) else -1.0,
			"forward_clear_m": snappedf(float(pick.clear_m), 0.1),
			"pitch_deg": snappedf(float(pick.pitch), 0.1),
			"blocked_ratio": snappedf(blk, 0.01),
			"near_wall_fill": snappedf(float(pick.get("near_fill", 0.0)), 0.01),
			"landmark_visible": bool(pick.lm_vis),
			"water_share": snappedf(float(pick.water), 0.01),
			"view_mode": str(pick.mode),
			"waypoint_idx": int(pick.idx),
			"hero": bool(pick.get("hero", false)),
			"depth_p10_m": dstat.depth_p10_m,
			"sky_share": dstat.sky_share,
			"sky_pred": snappedf(float(pick.get("sky_pred", -1.0)), 0.01),
			"open_side": snappedf(float(pick.get("open_side", -1.0)), 0.01),
			"near_mass": snappedf(float(pick.get("near_mass", -1.0)), 0.01),
			"slope_side": snappedf(float(pick.get("slope_side", -1.0)), 0.01),
			"landmark_focal_axis": bool(pick.get("lm_focus", false)),
			"enclosure_sides": int(pick.get("enclosure", 0)),
			"clear": bool(pick.ok),
		})
	if wps.size() > 4:
		var best_lb := _pick_lookback_cam(wps)
		cam.global_position = best_lb.eye
		cam.look_at(best_lb.tgt, Vector3.UP)
		cam.make_current()
		await _shot(dir + "/lookback.png")
		var lstat := _view_depth_stats()
		shot_reports.append({
			"shot": "lookback.png",
			"depth_p10_m": lstat.depth_p10_m,
			"sky_share": lstat.sky_share,
			"blocked_ratio": snappedf(best_lb.blocked, 0.01),
			"downhill_roofs": int(best_lb.get("roofs", 0)),
			"lower_near_15m": snappedf(float(best_lb.get("lower_near", -1.0)), 0.01),
			"clear": best_lb.blocked <= 0.15 and float(best_lb.get("lower_near", 1.0)) <= LOOKBACK_MAX_NEAR_LOWER,
		})
	top_view()
	await _shot(dir + "/top.png")

	var cap_rep := {
		"luminance_ref": snappedf(med_ref, 0.001),
		"luminance_render": snappedf(med_ren, 0.001),
		"luminance_delta": snappedf(med_ren - med_ref, 0.001),
		"exposure_used": snappedf(world_env.environment.tonemap_exposure, 0.001),
		"painting_lower40_crown_cover": snappedf(crown_lower, 0.001),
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
		var w0 := _pick_street_cam(wps, int(0.1 * (wps.size() - 1)))
		var w2 := _pick_street_cam(wps, int(0.65 * (wps.size() - 1)))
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

# ---------------- M1 handoff bundle: --bundle=<abs dir> ----------------
# clay_painting / clay_section / clay_nolli diagnostics, depth passes, cameras.json and a cross-engine whitebox.glb
const BUNDLE_FAR_M := 600.0
const DEPTH_SHADER := """
shader_type spatial;
render_mode unshaded, cull_disabled, fog_disabled, depth_draw_always;
uniform float far_m = 600.0;
uniform bool compensate = true;
uniform bool calib = false;
uniform sampler2D alpha_tex : filter_linear_mipmap;
uniform bool use_alpha = false;
float s2l(float c) { return c <= 0.04045 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4); }
void fragment() {
	if (use_alpha && texture(alpha_tex, UV).a < 0.5) { discard; }
	float d = clamp(-VERTEX.z / far_m, 0.0, 1.0);
	float v = floor(d * 65535.0 + 0.5);
	float hi = floor(v / 256.0);
	float lo = v - hi * 256.0;
	vec3 enc = vec3(hi / 255.0, lo / 255.0, 128.0 / 255.0);
	ALBEDO = compensate ? vec3(s2l(enc.r), s2l(enc.g), s2l(enc.b)) : enc;
	if (calib) { float k = floor(SCREEN_UV.x * 256.0) / 255.0; ALBEDO = vec3(k, k, k); }
}
"""

func _bundle(dir: String) -> void:
	DirAccess.make_dir_recursive_absolute(dir)
	player.set_physics_process(false)
	var size: Array = L.camera.get("size_px", [768, 960])
	var pw := int(float(size[0]) * 960.0 / float(size[1]))
	await _frames(8)
	if options.has("glb_only"):   # re-export only the whitebox (clay / depth / cameras already written)
		var rep0 := _export_whitebox(dir + "/whitebox.glb")
		var f0 := FileAccess.open(dir + "/bundle_report.json", FileAccess.WRITE)
		f0.store_string(JSON.stringify(rep0, "  "))
		f0.close()
		print("bundle OK (glb only) -> ", dir)
		get_tree().quit(0)
		return
	# 1. cameras first (the walk / lookback selectors read the finished scene through physics)
	var wps: Array = L.walk.get("waypoints", [])
	var specs := [{"name": "painting", "role": "painting", "w": pw, "h": 960}]
	specs.append({"name": "elevated_45", "role": "overview", "w": 1280, "h": 720})
	specs.append({"name": "elevated_45_back", "role": "overview", "w": 1280, "h": 720, "flip": true})   # covers faces the painter never sees
	if wps.size() >= 3:
		var shot_set := _pick_walk_shot_set(wps, [0.08, 0.30, 0.56, 0.94])
		for k in shot_set.size():
			specs.append({"name": "walk_%d" % k, "role": "walk", "w": 1280, "h": 720, "eye": shot_set[k].eye, "tgt": shot_set[k].tgt,
				"street": str(wps[int(shot_set[k].idx)].get("street", ""))})
	if wps.size() > 4:
		var lb := _pick_lookback_cam(wps)
		specs.append({"name": "lookback", "role": "lookback", "w": 1280, "h": 720, "eye": lb.eye, "tgt": lb.tgt})
	# --keep_cams=<cameras.json>: reuse the walk / lookback poses of an earlier bundle (geometry edits such as new
	# foliage must not move the cameras the M2 restyles were painted for)
	if options.has("keep_cams"):
		var kj: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(str(options.keep_cams)))
		var prev := {}
		for pc in kj.cameras:
			prev[str(pc.name)] = pc
		for c in specs:
			if str(c.role) in ["walk", "lookback"] and prev.has(str(c.name)):
				var pc: Dictionary = prev[str(c.name)]
				var e := Vector3(float(pc.eye[0]), float(pc.eye[1]), float(pc.eye[2]))
				c["eye"] = e
				c["tgt"] = e + Vector3(float(pc.forward[0]), float(pc.forward[1]), float(pc.forward[2])) * 10.0
	# --bundle_cams=<json> {cameras: [{name, eye, tgt, w, h, street?}]}: extra street cameras ONLY (M2 close-up skin):
	# clay / depth / id frames + cameras_extra.json / ids_extra.json in <dir>; no diagnostics, no glb, cameras.json untouched
	var extra_only := options.has("bundle_cams")
	var sec := {}
	var nolli := {}
	if extra_only:
		specs = []
		var ej: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(str(options.bundle_cams)))
		for c in ej.cameras:
			specs.append({"name": str(c.name), "role": "walk", "w": int(c.get("w", 1280)), "h": int(c.get("h", 720)),
				"eye": Vector3(float(c.eye[0]), float(c.eye[1]), float(c.eye[2])),
				"tgt": Vector3(float(c.tgt[0]), float(c.tgt[1]), float(c.tgt[2])), "street": str(c.get("street", ""))})
	else:
		# 2. clay diagnostics
		_apply_clay()
		get_window().size = Vector2i(pw, 960)
		await _frames(4)
		painting_view()
		await _shot(dir + "/clay_painting.png")
		get_window().size = Vector2i(1600, 800)
		await _frames(4)
		sec = _section_view()
		await _shot(dir + "/clay_section.png")
		get_window().size = Vector2i(1024, 1024)
		await _frames(4)
		nolli = _apply_nolli()
		top_view()
		await _shot(dir + "/clay_nolli.png")
	# 3. clay frame for every camera (M2 restyle input), then depth passes + calibrated camera records
	_apply_clay()
	for c in specs:
		get_window().size = Vector2i(int(c.w), int(c.h))
		await _frames(4)
		_set_bundle_cam(c)
		await _shot(dir + "/clay_view_%s.png" % str(c.name))
	# 3a. flat-light clay (M2 input for sources with little shading): no cast shadows, faces differ only slightly
	_clay_flat_light()
	for c in specs:
		get_window().size = Vector2i(int(c.w), int(c.h))
		await _frames(4)
		_set_bundle_cam(c)
		await _shot(dir + "/clay_flat_view_%s.png" % str(c.name))
	_apply_depth()
	var cams := []
	var depth_mode := ""
	for c in specs:
		get_window().size = Vector2i(int(c.w), int(c.h))
		await _frames(4)
		_set_bundle_cam(c)
		var dres: Dictionary = await _depth_pass(dir, str(c.name), depth_mode)
		depth_mode = str(dres.mode)
		var rec := _cam_record(c)
		rec["depth"] = dres.files
		cams.append(rec)
	# 3b. object-id pass per camera (M2 bake masks): every mesh node gets a coarse code colour (16-level steps)
	var ids := _apply_ids()
	for c in specs:
		get_window().size = Vector2i(int(c.w), int(c.h))
		await _frames(4)
		_set_bundle_cam(c)
		await _shot(dir + "/id_%s.png" % str(c.name))
	var fi := FileAccess.open(dir + ("/ids_extra.json" if extra_only else "/ids.json"), FileAccess.WRITE)
	fi.store_string(JSON.stringify({"code": "index = rq + 16 * gq + 256 * bq, q = round((LUT[byte] - 8) / 16); 0 = background",
		"lut": Array(depth_lut), "nodes": ids}, "  "))
	fi.close()
	var cj := {"schema": "image-to-city/cameras-1", "glb": "whitebox.glb", "units": "metres",
		"axes": "Y up, right-handed, camera looks along -Z (glTF / Godot); world_from_camera is row-major 4x4",
		"depth": {"far_m": BUNDLE_FAR_M, "exr": "linear view-space depth in metres (float); sky = far_m",
			"png16": "R = high byte, G = low byte of round(depth / far_m * 65535)", "preview": "8-bit disparity (near = white)",
			"readback": depth_mode},
		"section": sec, "nolli": nolli, "cameras": cams}
	var f := FileAccess.open(dir + ("/cameras_extra.json" if extra_only else "/cameras.json"), FileAccess.WRITE)
	f.store_string(JSON.stringify(cj, "  "))
	f.close()
	if extra_only:
		print("bundle OK (extra cameras only) -> ", dir)
		get_tree().quit(0)
		return
	# 4. cross-engine whitebox (skip with --no_glb and run --glb_only separately when memory is tight)
	if options.has("no_glb"):
		print("bundle OK (no glb) -> ", dir)
		get_tree().quit(0)
		return
	var rep := _export_whitebox(dir + "/whitebox.glb")
	var f2 := FileAccess.open(dir + "/bundle_report.json", FileAccess.WRITE)
	f2.store_string(JSON.stringify(rep, "  "))
	f2.close()
	print("bundle OK -> ", dir)
	get_tree().quit(0)

const M2_SKIN_SHADER := """
shader_type spatial;
render_mode unshaded, cull_disabled;
uniform sampler2D albedo_tex : source_color, filter_linear_mipmap;
uniform sampler2D mask_tex : filter_linear_mipmap;
uniform bool has_mask = false;
uniform sampler2D d_wall : filter_linear_mipmap, repeat_enable;
uniform sampler2D d_masonry : filter_linear_mipmap, repeat_enable;
uniform sampler2D d_roof : filter_linear_mipmap, repeat_enable;
uniform sampler2D d_ground : filter_linear_mipmap, repeat_enable;
uniform sampler2D d_foliage : filter_linear_mipmap, repeat_enable;
uniform int cls = 0;
uniform vec4 tiles = vec4(2.0, 1.6, 1.2, 2.5);
uniform float tile_fol = 1.5;
uniform float s_obs = 0.35;
uniform float s_unobs = 0.9;
uniform float near_m = 8.0;
uniform float far_m = 45.0;
varying vec3 wpos;
varying vec3 wn;
void vertex() {
	wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	wn = normalize((MODEL_MATRIX * vec4(NORMAL, 0.0)).xyz);
}
float tri(sampler2D t, vec3 p, vec3 n, float m) {
	vec3 w = pow(abs(n), vec3(4.0));
	w /= (w.x + w.y + w.z + 1e-5);
	return texture(t, p.zy / m).r * w.x + texture(t, p.xz / m).r * w.y + texture(t, p.xy / m).r * w.z;
}
void fragment() {
	vec3 macro = texture(albedo_tex, UV).rgb;
	float mask = has_mask ? texture(mask_tex, UV).r : 1.0;
	vec3 n = normalize(wn);
	float d = 0.5;
	if (cls == 2) { d = tri(d_foliage, wpos, n, tile_fol); }
	else if (cls == 1) { d = abs(n.y) > 0.6 ? tri(d_ground, wpos, n, tiles.w) : tri(d_masonry, wpos, n, tiles.y); }
	else if (cls == 0) { d = n.y > 0.45 ? tri(d_roof, wpos, n, tiles.z) : tri(d_wall, wpos, n, tiles.x); }
	float dist = length(CAMERA_POSITION_WORLD - wpos);
	float fade = 1.0 - smoothstep(near_m, far_m, dist);
	float st = mix(s_unobs, s_obs, clamp(mask, 0.0, 1.0)) * mix(0.15, 1.0, fade);
	ALBEDO = clamp(macro * (1.0 + (d - 0.5) * 4.0 * st), 0.0, 1.0);
}
"""
const M2_WATER_SHADER := """
shader_type spatial;
render_mode unshaded, cull_disabled;
uniform vec3 deep : source_color;
uniform vec3 shallow : source_color;
uniform vec3 sky_h : source_color;
uniform vec3 sky_z : source_color;
varying vec3 wpos;
void vertex() {
	wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}
float h21(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float vn(vec2 p) {
	vec2 i = floor(p); vec2 f = fract(p); f = f * f * (3.0 - 2.0 * f);
	return mix(mix(h21(i), h21(i + vec2(1, 0)), f.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), f.x), f.y);
}
void fragment() {
	vec3 v = normalize(CAMERA_POSITION_WORLD - wpos);
	float t = TIME * 0.25;
	// soft, irregular ripples (value noise, two drifting octaves stretched across the flow) - no regular grid
	vec2 q = vec2(wpos.x * 0.35, wpos.z * 1.1);
	float r = (vn(q + vec2(t, 0.3 * t)) * 0.65 + vn(q * 2.7 - vec2(0.6 * t, t)) * 0.35) * 2.0 - 1.0;
	float fres = pow(1.0 - clamp(v.y, 0.0, 1.0), 3.0);
	vec3 base = mix(deep, shallow, clamp(0.18 + 0.12 * r, 0.0, 1.0));
	vec3 refl = mix(sky_h, sky_z, 0.3);
	ALBEDO = mix(base, refl, clamp(fres * 0.65 + 0.04 * r, 0.0, 0.85));
}
"""

func _glb_view(glb: String, cams_path: String, out_dir: String) -> void:
	# Render any whitebox / skinned .glb from the calibrated cameras of a cameras.json (consumer-side check of the
	# M1 handoff bundle): textures shown unshaded (the painting already carries its light), collision group hidden.
	DirAccess.make_dir_recursive_absolute(out_dir)
	if not _glb_load(glb, {}):
		get_tree().quit(1)
		return
	var cj: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(cams_path))
	for c in cj.cameras:
		var w := int(c.width)
		var h := int(c.height)
		get_window().size = Vector2i(w, h)
		await _frames(4)
		_glb_cam(c, w, h)
		await _shot(out_dir + "/%s.png" % str(c.name))
	print("glbview OK -> ", out_dir)
	get_tree().quit(0)

func _glb_cam(c: Dictionary, w: int, h: int) -> void:
	# calibrated pinhole from a cameras.json record (row-major world_from_camera + pixel intrinsics, any principal point)
	var m: Array = c.world_from_camera
	var basis := Basis(Vector3(m[0][0], m[1][0], m[2][0]), Vector3(m[0][1], m[1][1], m[2][1]), Vector3(m[0][2], m[1][2], m[2][2]))
	cam.global_transform = Transform3D(basis, Vector3(m[0][3], m[1][3], m[2][3]))
	var k: Dictionary = c.intrinsics
	var near := 0.1
	cam.keep_aspect = Camera3D.KEEP_HEIGHT
	cam.set_frustum(float(h) / float(k.fy) * near, Vector2((w * 0.5 - float(k.cx)) / float(k.fx) * near, (float(k.cy) - h * 0.5) / float(k.fy) * near), near, 2000.0)
	cam.make_current()

func _video_frames(job_path: String) -> void:
	# --video_frames=<job.json>: {glb, out, width, height, clay?, sun_az_deg?, sun_alt_deg?, frames: [cameras.json records]}
	# One window size for the whole sequence, 4x MSAA, two settle frames per shot -> clean 30 fps PNG sequences.
	var job: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(job_path))
	var out_dir := str(job.out)
	DirAccess.make_dir_recursive_absolute(out_dir)
	if not _glb_load(str(job.glb), job):
		get_tree().quit(1)
		return
	var w := int(job.width)
	var h := int(job.height)
	get_window().size = Vector2i(w, h)
	get_viewport().msaa_3d = Viewport.MSAA_4X
	await _frames(8)
	var fr: Array = job.frames
	for i in fr.size():
		_glb_cam(fr[i], w, h)
		await _frames(2)
		await RenderingServer.frame_post_draw
		var img := get_viewport().get_texture().get_image()
		if img.get_width() != w or img.get_height() != h:
			print("video_frames FAILED size ", img.get_size(), " != ", Vector2i(w, h))
			get_tree().quit(2)
			return
		img.save_png(out_dir + "/f_%04d.png" % i)
	print("video_frames OK ", fr.size(), " -> ", out_dir)
	get_tree().quit(0)

func _glb_load(glb: String, job: Dictionary) -> bool:
	# shared by --glbview / --video_frames: load the .glb, apply M2 skin / water shaders (or lit matte clay when
	# job.clay is true), hide colliders, set the background, add the camera
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if doc.append_from_file(glb, state) != OK:
		print("glbview FAILED load ", glb)
		return false
	var scene := doc.generate_scene(state)
	add_child(scene)
	var clay := bool(job.get("clay", false))
	var clay_mat := StandardMaterial3D.new()
	clay_mat.albedo_color = Color(str(job.get("clay_color", "#9c9890")))
	clay_mat.roughness = 1.0
	clay_mat.metallic_specular = 0.0
	clay_mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	var hi: Dictionary = job.get("highlight", {})
	# M2 v2 environment (sky / water palettes, detail layer) written by tools/m2_skin/bake_skin.py next to the glb
	var envp := glb.get_base_dir() + "/m2_env.json"
	var m2env: Dictionary = {}
	if FileAccess.file_exists(envp) and not clay:
		m2env = JSON.parse_string(FileAccess.get_file_as_string(envp))
	var skin_sh: Shader = null
	var water_sh: Shader = null
	var details := {}
	if not m2env.is_empty():
		skin_sh = Shader.new()
		skin_sh.code = M2_SKIN_SHADER
		water_sh = Shader.new()
		water_sh.code = M2_WATER_SHADER
		var dd: Dictionary = m2env.detail
		for k in ["wall", "masonry", "roof", "ground", "foliage"]:
			var img := Image.new()
			if img.load(ProjectSettings.globalize_path("res://" + str(dd.dir) + "/" + str(dd.textures[k]))) == OK:
				img.generate_mipmaps()
				details[k] = ImageTexture.create_from_image(img)
	var cls_of := {"buildings": 0, "landmarks": 0, "terraces": 1, "streets": 1, "vegetation": 2, "context": 3}
	var stack := [[scene, 3]]
	while not stack.is_empty():
		var item: Array = stack.pop_back()
		var cur: Node = item[0]
		var cls: int = item[1]
		var nm := str(cur.name)
		if nm == "colliders" and cur is Node3D:
			(cur as Node3D).visible = false          # *_col collision meshes never render
			continue
		if cls_of.has(nm):
			cls = int(cls_of[nm])
		if cur is MeshInstance3D:
			var mi := cur as MeshInstance3D
			if clay:
				mi.material_override = clay_mat   # every surface, including ones without a material
				if hi.has(nm):   # job.highlight {node name: colour}: tint one object (e.g. the street a patch edited)
					var hm := clay_mat.duplicate() as StandardMaterial3D
					hm.albedo_color = Color(str(hi[nm]))
					mi.material_override = hm
			if nm == "Sky" or options.has("debug_nodes"):
				print("glbview node ", nm, " visible=", mi.is_visible_in_tree(), " aabb=", mi.get_aabb(), " surfaces=", mi.mesh.get_surface_count(), " mat=", mi.mesh.surface_get_material(0))
			for si in (0 if clay else mi.mesh.get_surface_count()):
				var m := mi.mesh.surface_get_material(si)
				if not (m is BaseMaterial3D):
					continue
				var bm := m as BaseMaterial3D
				if skin_sh != null and (nm == "Water" or nm.begins_with("Water_") or str(bm.resource_name) == "m2_water"):
					var wm := ShaderMaterial.new()
					wm.shader = water_sh
					var wp = m2env.get("water", {}).get("palette", null)
					var deep := Color8(40, 60, 64)
					var shallow := Color8(90, 110, 110)
					if wp != null:
						deep = Color8(int(wp.deep[0]), int(wp.deep[1]), int(wp.deep[2]))
						shallow = Color8(int(wp.shallow[0]), int(wp.shallow[1]), int(wp.shallow[2]))
					var sk: Dictionary = m2env.sky
					wm.set_shader_parameter("deep", deep)
					wm.set_shader_parameter("shallow", shallow)
					wm.set_shader_parameter("sky_h", Color8(int(sk.horizon[0]), int(sk.horizon[1]), int(sk.horizon[2])))
					wm.set_shader_parameter("sky_z", Color8(int(sk.zenith[0]), int(sk.zenith[1]), int(sk.zenith[2])))
					mi.set_surface_override_material(si, wm)
				elif skin_sh != null and bm.albedo_texture != null and nm != "Sky":
					var sm := ShaderMaterial.new()
					sm.shader = skin_sh
					sm.set_shader_parameter("albedo_tex", bm.albedo_texture)
					sm.set_shader_parameter("has_mask", bm.ao_texture != null)
					if bm.ao_texture != null:
						sm.set_shader_parameter("mask_tex", bm.ao_texture)
					for k in details:
						sm.set_shader_parameter("d_" + str(k), details[k])
					var dd2: Dictionary = m2env.detail
					var mt: Dictionary = dd2.metres_per_tile
					sm.set_shader_parameter("tiles", Vector4(float(mt.wall), float(mt.masonry), float(mt.roof), float(mt.ground)))
					sm.set_shader_parameter("tile_fol", float(mt.foliage))
					sm.set_shader_parameter("s_obs", float(dd2.strength_observed))
					sm.set_shader_parameter("s_unobs", float(dd2.strength_unobserved))
					sm.set_shader_parameter("near_m", float(dd2.near_m))
					sm.set_shader_parameter("far_m", float(dd2.far_m))
					sm.set_shader_parameter("cls", cls)
					mi.set_surface_override_material(si, sm)
				else:
					var m2 := bm.duplicate() as BaseMaterial3D
					m2.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
					m2.cull_mode = BaseMaterial3D.CULL_DISABLED
					m2.metallic_specular = 0.0
					m2.roughness = 1.0
					mi.set_surface_override_material(si, m2)
		for ch in cur.get_children():
			stack.append([ch, cls])
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color("#ece6d8")
	if not m2env.is_empty():
		var hz: Array = m2env.sky.horizon
		env.background_color = Color8(int(hz[0]), int(hz[1]), int(hz[2]))
	var we := WorldEnvironment.new()
	we.environment = env
	add_child(we)
	if clay:
		# lit matte clay (same recipe as _apply_clay / _environment): white ambient 0.18, linear tonemap, one sun
		env.background_color = Color(str(job.get("background", "#eceae6")))
		env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
		env.ambient_light_color = Color(1, 1, 1)
		env.ambient_light_energy = float(job.get("ambient_energy", 0.18))
		env.tonemap_mode = Environment.TONE_MAPPER_LINEAR
		env.tonemap_white = 2.4
		var az := deg_to_rad(float(job.get("sun_az_deg", -140.0)))
		var alt := deg_to_rad(float(job.get("sun_alt_deg", 44.0)))
		var sun := DirectionalLight3D.new()
		sun.light_color = Color(1.0, 0.985, 0.955)
		sun.light_energy = float(job.get("sun_energy", 1.0))
		sun.shadow_enabled = true
		sun.shadow_bias = 0.12
		sun.shadow_normal_bias = 2.0
		sun.shadow_blur = 1.6
		sun.directional_shadow_max_distance = 280.0
		add_child(sun)
		sun.look_at_from_position(Vector3(cos(alt) * sin(az), sin(alt), -cos(alt) * cos(az)) * 100.0, Vector3.ZERO, Vector3.UP)
	add_child(cam)
	return true

func _apply_clay() -> void:
	# uniform matte neutral clay: no textures, no specular, no ink, no sky, no fog
	var clay := StandardMaterial3D.new()
	clay.albedo_color = Color("#9c9890")   # mid clay: lit faces stay below white under the 1.0 sun
	clay.roughness = 1.0
	clay.metallic = 0.0
	clay.metallic_specular = 0.0
	clay.cull_mode = BaseMaterial3D.CULL_DISABLED
	var clay_leaf := clay.duplicate() as StandardMaterial3D   # leaf cards keep their brush silhouette in clay
	clay_leaf.albedo_texture = _leaf_material().albedo_texture
	clay_leaf.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA_SCISSOR
	clay_leaf.alpha_scissor_threshold = 0.5
	clay_leaf.albedo_color = Color("#b8b3a8")   # bright neutral clay foliage (never an ink blot)
	var clay_pave := clay.duplicate() as StandardMaterial3D   # paving 4 cm over terraces: no shadow-acne stripes
	clay_pave.disable_receive_shadows = true
	var st_ids_clay := {}
	for s2 in L.get("streets", []):
		st_ids_clay[str(s2.id)] = true
	for ch in geo.get_children():
		if ch is MeshInstance3D:
			if str(ch.name).ends_with("_Ink"):
				ch.visible = false
			else:
				ch.visible = true
				ch.material_override = clay_leaf if str(ch.name).ends_with("_leaves") else (clay_pave if st_ids_clay.has(str(ch.name)) else clay)
	for ch in get_children():
		if ch is MeshInstance3D and str(ch.name) == "SkyDome":
			ch.visible = false
	var env: Environment = world_env.environment
	env.fog_enabled = false
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color("#eceae6")
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(1, 1, 1)
	env.ambient_light_energy = 0.62   # soft studio fill: shaded walls stay mid-grey, never black
	for ch in get_children():
		if ch is DirectionalLight3D:
			(ch as DirectionalLight3D).light_energy = 0.46
			(ch as DirectionalLight3D).shadow_blur = 2.5
			(ch as DirectionalLight3D).shadow_bias = 0.35          # no self-shadow acne stripes on long paved strips
			(ch as DirectionalLight3D).shadow_normal_bias = 4.0
			(ch as DirectionalLight3D).directional_shadow_max_distance = 120.0   # finer depth steps: paving 4 cm over a terrace
			(ch as DirectionalLight3D).directional_shadow_mode = DirectionalLight3D.SHADOW_PARALLEL_4_SPLITS
			(ch as DirectionalLight3D).shadow_enabled = not options.has("clay_no_shadow")

func _clay_flat_light() -> void:
	# ambient-dominated clay: lit and shaded faces of one volume differ by ~10 % value, nothing casts a shadow
	world_env.environment.ambient_light_energy = 0.9
	for ch in get_children():
		if ch is DirectionalLight3D:
			(ch as DirectionalLight3D).light_energy = 0.12
			(ch as DirectionalLight3D).shadow_enabled = false

func _section_view() -> Dictionary:
	# orthographic camera standing ON the section line, looking along its normal; the near clip plane is the cut
	var secs: Array = L.get("sections", [])
	var a: Vector2
	var b: Vector2
	var src := "spec.sections[0]"
	var lm_c := Vector2.ZERO
	if not L.landmarks.is_empty():
		lm_c = Vector2(L.landmarks[0].c[0], L.landmarks[0].c[1])
	if secs.size() > 0:
		a = Vector2(secs[0].a[0], secs[0].a[1])
		b = Vector2(secs[0].b[0], secs[0].b[1])
	else:
		var k: Dictionary = L.camera
		a = Vector2(k.eye[0], k.eye[2])
		b = lm_c + (lm_c - a).normalized() * 30.0
		src = "painting eye -> primary landmark"
	var length := maxf(a.distance_to(b), 10.0)
	var dir := (b - a) / length
	var nrm := Vector2(-dir.y, dir.x)
	var top := 0.0
	for t in L.terraces:
		top = maxf(top, float(t.y))
	for l in L.landmarks:
		top = maxf(top, float(l.get("apex_y", float(l.base) + float(l.h))))
	var lo := -6.0
	var hi := top + 12.0
	var aspect := 1600.0 / 800.0
	cam.projection = Camera3D.PROJECTION_ORTHOGONAL
	cam.keep_aspect = Camera3D.KEEP_WIDTH
	cam.size = maxf(length * 1.08, (hi - lo) * aspect)
	cam.near = 0.02
	cam.far = 900.0
	var mid := (a + b) * 0.5
	cam.global_position = Vector3(mid.x, (lo + hi) * 0.5, mid.y)
	cam.look_at(cam.global_position + Vector3(nrm.x, 0.0, nrm.y), Vector3.UP)
	cam.make_current()
	return {"source": src, "a_xz": [a.x, a.y], "b_xz": [b.x, b.y], "look_dir_xz": [nrm.x, nrm.y], "y_range": [lo, hi]}

func _apply_nolli() -> Dictionary:
	# figure-ground: building / landmark solids black, everything walkable or open white; trees / ridges hidden
	var black := StandardMaterial3D.new()
	black.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	black.albedo_color = Color.BLACK
	var white := StandardMaterial3D.new()
	white.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	white.albedo_color = Color.WHITE
	var nb := 0
	for ch in geo.get_children():
		if not (ch is MeshInstance3D): continue
		var nm := str(ch.name)
		if nm.ends_with("_Ink") or veg_nodes.has(nm) or nm in ["Ridges", "Hill"]:
			ch.visible = false
		elif nm.begins_with("B_") or nm.begins_with("LM_"):
			ch.material_override = black
			nb += 1
		else:
			ch.material_override = white
	world_env.environment.background_color = Color.WHITE
	return {"solid_nodes": nb, "rule": "black = B_* and LM_* nodes, white = terraces / streets / water / ground"}

func _apply_ids() -> Dictionary:
	var sh := Shader.new()
	sh.code = "shader_type spatial;
render_mode unshaded, cull_disabled, fog_disabled;
uniform vec3 code;
uniform sampler2D alpha_tex : filter_linear_mipmap;
uniform bool use_alpha = false;
void fragment() { if (use_alpha && texture(alpha_tex, UV).a < 0.5) { discard; } ALBEDO = code; }
"
	var ids := {}
	var i := 0
	for ch in geo.get_children():
		if not (ch is MeshInstance3D): continue
		var nm := str(ch.name)
		if nm.ends_with("_Ink"):
			ch.visible = false
			continue
		i += 1
		ids[nm] = i
		var m := ShaderMaterial.new()
		m.shader = sh
		m.set_shader_parameter("code", Vector3(float((i % 16) * 16 + 8), float(((i / 16) % 16) * 16 + 8), float((i / 256) * 16 + 8)) / 255.0)
		if nm.ends_with("_leaves"):
			m.set_shader_parameter("use_alpha", true)
			m.set_shader_parameter("alpha_tex", _leaf_material().albedo_texture)
		ch.material_override = m
		ch.visible = true
	world_env.environment.background_color = Color.BLACK
	return ids

func _apply_depth() -> void:
	var sh := Shader.new()
	sh.code = DEPTH_SHADER
	var dm := ShaderMaterial.new()
	dm.shader = sh
	dm.set_shader_parameter("far_m", BUNDLE_FAR_M)
	var dm_leaf := dm.duplicate() as ShaderMaterial
	dm_leaf.set_shader_parameter("use_alpha", true)
	dm_leaf.set_shader_parameter("alpha_tex", _leaf_material().albedo_texture)
	for ch in geo.get_children():
		if ch is MeshInstance3D:
			var nm := str(ch.name)
			ch.visible = not nm.ends_with("_Ink")
			ch.material_override = dm_leaf if nm.ends_with("_leaves") else dm
	world_env.environment.background_color = Color8(255, 255, 128)
	world_env.environment.ambient_light_energy = 0.0

func _set_bundle_cam(c: Dictionary) -> void:
	cam.keep_aspect = Camera3D.KEEP_HEIGHT
	if str(c.role) == "painting":
		cam.projection = Camera3D.PROJECTION_PERSPECTIVE
		painting_view()
		return
	cam.projection = Camera3D.PROJECTION_PERSPECTIVE
	cam.near = 0.3     # depth precision: paving 4 cm above a terrace must not z-fight at 60 m (walk eyes keep > 0.3 m clear)
	cam.far = 2000.0
	if str(c.role) == "overview":
		var k: Dictionary = L.camera
		var yaw := float(k.yaw)
		var fwd_h := Vector3(sin(yaw), 0.0, -cos(yaw)) * (-1.0 if bool(c.get("flip", false)) else 1.0)
		var e: Array = L.extent_m
		var top := 0.0
		for t in L.terraces:
			top = maxf(top, float(t.y))
		var centre := Vector3(0.0, top * 0.5, 0.0)
		cam.fov = 45.0
		var dist := maxf(float(e[0]), float(e[1])) * 0.62 / tan(deg_to_rad(22.5)) * 0.5   # the built site fills the frame
		cam.global_position = centre - fwd_h * dist * cos(deg_to_rad(45.0)) + Vector3.UP * dist * sin(deg_to_rad(45.0))
		cam.look_at(centre, Vector3.UP)
	else:
		cam.fov = 62.0
		cam.global_position = c.eye
		cam.look_at(c.tgt, Vector3.UP)
	cam.make_current()

func _cam_record(c: Dictionary) -> Dictionary:
	# calibrated pinhole intrinsics measured from the live camera (exact for the lens-shift painting frustum too)
	var t := cam.global_transform
	var fwd := -t.basis.z
	var p0 := t.origin + fwd * 10.0
	var pp := cam.unproject_position(p0)
	var px := cam.unproject_position(p0 + t.basis.x * 1.0)
	var py := cam.unproject_position(p0 + t.basis.y * 1.0)
	var fx := (px.x - pp.x) * 10.0
	var fy := (pp.y - py.y) * 10.0
	var b := t.basis
	var m := [[b.x.x, b.y.x, b.z.x, t.origin.x], [b.x.y, b.y.y, b.z.y, t.origin.y], [b.x.z, b.y.z, b.z.z, t.origin.z], [0, 0, 0, 1]]
	var rec := {"name": c.name, "role": c.role, "width": int(c.w), "height": int(c.h),
		"intrinsics": {"fx": snappedf(fx, 0.01), "fy": snappedf(fy, 0.01), "cx": snappedf(pp.x, 0.01), "cy": snappedf(pp.y, 0.01)},
		"fov_y_deg": snappedf(rad_to_deg(2.0 * atan(float(c.h) * 0.5 / maxf(fy, 1e-3))), 0.01),
		"world_from_camera": m, "eye": [t.origin.x, t.origin.y, t.origin.z], "forward": [fwd.x, fwd.y, fwd.z]}
	if c.has("street"):
		rec["street"] = c.street
	if str(c.role) == "painting":
		rec["cy_offset"] = float(L.camera.get("cy_offset", 0.0))
		rec["painting_size_px"] = L.camera.get("size_px", [])
	return rec

func _depth_pass(dir: String, name: String, mode: String) -> Dictionary:
	# Packed 16-bit depth (R = high byte, G = low byte). The output transfer curve of the renderer is MEASURED:
	# a plane in front of the camera shows the 256 code values, the read-back bytes give a LUT that is inverted
	# when decoding (no assumption about sRGB conversion).
	var sh_mat: ShaderMaterial = null
	for ch in geo.get_children():
		if ch is MeshInstance3D and ch.material_override is ShaderMaterial:
			sh_mat = ch.material_override
			break
	if sh_mat != null:
		sh_mat.set_shader_parameter("compensate", false)
	if depth_lut.is_empty() and sh_mat != null:
		var plane := MeshInstance3D.new()
		var qm := QuadMesh.new()
		qm.size = Vector2(4000, 4000)
		plane.mesh = qm
		plane.material_override = sh_mat
		cam.add_child(plane)
		plane.position = Vector3(0, 0, -0.5)
		sh_mat.set_shader_parameter("calib", true)
		await _frames(6)
		await RenderingServer.frame_post_draw
		var cimg := get_viewport().get_texture().get_image()
		sh_mat.set_shader_parameter("calib", false)
		plane.queue_free()
		var cw := cimg.get_width()
		var acc := {}
		for x in cw:
			var code := int(floor((float(x) + 0.5) / float(cw) * 256.0))
			var outb := cimg.get_pixel(x, cimg.get_height() / 2).r8
			if not acc.has(outb):
				acc[outb] = []
			acc[outb].append(code)
		depth_lut.resize(256)
		var last := 0.0
		for b in 256:
			if acc.has(b):
				var sm := 0.0
				for v in acc[b]:
					sm += float(v)
				last = sm / float(acc[b].size())
			depth_lut[b] = last
		await _frames(2)
	await _frames(6)
	await RenderingServer.frame_post_draw
	var img := get_viewport().get_texture().get_image()
	var w := img.get_width()
	var h := img.get_height()
	mode = "measured_lut"
	var fimg := Image.create(w, h, false, Image.FORMAT_RF)
	var p16 := Image.create(w, h, false, Image.FORMAT_RGB8)
	var zs := PackedFloat32Array()
	zs.resize(w * h)
	var zmin := INF
	for y in h:
		for x in w:
			var c := img.get_pixel(x, y)
			var hi := int(round(depth_lut[c.r8])) if depth_lut.size() == 256 else c.r8
			var lo := int(round(depth_lut[c.g8])) if depth_lut.size() == 256 else c.g8
			var v := hi * 256 + lo
			var z := float(v) / 65535.0 * BUNDLE_FAR_M
			zs[y * w + x] = z
			if v < 65000:
				zmin = minf(zmin, z)
			fimg.set_pixel(x, y, Color(z, 0, 0))
			p16.set_pixel(x, y, Color8(hi, lo, 0))
	var prev := Image.create(w, h, false, Image.FORMAT_L8)
	zmin = maxf(zmin if zmin < INF else 1.0, 0.5)
	for y in h:
		for x in w:
			var z2 := zs[y * w + x]
			prev.set_pixel(x, y, Color(1, 1, 1) * clampf(zmin / maxf(z2, zmin), 0.0, 1.0) if z2 < BUNDLE_FAR_M * 0.99 else Color.BLACK)
	var files := {"exr": "depth_%s.exr" % name, "png16": "depth_%s_16.png" % name, "preview": "depth_%s.png" % name}
	fimg.save_exr(dir + "/" + files.exr, true)
	p16.save_png(dir + "/" + files.png16)
	prev.save_png(dir + "/" + files.preview)
	return {"files": files, "mode": mode}

func _export_whitebox(path: String) -> Dictionary:
	# Cross-engine whitebox: one node per architect_ir id, non-overlapping UV0 (= xatlas lightmap UV), standard matte
	# materials (vertex colour, alpha forced to 1), collision as separate *_col meshes, no ink-outline shells.
	var root := Node3D.new()
	root.name = "City"
	var groups := {}
	for gname in ["terraces", "streets", "buildings", "landmarks", "vegetation", "context", "colliders"]:
		var g := Node3D.new()
		g.name = gname
		root.add_child(g)
		groups[gname] = g
	var ter_ids := {}
	for t in L.terraces:
		ter_ids[str(t.id)] = true
	var st_ids := {}
	for s2 in L.streets:
		st_ids[str(s2.id)] = true
	var lm_ids := {}
	for l in L.landmarks:
		lm_ids[str(l.id)] = true
	var mats := {}
	for gname in groups:
		var m := StandardMaterial3D.new()
		m.resource_name = "matte_" + gname
		m.vertex_color_use_as_albedo = gname != "colliders"
		m.albedo_color = Color(1, 1, 1) if gname != "colliders" else Color(1.0, 0.2, 0.6)
		m.roughness = 1.0
		m.metallic = 0.0
		m.metallic_specular = 0.0
		mats[gname] = m
	var rep := {"nodes": {}, "uv": {"xatlas": 0, "grid_fallback": 0}, "skipped_ink": 0, "colliders": 0}
	for ch in geo.get_children():
		if not (ch is MeshInstance3D): continue
		var nm := str(ch.name)
		if nm.ends_with("_Ink"):
			rep.skipped_ink += 1
			continue
		var grp := "context"
		var base_nm := nm.trim_suffix("_skin")
		if ter_ids.has(base_nm):
			grp = "terraces"
		elif st_ids.has(nm):
			grp = "streets"
		elif nm.begins_with("B_"):
			grp = "buildings"
		elif nm.begins_with("LM_"):
			grp = "landmarks"
		elif veg_nodes.has(nm):
			grp = "vegetation"
		var em: ArrayMesh
		if nm.ends_with("_leaves"):
			em = ch.mesh.duplicate() as ArrayMesh
			if em == null or em.get_surface_count() == 0: continue
			var fm := _leaf_material().duplicate() as StandardMaterial3D
			fm.resource_name = "foliage_cards"     # glTF: alphaMode MASK, cutoff 0.5, matte, M2 bake never touches it
			em.surface_set_material(0, fm)
			rep["leaf_nodes"] = int(rep.get("leaf_nodes", 0)) + 1
		else:
			em = _export_mesh(ch.mesh, rep)
			if em == null: continue
			em.surface_set_material(0, mats[grp])
		var mi := MeshInstance3D.new()
		mi.name = nm
		mi.mesh = em
		mi.set_meta("architect_id", base_nm.trim_prefix("LM_"))
		groups[grp].add_child(mi)
		rep.nodes[grp] = int(rep.nodes.get(grp, 0)) + 1
	var used := {}
	for c in export_cols:
		var cname := str(c.name)
		var tag := cname.trim_suffix("_col")
		if lm_ids.has(tag):
			cname = "LM_" + cname
		if used.has(cname):
			used[cname] = int(used[cname]) + 1
			cname = "%s%d" % [cname.trim_suffix("_col"), int(used[cname])] + "_col"
		else:
			used[cname] = 1
		var cm := _collider_mesh(c)
		if cm == null: continue
		cm.surface_set_material(0, mats.colliders)
		var cmi := MeshInstance3D.new()
		cmi.name = cname
		cmi.mesh = cm
		groups.colliders.add_child(cmi)
		rep.colliders += 1
	add_child(root)
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_scene(root, state)
	if err == OK:
		err = doc.write_to_filesystem(state, path)
	rep["glb"] = path
	rep["ok"] = err == OK
	root.queue_free()
	return rep

func _export_mesh(src: Mesh, rep: Dictionary) -> ArrayMesh:
	if src == null or src.get_surface_count() == 0:
		return null
	var arr := src.surface_get_arrays(0)
	var vs: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]
	if vs.size() < 3:
		return null
	if arr[Mesh.ARRAY_COLOR] != null:
		var cs: PackedColorArray = arr[Mesh.ARRAY_COLOR]
		for i in cs.size():
			cs[i].a = 1.0          # alpha carried the surface kind for the Godot shader; other engines read it as opacity
		arr[Mesh.ARRAY_COLOR] = cs
	if arr[Mesh.ARRAY_NORMAL] == null:
		var st := SurfaceTool.new()
		st.create_from_arrays(arr)
		st.generate_normals()
		arr = st.commit_to_arrays()
	arr[Mesh.ARRAY_TANGENT] = null
	arr[Mesh.ARRAY_TEX_UV] = null
	arr[Mesh.ARRAY_TEX_UV2] = null
	var am := ArrayMesh.new()
	am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arr)
	# texel size so every mesh lands on roughly a 1024 px atlas
	var area := 0.0
	var idx: PackedInt32Array = arr[Mesh.ARRAY_INDEX] if arr[Mesh.ARRAY_INDEX] != null else PackedInt32Array()
	var tri_n := (idx.size() if idx.size() > 0 else vs.size()) / 3
	for k in tri_n:
		var a := vs[idx[k * 3]] if idx.size() > 0 else vs[k * 3]
		var b := vs[idx[k * 3 + 1]] if idx.size() > 0 else vs[k * 3 + 1]
		var c := vs[idx[k * 3 + 2]] if idx.size() > 0 else vs[k * 3 + 2]
		area += (b - a).cross(c - a).length() * 0.5
	var texel := clampf(sqrt(maxf(area, 1.0) / (1024.0 * 1024.0 * 0.45)), 0.02, 2.0)
	if am.lightmap_unwrap(Transform3D.IDENTITY, texel) == OK and am.get_surface_count() > 0:
		var a2 := am.surface_get_arrays(0)
		a2[Mesh.ARRAY_TEX_UV] = a2[Mesh.ARRAY_TEX_UV2]
		var out := ArrayMesh.new()
		out.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, a2)
		rep.uv.xatlas += 1
		return out
	rep.uv.grid_fallback += 1
	return _grid_uv_mesh(arr)

func _grid_uv_mesh(arr: Array) -> ArrayMesh:
	# fallback atlas: every triangle gets its own cell (never overlaps, low quality)
	var st := SurfaceTool.new()
	st.create_from_arrays(arr)
	st.deindex()
	var a := st.commit_to_arrays()
	var vs: PackedVector3Array = a[Mesh.ARRAY_VERTEX]
	var n := vs.size() / 3
	var k := int(ceil(sqrt(float(maxi(n, 1)))))
	var cell := 1.0 / float(k)
	var uv := PackedVector2Array()
	uv.resize(vs.size())
	for i in n:
		var o := Vector2(float(i % k), float(i / k)) * cell
		uv[i * 3] = o + Vector2(0.05, 0.05) * cell
		uv[i * 3 + 1] = o + Vector2(0.95, 0.05) * cell
		uv[i * 3 + 2] = o + Vector2(0.05, 0.95) * cell
	a[Mesh.ARRAY_TEX_UV] = uv
	a[Mesh.ARRAY_TEX_UV2] = uv
	var out := ArrayMesh.new()
	out.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, a)
	return out

func _collider_mesh(c: Dictionary) -> ArrayMesh:
	var verts := PackedVector3Array()
	if c.has("mesh"):
		var faces: PackedVector3Array = (c.mesh as Mesh).get_faces()
		verts = faces
	else:
		var bx: Array = c.box
		var ctr: Vector3 = bx[0]
		var basis: Basis = bx[1]
		var hw := float(bx[2]) * 0.5
		var hh := float(bx[3])
		var hd := float(bx[4]) * 0.5
		var y0 := float(bx[5])
		var P := func(x: float, y: float, z: float) -> Vector3: return Vector3(ctr.x, y0, ctr.z) + basis * Vector3(x, y, z)
		var q := [[P.call(-hw, 0, -hd), P.call(hw, 0, -hd), P.call(hw, hh, -hd), P.call(-hw, hh, -hd)],
			[P.call(hw, 0, -hd), P.call(hw, 0, hd), P.call(hw, hh, hd), P.call(hw, hh, -hd)],
			[P.call(hw, 0, hd), P.call(-hw, 0, hd), P.call(-hw, hh, hd), P.call(hw, hh, hd)],
			[P.call(-hw, 0, hd), P.call(-hw, 0, -hd), P.call(-hw, hh, -hd), P.call(-hw, hh, hd)],
			[P.call(-hw, hh, -hd), P.call(hw, hh, -hd), P.call(hw, hh, hd), P.call(-hw, hh, hd)],
			[P.call(-hw, 0, hd), P.call(hw, 0, hd), P.call(hw, 0, -hd), P.call(-hw, 0, -hd)]]
		for f in q:
			verts.append_array(PackedVector3Array([f[0], f[2], f[1], f[0], f[3], f[2]]))
	if verts.size() < 3:
		return null
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	for v in verts:
		st.add_vertex(v)
	st.generate_normals()
	return st.commit()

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

# ---------------- colour calibration (--calib=<abs json>) ----------------
# Renders flat colour cards through the real painterly material, sun and environment,
# reads the pixels back and reports spec colour vs rendered colour (target error <= 8/255 on sun-lit cards).
const CALIB_COLOURS := ["#808080", "#c2693f", "#dbcca1", "#afa379", "#61644e", "#4f7c8a", "#3a3530", "#e8dfc4"]

func _calib(out_path: String) -> void:
	# Top-down orthographic camera. Every card faces up enough to be seen from above, and is tilted
	# so its normal makes a chosen angle with the sun: lit (flat ground), grazing (ndl ~0.1), shadow (ndl ~-0.45).
	get_window().size = Vector2i(1280, 960)
	geo.name = "Calib"
	add_child(geo)
	var sun: DirectionalLight3D = null
	for ch in get_children():
		if ch is DirectionalLight3D: sun = ch
	var to_sun := sun.global_transform.basis.z.normalized()   # light shines along -Z, so +Z points towards the sun
	var sun_h := Vector3(to_sun.x, 0.0, to_sun.z).normalized()
	var side_h := sun_h.cross(Vector3.UP).normalized()
	var spacing := 3.0
	var half := 0.9
	var n := CALIB_COLOURS.size()
	var variants := {
		"unshaded": Vector3.UP,
		"lit": Vector3.UP,
		"grazing": (Vector3.UP * 0.55 - sun_h * 0.40).normalized(),
		"shadow": (Vector3.UP * 0.30 - sun_h * 0.95).normalized(),
	}
	var unshaded := StandardMaterial3D.new()
	unshaded.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	unshaded.vertex_color_use_as_albedo = true
	var cards := []
	var vnames: Array = variants.keys()
	for i in n:
		var c := Color(CALIB_COLOURS[i])
		for v in vnames.size():
			var vname: String = vnames[v]
			var nrm: Vector3 = variants[vname]
			var centre := Vector3((float(v) - (vnames.size() - 1) * 0.5) * spacing * 1.2, 0.0, (float(i) - (n - 1) * 0.5) * spacing * 0.8)
			# in-plane axes: u horizontal (perpendicular to the tilt), w = n x u, stretched so the top-down footprint stays square
			var u := side_h if nrm.cross(Vector3.UP).length() > 0.01 else Vector3(1, 0, 0)
			var w := nrm.cross(u).normalized()
			w = w / maxf(Vector2(w.x, w.z).length(), 0.05)
			var a := centre - u * half - w * half
			var b := centre + u * half - w * half
			var cc := centre + u * half + w * half
			var d := centre - u * half + w * half
			var st := SurfaceTool.new()
			st.begin(Mesh.PRIMITIVE_TRIANGLES)
			for p in [a, cc, b, a, d, cc]:   # counter-clockwise seen from above (front face up)
				st.set_normal(nrm)
				st.set_color(vcol(c, 1))
				st.add_vertex(p)
			var mi := MeshInstance3D.new()
			mi.mesh = st.commit()
			mi.material_override = unshaded if vname == "unshaded" else painterly_mat
			mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			geo.add_child(mi)
			cards.append({"colour": CALIB_COLOURS[i], "variant": vname, "centre": centre, "ndl": snappedf(nrm.dot(to_sun), 0.01)})
	add_child(cam)
	cam.projection = Camera3D.PROJECTION_ORTHOGONAL
	cam.size = float(n) * spacing * 0.8 + 2.0
	cam.near = 0.1
	cam.far = 200.0
	cam.global_position = Vector3(0, 6, 0)   # close camera: keeps distance fog (aerial perspective) out of the measurement
	cam.look_at(Vector3.ZERO, Vector3(0, 0, -1))
	cam.make_current()
	var png := out_path.get_basename() + ".png"
	await _shot(png)
	var img := Image.new()
	img.load(png)
	var rows := []
	var worst := 0.0
	var lit_val := {}
	for card in cards:
		var sp := cam.unproject_position(card.centre)
		var rr := []; var gg := []; var bb := []
		for dy in range(-6, 7):
			for dx in range(-6, 7):
				var px := img.get_pixel(clampi(int(sp.x) + dx, 0, img.get_width() - 1), clampi(int(sp.y) + dy, 0, img.get_height() - 1))
				rr.append(px.r); gg.append(px.g); bb.append(px.b)
		rr.sort(); gg.sort(); bb.sort()
		var mid := rr.size() / 2
		var got := Color(rr[mid], gg[mid], bb[mid])
		var want := Color(str(card.colour))
		var err := maxf(absf(got.r - want.r), maxf(absf(got.g - want.g), absf(got.b - want.b))) * 255.0
		if card.variant == "lit":
			worst = maxf(worst, err)
			lit_val[card.colour] = got.v
		rows.append({"spec": card.colour, "variant": card.variant, "ndl": card.ndl, "rendered": "#" + got.to_html(false),
			"max_channel_err_255": snappedf(err, 0.1),
			"hue_spec": snappedf(want.h * 360.0, 1.0), "hue_rendered": snappedf(got.h * 360.0, 1.0),
			"sat_spec": snappedf(want.s, 0.01), "sat_rendered": snappedf(got.s, 0.01),
			"val_spec": snappedf(want.v, 0.01), "val_rendered": snappedf(got.v, 0.01)})
	# shadow/lit value ratio per colour (a watercolour shadow side should be clearly darker than the lit side, same hue family)
	var ratios := []
	for r in rows:
		if r.variant == "shadow" and lit_val.has(r.spec) and lit_val[r.spec] > 0.01:
			r["shadow_to_lit_value"] = snappedf(float(r.val_rendered) / float(lit_val[r.spec]), 0.01)
			ratios.append(r.shadow_to_lit_value)
	ratios.sort()
	var rep := {"worst_lit_err_255": snappedf(worst, 0.1), "target_255": 8.0, "lit_pass": worst <= 8.0,
		"shadow_to_lit_value_min": ratios[0] if ratios.size() > 0 else -1.0,
		"shadow_to_lit_value_max": ratios[-1] if ratios.size() > 0 else -1.0,
		"cards": rows, "image": png}
	var f := FileAccess.open(out_path, FileAccess.WRITE)
	f.store_string(JSON.stringify(rep, "  "))
	f.close()
	print("calib -> ", out_path, " worst_lit=", worst)
	get_tree().quit(0)
