extends RefCounted

const WASH = preload("res://art/waterfront_wash.gdshader")
var root: Node3D
var pigments: Dictionary
var materials := {}
var shapes := {}
var meshes := {}

func _init(scene: Node3D, palette: Dictionary):
	root = scene
	pigments = palette

func attach(parent: Node3D, child: Node3D, title: String, pos: Vector3) -> Node3D:
	child.name = title
	parent.add_child(child, true)
	child.owner = root
	child.position = pos
	return child

func group(parent: Node3D, title: String, pos := Vector3.ZERO) -> Node3D:
	return attach(parent, Node3D.new(), title, pos)

func marker(parent: Node3D, title: String, pos: Vector3) -> Marker3D:
	return attach(parent, Marker3D.new(), title, pos) as Marker3D

func paint(key: String) -> ShaderMaterial:
	if not materials.has(key):
		var mat := ShaderMaterial.new()
		mat.shader = WASH
		var tint:=Color(str(pigments.get(key,key)))
		if key in ["sand","stone","paving"]:
			tint=tint.lerp(Color("#9da0a4"),.49).darkened(.14)
		if key in ["#5f8059","#7f975f","#819562","#889964","#a0a86a","#71885d","#a8ac73"]:
			tint=tint.lerp(Color("#939d9d"),.45)
		mat.set_shader_parameter("pigment", tint)
		mat.set_shader_parameter("water", float(key == "water" or key == "deep"))
		var styles:={"brick":1,"tile":2,"terracotta":2,"stone":3,"paving":4,"timber":5,"glass":6}
		for mountain in ["#c6d2ce","#adc0bc","#92aaa2","#839a89","#b1c6d6","#99b8cc","#829fb4","#78979c"]: styles[mountain]=7
		mat.set_shader_parameter("surface_kind",int(styles.get(key,0)))
		mat.resource_name = key
		materials[key] = mat
	return materials[key]

func display(parent: Node3D, title: String, pos: Vector3, mesh: Mesh, ink: String) -> MeshInstance3D:
	var node := attach(parent, MeshInstance3D.new(), title, pos) as MeshInstance3D
	node.mesh = mesh
	node.material_override = paint(ink)
	# Tiny distant attachments disappear before they become sub-pixel detail. The primary
	# roofs, facade masses, bridge and sample bay retain their full draw distances.
	if title in ["Transom","Mullion","Jar","LampRing","CrateBand","RopeTurns","BoxSlat","PanelRail","Boot","Forearm","Sleeve","CantedBracket","ClayRidge","TileLap","Bough","Branch","GuyLine","Hour"]:
		node.visibility_range_end=40.
		node.visibility_range_end_margin=3.
	node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_ON if title not in ["Estuary","DistantRange","GreenTerraces","Paving","Terrace","RopeTurns","Mullion","Transom","FishBox","CrateBand","Clip","LampRing","PierCapital","ClayRidge","TileLap","BoxSlat","ArchStone","Voussoir","GuyLine","Stay"] else GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	return node

func box(parent: Node3D, title: String, pos: Vector3, size: Vector3, ink: String) -> MeshInstance3D:
	if not meshes.has(size):
		var mesh := BoxMesh.new()
		mesh.size = size
		meshes[size] = mesh
	var node:=display(parent,title,pos,meshes[size],ink)
	if ink in ["timber","#83583b","#514438","#b8915e"]:
		var axis:=size.max_axis_index()
		var key:=ink+str(axis)
		if not materials.has(key):
			var wood:ShaderMaterial=paint(ink).duplicate()
			wood.set_shader_parameter("surface_kind",5)
			wood.set_shader_parameter("grain_axis",axis)
			materials[key]=wood
		node.material_override=materials[key]
	return node

func body(parent: Node3D, title: String, pos: Vector3) -> StaticBody3D:
	return attach(parent, StaticBody3D.new(), title, pos) as StaticBody3D

func solid(node: StaticBody3D, pos: Vector3, size: Vector3) -> CollisionShape3D:
	if not shapes.has(size):
		var shape := BoxShape3D.new()
		shape.size = size
		shapes[size] = shape
	var collider := attach(node, CollisionShape3D.new(), "Collision", pos) as CollisionShape3D
	collider.shape = shapes[size]
	return collider

func post(parent: Node3D, title: String, a: Vector3, b: Vector3, width: float, depth: float, ink: String) -> MeshInstance3D:
	var node := box(parent,title,(a+b)*.5,Vector3(width,a.distance_to(b),depth),ink)
	node.quaternion = Quaternion(Vector3.UP,(b-a).normalized())
	return node

