extends SceneTree

const ART=preload("res://art/market_bay.gd")
const RULE_SOURCES=["res://tools/generate.gd","res://art/geometry.gd","res://art/architecture.gd","res://art/landscape.gd","res://art/waterfront.gd","res://art/market_bay.gd","res://art/market_view.gd"]
var output:="res://waterfront"
var move_street:=false
var expand:=false
var duplicate:=false
var blocked:=false
var palette:Dictionary
var landmark_parameters:Dictionary
var previous:Dictionary
var scene_hashes:Dictionary
var district_palettes:Dictionary
var stage:=""
var lock_dir:=""
var wrote_stage:=false
var digests:Dictionary
var sources:=""
var updated:Array[String]=[]
var ids:={}
var failure:=""
var plan_path:="res://city.plan.json"

func _initialize():
	call_deferred("generate")

func read_json(path:String) -> Dictionary:
	if not FileAccess.file_exists(path): return {}
	var json:=JSON.new()
	if json.parse(FileAccess.get_file_as_string(path)) != OK or not json.data is Dictionary:
		push_error("%s:%d %s" % [path,json.get_error_line(),json.get_error_message()])
		return {}
	return json.data

func generate():
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--output="): output=arg.trim_prefix("--output=").trim_suffix("/")
		elif arg.begins_with("--plan="): plan_path=arg.trim_prefix("--plan=")
		elif arg=="--move-street": move_street=true
		elif arg=="--expand": expand=true
		elif arg=="--duplicate-id": duplicate=true
		elif arg=="--block-operate": blocked=true
		else:
			push_error("Unknown generator argument "+arg)
			quit(2)
			return
	if not output.begins_with("res://") or ".." in output or output=="res:/" or output=="res://":
		push_error("Use a project subdirectory for --output")
		quit(2)
		return
	var plan:=read_json(plan_path)
	if plan.is_empty():
		push_error("Missing or invalid city plan "+plan_path)
		quit(2)
		return
	var layout:=read_json(plan.get("layout","res://config/layout.json"))
	if layout.is_empty() or DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(output)) != OK:
		push_error("Could not open layout or create output directory")
		quit(2)
		return
	palette=layout.palette_defaults.duplicate()
	palette.merge(plan.get("palette",{}),true)
	landmark_parameters=plan.get("landmark_parameters",{})
	var index:=read_json(output+"/generation.json")
	previous=index.get("digests",{})
	scene_hashes=index.get("scene_hashes",{})
	district_palettes=plan.get("district_palettes",{})
	lock_dir=output+"/.generation-lock"
	if DirAccess.make_dir_absolute(lock_dir)!=OK:
		push_error("Output is locked by another generator: "+lock_dir)
		quit(1)
		return
	stage=lock_dir
	for path in RULE_SOURCES: sources+=FileAccess.get_sha256(path)
	var districts:Array=layout.districts.duplicate(true)
	if expand:
		for extension in layout.expansion: districts.append(extension_of(districts[1],extension))
	for d in districts:
		validate_plots(d)
		for section in ["plots","streets","interactions"]:
			for record in d[section]:
				if ids.has(record.id): failure="duplicate persistent ID "+str(record.id)
				ids[record.id]=true
	if not failure.is_empty():
		DirAccess.remove_absolute(lock_dir)
		push_error(failure)
		quit(1)
		return
	for d in districts:
		var parameters:={}
		for plot in d.plots:
			if landmark_parameters.has(plot.id): parameters[plot.id]=landmark_parameters[plot.id]
		var key:=signature([d,local_palette(d.id),parameters,move_street and d.id=="B",duplicate and d.id=="B",blocked and d.id=="B"])
		if rebuild(d.id,key): district(d)
	var lane:Dictionary=layout.districts[1].streets[2]
	var lane_path:Array=lane.get("move_path",lane.path) if move_street else lane.path
	var proxies:=[]
	for d in districts:
		var road:Array=d.streets[0].path
		var a:=Vector2(road[0][0],road[0][1])
		var b:=Vector2(road[1][0],road[1][1])
		var entry:=a.lerp(b,.5)
		proxies.append({"id":d.id,"seed":d.seed,"boundary":d.boundary,"plots":d.plots,"entry":[entry.x,entry.y]})
	var common_key:=signature([layout.common,palette,landmark_parameters.get("bridge.stone",{}),expand,lane_path,proxies])
	if rebuild("common",common_key): common(layout.common,lane_path,proxies)
	var active:=[]
	for d in districts: active.append(d.id)
	# The editor composition text references the district scene paths, so retained
	# children open with their own editable owners and need no duplicated meshes.
	if rebuild("City",signature([active,layout.common.cameras.Overview,output])):
		editor_composition(active,layout.common.cameras.Overview)
	if failure.is_empty():
		var file:=FileAccess.open(stage+"/generation.json",FileAccess.WRITE)
		if file==null: failure="Cannot write generation index"
		else:
			for id in updated: scene_hashes[id]=FileAccess.get_sha256(stage+"/"+id+".tscn")
			file.store_string(JSON.stringify({"version":layout.version,"districts":active,"digests":digests,"scene_hashes":scene_hashes,"updated":updated,"moved_street":move_street}, "  ")+"\n")
			file.close()
			publish()
	if not wrote_stage:
		var temp:=DirAccess.open(stage)
		if temp:
			for name_ in temp.get_files(): temp.remove(name_)
		DirAccess.remove_absolute(lock_dir)
	if not failure.is_empty():
		push_error(failure)
		quit(1)
	else:
		print("City generated in ",output," | districts ",active," | rebuilt ",updated)
		quit(0)

