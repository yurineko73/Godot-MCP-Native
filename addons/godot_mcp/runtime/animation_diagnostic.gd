extends RefCounted
## Passive inspection of one running AnimationPlayer and its 3D rig.
## Motion is an observation, not proof that this player caused a change or rendered it.

const SAMPLE_COUNT: int = 3
const SAMPLE_INTERVAL_SECONDS: float = 0.15
const MAX_SCAN_NODES: int = 2048
const MAX_TRACKS: int = 1024
const MAX_BONES: int = 512
const MAX_EXAMPLES: int = 24
const MAX_LABEL_LENGTH: int = 512

static func observe(player: AnimationPlayer, explicit_skeleton: Skeleton3D = null) -> Dictionary:
	var animation_root: Node = player.get_node_or_null(player.root_node)
	if not animation_root:
		return {"error": "AnimationPlayer root_node does not resolve"}
	var clip_name: StringName = player.current_animation
	if clip_name.is_empty():
		return {"diagnosis": "no_current_animation", "node_path": _label(player.get_path())}
	var clip: Animation = player.get_animation(clip_name)
	if not clip:
		return {"error": "Current animation is unavailable"}
	if clip.get_track_count() > MAX_TRACKS:
		return {"error": "Current animation exceeds the diagnostic track limit (%d)" % MAX_TRACKS}

	var scope: Node = animation_root
	if explicit_skeleton and scope != explicit_skeleton and not scope.is_ancestor_of(explicit_skeleton):
		scope = player.get_tree().current_scene
	if not scope:
		return {"error": "A current runtime scene is required"}
	if explicit_skeleton and explicit_skeleton != scope and not scope.is_ancestor_of(explicit_skeleton):
		return {"error": "Selected Skeleton3D must be inside the scoped runtime scene"}
	var scene_scan: Dictionary = _scan_scope(scope)
	var tracks: Dictionary = _inspect_tracks(animation_root, clip)
	var skeleton: Skeleton3D = explicit_skeleton
	if not skeleton:
		var candidates: Array = tracks.rigs.values()
		if candidates.is_empty():
			candidates = scene_scan.rigs
		if candidates.size() != 1 or (tracks.rigs.is_empty() and scene_scan.truncated):
			var paths: Array[String] = []
			for candidate in candidates:
				if paths.size() >= MAX_EXAMPLES:
					break
				paths.append(_label(candidate.get_path()))
			return {
				"diagnosis": "skeleton_not_found" if candidates.is_empty() and not scene_scan.truncated else "skeleton_selection_required",
				"candidate_paths": paths,
				"scan_truncated": scene_scan.truncated,
				"node_path": _label(player.get_path()),
				"animation": _label(clip_name),
			}
		skeleton = candidates[0]
	var total_bones: int = skeleton.get_bone_count()
	if total_bones > MAX_BONES:
		return {"error": "Selected Skeleton3D exceeds the diagnostic bone limit (%d)" % MAX_BONES}

	var tree: SceneTree = player.get_tree()
	var initial_scene_id: int = tree.current_scene.get_instance_id() if tree.current_scene else 0
	var mesh_links: Dictionary = _inspect_mesh_links(scene_scan, skeleton, tracks.rigs.size() <= 1)
	var selected_tracks: int = int(tracks.count_by_rig.get(skeleton.get_instance_id(), 0))
	var positions: Array[float] = []
	var initial_poses: Array[Transform3D] = []
	var moved_indexes: Dictionary = {}
	var observed_start_usec: int = Time.get_ticks_usec()
	for sample in SAMPLE_COUNT:
		if sample > 0:
			await tree.create_timer(SAMPLE_INTERVAL_SECONDS, true, false, true).timeout
		var scene_id: int = tree.current_scene.get_instance_id() if tree.current_scene else 0
		if not is_instance_valid(player) or not is_instance_valid(skeleton) or scene_id != initial_scene_id:
			return {"diagnosis": "observation_interrupted", "reason": "scene_or_node_changed"}
		if (not player.is_inside_tree() or not skeleton.is_inside_tree()
			or player.current_animation != clip_name or skeleton.get_bone_count() != total_bones
			or player.get_animation(clip_name) != clip):
			return {"diagnosis": "observation_interrupted", "reason": "animation_or_rig_changed"}
		positions.append(player.current_animation_position)
		for index in total_bones:
			var pose: Transform3D = skeleton.get_bone_global_pose(index)
			if sample == 0:
				initial_poses.append(pose)
			elif not pose.is_equal_approx(initial_poses[index]):
				moved_indexes[index] = true

	var moved_names: Array[String] = []
	for index in moved_indexes:
		if moved_names.size() >= MAX_EXAMPLES:
			break
		moved_names.append(_label(skeleton.get_bone_name(index)))
	var playback_advanced: bool = not is_equal_approx(positions[0], positions[1]) or not is_equal_approx(positions[1], positions[2])
	var findings: Array[String] = []
	if tracks.unresolved_count > 0:
		findings.append("track_targets_unresolved")
	if selected_tracks == 0:
		findings.append("no_transform_tracks_for_selected_skeleton")
	if mesh_links.broken_count > 0:
		findings.append("skin_link_missing")
	if mesh_links.linked_count == 0 and mesh_links.broken_count == 0 and not scene_scan.truncated:
		findings.append("no_linked_skinned_mesh_found")
	if not playback_advanced:
		findings.append("playback_did_not_advance")
	if moved_indexes.is_empty():
		findings.append("no_bone_motion_observed")
	return {
		"diagnosis": findings[0] if not findings.is_empty() else "motion_observed",
		"findings": findings,
		"node_path": _label(player.get_path()),
		"animation": _label(clip_name),
		"skeleton_path": _label(skeleton.get_path()),
		"is_playing": player.is_playing(),
		"playback_positions": positions,
		"playback_advanced": playback_advanced,
		"observation_ms": (Time.get_ticks_usec() - observed_start_usec) / 1000.0,
		"bone_count": total_bones,
		"moved_bone_count": moved_indexes.size(),
		"moved_bones": moved_names,
		"selected_skeleton_tracks": selected_tracks,
		"other_skeleton_tracks": tracks.resolved_count - selected_tracks,
		"unresolved_track_count": tracks.unresolved_count,
		"unresolved_tracks": tracks.unresolved,
		"ignored_track_count": tracks.ignored_count,
		"mesh_links": mesh_links,
		"scope_path": _label(scope.get_path()) if is_instance_valid(scope) and scope.is_inside_tree() else "",
		"scan_truncated": scene_scan.truncated,
	}

