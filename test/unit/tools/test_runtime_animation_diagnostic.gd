extends "res://addons/gut/test.gd"

const Diagnostic = preload("res://addons/godot_mcp/runtime/animation_diagnostic.gd")

func _fixture(target: String = "Rig:Bone", skin_path: String = "../Rig", second_rig: bool = false, extra_missing_tracks: int = 0, play_clip: bool = true) -> Dictionary:
	var actor := Node3D.new()
	actor.name = "Actor"
	add_child_autofree(actor)
	var rig := Skeleton3D.new()
	rig.name = "Rig"
	rig.add_bone("Bone")
	actor.add_child(rig)
	if second_rig:
		var other := Skeleton3D.new()
		other.name = "OtherRig"
		other.add_bone("Bone")
		actor.add_child(other)
	var mesh := MeshInstance3D.new()
	mesh.name = "Mesh"
	mesh.skin = Skin.new()
	mesh.skin.add_bind(0, Transform3D.IDENTITY)
	mesh.skeleton = NodePath(skin_path)
	actor.add_child(mesh)
	var player := AnimationPlayer.new()
	player.name = "Player"
	actor.add_child(player)
	var animation := Animation.new()
	animation.length = 2.0
	animation.loop_mode = Animation.LOOP_LINEAR
	_append_track(animation, target)
	if second_rig:
		_append_track(animation, "OtherRig:Bone")
	for index in extra_missing_tracks:
		_append_track(animation, "Missing%d:Bone" % index)
	var library := AnimationLibrary.new()
	library.add_animation("active", animation)
	player.add_animation_library("", library)
	if play_clip:
		player.play("active")
	return {"player": player, "rig": rig}

func _append_track(animation: Animation, target: String) -> void:
	var track: int = animation.add_track(Animation.TYPE_POSITION_3D)
	animation.track_set_path(track, NodePath(target))
	animation.track_insert_key(track, 0.0, Vector3.ZERO)
	animation.track_insert_key(track, 1.0, Vector3.RIGHT)

func test_observes_bone_motion_and_valid_mesh_link_without_mutating_playback() -> void:
	var f: Dictionary = _fixture()
	var result: Dictionary = await Diagnostic.observe(f.player)
	assert_eq(result.get("diagnosis"), "motion_observed")
	assert_eq(result.get("selected_skeleton_tracks"), 1)
	assert_eq(result.get("moved_bone_count"), 1)
	assert_eq(result.get("mesh_links", {}).get("linked_count"), 1)
	assert_eq(result.get("playback_positions", []).size(), 3)
	assert_true(result.get("playback_advanced", false))
	assert_eq(f.player.current_animation, "active")
	assert_eq(f.player.speed_scale, 1.0)

func test_unresolved_bone_track_does_not_claim_motion() -> void:
	var f: Dictionary = _fixture("Rig:OtherBone")
	var result: Dictionary = await Diagnostic.observe(f.player)
	assert_eq(result.get("diagnosis"), "track_targets_unresolved")
	assert_eq(result.get("unresolved_track_count"), 1)
	assert_eq(result.get("unresolved_tracks", [{}])[0].get("reason"), "target_bone_missing")
	assert_eq(result.get("moved_bone_count"), 0)
	assert_true(result.get("playback_advanced", false))

func test_missing_skin_link_with_moving_bone() -> void:
	var f: Dictionary = _fixture("Rig:Bone", "../Missing")
	var result: Dictionary = await Diagnostic.observe(f.player)
	assert_eq(result.get("diagnosis"), "skin_link_missing")
	assert_eq(result.get("selected_skeleton_tracks"), 1)
	assert_eq(result.get("moved_bone_count"), 1)
	var links: Dictionary = result.get("mesh_links", {})
	assert_eq(links.get("broken_count"), 1)
	assert_true(String(links.get("broken", [{}])[0].get("mesh_path", "")).ends_with("/Actor/Mesh"))
	assert_eq(links.get("broken", [{}])[0].get("configured_skeleton_path"), "../Missing")

func test_multiple_target_skeletons_require_selection() -> void:
	var f: Dictionary = _fixture("Rig:Bone", "../Rig", true)
	var ambiguous: Dictionary = await Diagnostic.observe(f.player)
	assert_eq(ambiguous.get("diagnosis"), "skeleton_selection_required")
	assert_eq(ambiguous.get("candidate_paths", []).size(), 2)
	var selected: Dictionary = await Diagnostic.observe(f.player, f.rig)
	assert_eq(selected.get("diagnosis"), "motion_observed")
	assert_eq(selected.get("selected_skeleton_tracks"), 1)
	assert_eq(selected.get("other_skeleton_tracks"), 1)

func test_paused_window_is_inconclusive_not_broken() -> void:
	var f: Dictionary = _fixture()
	f.player.speed_scale = 0.0
	f.player.advance(0.0)
	var result: Dictionary = await Diagnostic.observe(f.player)
	assert_eq(result.get("diagnosis"), "playback_did_not_advance")
	assert_eq(result.get("moved_bone_count"), 0)
	assert_eq(result.get("mesh_links", {}).get("linked_count"), 1)
	assert_eq(f.player.speed_scale, 0.0)

func test_stopping_player_during_observation_interrupts_result() -> void:
	var f: Dictionary = _fixture()
	get_tree().create_timer(0.04).timeout.connect(func() -> void: f.player.stop())
	var result: Dictionary = await Diagnostic.observe(f.player)
	assert_eq(result.get("diagnosis"), "observation_interrupted")

func test_sample_report_caps_issue_examples() -> void:
	var f: Dictionary = _fixture("Rig:Bone", "../Rig", false, 36, false)
	var inspection: Dictionary = Diagnostic._inspect_tracks(f.player.get_parent(), f.player.get_animation("active"))
	assert_eq(inspection.get("unresolved_count"), 36)
	assert_eq(inspection.get("unresolved", []).size(), 24)
	assert_eq(inspection.get("resolved_count"), 1)

func test_reports_no_current_clip_without_starting_it() -> void:
	var f: Dictionary = _fixture()
	f.player.stop()
	var result: Dictionary = await Diagnostic.observe(f.player)
	assert_eq(result.get("diagnosis"), "no_current_animation")
	assert_false(f.player.is_playing())