func signature(parts:Array) -> String:
	return (sources+JSON.stringify(parts)).sha256_text()

func rebuild(id:String,key:String) -> bool:
	digests[id]=key
	var target:=output+"/"+id+".tscn"
	if not FileAccess.file_exists(target): return true
	if previous.get(id,"")==key: return false
	if scene_hashes.get(id,"")!=FileAccess.get_sha256(target):
		failure="Existing scene has edits or belongs to another build. Preserved "+target+"; choose a fresh --output or save your edits separately."
		return false
	return true

func local_palette(id:String)->Dictionary:
	var colors:=palette.duplicate()
	colors.merge(district_palettes.get(id,{}),true)
	return colors

func publish():
	var names:Array[String]=[]
	for id in updated: names.append(id+".tscn")
	names.append("generation.json")
	var published:Array[String]=[]
	for name_ in names:
		var destination:=output+"/"+name_
		if FileAccess.file_exists(destination):
			if DirAccess.copy_absolute(destination,stage+"/before-"+name_)!=OK:
				failure="Cannot back up "+destination
				break
		if DirAccess.rename_absolute(stage+"/"+name_,destination)!=OK:
			failure="Cannot replace "+destination
			break
		published.append(name_)
	if not failure.is_empty():
		for name_ in published:
			var backup:=stage+"/before-"+name_
			var dest:=output+"/"+name_
			var err:=DirAccess.rename_absolute(backup,dest) if FileAccess.file_exists(backup) else DirAccess.remove_absolute(dest)
			if err!=OK:
				wrote_stage=true
				failure+="; restore backups at "+stage