static func _label(value: Variant) -> String:
	var text: String = str(value)
	return text if text.length() <= MAX_LABEL_LENGTH else text.left(MAX_LABEL_LENGTH - 3) + "..."

static func _scan_scope(scope: Node) -> Dictionary:
	var rigs: Array[Skeleton3D] = []
	var skinned_meshes: Array[MeshInstance3D] = []
	var pending: Array[Node] = [scope]
	var frontier_index: int = 0
	var truncated: bool = false
	while frontier_index < pending.size():
		var current: Node = pending[frontier_index]
		frontier_index += 1
		if current is Skeleton3D:
			rigs.append(current)
		elif current is MeshInstance3D and current.skin:
			skinned_meshes.append(current)
		var capacity: int = MAX_SCAN_NODES - pending.size()
		var child_count: int = current.get_child_count()
		if child_count > capacity:
			truncated = true
		for index in mini(child_count, capacity):
			pending.append(current.get_child(index))
	return {"rigs": rigs, "skinned_meshes": skinned_meshes, "truncated": truncated}

static func _inspect_tracks(animation_root: Node, animation: Animation) -> Dictionary:
	var rigs: Dictionary = {}
	var count_by_rig: Dictionary = {}
	var unresolved: Array[Dictionary] = []
	var unresolved_count: int = 0
	var ignored_count: int = 0
	var resolved_count: int = 0
	for index in animation.get_track_count():
		var type: int = animation.track_get_type(index)
		if not animation.track_is_enabled(index) or type not in [Animation.TYPE_POSITION_3D, Animation.TYPE_ROTATION_3D, Animation.TYPE_SCALE_3D]:
			ignored_count += 1
			continue
		var path: NodePath = animation.track_get_path(index)
		# A 3D transform track with no subname animates a Node3D, not a skeleton bone.
		if path.get_subname_count() == 0:
			ignored_count += 1
			continue
		var target_path: NodePath = NodePath(path.get_concatenated_names())
		var target: Node = animation_root if target_path.is_empty() else animation_root.get_node_or_null(target_path)
		var reason: String = ""
		if not target:
			reason = "target_node_missing"
		elif not target is Skeleton3D:
			reason = "target_not_skeleton_3d"
		elif path.get_subname_count() != 1 or target.find_bone(path.get_subname(0)) < 0:
			reason = "target_bone_missing"
		if not reason.is_empty():
			unresolved_count += 1
			if unresolved.size() < MAX_EXAMPLES:
				unresolved.append({"index": index, "path": _label(path), "reason": reason})
			continue
		var rig_id: int = target.get_instance_id()
		rigs[rig_id] = target
		count_by_rig[rig_id] = int(count_by_rig.get(rig_id, 0)) + 1
		resolved_count += 1
	return {
		"rigs": rigs,
		"count_by_rig": count_by_rig,
		"resolved_count": resolved_count,
		"ignored_count": ignored_count,
		"unresolved_count": unresolved_count,
		"unresolved": unresolved,
	}

static func _inspect_mesh_links(scene_scan: Dictionary, skeleton: Skeleton3D, one_tracked_rig: bool) -> Dictionary:
	var output: Dictionary = {
		"linked_count": 0, "linked": [], "broken_count": 0, "broken": [],
		"other_skeleton_count": 0, "unattributed_missing_count": 0,
	}
	var single_rig_scope: bool = scene_scan.rigs.size() == 1 and not scene_scan.truncated and one_tracked_rig
	for candidate in scene_scan.skinned_meshes:
		var mesh: MeshInstance3D = candidate
		var target: Node = mesh.get_node_or_null(mesh.skeleton)
		if target == skeleton:
			output.linked_count += 1
			if output.linked.size() < MAX_EXAMPLES:
				output.linked.append(_label(mesh.get_path()))
		elif target is Skeleton3D:
			output.other_skeleton_count += 1
		elif single_rig_scope or skeleton.is_ancestor_of(mesh):
			output.broken_count += 1
			if output.broken.size() < MAX_EXAMPLES:
				output.broken.append({
					"mesh_path": _label(mesh.get_path()),
					"configured_skeleton_path": _label(mesh.skeleton),
					"reason": "target_not_skeleton_3d" if target else "target_node_missing",
				})
		else:
			# Avoid claiming an unlinked mesh elsewhere in a multi-rig scene belongs here.
			output.unattributed_missing_count += 1
	return output

