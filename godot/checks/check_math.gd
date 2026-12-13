extends SceneTree
## Acceptance check for TideSpatial and TideDuck math helpers.

func _initialize() -> void:
	var c := TideCheck.new()
	_spatial(c)
	_duck(c)
	quit(c.finish("check_math"))

func _spatial(c: TideCheck) -> void:
	var listener := Vector3.ZERO
	c.expect_near(TideSpatial.gain_db(listener, Vector3(0.0, 0.0, -1.0), 1.0, 8.0), 0.0, 0.0001, "gain is unity at reference distance")
	c.expect_near(TideSpatial.gain_db(listener, Vector3(0.0, 0.0, -0.5), 1.0, 8.0), 0.0, 0.0001, "gain is unity inside reference distance")
	c.expect_near(TideSpatial.gain_db(listener, Vector3(0.0, 0.0, -2.0), 1.0, 8.0), -6.0206, 0.0002, "gain falls with inverse distance")
	c.expect_near(TideSpatial.gain_db(listener, Vector3(0.0, 0.0, -4.0), 1.0, 4.0), -12.0412, 0.0002, "gain uses max distance at clamp")
	c.expect_near(TideSpatial.gain_db(listener, Vector3(0.0, 0.0, -10.0), 1.0, 4.0), -12.0412, 0.0002, "gain stays continuous beyond max distance")
	c.expect_near(TideSpatial.pan(listener, 0.0, Vector3(2.0, 0.0, 0.0)), 1.0, 0.0001, "yaw zero places positive X on the right")
	c.expect_near(TideSpatial.pan(listener, 0.0, Vector3(-2.0, 0.0, 0.0)), -1.0, 0.0001, "yaw zero places negative X on the left")
	c.expect_near(TideSpatial.pan(listener, 0.0, Vector3(0.0, 0.0, -2.0)), 0.0, 0.0001, "yaw zero faces negative Z")
	c.expect_near(TideSpatial.pan(listener, PI / 2.0, Vector3(0.0, 0.0, -2.0)), 1.0, 0.0001, "yaw rotation maps listener right into world space")
	c.expect_near(TideSpatial.pan(listener, 0.7, listener), 0.0, 0.0001, "pan is centered at zero distance")
	var center_gains := TideSpatial.pan_gains(0.0)
	c.expect_near(center_gains.x, 0.7071068, 0.0001, "center pan has equal left gain")
	c.expect_near(center_gains.y, 0.7071068, 0.0001, "center pan has equal right gain")
	var left_gains := TideSpatial.pan_gains(-1.0)
	var right_gains := TideSpatial.pan_gains(1.0)
	c.expect_near(left_gains.x, 1.0, 0.0001, "hard left keeps full left gain")
	c.expect_near(left_gains.y, 0.0, 0.0001, "hard left mutes right gain")
	c.expect_near(right_gains.x, 0.0, 0.0001, "hard right mutes left gain")
	c.expect_near(right_gains.y, 1.0, 0.0001, "hard right keeps full right gain")
	var angled_gains := TideSpatial.pan_gains(0.35)
	c.expect_near(angled_gains.length_squared(), 1.0, 0.0001, "pan gains preserve equal power")

func _duck(c: TideCheck) -> void:
	var depth_db := -5.0
	var attack_frames := 1680
	var hold_frames := 18960
	var release_frames := 34080
	c.expect_near(TideDuck.db_at(depth_db, attack_frames, hold_frames, release_frames, 0), 0.0, 0.0001, "duck begins at unity")
	c.expect_near(TideDuck.db_at(depth_db, attack_frames, hold_frames, release_frames, 840), -2.5, 0.0001, "duck attack midpoint is linear in dB")
	c.expect_near(TideDuck.db_at(depth_db, attack_frames, hold_frames, release_frames, 1680), -5.0, 0.0001, "duck reaches depth at attack end")
	c.expect_near(TideDuck.db_at(depth_db, attack_frames, hold_frames, release_frames, 20640), -5.0, 0.0001, "duck holds depth through hold end")
	c.expect_near(TideDuck.db_at(depth_db, attack_frames, hold_frames, release_frames, 37680), -2.5, 0.0001, "duck release midpoint is linear in dB")
	c.expect_eq(TideDuck.db_at(depth_db, attack_frames, hold_frames, release_frames, 54720), 0.0, "duck is zero at release end")
	c.expect_eq(TideDuck.db_at(depth_db, attack_frames, hold_frames, release_frames, 54721), 0.0, "duck is zero after release")
	c.expect_eq(TideDuck.db_at(depth_db, attack_frames, hold_frames, release_frames, -1), 0.0, "duck is zero before elapsed time")
