extends SceneTree
## Render the live streamed world with a calibrated 3:2 window.
var world
var options := {}
var folder: String
var cam: Camera3D
var poses := []
var landmarks := {}
var art_layout: Dictionary
func _initialize():
	call_deferred("run")

func run():
	for arg in OS.get_cmdline_user_args():
		var parts = arg.trim_prefix("--").split("=",true,1)
		options[parts[0]]=parts[1] if parts.size()>1 else true
	folder=ProjectSettings.globalize_path(options["review-dir"])
	DirAccess.make_dir_recursive_absolute(folder)
	root.content_scale_mode=Window.CONTENT_SCALE_MODE_DISABLED
	root.size=Vector2i(1080,720)
	world=load("res://main.tscn").instantiate()
	root.add_child(world)
	world.player.driven=true
	world.hud.visible=false
	Input.mouse_mode=Input.MOUSE_MODE_VISIBLE
	await physics_frame
	if world.common==null: quit(1); return
	world.set_physics_process(false)
	for id in world.stream_bounds: world.load_district(id)
	cam=Camera3D.new()
	world.add_child(cam)
	cam.near=.06
	cam.far=620
	cam.current=true
	art_layout=JSON.parse_string(FileAccess.get_file_as_string("res://config/layout.json"))
	if options.has("gray"):
		var matte:=StandardMaterial3D.new()
		matte.albedo_color=Color(.57,.57,.57)
		matte.roughness=1
		matte.metallic_specular=0
		matte.cull_mode=BaseMaterial3D.CULL_DISABLED
		for mesh in world.find_children("*","MeshInstance3D",true,false):
			mesh.material_override=matte
			mesh.cast_shadow=GeometryInstance3D.SHADOW_CASTING_SETTING_ON
		for label in world.find_children("*","Label3D",true,false): label.hide()
		var env:Environment=world.get_world_3d().environment
		env.background_mode=Environment.BG_COLOR
		env.background_color=Color(.83,.83,.83)
		env.ambient_light_color=Color.WHITE
		env.ambient_light_sky_contribution=0
		env.reflected_light_source=Environment.REFLECTION_SOURCE_DISABLED
		env.ambient_light_energy=.54
		var sun=world.find_children("*","DirectionalLight3D",true,false)[0]
		sun.light_color=Color.WHITE
		sun.light_energy=.55
		sun.shadow_enabled=true
		sun.directional_shadow_max_distance=180
	await process_frame
	if options.has("motion"):
		await shoot_motion()
		return
	var marker=world.common.get_node("Overview")
	cam.global_transform=marker.global_transform
	cam.fov=float(marker.get_meta("fov",64))
	await shoot("Overview")
	var district:Node3D=world.districts.A
	var hall=district.get_node("building_market")
	var tiled:MeshInstance3D=hall.find_children("GlazedTileRoof","MeshInstance3D",true,false)[0]
	var bounds=tiled.mesh.get_aabb()
	var a=bounds.position
	var b=bounds.end
	record("roof",[tiled.to_global(Vector3(a.x,a.y,a.z)),tiled.to_global(Vector3(b.x,a.y,a.z)),tiled.to_global(Vector3(b.x,a.y,b.z)),tiled.to_global(Vector3(a.x,a.y,b.z)),tiled.to_global(Vector3(a.x,a.y,a.z))])
	var station=district.get_node("building_station")
	var body:MeshInstance3D=station.get_node("Masonry")
	bounds=body.mesh.get_aabb()
	record("station",[body.to_global(Vector3(bounds.position.x,bounds.end.y,bounds.end.z)),body.to_global(bounds.end)])
	var tip=station.find_children("Finial","MeshInstance3D",true,false)[0]
	record("tower",[tip.to_global(Vector3.UP*tip.mesh.get_aabb().end.y)])
	var bridge=world.common.get_node("StoneBridge")
	record("bridge",[bridge.to_global(Vector3(-8,0,3)),bridge.to_global(Vector3(0,bridge.get_meta("arch_crown",-.60),3)),bridge.to_global(Vector3(8,0,3))])
	var light=world.common.get_node("LightOnTheHeadland")
	record("light",[light.to_global(Vector3(0,8.89,0))])
	var bank=[]
	for v in art_layout.districts[0].boundary:
		bank.append(Vector3(v[0],0,v[1]))
	record("shore",bank)
	var ridge=[]
	for layer in world.common.find_children("DistantRange*","MeshInstance3D",true,false):
		var verts=layer.mesh.surface_get_arrays(0)[Mesh.ARRAY_VERTEX]
		for v in verts:
			if v.y>0: ridge.append(layer.to_global(v))
	record("peaks",ridge)
	write_json("projection",landmarks)
	if options.has("details"):
		for pose in [["Eaves",[-43.2,1.58,29.4],[-49.4,2.25,29.8]],["Tide",[-32.6,-1.0,35.5],[-40.9,-2.15,32.1]],["Bridge",[4,1.66,1.85],[-27,5,-8]]]:
			var m=pose[1]; var t=pose[2]
			cam.position=Vector3(m[0],m[1],m[2]); cam.look_at(Vector3(t[0],t[1],t[2]))
			cam.fov=57
			await shoot(pose[0])
	write_json("cameras",poses)
	quit(0)

