extends SceneTree
## Bake a single small panorama for the Compatibility renderer. No per-frame noise.

func _initialize() -> void:
	var wind := FastNoiseLite.new()
	wind.noise_type = FastNoiseLite.TYPE_SIMPLEX_SMOOTH
	wind.fractal_octaves = 4
	wind.frequency = 1.0
	wind.seed = 421
	var paper := RandomNumberGenerator.new()
	paper.seed = 552
	var width := 1024
	var height := 512
	var image := Image.create_empty(width, height, false, Image.FORMAT_RGB8)
	var horizon := Color("#cddfd9")
	var blue := Color("#669cd0")
	var cloud := Color("#fff6df")
	var cloud_shadow := Color("#b7cbdc")
	for y in height:
		var pitch := PI * (0.5 - (y + 0.5) / height)
		var altitude := sin(pitch)
		for x in width:
			var az := TAU * x / width
			var n := Vector3(cos(az) * cos(pitch), altitude, sin(az) * cos(pitch))
			var wash := wind.get_noise_3dv(n * 10.5)
			var sky := horizon.lerp(blue, smoothstep(-0.08, 0.58, altitude))
			sky = sky.lerp(cloud, wash * 0.06 + 0.05)
			var projection := n / (0.19 + maxf(altitude, 0.0))
			var cloud_pos := Vector3(projection.x * 1.45, projection.y * 2.1, projection.z * 1.45)
			var density := wind.get_noise_3dv(cloud_pos) + 0.11 * wash
			var soft_edge := smoothstep(-0.11, 0.15, density) * smoothstep(-0.015, 0.11, altitude)
			var light := smoothstep(-0.12, 0.23, density + 0.35 * altitude)
			var paint := sky.lerp(cloud_shadow.lerp(cloud, light), soft_edge * 0.93)
			var grain := paper.randf_range(-0.009, 0.009)
			image.set_pixel(x, y, Color(paint.r + grain, paint.g + grain, paint.b + grain))
	image.generate_mipmaps()
	var result := ResourceSaver.save(image, "res://art/harbor_sky.res", ResourceSaver.FLAG_COMPRESS)
	quit(0 if result == OK else 1)
