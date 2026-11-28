extends CharacterBody3D

const WALK_SPEED := 5.5
var eye := Camera3D.new()
var driven := false
var walking := Vector3.ZERO
var pitch := 0.0

func _ready() -> void:
	var capsule := CapsuleShape3D.new()
	capsule.radius = 0.30
	capsule.height = 1.72
	var body := CollisionShape3D.new()
	body.shape = capsule
	body.position.y = 0.87
	add_child(body)
	eye.position.y = 1.55
	eye.fov = 68.0
	eye.near = 0.06
	eye.far = 550.0
	add_child(eye)
	eye.make_current()
	floor_snap_length = 0.30

func _unhandled_input(event: InputEvent) -> void:
	if driven:
		return
	if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		rotate_y(-event.relative.x * 0.0022)
		pitch = clampf(pitch - event.relative.y * 0.0022, -1.47, 1.47)
		eye.rotation.x = pitch

func _physics_process(delta: float) -> void:
	var direction := walking
	if not driven:
		var x := float(Input.is_physical_key_pressed(KEY_D) or Input.is_key_pressed(KEY_RIGHT)) - float(Input.is_physical_key_pressed(KEY_A) or Input.is_key_pressed(KEY_LEFT))
		var z := float(Input.is_physical_key_pressed(KEY_S) or Input.is_key_pressed(KEY_DOWN)) - float(Input.is_physical_key_pressed(KEY_W) or Input.is_key_pressed(KEY_UP))
		direction = global_basis * Vector3(x, 0.0, z).normalized()
	velocity.x = direction.x * WALK_SPEED
	velocity.z = direction.z * WALK_SPEED
	velocity.y -= 18.0 * delta
	move_and_slide()
	if is_on_floor():
		velocity.y = 0.0

func look_at_target(point: Vector3) -> void:
	if eye.global_position.distance_to(point) > 0.03:
		eye.look_at(point, Vector3.UP)