func cylinder(parent: Node3D, title: String, pos: Vector3, low: float, high: float, h: float, sides: int, ink: String) -> MeshInstance3D:
	var key := str([low,high,h,sides])
	if not meshes.has(key):
		var mesh := CylinderMesh.new()
		mesh.bottom_radius = low
		mesh.top_radius = high
		mesh.height = h
		mesh.radial_segments = sides
		mesh.rings = 0
		meshes[key] = mesh
	return display(parent,title,pos,meshes[key],ink)

func triangle(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, normal: Vector3):
	var ordered:=[a,c,b] if (b-a).cross(c-a).dot(normal)>0. else [a,b,c]
	for v in ordered:
		st.set_normal(normal)
		st.add_vertex(v)

func quad(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, d: Vector3, normal: Vector3):
	triangle(st,a,b,c,normal)
	triangle(st,a,c,d,normal)

func brush_clump(st:SurfaceTool, center:Vector3, radii:Vector3, seed_value:int):
	# An asymmetric dapple of foliage or rock, batched with others of the same wash.
	var rng:=RandomNumberGenerator.new()
	rng.seed=seed_value
	var rings:=[]
	var sides:=7
	for band in 3:
		var ring:=[]
		for i in sides:
			var a:=TAU*(i+.22*band)/sides
			var length:=rng.randf_range(.80,1.14)*([.70,1.,.62][band] as float)
			ring.append(Vector3(cos(a)*length,(-.48+band*.50)+rng.randf_range(-.10,.1),sin(a)*length))
		rings.append(ring)
	for i in sides:
		var j:=(i+1)%sides
		for b in 2:
			var a:Vector3=rings[b][i]
			var c:Vector3=rings[b+1][j]
			quad(st,center+radii*a,center+radii*rings[b][j],center+radii*c,center+radii*rings[b+1][i],(a+c).normalized())
		triangle(st,center+radii*rings[2][i],center+radii*rings[2][j],center+Vector3(0,radii.y*.86,0),Vector3.UP)
		triangle(st,center+radii*rings[0][j],center+radii*rings[0][i],center-Vector3(0,radii.y*.82,0),Vector3.DOWN)

func roof(p: Node3D, center: Vector3, width: float, depth: float, rise: float, ink: String):
	var h := Vector2(width,depth)*.5
	var t := minf(width*.26,depth*.42)
	var a:=Vector3(-h.x,0,-h.y)
	var b:=Vector3(h.x,0,-h.y)
	var c:=Vector3(h.x,0,h.y)
	var d:=Vector3(-h.x,0,h.y)
	var l:=Vector3(-h.x+t,rise,0)
	var r:=Vector3(h.x-t,rise,0)
	var st:=SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	quad(st,a,l,r,b,Vector3(0,h.y,-rise).normalized())
	quad(st,d,c,r,l,Vector3(0,h.y,rise).normalized())
	triangle(st,a,d,l,Vector3(-rise,t,0).normalized())
	triangle(st,b,r,c,Vector3(rise,t,0).normalized())
	display(p,"GlazedTileRoof",center,st.commit(),ink)
	box(p,"Fascia",center-Vector3(0,.11,0),Vector3(width,.22,depth),"ink")
	post(p,"ClayRidge",center+l,center+r,.15,.15,ink)
	for delta in [0.22,0.43,0.65,0.85]:
		var f := float(delta)
		for sign_z in [-1,1]:
			var z:float = h.y*sign_z*(1.-f)
			var x := h.x-t*f
			post(p,"TileLap",center+Vector3(-x,rise*f+.022,z),center+Vector3(x,rise*f+.022,z),.042,.045,ink)

func bank(parent: Node3D, coords: Array):
	var points:=PackedVector2Array()
	for p in coords: points.append(Vector2(p[0],p[1]))
	var idx:=Geometry2D.triangulate_polygon(points)
	var st:=SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	for i in range(0,idx.size(),3):
		var a:=points[idx[i]]
		var b:=points[idx[i+1]]
		var c:=points[idx[i+2]]
		# Godot front faces wind clockwise. A top face needs a downward cross product.
		if (b-a).cross(c-a)<0:
			var tmp:=c
			c=b
			b=tmp
		triangle(st,Vector3(a.x,0,a.y),Vector3(b.x,0,b.y),Vector3(c.x,0,c.y),Vector3.UP)
	var mesh := st.commit()
	display(parent,"Terrace",Vector3.ZERO,mesh,"sand")
	var floor_body:=body(parent,"WalkableLand",Vector3.ZERO)
	var shape:=attach(floor_body,CollisionShape3D.new(),"Surface",Vector3.ZERO) as CollisionShape3D
	shape.shape=mesh.create_trimesh_shape()
	for i in points.size():
		var a:=points[i]
		var b:=points[(i+1)%points.size()]
		var edge:=box(parent,"QuayWall",Vector3((a.x+b.x)*.5,-1.95,(a.y+b.y)*.5),Vector3(.28,3.88,a.distance_to(b)),"stone")
		edge.rotation.y=atan2(b.x-a.x,b.y-a.y)