func editor_composition(active:Array,pose:Dictionary):
	var lines:=PackedStringArray(["[gd_scene format=3]",""])
	lines.append('[ext_resource type="Script" path="res://runtime/harbor_light.gd" id="light"]')
	var regions:=active.duplicate()
	regions.push_front("common")
	for id in regions:
		lines.append('[ext_resource type="PackedScene" path="%s/%s.tscn" id="%s"]' % [output,id,id])
	lines.append("")
	lines.append('[node name="City" type="Node3D"]')
	lines.append('script = ExtResource("light")')
	for id in regions:
		lines.append("")
		lines.append('[node name="%s" parent="." instance=ExtResource("%s")]' % [id,id])
	var eye:=Vector3(pose.eye[0],pose.eye[1],pose.eye[2])
	var target:=Vector3(pose.target[0],pose.target[1],pose.target[2])
	var orientation:=Basis.looking_at(target-eye).get_euler()
	lines.append("")
	lines.append('[node name="Overview" type="Camera3D" parent="."]')
	lines.append("position = Vector3(%s, %s, %s)" % [eye.x,eye.y,eye.z])
	lines.append("rotation = Vector3(%s, %s, %s)" % [orientation.x,orientation.y,orientation.z])
	lines.append("fov = %s" % float(pose.get("fov",64)))
	lines.append("current = true")
	var file:=FileAccess.open(stage+"/City.tscn",FileAccess.WRITE)
	if file==null:
		failure="Cannot save editor composition"
		return
	file.store_string("\n".join(lines)+"\n")
	file.close()
	updated.append("City")

func extension_of(template:Dictionary,config:Dictionary) -> Dictionary:
	var d:Dictionary=template.duplicate(true)
	d.id=config.id
	d.seed=config.seed
	var shift:Array=config.offset
	var mirror:int=config.mirror
	for path in [d.boundary,d.shore_setback,d.trees]:
		for point in path: translate(point,shift,mirror)
	for plot in d.plots:
		translate(plot.at,shift,mirror)
		plot.id=str(plot.id).replace("B.",str(d.id)+".")
	for road in d.streets:
		road.id=str(road.id).replace("B.",str(d.id)+".")
		road.erase("move_path")
		for point in road.path: translate(point,shift,mirror)
	d.interactions.resize(1)
	var counter:Dictionary=d.interactions[0]
	translate(counter.at,shift,mirror)
	counter.id="city."+str(d.id)+".slip"
	counter.item="slip_"+str(d.id)
	return d

func translate(p:Array, shift:Array, mirror:int):
	p[0]=p[0]*mirror+shift[0]
	p[1]+=shift[1]

func validate_plots(d:Dictionary):
	var boundary:=PackedVector2Array()
	var setback:=PackedVector2Array()
	for p in d.boundary: boundary.append(Vector2(p[0],p[1]))
	for p in d.shore_setback: setback.append(Vector2(p[0],p[1]))
	for plot in d.plots:
		var r:=Vector2(plot.size[0],plot.size[2])*.5
		var at:=Vector2(plot.at[0],plot.at[1])
		var polygon:=PackedVector2Array()
		for corner in [-r,Vector2(r.x,-r.y),r,Vector2(-r.x,r.y)]:
			polygon.append(at+Vector2(corner).rotated(-deg_to_rad(float(plot.get("yaw",0)))))
		for point in polygon:
			if not Geometry2D.is_point_in_polygon(point,boundary): failure=str(plot.id)+" extends outside district"
		if not Geometry2D.intersect_polygons(polygon,setback).is_empty(): failure=str(plot.id)+" intrudes into shore setback"

