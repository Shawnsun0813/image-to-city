extends "res://tools/art_review.gd"
const Pose=preload("res://art/market_view.gd")

func run():
	for arg in OS.get_cmdline_user_args():
		var pair=arg.trim_prefix("--").split("=",true,1)
		options[pair[0]]=pair[1] if pair.size()>1 else true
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
	if world.common==null: quit(1);return
	cam=Camera3D.new()
	world.add_child(cam)
	cam.near=.06
	cam.far=620
	cam.current=true
	world.set_physics_process(false)
	for id in world.stream_bounds: world.load_district(id)
	var overview=world.common.get_node("Overview")
	cam.global_transform=overview.global_transform
	cam.fov=overview.get_meta("fov")
	await shoot("Overview")
	var player=world.player
	player.global_position=Pose.point(Pose.EYE)-Vector3.UP*1.60
	player.velocity=Vector3.ZERO
	player.walking=Vector3.ZERO
	world.set_physics_process(true)
	for i in 5: await physics_frame
	cam.position=Pose.point(Pose.EYE)
	cam.look_at(Pose.point(Pose.GAZE))
	cam.fov=Pose.FOV
	await shoot("MarketEye")
	write_json("locked-cameras",poses)
	if not options.has("motion"): quit(0);return
	poses.clear()
	var start:Vector3=player.global_position
	for k in 300:
		await physics_frame
		var u:=clampf((k-110.)/166.,0.,1.)
		u=u*u*(3.-2.*u)
		var direction:=Vector3(1,0,0) if k<122 else Vector3(.54,0,.84)
		if k>211: direction=Vector3.ZERO
		player.walking=direction.rotated(Vector3.UP,Pose.ANGLE)*.31
		cam.position=player.global_position+Vector3.UP*1.61
		var forward:Vector3=(Pose.point(Pose.GAZE)-Pose.point(Pose.EYE)).normalized()
		var final:Vector3=(Pose.point(Vector3(.3,1.35,-1.65))-cam.position).normalized()
		cam.look_at(cam.position+forward.slerp(final,u),Vector3.UP)
		if player.global_position.distance_to(start)>8 or player.global_position.y < -3.0:
			push_error("Review path left the fish landing")
			quit(2);return
		if k%4==0:
			await RenderingServer.frame_post_draw
			var image=root.get_texture().get_image()
			if image.save_jpg(folder.path_join("frame_%03d.jpg"%(k/4)),.94)!=OK: quit(1);return
			poses.append({"frame":k/4,"eye":[cam.position.x,cam.position.y,cam.position.z],"forward":-cam.basis.z,"player":player.position,"on_floor":player.is_on_floor()})
	player.walking=Vector3.ZERO
	write_json("walk",{"start":start,"end":player.global_position,"travel_m":start.distance_to(player.global_position),"fps":15,"frames":poses})
	quit(0 if start.distance_to(player.global_position)>2.0 else 2)

