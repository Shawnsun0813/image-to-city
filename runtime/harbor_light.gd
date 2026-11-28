extends Node3D

func _ready() -> void:
	var env := Environment.new()
	if DisplayServer.get_name() != "headless":
		var sky_material := PanoramaSkyMaterial.new()
		sky_material.panorama = ImageTexture.create_from_image(preload("res://art/harbor_sky.res"))
		var sky := Sky.new()
		sky.sky_material = sky_material
		sky.radiance_size = Sky.RADIANCE_SIZE_32
		env.sky = sky
		env.background_mode = Environment.BG_SKY
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color("#fff3da")
	env.ambient_light_sky_contribution = 0.0
	env.ambient_light_energy = 0.62
	env.reflected_light_source = Environment.REFLECTION_SOURCE_DISABLED
	var world_env := WorldEnvironment.new()
	world_env.environment = env
	add_child(world_env)
	var sun := DirectionalLight3D.new()
	sun.light_color = Color("#fff7ed")
	sun.light_energy = 0.53
	sun.rotation_degrees = Vector3(-52, -32, 0)
	sun.shadow_enabled = true
	sun.directional_shadow_mode = DirectionalLight3D.SHADOW_PARALLEL_2_SPLITS
	sun.directional_shadow_max_distance = 64.0
	sun.shadow_bias = 0.042
	add_child(sun)

