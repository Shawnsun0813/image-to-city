extends RefCounted
## One non-interactive, vertex-colored silhouette mesh per dormant district.
## Footprints, shoreline, colors and roof seeds come from its generated description.

var surface := SurfaceTool.new()
var palette: Dictionary

func build(spec: Dictionary, pigments: Dictionary) -> MeshInstance3D:
	palette = pigments
	surface.begin(Mesh.PRIMITIVE_TRIANGLES)
	var boundary := PackedVector2Array()
	for p in spec.boundary:
		boundary.append(Vector2(p[0], p[1]))
	var faces := Geometry2D.triangulate_polygon(boundary)
	for i in range(0, faces.size(), 3):
		var a := boundary[faces[i]]
		var b := boundary[faces[i+1]]
		var c := boundary[faces[i+2]]
		triangle(Vector3(a.x,0,a.y), Vector3(b.x,0,b.y), Vector3(c.x,0,c.y), ink("sand"))
	for i in boundary.size():
		var a := boundary[i]
		var b := boundary[(i+1) % boundary.size()]
		quad(Vector3(a.x,0,a.y), Vector3(a.x,-1.8,a.y), Vector3(b.x,-1.8,b.y), Vector3(b.x,0,b.y), ink("stone"))
	for footprint in spec.plots:
		var p := Vector3(footprint.at[0], 0, footprint.at[1])
		var dims := Vector3(footprint.size[0], footprint.size[1], footprint.size[2])
		var eaves := p + Vector3.UP * dims.y
		match str(footprint.type):
			"station":
				box(p, dims, ink("brick"))
				roof(eaves, dims.x+.9, dims.z+1, 2.25, ink("tile"))
				var tower := p + Vector3(-dims.x*.30, 0, dims.z*.22)
				box(tower, Vector3(3.25,11.6,3.25), ink("brick"))
				roof(tower+Vector3.UP*11.7,4.17,4.17,1.95,ink("tile"))
				var clock := tower + Vector3(0,10.02,1.65)
				for i in 12:
					var a := TAU * i / 12.
					var b := TAU * (i+1) / 12.
					triangle(clock,clock+Vector3(cos(a),sin(a),0)*.79,clock+Vector3(cos(b),sin(b),0)*.79, ink("trim"))
			"market", "platform":
				for side in [-1., 1.]:
					for end in [-1., 1.]:
						box(p+Vector3(dims.x*.46*side,0,dims.z*.42*end),Vector3(.32,dims.y,.32),ink("timber"))
				roof(eaves,dims.x+.8,dims.z+.8,dims.z*.34,ink("tile"))
				box(p+Vector3(0,.12,0),Vector3(dims.x,.88,dims.z),ink("timber"))
			_:
				var rng := RandomNumberGenerator.new()
				rng.seed = int(spec.seed) + str(footprint.id).hash()
				box(p,dims,ink("plaster"))
				roof(eaves+Vector3.UP*.15,dims.x+.94,dims.z+.82,dims.z*.32,ink("tile") if rng.randf()>.27 else ink("terracotta"))
				for side in [-1.,1.]:
					box(p+Vector3(dims.x*.32*side,dims.y*.56,dims.z*.50+.05), Vector3(.8,1.1,.08), ink("glass"))
	var material := StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.vertex_color_use_as_albedo = true
	material.vertex_color_is_srgb = true
	material.cull_mode = BaseMaterial3D.CULL_DISABLED
	surface.set_material(material)
	var result := MeshInstance3D.new()
	result.mesh = surface.commit()
	result.name = "ShoreSilhouette_" + str(spec.id)
	result.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	return result

func ink(name: String) -> Color:
	return Color(str(palette.get(name, "#bcaf98"))).lerp(Color("#d8dbd2"), .13)

func triangle(a: Vector3, b: Vector3, c: Vector3, tint: Color) -> void:
	for v in [a,b,c]:
		surface.set_color(tint)
		surface.add_vertex(v)

func quad(a: Vector3, b: Vector3, c: Vector3, d: Vector3, tint: Color) -> void:
	triangle(a,b,c,tint)
	triangle(a,c,d,tint)

func box(base: Vector3, size: Vector3, tint: Color) -> void:
	var r := size * .5
	var a := base+Vector3(-r.x,0,-r.z)
	var b := base+Vector3(r.x,0,-r.z)
	var c := base+Vector3(r.x,0,r.z)
	var d := base+Vector3(-r.x,0,r.z)
	var h := Vector3.UP*size.y
	quad(a,b,b+h,a+h,tint.darkened(.12))
	quad(b,c,c+h,b+h,tint.darkened(.07))
	quad(c,d,d+h,c+h,tint)
	quad(d,a,a+h,d+h,tint.darkened(.10))
	quad(a+h,b+h,c+h,d+h,tint.lightened(.04))

func roof(center: Vector3, width: float, depth: float, rise: float, tint: Color) -> void:
	var x := width*.5
	var z := depth*.5
	var inset := minf(width*.26,depth*.42)
	var a := center + Vector3(-x,0,-z)
	var b := center + Vector3(x,0,-z)
	var c := center + Vector3(x,0,z)
	var d := center + Vector3(-x,0,z)
	var left := center + Vector3(-x+inset,rise,0)
	var right := center + Vector3(x-inset,rise,0)
	quad(a,left,right,b,tint.darkened(.12))
	quad(d,c,right,left,tint)
	triangle(a,d,left,tint.lightened(.12))
	triangle(b,right,c,tint.darkened(.06))
