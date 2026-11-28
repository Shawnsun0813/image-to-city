extends RefCounted
# Quay coordinates: +X follows the bank towards the bridge, +Z faces the water.
const ORIGIN := Vector3(-46.0, 0.0, 34.8)
const ANGLE := 0.54105207
const EYE := Vector3(-2.45, 1.60, -.48)
const GAZE := Vector3(12.0, 0.62, 1.35)
const FOV := 68.0

static func point(local:Vector3) -> Vector3:
	return ORIGIN + local.rotated(Vector3.UP, ANGLE)