func district(d:Dictionary):
	var root:=Node3D.new()
	root.name=d.id
	root.set_meta("district_id",d.id)
	var art=ART.new(root,local_palette(d.id))
	art.bank(root,d.boundary)
	art.shore_details(root,d)
	if d.id=="A": art.market_neighborhood(root)
	for road in d.streets: art.street(root,road,move_street and d.id=="B")
	for plot in d.plots:
		var node:Node3D=art.group(root,str(plot.id).replace(".","_"),Vector3(plot.at[0],0,plot.at[1]))
		node.set_meta("object_id",plot.id)
		node.rotation.y=deg_to_rad(float(plot.get("yaw",0)))
		var size:Array=plot.size
		var params:Dictionary=landmark_parameters.get(plot.id,{})
		match plot.type:
			"station": art.station(node,size[0],size[1],size[2],int(params.get("windows",3)))
			"market","platform": art.pavilion(node,size[0],size[1],size[2],int(params.get("windows",5)) if plot.type=="market" else 3,plot.type=="market")
			"home":
				var rng:=RandomNumberGenerator.new()
				rng.seed=int(d.seed)+str(plot.id).hash()
				art.dwelling(node,size[0],size[1],size[2],rng)
	for record in d.interactions:
		var spec:Dictionary=record.duplicate()
		if duplicate and d.id=="B" and spec.action=="grant": spec.id="city.station.ticket"
		art.interactable(root,spec)
		if blocked and d.id=="B" and spec.action=="grant":
			var fence:StaticBody3D=art.body(root,"ObstructingRailing",Vector3(spec.at[0],0,spec.at[1]+1.00))
			art.solid(fence,Vector3(0,1.,0),Vector3(3.1,2.,.14))
			art.box(fence,"Rail",Vector3(0,1.,0),Vector3(3.1,2.,.14),"timber")
	var rng:=RandomNumberGenerator.new()
	rng.seed=int(d.seed)
	for i in d.trees.size():
		var point:Array=d.trees[i]
		art.tree(root,Vector3(point[0],0,point[1]),rng,i%3!=1)
	save_scene(root,d.id)

func common(data:Dictionary,lane_path:Array,proxies:Array):
	var root:=Node3D.new()
	root.name="common"
	var art=ART.new(root,palette)
	root.set_meta("expanded",expand)
	root.set_meta("shore_proxies",proxies)
	root.set_meta("proxy_palette",palette)
	art.horizons(root,expand)
	var arches:=int(landmark_parameters.get("bridge.stone",{}).get("arches",1))
	art.bridge(root,data.bridge,arches)
	if expand:
		var second:Dictionary=data.bridge.duplicate(true)
		second.at=[0,-49]
		second.id="bridge.upper"
		art.bridge(root,second,arches)
		for x in [-40.,40.]:
			var link:StaticBody3D=art.body(root,"UpperQuayLink",Vector3(x,-.15,-25.))
			art.solid(link,Vector3.ZERO,Vector3(4,.30,5.))
			art.box(link,"Cobblestones",Vector3.ZERO,Vector3(4,.30,5.),"paving")
	for title in data.markers:
		var pt:Array=data.markers[title]
		art.marker(root,title,Vector3(pt[0],pt[1],pt[2]))
	var bay_view=preload("res://art/market_view.gd")
	var eye_marker:Marker3D=art.marker(root,"MarketEye",bay_view.point(bay_view.EYE))
	eye_marker.basis=Basis.looking_at(bay_view.point(bay_view.GAZE)-eye_marker.position)
	eye_marker.set_meta("fov",bay_view.FOV)
	for title in data.cameras:
		var pose:Dictionary=data.cameras[title]
		var eye:=Vector3(pose.eye[0],pose.eye[1],pose.eye[2])
		var to:=Vector3(pose.target[0],pose.target[1],pose.target[2])-eye
		var node:Marker3D=art.marker(root,title,eye)
		node.basis=Basis.looking_at(to)
		node.set_meta("fov",pose.get("fov",64.0))
	for pair in [["MarketLoop",data.market_loop],["GateRoute",[[22,0],[29,0],[29,2.7]]],["LaneRoute",lane_path]]:
		var folder:Node3D=art.group(root,pair[0])
		var i:=0
		for pt in pair[1]:
			i+=1
			art.marker(folder,"%02d"%i,Vector3(pt[0],0,pt[1]))
	save_scene(root,"common")

func save_scene(root:Node3D,id:String):
	var scene:=PackedScene.new()
	var target:=stage+"/"+id+".tscn"
	var err:=scene.pack(root)
	if err==OK: err=ResourceSaver.save(scene,target)
	root.free()
	if err!=OK: failure="Saving "+target+" failed: "+error_string(err)
	else: updated.append(id)