func record(key:String,points:Array):
	var arr=[]
	for pt in points:
		var uv=cam.unproject_position(pt)/Vector2(root.size)
		arr.append([uv.x,uv.y])
	landmarks[key]=arr

func shoot(label:String):
	await process_frame
	await RenderingServer.frame_post_draw
	var photo=root.get_texture().get_image()
	if photo.save_png(folder.path_join(label+".png"))!=OK: quit(1)
	poses.append({"file":label+".png","size":[photo.get_width(),photo.get_height()],"eye":[cam.position.x,cam.position.y,cam.position.z],"forward":[-cam.basis.z.x,-cam.basis.z.y,-cam.basis.z.z],"vfov":cam.fov,"physics_tick":Engine.get_physics_frames()})

func write_json(label:String,data):
	var f=FileAccess.open(folder.path_join(label+".json"),FileAccess.WRITE)
	f.store_string(JSON.stringify(data,"  "))

func shoot_motion():
	var no_image:=DisplayServer.get_name()=="headless"
	var player=world.player
	var hall=world.districts.A.get_node("building_market")
	var side:Vector3=hall.to_global(Vector3(-8.55,0,1.82))
	var back:Vector3=hall.to_global(Vector3(-8.55,0,-4.28))
	var rear_window:Vector3=hall.to_global(Vector3(-4.8,1.85,-2.82))
	var route=[
		[Vector3(5.4,0,.85),Vector3(-28,8,-8),1.8,"bridge"],
		[Vector3(-7.8,0,.85),Vector3(-27,4.5,-8),3.6,"bridge"],
		[Vector3(-13.3,0,5.6),Vector3(-37,3.5,17),3.0,"station approach"],
		[Vector3(-18.5,0,13.2),Vector3(-45,3.7,25),3.4,"quay"],
		[Vector3(-28.8,0,18.7),Vector3(-49,3.3,27.4),3.5,"quay"],
		[Vector3(-39.4,0,25.1),Vector3(-52,3.1,28.1),3.3,"market approach"],
		[hall.to_global(Vector3(8.35,0,1.82)),hall.to_global(Vector3(-3,2.3,1.12)),2.55,"east opening"],
		[hall.to_global(Vector3(2.7,0,1.82)),hall.to_global(Vector3(-4.8,2.21,.1)),2.35,"under eaves"],
		[hall.to_global(Vector3(-3.3,0,1.82)),hall.to_global(Vector3(-6.9,1.73,-.15)),2.15,"under eaves"],
		[side,hall.to_global(Vector3(-7.2,1.75,-1.93)),1.85,"west opening"],
		[back,hall.to_global(Vector3(-6.9,1.8,-2.28)),1.55,"corner"],
		[hall.to_global(Vector3(-4.8,0,-4.28)),rear_window,1.40,"side alley"]]
	player.position=Vector3(5.6,1.51,.85)
	player.velocity=Vector3.ZERO
	player.walking=Vector3.ZERO
	cam.global_position=player.eye.global_position
	cam.fov=65
	cam.look_at(Vector3(-28,8,-8))
	world.set_physics_process(true)
	var idx:=0
	var ticks:=0
	var best:=INF
	var stuck:=0
	var frames:=0
	var markers:=[]
	while idx<route.size():
		await physics_frame
		var goal:Vector3=route[idx][0]
		var delta:Vector3=goal-player.global_position
		delta.y=0
		if delta.length()<.12:
			markers.append({"segment":route[idx][3],"frame":frames,"position":str(player.global_position)})
			idx+=1
			best=INF
			stuck=0
			continue
		if delta.length()<best-.05:
			best=delta.length()
			stuck=0
		else: stuck+=1
		if stuck>140 or ticks>6000 or player.global_position.y < -1.0:
			push_error("Blocked motion route at %s toward %s" % [player.global_position,goal])
			write_json("route-failure",markers)
			quit(1)
			return
		player.walking=delta.normalized()*float(route[idx][2])/player.WALK_SPEED
		cam.global_position=player.eye.global_position
		var gaze:Vector3=route[idx][1]-cam.global_position
		var desire:=Basis.looking_at(gaze.normalized(),Vector3.UP)
		cam.basis=cam.basis.slerp(desire,.052).orthonormalized()
		if ticks%4==0:
			if not no_image:
				await RenderingServer.frame_post_draw
				var photo:=root.get_texture().get_image()
				if photo.save_jpg(folder.path_join("frame_%04d.jpg"%frames),.91)!=OK: quit(1);return
			var eye:=cam.global_position
			var fwd:=-cam.global_basis.z
			poses.append({"frame":frames,"time_s":ticks/60.,"eye":[eye.x,eye.y,eye.z],"forward":[fwd.x,fwd.y,fwd.z],"vfov":cam.fov,"segment":route[idx][3],"physics_tick":Engine.get_physics_frames()})
			frames+=1
		ticks+=1
	player.walking=Vector3.ZERO
	write_json("cameras",poses)
	write_json("walk",{"frames":frames,"fps":15,"waypoints":markers,"complete":true,"physics_capsule":true})
	quit(0)

